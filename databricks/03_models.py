"""Databricks task 3: the pass-through, competition and forecasting models (pandas, statsmodels,
scikit-learn) on a single node, reading the ANP files from the raw volume and logging to the
workspace's MLflow."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fuelx import cli  # noqa: E402

raw, catalog, schema = sys.argv[1:4]
cli.main(["--data", raw, "--out", "/tmp/fuel/results", "--track", "databricks"])
