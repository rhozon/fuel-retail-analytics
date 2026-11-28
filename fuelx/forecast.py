"""Monthly fuel sales by state, region and country: forecasts at every level, reconciled.

Models, each fitted on the past only at every forecast origin (rolling origin, 12 months ahead):
* seasonal naive: the same month a year earlier;
* ETS: exponential smoothing on the log of sales, damped additive trend, additive seasonality;
* a global gradient-boosting model across all states, on lags and calendar features, forecasting
  recursively.
Forecasts of the 33 series of each product (Brazil, 5 regions, 27 states) are then reconciled
with MinT so that states add up to regions and regions to the country.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from . import reconcile
from .data import STATE_REGION

H = 12


def hierarchy(sales: pd.DataFrame, product: str) -> tuple[pd.DataFrame, np.ndarray, list[str]]:
    """Wide monthly frame with columns Brazil, the regions and the states, and the summing matrix."""
    s = sales[sales["product"] == product].pivot_table(index="date", columns="state", values="m3", aggfunc="sum").sort_index()
    s = s.asfreq("MS")
    states = sorted(s.columns)
    regions = sorted(set(STATE_REGION[x] for x in states))
    agg = {"Brazil": states}
    agg.update({f"Region {r}": [x for x in states if STATE_REGION[x] == r] for r in regions})
    S = reconcile.summing_matrix(agg, states)
    wide = pd.concat([s[states].sum(axis=1).rename("Brazil")] +
                     [s[agg[f"Region {r}"]].sum(axis=1).rename(f"Region {r}") for r in regions] + [s[states]], axis=1)
    return wide, S, list(wide.columns)


def snaive(y: pd.Series, h: int = H) -> np.ndarray:
    return y.iloc[-12:].to_numpy()[:h]


def ets(y: pd.Series, h: int = H) -> tuple[np.ndarray, np.ndarray]:
    """Forecast and one-step in-sample residuals (in m3)."""
    ly = np.log(y.clip(lower=1))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(ly, trend="add", damped_trend=True, seasonal="add", seasonal_periods=12,
                                   initialization_method="estimated").fit()
    fc = np.exp(fit.forecast(h).to_numpy())
    resid = (y - np.exp(fit.fittedvalues)).to_numpy()
    return fc, resid


def _features(panel: pd.DataFrame) -> pd.DataFrame:
    """panel: long frame with series, date, y (log). Lags 1-3, 6, 12, rolling means, month."""
    p = panel.sort_values(["series", "date"]).copy()
    g = p.groupby("series")["y"]
    for k in (1, 2, 3, 6, 12):
        p[f"lag{k}"] = g.shift(k)
    p["ma3"] = g.transform(lambda v: v.shift(1).rolling(3).mean())
    p["ma12"] = g.transform(lambda v: v.shift(1).rolling(12).mean())
    p["month"] = p["date"].dt.month
    p["code"] = p["series"].astype("category").cat.codes
    return p


FEATS = ["lag1", "lag2", "lag3", "lag6", "lag12", "ma3", "ma12", "month", "code"]


def gbm_global(wide: pd.DataFrame, cols: list[str], h: int = H, seed: int = 0) -> np.ndarray:
    """One model for all bottom series, trained on log sales minus each series' 12-month mean,
    forecast recursively. Returns (h, len(cols)) in m3."""
    long = wide[cols].stack().rename("m3").reset_index()
    long.columns = ["date", "series", "m3"]
    long["y"] = np.log(long["m3"].clip(lower=1))
    f = _features(long).dropna()
    f["target"] = f["y"] - f["ma12"]
    X = f[FEATS].copy()
    for c in ("lag1", "lag2", "lag3", "lag6", "lag12", "ma3"):
        X[c] = X[c] - f["ma12"]
    X = X.drop(columns="ma12")
    model = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, random_state=seed,
                                          categorical_features=[X.columns.get_loc("code"), X.columns.get_loc("month")])
    model.fit(X, f["target"])
    hist = long[["date", "series", "y"]].copy()
    out = np.zeros((h, len(cols)))
    codes = dict(zip(long["series"].astype("category").cat.categories, range(len(cols))))
    last = hist["date"].max()
    for step in range(h):
        d = last + pd.DateOffset(months=step + 1)
        new = pd.DataFrame({"date": d, "series": cols, "y": np.nan})
        hist = pd.concat([hist, new], ignore_index=True)
        ff = _features(hist)
        row = ff[ff["date"] == d].copy()
        Xr = row[FEATS].copy()
        for c in ("lag1", "lag2", "lag3", "lag6", "lag12", "ma3"):
            Xr[c] = Xr[c] - row["ma12"]
        Xr["code"] = row["series"].map(codes)
        Xr = Xr.drop(columns="ma12")
        pred = model.predict(Xr) + row["ma12"].to_numpy()
        hist.loc[hist["date"] == d, "y"] = pred
        out[step] = np.exp(pred)
    return out


def wape(f: np.ndarray, a: np.ndarray) -> float:
    return float(np.abs(f - a).sum() / np.abs(a).sum())


def backtest(wide: pd.DataFrame, S: np.ndarray, names: list[str], origins: list[pd.Timestamp], h: int = H) -> pd.DataFrame:
    """Rolling-origin evaluation. Rows: origin, step, series, model, forecast, actual."""
    nb = S.shape[1]
    bottom = names[-nb:]
    rows = []
    for o in origins:
        train = wide.loc[:o]
        test = wide.loc[o + pd.DateOffset(months=1): o + pd.DateOffset(months=h)]
        if len(test) < h:
            continue
        base_ets, resid = np.zeros((h, len(names))), np.zeros((len(train), len(names)))
        base_sn = np.zeros((h, len(names)))
        for j, c in enumerate(names):
            base_ets[:, j], resid[:, j] = ets(train[c], h)
            base_sn[:, j] = snaive(train[c], h)
        gb_bottom = gbm_global(train, bottom, h)
        gb = (S @ gb_bottom.T).T  # bottom-up for the global model
        R = resid[12:]
        rec = np.vstack([reconcile.mint(base_ets[k], S, R) for k in range(h)])
        for model, F in (("Seasonal naive", base_sn), ("ETS", base_ets), ("ETS + MinT", rec), ("Global GBM, bottom-up", gb)):
            for k in range(h):
                for j, c in enumerate(names):
                    rows.append({"origin": o, "step": k + 1, "series": c, "model": model,
                                 "forecast": float(F[k, j]), "actual": float(test[c].iloc[k])})
    return pd.DataFrame(rows)


def level_of(series: str) -> str:
    return "Brazil" if series == "Brazil" else ("region" if series.startswith("Region ") else "state")
