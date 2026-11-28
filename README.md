# Fuel retail analytics on public ANP data

How fast do pump prices follow the cost, and do they rise faster than they fall? How do brand
and local competition shape a station's price? How much fuel will each state sell in the next
twelve months? This repository answers the three on public data from ANP, Brazil's oil, gas
and biofuels regulator, on a bronze, silver and gold Delta lakehouse with a Databricks bundle.

## Data

All public, downloaded by `tools/fetch_anp_data.py` (no account needed) to `~/data/anp` (or set
`ANP_DIR`):

* ANP weekly retail price survey, station by station (4.2 million prices from 18,921 stations
  in 464 municipalities, January 2021 to June 2026; the first half of 2022 is not published);
* ANP weekly weighted prices of producers and importers since 2013;
* ANP weekly distribution prices by state since August 2020;
* ANP monthly sales by state and product since 1990;
* IBGE state population and the Banco Central IPCA series.

## What the code does

| Step | Module | Method |
|---|---|---|
| Lakehouse | `fuelx/data.py`, `sql/` | DuckDB SQL from the published files to silver; gold weekly state series; Delta tables (delta-rs) |
| Pass-through | `fuelx/passthrough.py` | Error-correction model with separate coefficients for cost rises and falls, Newey-West errors, Wald symmetry test, Benjamini-Hochberg across states |
| Competition | `fuelx/competition.py` | Station price relative to the municipality-week mean, on brand group and competitors nearby, errors clustered by municipality; dispersion by market size |
| Forecasting | `fuelx/forecast.py`, `fuelx/reconcile.py` | Seasonal naive, ETS, a global gradient-boosting model, and MinT reconciliation over Brazil, 5 regions and 27 states; rolling origin, 12 months ahead |
| Platform | `databricks.yml`, `databricks/` | Databricks Asset Bundle: bronze and silver, gold, and models as a weekly job on Unity Catalog; MLflow tracking |

Brands are only reported in three groups (major brands, other brands, white flag).

## Results

From `results/results.json`.

**No rockets and feathers at the pump.** Weekly, July 2022 to June 2026, distribution price to
pump price by state: symmetry is rejected at 5% in 4 of 27 states and in 2 after the
Benjamini-Hochberg correction, one where rises pass faster and one where falls do. In 15 states
the short-run sum is larger for rises, in 12 for falls. In Sao Paulo about half of a cost change
reaches the pump in the same week and all of it within two weeks, in either direction.

**Brand and place.** Within the same municipality and week, stations of the major brands charge
2.1% more for regular gasoline than white-flag stations (95% interval 1.7% to 2.6%), and other
brands 1.1% more. The price gap between the 90th and the 10th percentile station is R$ 0.22 per
litre in municipalities with 5 to 9 surveyed stations and R$ 0.64 in those with 50 or more.

**Forecasts**, mean error 12 months ahead (WAPE), 12 origins from 2023 to 2025:

| Product | Level | Seasonal naive | ETS | ETS + MinT | Global GBM |
|---|---|---:|---:|---:|---:|
| Gasoline C | Brazil | 5.3% | 3.2% | 3.2% | 3.9% |
| Gasoline C | State | 6.4% | 4.1% | 4.1% | 5.2% |
| Diesel | Brazil | 4.3% | 3.2% | 3.2% | 3.3% |
| Diesel | State | 6.0% | 4.7% | 4.7% | 5.0% |
| Hydrous ethanol | Brazil | 14.0% | 11.9% | 12.0% | 12.0% |
| Hydrous ethanol | State | 15.7% | 13.2% | 13.2% | 14.1% |

MinT makes the 33 forecasts of each product add up at no cost in accuracy. Ethanol is hard
because drivers of flex cars switch with the ethanol-to-gasoline price ratio.

## Limits

The producer-to-distributor link is not identified at weekly frequency in this window: state tax
changes in 2022 to 2025 and the move of ethanol in gasoline from 27% to 30% shift the
distribution price without the producer price, and since 2023 refinery prices change in rare
steps. Only its long-run share, about 0.74 of a producer price change, matching the share of
gasoline A in gasoline C, is reported. The station survey is a sample, not a census. Competition
estimates are associations. The bundle has not been deployed to a Databricks workspace from this
repository; CI checks that it parses and that its tasks point to working scripts.

## Run it

```bash
pip install -e ".[dev,track]"
pytest -v
python -I tools/fetch_anp_data.py ~/data/anp
python -m fuelx.cli --out results --lake lake --track sqlite:///mlflow.db    # about 15 minutes
```

## License

Code under the MIT license. The data belongs to ANP, IBGE and Banco Central, published as open data.
