"""Run the whole case: python -m fuelx.cli [--out results] [--site DIR] [--lake DIR] [--track URI] [--quick]"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import false_discovery_control

from . import competition, data, forecast, passthrough

WINDOW = ("2022-07-09", "2026-06-27")  # continuous station-level coverage (the first half of 2022 is not published)
PRODUCTS = {"GASOLINA C": "Gasoline C", "ETANOL HIDRATADO": "Hydrous ethanol", "OLEO DIESEL": "Diesel"}


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


def clean(x):
    if isinstance(x, (float, np.floating)):
        return round(float(x), 6) if math.isfinite(float(x)) else None
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (pd.Timestamp,)):
        return x.date().isoformat()
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    return x


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(data.DATA_DIR))
    ap.add_argument("--out", default="results")
    ap.add_argument("--site", default=None)
    ap.add_argument("--lake", default=None)
    ap.add_argument("--track", default=None)
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args(argv)
    root, out = Path(a.data), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    R: dict = {}

    log("silver tables")
    st = data.silver_stations(root)
    prod, dist, sales = data.silver_producer(root), data.silver_distribution(root), data.silver_sales(root)
    R["data"] = {"station_rows": len(st), "stations": int(st["cnpj"].nunique()), "municipalities": int(st["municipality"].nunique()),
                 "station_first": st["date"].min(), "station_last": st["date"].max(), "producer_last": prod["week"].max(),
                 "distribution_first": dist["week"].min(), "distribution_last": dist["week"].max(),
                 "sales_first": sales["date"].min(), "sales_last": sales["date"].max(),
                 "brand_share": st.drop_duplicates("cnpj")["brand_group"].value_counts(normalize=True).to_dict()}

    log("pass-through by state")
    g = data.gold_weekly(st, dist, prod)
    g = g[(g["week"] >= WINDOW[0]) & (g["week"] <= WINDOW[1])]
    rows, series = [], {}
    for state, x in g.groupby("state"):
        x = x.set_index("week").asfreq("W-SAT")
        retail = x["retail"].interpolate(limit=2)
        f1 = passthrough.asymmetric_ecm(retail, x["distribution"], lags=3)
        f2 = passthrough.asymmetric_ecm(x["distribution"], x["producer"], lags=3)
        up1, dn1 = passthrough.cumulative_response(f1, 26)
        up2, dn2 = passthrough.cumulative_response(f2, 26)
        rows.append({"state": state, "pump": {k: f1[k] for k in ("sum_up", "sum_down", "symmetry_p", "adjustment", "long_run", "beta_up", "beta_down")},
                     "upstream": {k: f2[k] for k in ("sum_up", "sum_down", "symmetry_p", "adjustment", "long_run", "beta_up", "beta_down")},
                     "irf_pump": {"up": up1.tolist(), "down": dn1.tolist()}, "irf_upstream": {"up": up2.tolist(), "down": dn2.tolist()}})
        series[state] = {"weeks": [d.date().isoformat() for d in x.index], "retail": retail.round(3).tolist(),
                         "distribution": x["distribution"].round(3).tolist(), "producer": x["producer"].round(3).tolist()}
    for stage in ("pump", "upstream"):
        q = false_discovery_control([r[stage]["symmetry_p"] for r in rows])
        for r, v in zip(rows, q):
            r[stage]["symmetry_q"] = float(v)
    R["passthrough"] = {"window": list(WINDOW), "states": rows,
                        "summary": {s: {"reject_5pct": int(sum(r[s]["symmetry_p"] < 0.05 for r in rows)),
                                        "reject_bh": int(sum(r[s]["symmetry_q"] < 0.05 for r in rows)),
                                        "up_larger": int(sum(r[s]["sum_up"] > r[s]["sum_down"] for r in rows)),
                                        "median_long_run": float(np.median([r[s]["long_run"] for r in rows])),
                                        "median_adjustment": float(np.median([r[s]["adjustment"] for r in rows]))}
                                    for s in ("pump", "upstream")}}
    R["series"] = series
    sp = next(r for r in rows if r["state"] == "SP")
    R["sim_reference"] = {"state": "SP", "shock": 0.2, "pump": passthrough.pump_path(sp["irf_pump"], 0.2).tolist()}

    log("competition and dispersion")
    x = competition.weekly_station_prices(st)
    pp = competition.price_position(x)
    disp = competition.dispersion(x)
    R["competition"] = {"position": pp, "dispersion_by_size": competition.dispersion_by_size(disp).to_dict(orient="records"),
                        "since": "2025-01-01",
                        "by_state": disp.groupby("state")[["cv", "p90_p10"]].median().round(4).reset_index().to_dict(orient="records")}

    log("forecasting")
    origins = pd.date_range("2023-01-01", "2025-10-01", freq="3MS")
    if a.quick:
        origins = origins[::4]
    fc, bts = {}, []
    for code, label in PRODUCTS.items():
        wide, S, names = forecast.hierarchy(sales[sales["date"] >= "2012-01-01"], code)
        bt = forecast.backtest(wide, S, names, list(origins))
        bt["product"] = label
        bts.append(bt)
        base, resid = np.zeros((12, len(names))), np.zeros((len(wide), len(names)))
        for j, c in enumerate(names):
            base[:, j], resid[:, j] = forecast.ets(wide[c])
        from . import reconcile
        rec = np.vstack([reconcile.mint(base[k], S, resid[12:]) for k in range(12)])
        future = pd.date_range(wide.index[-1] + pd.DateOffset(months=1), periods=12, freq="MS")
        fc[label] = {"history_dates": [d.date().isoformat() for d in wide.index[-48:]],
                     "history": {c: wide[c].iloc[-48:].round(0).tolist() for c in names},
                     "dates": [d.date().isoformat() for d in future], "forecast": {c: rec[:, j].round(0).tolist() for j, c in enumerate(names)},
                     "names": names}
        log(f"  {label}: {len(bt)} backtest rows")
    bt = pd.concat(bts)
    bt["level"] = bt["series"].map(forecast.level_of)
    w = bt.groupby(["product", "level", "model"]).apply(lambda d: forecast.wape(d["forecast"].to_numpy(), d["actual"].to_numpy()),
                                                         include_groups=False).rename("wape").reset_index()
    w_state = bt[bt["level"] == "state"].groupby(["product", "series", "model"]).apply(
        lambda d: forecast.wape(d["forecast"].to_numpy(), d["actual"].to_numpy()), include_groups=False).rename("wape").reset_index()
    R["forecast"] = {"origins": [d.date().isoformat() for d in origins], "wape": w.to_dict(orient="records"),
                     "wape_state": w_state.to_dict(orient="records"), "future": fc}
    bt.to_parquet(out / "backtest.parquet")

    if a.lake:
        log("Delta tables")
        lake = Path(a.lake)
        R["lake"] = {"silver/stations": data.write_delta(st.assign(month=st["date"].dt.strftime("%Y-%m")), lake / "silver" / "stations", ["month"]),
                     "silver/producer": data.write_delta(prod, lake / "silver" / "producer"),
                     "silver/distribution": data.write_delta(dist, lake / "silver" / "distribution"),
                     "silver/sales": data.write_delta(sales, lake / "silver" / "sales"),
                     "gold/weekly_prices": data.write_delta(g, lake / "gold" / "weekly_prices"),
                     "gold/forecast_backtest": data.write_delta(bt, lake / "gold" / "forecast_backtest")}
    if a.track:
        log("MLflow")
        import mlflow

        mlflow.set_tracking_uri(a.track)
        mlflow.set_experiment("fuel-retail")
        with mlflow.start_run(run_name="pipeline") as run:
            mlflow.log_params({"window_start": WINDOW[0], "window_end": WINDOW[1], "origins": len(origins)})
            for r in w.itertuples():
                mlflow.log_metric(f"wape/{r.product}/{r.level}/{r.model}".replace(" ", "_").replace(",", "").replace("+", "plus"), r.wape)
            R["mlflow_run"] = run.info.run_id

    R = clean(R)
    (out / "results.json").write_text(json.dumps(R, indent=1, ensure_ascii=False))
    if a.site:
        site = Path(a.site)
        site.mkdir(parents=True, exist_ok=True)
        (site / "data.json").write_text(json.dumps(R, separators=(",", ":"), ensure_ascii=False, allow_nan=False), encoding="utf-8")
    log("done")


if __name__ == "__main__":
    main()
