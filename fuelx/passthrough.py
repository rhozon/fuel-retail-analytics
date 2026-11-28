"""Asymmetric price transmission ("rockets and feathers", Borenstein, Cameron and Gilbert, 1997).

Retail price r and cost c (both in R$ per litre) share a long-run relation r = a + b c (Engle and
Granger, 1987). The short run is an error-correction model in which rises and falls of the cost
get their own coefficients:

    dr_t = k + sum_i b+_i dc+_{t-i} + sum_i b-_i dc-_{t-i} + g (r_{t-1} - a - b c_{t-1}) + e_t

with dc+ = max(dc, 0) and dc- = min(dc, 0). Symmetry is the Wald test that the sums of b+ and
b- are equal. Standard errors are Newey-West (HAC) because weekly residuals are autocorrelated.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm


def asymmetric_ecm(r: pd.Series, c: pd.Series, lags: int = 3, hac_lags: int = 4) -> dict:
    df = pd.concat([r.rename("r"), c.rename("c")], axis=1).dropna()
    lr = sm.OLS(df["r"], sm.add_constant(df["c"])).fit()
    a, b = lr.params["const"], lr.params["c"]
    ect = df["r"] - a - b * df["c"]
    dr, dc = df["r"].diff(), df["c"].diff()
    X = pd.DataFrame(index=df.index)
    for i in range(lags + 1):
        X[f"up{i}"] = dc.clip(lower=0).shift(i)
        X[f"dn{i}"] = dc.clip(upper=0).shift(i)
    X["ect"] = ect.shift(1)
    d = pd.concat([dr.rename("dr"), X], axis=1).dropna()
    fit = sm.OLS(d["dr"], sm.add_constant(d.drop(columns="dr"))).fit(cov_type="HAC", cov_kwds={"maxlags": hac_lags})
    up = [float(fit.params[f"up{i}"]) for i in range(lags + 1)]
    dn = [float(fit.params[f"dn{i}"]) for i in range(lags + 1)]
    R = np.zeros((1, len(fit.params)))
    names = list(fit.params.index)
    for i in range(lags + 1):
        R[0, names.index(f"up{i}")] = 1
        R[0, names.index(f"dn{i}")] = -1
    w = fit.wald_test(R, scalar=True)
    return {"beta_up": up, "beta_down": dn, "adjustment": float(fit.params["ect"]), "adjustment_se": float(fit.bse["ect"]),
            "long_run": float(b), "long_run_const": float(a), "symmetry_p": float(w.pvalue),
            "sum_up": float(sum(up)), "sum_down": float(sum(dn)), "n": int(fit.nobs), "lags": lags}


def cumulative_response(fit: dict, horizon: int = 26) -> tuple[np.ndarray, np.ndarray]:
    """Cumulative change of the retail price after a permanent 1-unit rise (and fall) of the cost,
    in units of the cost change: the curve starts with the short-run coefficients and converges to
    the long-run pass-through through the error correction."""
    out = []
    for key in ("beta_up", "beta_down"):
        beta = fit[key]
        r, path = 0.0, []
        for t in range(horizon + 1):
            dr = (beta[t] if t < len(beta) else 0.0) + fit["adjustment"] * (r - fit["long_run"] * (1.0 if t > 0 else 0.0))
            if t == 0:
                dr = beta[0]
            r += dr
            path.append(r)
        out.append(np.array(path))
    return out[0], out[1]


def pump_path(irf_pump: dict, shock: float) -> np.ndarray:
    """Expected change of the pump price, week by week, after a permanent change `shock` (R$/l) of
    the distribution price, using the rise or the fall curve according to its sign."""
    return shock * np.asarray(irf_pump["up" if shock >= 0 else "down"], float)
