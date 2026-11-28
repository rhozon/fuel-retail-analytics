"""Download the public data for the fuel retail case (ANP, IBGE, Banco Central).

    python -I fetch_anp_data.py C:/Users/rodri/data/anp

* ANP, station-level retail prices (gasoline, ethanol, diesel, CNG), semestral files 2021-2026
  (and the monthly files of 2022 to fill the missing first half of 2022);
* ANP, weekly weighted prices of producers and importers since 2013 (the refinery gate);
* ANP, weekly distribution prices by state;
* ANP, monthly sales by state and product, 1990 onward;
* IBGE (SIDRA), state population estimates; Banco Central (SGS), IPCA and the dollar.
"""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (data download)"}
BASE = "https://www.gov.br/anp/pt-br/"


def get(url: str) -> bytes:
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:
                return r.read()
        except Exception as e:
            err = e
            time.sleep(5 * (k + 1))
    raise err


def save(url: str, path: Path) -> None:
    """Stream to disk and resume with an HTTP Range request when the server cuts the transfer."""
    if path.exists() and path.stat().st_size > 0:
        print("have", path.name)
        return
    part = path.with_suffix(path.suffix + ".part")
    total = None
    for attempt in range(30):
        have = part.stat().st_size if part.exists() else 0
        hdr = dict(UA, **({"Range": f"bytes={have}-"} if have else {}))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=300) as r:
                if have and r.status != 206:
                    have = 0
                    part.unlink()
                cl = r.headers.get("Content-Length")
                if cl and total is None:
                    total = have + int(cl)
                with open(part, "ab") as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
            if total is None or part.stat().st_size >= total:
                break
        except Exception as e:
            print("retry", path.name, attempt, type(e).__name__, flush=True)
            time.sleep(3)
    part.rename(path)
    print("got", path.name, f"{path.stat().st_size / 1e6:.1f} MB", flush=True)


def main(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    st = root / "stations"
    st.mkdir(exist_ok=True)
    page = get(BASE + "centrais-de-conteudo/dados-abertos/serie-historica-de-precos-de-combustiveis").decode("utf-8", "ignore")
    links = sorted(set(re.findall(r'href="([^"]+\.(?:csv|zip))"', page)))
    for l in links:
        m = re.search(r"/dsas/ca/ca-(\d{4})-0([12])\.(csv|zip)$", l)
        if m and int(m.group(1)) >= 2021:
            save(l, st / l.split("/")[-1])
        m2 = re.search(r"/dsan/2022/([^/]+gasolina[^/]*|[^/]+diesel[^/]*)\.csv$", l)
        if m2:
            save(l, st / ("2022-monthly-" + l.split("/")[-1]))
    P = BASE + "assuntos/precos-e-defesa-da-concorrencia/precos/"
    save(P + "ppidp/precos-medios-ponderados-semanais-2013.xls", root / "producer_prices_weekly_2013.xls")
    save(P + "pdc/semanal/combustiveis-liquidos-estados.xlsx", root / "distribution_prices_weekly_states.xlsx")
    save(BASE + "centrais-de-conteudo/dados-abertos/arquivos/vdpb/vendas-derivados-petroleo-e-etanol/vendas-combustiveis-m3-1990-2025.csv",
         root / "sales_m3_1990_2025.csv")
    # IBGE SIDRA: table 6579, population estimates by state (variable 9324)
    save("https://apisidra.ibge.gov.br/values/t/6579/n3/all/v/9324/p/all?formato=json", root / "ibge_population_states.json")
    for code, name in ((433, "ipca"), (1, "usd")):
        save(f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados?formato=json&dataInicial=01/01/2013&dataFinal=31/12/2026",
             root / f"bcb_{name}.json")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
