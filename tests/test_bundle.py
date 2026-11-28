import py_compile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_bundle_tasks_point_to_files_and_dependencies_exist():
    b = yaml.safe_load((ROOT / "databricks.yml").read_text())
    tasks = b["resources"]["jobs"]["fuel_retail_pipeline"]["tasks"]
    keys = {t["task_key"] for t in tasks}
    for t in tasks:
        f = ROOT / t["spark_python_task"]["python_file"]
        assert f.exists(), f
        py_compile.compile(str(f), doraise=True)
        assert all(d["task_key"] in keys for d in t.get("depends_on", []))
