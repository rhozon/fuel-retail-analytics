import numpy as np
import pandas as pd
import pytest

from fuelx import passthrough, reconcile


def simulated_prices(n=600, up=0.6, down=0.2, seed=0):
    """Retail follows cost with an error-correction model whose short-run response to cost
    rises (`up`) is larger than to cost falls (`down`)."""
    rng = np.random.default_rng(seed)
    dc = rng.normal(0, 0.02, n)
    c = 1.5 + np.cumsum(dc)
    r = np.empty(n)
    r[0] = c[0] + 0.8
    for t in range(1, n):
        gap = r[t - 1] - (c[t - 1] + 0.8)
        r[t] = r[t - 1] + up * max(dc[t], 0) + down * min(dc[t], 0) - 0.15 * gap + rng.normal(0, 0.003)
    idx = pd.date_range("2015-01-04", periods=n, freq="W")
    return pd.Series(r, idx), pd.Series(c, idx)


def test_asymmetric_ecm_recovers_rockets_and_feathers():
    r, c = simulated_prices()
    fit = passthrough.asymmetric_ecm(r, c, lags=2)
    assert fit["beta_up"][0] == pytest.approx(0.6, abs=0.06)
    assert fit["beta_down"][0] == pytest.approx(0.2, abs=0.06)
    assert fit["adjustment"] == pytest.approx(-0.15, abs=0.05)
    assert fit["symmetry_p"] < 0.01


def test_symmetric_data_does_not_reject_symmetry():
    r, c = simulated_prices(up=0.4, down=0.4, seed=1)
    assert passthrough.asymmetric_ecm(r, c, lags=2)["symmetry_p"] > 0.01


def test_cumulative_response_converges_to_the_long_run_pass_through():
    r, c = simulated_prices(seed=2)
    fit = passthrough.asymmetric_ecm(r, c, lags=2)
    up, down = passthrough.cumulative_response(fit, horizon=40)
    assert up[-1] == pytest.approx(fit["long_run"], abs=0.05)
    assert down[-1] == pytest.approx(fit["long_run"], abs=0.05)
    assert up[1] > down[1]


def hierarchy_example():
    # Brazil = region N + region S; N = A + B; S = C
    bottom = ["A", "B", "C"]
    S = reconcile.summing_matrix({"Brazil": ["A", "B", "C"], "N": ["A", "B"], "S": ["C"]}, bottom)
    return S, bottom


def test_summing_matrix_and_reconciled_forecasts_add_up():
    S, bottom = hierarchy_example()
    assert S.shape == (6, 3)
    rng = np.random.default_rng(0)
    base = rng.normal(10, 1, 6)             # incoherent base forecasts (3 aggregates + 3 bottom)
    resid = rng.normal(0, 1, (60, 6))
    rec = reconcile.mint(base, S, resid)
    assert np.allclose(S @ rec[-3:], rec)
    assert np.allclose(rec[0], rec[1] + rec[2])


def test_mint_leaves_coherent_forecasts_unchanged():
    S, _ = hierarchy_example()
    b = np.array([1.0, 2.0, 3.0])
    rng = np.random.default_rng(1)
    rec = reconcile.mint(S @ b, S, rng.normal(0, 1, (60, 6)))
    assert np.allclose(rec, S @ b)


def test_pump_path_scales_the_matching_curve():
    irf = {"up": [0.5, 0.8, 1.0], "down": [0.2, 0.6, 1.0]}
    assert np.allclose(passthrough.pump_path(irf, 0.3), [0.15, 0.24, 0.3])
    assert np.allclose(passthrough.pump_path(irf, -0.1), [-0.02, -0.06, -0.1])
