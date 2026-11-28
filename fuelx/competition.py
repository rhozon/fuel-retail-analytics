"""Local competition and price dispersion among stations.

* Dispersion: within a municipality and week, the spread of gasoline prices across stations
  (coefficient of variation and the gap between the 90th and 10th percentile).
* Price position: each station's price relative to the municipality-week mean, regressed on its
  brand group and on the number of surveyed competitors within the same 5-digit postal code
  area, with municipality and week fixed effects absorbed by the relative price itself. Brands
  are only grouped (major brands, other brands, white flag); no distributor is singled out.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf


def weekly_station_prices(st: pd.DataFrame, product: str = "GASOLINA", since: str = "2025-01-01") -> pd.DataFrame:
    x = st[(st["product"] == product) & (st["date"] >= since)].copy()
    x["week"] = x["date"] + pd.to_timedelta((5 - x["date"].dt.weekday) % 7, unit="D")
    x = x.groupby(["cnpj", "week"], as_index=False).agg(price=("price", "mean"), state=("state", "first"),
                                                       municipality=("municipality", "first"), cep5=("cep5", "first"),
                                                       brand_group=("brand_group", "first"))
    g = x.groupby(["state", "municipality", "week"])["price"]
    x["mun_mean"] = g.transform("mean")
    x["mun_n"] = g.transform("size")
    x["rel"] = x["price"] / x["mun_mean"] - 1
    x["local_n"] = x.groupby(["cep5", "week"])["price"].transform("size") - 1
    return x


def dispersion(x: pd.DataFrame, min_stations: int = 5) -> pd.DataFrame:
    g = x[x["mun_n"] >= min_stations].groupby(["state", "municipality", "week"])["price"]
    d = pd.DataFrame({"cv": g.std() / g.mean(), "p90_p10": g.quantile(0.9) - g.quantile(0.1), "n": g.size(), "mean": g.mean()})
    return d.reset_index()


def price_position(x: pd.DataFrame, min_stations: int = 5) -> dict:
    d = x[x["mun_n"] >= min_stations].copy()
    d["rel_pct"] = 100 * d["rel"]
    d["local_bin"] = pd.cut(d["local_n"], [-1, 0, 2, 5, 10, 1e9], labels=["0", "1-2", "3-5", "6-10", "11+"])
    fit = smf.ols("rel_pct ~ C(brand_group, Treatment('white flag')) + C(local_bin, Treatment('0'))", data=d).fit(
        cov_type="cluster", cov_kwds={"groups": d["municipality"].astype("category").cat.codes})
    coefs = []
    for k, v in fit.params.items():
        if k == "Intercept":
            continue
        name = k.split("[T.")[-1].rstrip("]")
        kind = "brand" if "brand_group" in k else "competitors nearby"
        coefs.append({"term": name, "kind": kind, "coef": float(v), "lo": float(fit.conf_int().loc[k, 0]),
                      "hi": float(fit.conf_int().loc[k, 1])})
    by_brand = d.groupby("brand_group")["rel_pct"].mean().to_dict()
    return {"coefs": coefs, "raw_brand_gap_pct": by_brand, "n": int(fit.nobs), "stations": int(d["cnpj"].nunique()),
            "municipalities": int(d["municipality"].nunique())}


def dispersion_by_size(disp: pd.DataFrame) -> pd.DataFrame:
    disp = disp.copy()
    disp["size"] = pd.cut(disp["n"], [4, 9, 19, 49, 1e9], labels=["5-9", "10-19", "20-49", "50+"])
    return disp.groupby("size", observed=True).agg(cv=("cv", "median"), p90_p10=("p90_p10", "median"),
                                                   municipality_weeks=("cv", "size")).reset_index()
