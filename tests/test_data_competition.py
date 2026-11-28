import numpy as np
import pandas as pd

from fuelx import competition, data, forecast


def test_brand_groups_never_name_a_distributor_in_the_output():
    b = pd.Series(["BRANCA", "IPIRANGA", "VIBRA ENERGIA", "RAIZEN", "ALESAT", "SABBA"])
    g = data.brand_group(b)
    assert set(g) == {"white flag", "major brand", "other brand"}
    assert g.tolist() == ["white flag", "major brand", "major brand", "major brand", "other brand", "other brand"]


def stations(seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for m in range(6):
        for s in range(12):
            brand = "BRANCA" if s % 3 == 0 else "IPIRANGA"
            for w in range(4):
                p = 6.0 + 0.1 * m + (0.12 if brand != "BRANCA" else 0.0) + rng.normal(0, 0.02)
                rows.append({"state": "PR", "municipality": f"M{m}", "cnpj": f"{m}{s:02d}", "cep5": f"8{m}00{s % 2}",
                             "product": "GASOLINA", "date": pd.Timestamp("2025-03-03") + pd.Timedelta(weeks=w),
                             "price": p, "brand": brand})
    df = pd.DataFrame(rows)
    df["brand_group"] = data.brand_group(df["brand"])
    return df


def test_price_position_recovers_the_brand_premium():
    x = competition.weekly_station_prices(stations())
    pp = competition.price_position(x)
    major = [c for c in pp["coefs"] if c["term"] == "major brand"][0]
    assert abs(major["coef"] - 2.0) < 0.3   # 0.12 on about 6.2 R$/l is about 1.9%


def test_hierarchy_columns_and_summing_matrix_are_consistent():
    dates = pd.date_range("2015-01-01", periods=40, freq="MS")
    rows = [{"date": d, "state": s, "product": "GASOLINA C", "m3": 100.0 + i} for i, d in enumerate(dates) for s in ("PR", "SC", "SP", "SE")]
    wide, S, names = forecast.hierarchy(pd.DataFrame(rows), "GASOLINA C")
    assert names[0] == "Brazil" and "Region SE" in names and "SE" in names
    bottom = wide[names[-S.shape[1]:]].to_numpy()
    assert np.allclose(wide.to_numpy(), bottom @ S.T)
