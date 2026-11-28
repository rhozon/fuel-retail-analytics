"""Bronze, silver and gold tables from the public ANP files, with DuckDB SQL and Delta tables.

bronze  the files as published (station prices, producer, distribution and sales files)
silver  typed and cleaned: one row per station, product and survey date; weekly producer
        prices by region; weekly distribution prices by state; monthly sales by state
gold    the tables the models read: weekly state series of retail, distribution and producer
        prices; municipality-week price dispersion; monthly sales by state and product
"""
from __future__ import annotations

import os
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

DATA_DIR = Path(os.environ.get("ANP_DIR", Path.home() / "data" / "anp"))
SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
REGION = {"N": "Norte", "NE": "Nordeste", "CO": "Centro-Oeste", "S": "Sul", "SE": "Sudeste"}
STATE_REGION = {"AC": "N", "AM": "N", "AP": "N", "PA": "N", "RO": "N", "RR": "N", "TO": "N", "AL": "NE", "BA": "NE",
                "CE": "NE", "MA": "NE", "PB": "NE", "PE": "NE", "PI": "NE", "RN": "NE", "SE": "NE", "DF": "CO",
                "GO": "CO", "MS": "CO", "MT": "CO", "ES": "SE", "MG": "SE", "RJ": "SE", "SP": "SE", "PR": "S",
                "RS": "S", "SC": "S"}
STATE_NAME = {"ACRE": "AC", "ALAGOAS": "AL", "AMAPA": "AP", "AMAZONAS": "AM", "BAHIA": "BA", "CEARA": "CE",
              "DISTRITO FEDERAL": "DF", "ESPIRITO SANTO": "ES", "GOIAS": "GO", "MARANHAO": "MA", "MATO GROSSO": "MT",
              "MATO GROSSO DO SUL": "MS", "MINAS GERAIS": "MG", "PARA": "PA", "PARAIBA": "PB", "PARANA": "PR",
              "PERNAMBUCO": "PE", "PIAUI": "PI", "RIO DE JANEIRO": "RJ", "RIO GRANDE DO NORTE": "RN",
              "RIO GRANDE DO SUL": "RS", "RONDONIA": "RO", "RORAIMA": "RR", "SANTA CATARINA": "SC", "SAO PAULO": "SP",
              "SERGIPE": "SE", "TOCANTINS": "TO"}
# Distributors whose brands each hold a large share of stations nationally. The public page only
# shows them together, as "major brands", against white-flag and other brands.
MAJOR = ("VIBRA", "PETROBRAS", "BR ", "IPIRANGA", "RAIZEN", "SHELL")


def _plain(s: pd.Series) -> pd.Series:
    return (s.astype(str).str.normalize("NFKD").str.encode("ascii", "ignore").str.decode("ascii")
            .str.upper().str.strip())


def brand_group(b: pd.Series) -> pd.Series:
    p = _plain(b)
    major = np.zeros(len(p), bool)
    for m in MAJOR:
        major |= p.str.startswith(m.strip()) | p.str.contains(" " + m.strip(), regex=False)
    return pd.Series(np.where(p.eq("BRANCA"), "white flag", np.where(major, "major brand", "other brand")), index=b.index)


def station_files(root: Path = DATA_DIR) -> list[Path]:
    """CSV paths of the station files, unzipping zipped semesters next to them once."""
    out = []
    for f in sorted((root / "stations").glob("ca-*")):
        if f.suffix == ".csv":
            out.append(f)
        elif f.suffix == ".zip":
            target = f.with_suffix(".csv")
            if not target.exists():
                with zipfile.ZipFile(f) as z:
                    name = [n for n in z.namelist() if n.lower().endswith(".csv")][0]
                    target.write_bytes(z.read(name))
            out.append(target)
    return sorted(set(out))


def silver_stations(root: Path = DATA_DIR, con: duckdb.DuckDBPyConnection | None = None) -> pd.DataFrame:
    con = con or duckdb.connect()
    tmpl = (SQL_DIR / "silver_stations.sql").read_text()
    parts = []
    for f in station_files(root):
        head = f.read_bytes()[:2_000_000]
        try:
            head.decode("utf-8")
            enc = "utf-8"
        except UnicodeDecodeError:
            enc = "latin-1"
        q = tmpl.replace("{files}", "'" + str(f).replace("\\", "/") + "'").replace("encoding = 'latin-1'", f"encoding = '{enc}'")
        parts.append(con.execute(q).df())
    df = pd.concat(parts, ignore_index=True)
    df["brand_group"] = brand_group(df["brand"])
    return df


def silver_producer(root: Path = DATA_DIR) -> pd.DataFrame:
    p = pd.read_excel(root / "producer_prices_weekly_2013.xls", header=None, skiprows=9)
    p = p.iloc[:, :8]
    p.columns = ["product", "start", "end", "N", "NE", "CO", "S", "SE"]
    p = p[p["product"].astype(str).str.contains(r"\(R\$/litro\)", regex=True) & p["end"].notna()]
    p["product"] = _plain(p["product"]).str.replace(r"\s*\(R\$/LITRO\)", "", regex=True)
    long = p.melt(id_vars=["product", "start", "end"], var_name="region", value_name="price")
    long["price"] = pd.to_numeric(long["price"], errors="coerce")
    long["week"] = pd.to_datetime(long["end"], errors="coerce")
    return long.dropna(subset=["price", "week"])[["product", "region", "week", "price"]]


def silver_distribution(root: Path = DATA_DIR) -> pd.DataFrame:
    d = pd.read_excel(root / "distribution_prices_weekly_states.xlsx", header=None, skiprows=9).iloc[:, :8]
    d.columns = ["start", "end", "region", "state", "product", "unit", "price", "sd"]
    d["state"] = _plain(d["state"]).map(STATE_NAME)
    d["product"] = _plain(d["product"])
    d["price"] = pd.to_numeric(d["price"], errors="coerce")
    d["week"] = pd.to_datetime(d["end"], errors="coerce")
    return d.dropna(subset=["state", "price", "week"])[["state", "product", "week", "price"]]


def silver_sales(root: Path = DATA_DIR) -> pd.DataFrame:
    raw = (root / "sales_m3_1990_2025.csv").read_bytes()
    try:
        raw.decode("utf-8")
        enc = "utf-8-sig"
    except UnicodeDecodeError:
        enc = "latin-1"
    s = pd.read_csv(root / "sales_m3_1990_2025.csv", sep=";", encoding=enc)
    s.columns = ["year", "month", "region", "state", "product", "m3"]
    months = {"JAN": 1, "FEV": 2, "MAR": 3, "ABR": 4, "MAI": 5, "JUN": 6, "JUL": 7, "AGO": 8, "SET": 9, "OUT": 10,
              "NOV": 11, "DEZ": 12}
    s["date"] = pd.to_datetime(dict(year=s["year"], month=_plain(s["month"]).map(months), day=1))
    s["state"] = _plain(s["state"]).map(STATE_NAME)
    s["product"] = _plain(s["product"])
    s["m3"] = pd.to_numeric(s["m3"].astype(str).str.replace(".", "", regex=False).str.replace(",", ".", regex=False),
                            errors="coerce")
    return s.dropna(subset=["state", "m3"])[["date", "state", "product", "m3"]]


def gold_weekly(stations: pd.DataFrame, dist: pd.DataFrame, prod: pd.DataFrame, product: str = "GASOLINA") -> pd.DataFrame:
    """Weekly state series: mean retail price (stations), distribution price, producer price of
    gasoline A in the state's region. Weeks end on Saturday, as in the ANP files."""
    st = stations[stations["product"] == product].copy()
    st["week"] = st["date"] + pd.to_timedelta((5 - st["date"].dt.weekday) % 7, unit="D")
    retail = st.groupby(["state", "week"])["price"].mean().rename("retail")
    dmap = {"GASOLINA": "GASOLINA C COMUM", "ETANOL": "ETANOL HIDRATADO COMUM", "DIESEL S10": "OLEO DIESEL B S10 - COMUM"}
    dd = dist[dist["product"] == dmap.get(product, product)].groupby(["state", "week"])["price"].mean().rename("distribution")
    pp = prod[prod["product"] == "GASOLINA A COMUM"].copy()
    pp["week"] = pp["week"] + pd.to_timedelta((5 - pp["week"].dt.weekday) % 7, unit="D")
    out = pd.concat([retail, dd], axis=1).reset_index()
    out["region"] = out["state"].map(STATE_REGION)
    out = out.merge(pp.rename(columns={"price": "producer"})[["region", "week", "producer"]], on=["region", "week"], how="left")
    return out.sort_values(["state", "week"])


def write_delta(df: pd.DataFrame, path: Path, partition_by=None) -> dict:
    from deltalake import DeltaTable, write_deltalake

    df = df.copy()
    for c in df.columns:
        if str(df[c].dtype) in ("object", "string", "category"):
            df[c] = df[c].astype("string").astype(object).where(df[c].notna(), None)
    write_deltalake(str(path), df, mode="overwrite", partition_by=partition_by, schema_mode="overwrite")
    return {"rows": int(len(df)), "version": int(DeltaTable(str(path)).version())}
