"""Forecast reconciliation for a hierarchy (country, regions, states): forecasts made separately
at each level do not add up; MinT (Wickramasuriya, Athanasopoulos and Hyndman, 2019) finds the
coherent forecasts closest to them, weighting each series by its forecast-error covariance
(shrunk towards its diagonal, as in the paper)."""
from __future__ import annotations

import numpy as np


def summing_matrix(aggregates: dict[str, list[str]], bottom: list[str]) -> np.ndarray:
    """Rows: the aggregates in the order given, then the bottom series; columns: bottom series."""
    rows = [[1.0 if b in members else 0.0 for b in bottom] for members in aggregates.values()]
    return np.vstack([np.array(rows), np.eye(len(bottom))])


def shrink_cov(resid: np.ndarray) -> np.ndarray:
    """Schafer-Strimmer shrinkage of the residual correlation towards the identity."""
    E = resid - resid.mean(axis=0)
    n = E.shape[0]
    W = E.T @ E / n
    d = np.sqrt(np.clip(np.diag(W), 1e-12, None))
    R = W / np.outer(d, d)
    Z = E / d
    v = np.zeros_like(R)
    for i in range(R.shape[0]):
        for j in range(R.shape[1]):
            if i != j:
                w = Z[:, i] * Z[:, j]
                v[i, j] = n / (n - 1) ** 3 * ((w - w.mean()) ** 2).sum()
    off = ~np.eye(R.shape[0], dtype=bool)
    lam = float(np.clip(v[off].sum() / max((R[off] ** 2).sum(), 1e-12), 0, 1))
    Rs = (1 - lam) * R
    np.fill_diagonal(Rs, 1.0)
    return Rs * np.outer(d, d)


def mint(base: np.ndarray, S: np.ndarray, resid: np.ndarray) -> np.ndarray:
    """Reconciled forecasts S (S' W^-1 S)^-1 S' W^-1 base, for one horizon."""
    W = shrink_cov(resid)
    Wi = np.linalg.pinv(W)
    G = np.linalg.solve(S.T @ Wi @ S, S.T @ Wi)
    return S @ (G @ base)
