"""Robust statistical outlier detection for tabular evidence.

An outlier is an unusual *value*. It is never, by itself, an indication of wrongdoing."""
from __future__ import annotations

import re

import numpy as np

_NUM = re.compile(r"^\s*[-+]?[$€£]?\s?\d[\d,]*(?:\.\d+)?\s*%?\s*$")


def to_number(v: str) -> float | None:
    if v is None or not _NUM.match(str(v)):
        return None
    try:
        return float(re.sub(r"[^\d.\-+]", "", str(v)))
    except ValueError:
        return None


def numeric_columns(columns: list[str], rows: list[list[str]], min_values: int = 8) -> dict[str, list[tuple[int, float]]]:
    out = {}
    for ci, name in enumerate(columns):
        low = name.lower()
        if any(k in low for k in ("id", "number", "no.", "phone", "zip", "year", "serial", "page")):
            continue  # identifiers are not measurements
        vals = [(ri, to_number(r[ci])) for ri, r in enumerate(rows) if ci < len(r)]
        nums = [(ri, v) for ri, v in vals if v is not None]
        non_empty = sum(1 for r in rows if ci < len(r) and str(r[ci]).strip())
        if len(nums) >= min_values and len(nums) >= 0.8 * max(1, non_empty):
            out[name] = nums
    return out


def robust_outliers(values: list[tuple[int, float]], z_thresh: float = 3.5, iqr_k: float = 1.5) -> list[dict]:
    """Flag a value only when BOTH the MAD-based modified z-score and Tukey's IQR fence agree."""
    x = np.array([v for _, v in values], dtype=float)
    med = float(np.median(x))
    mad = float(np.median(np.abs(x - med)))
    q1, q3 = np.percentile(x, [25, 75])
    iqr = float(q3 - q1)
    if mad == 0 and iqr == 0:
        # constant column: any different value is, trivially, different - but that is rarely informative
        return []
    lo, hi = q1 - iqr_k * iqr, q3 + iqr_k * iqr
    out = []
    for (ri, v) in values:
        z = 0.6745 * (v - med) / mad if mad else float("inf") if v != med else 0.0
        if abs(z) > z_thresh and (v < lo or v > hi):
            out.append({"row": ri, "value": v, "median": med, "mad": mad, "modified_z": None if z in (float("inf"), float("-inf")) else round(z, 2),
                        "iqr_fence": [round(float(lo), 4), round(float(hi), 4)],
                        "far_out": bool(v < q1 - 3 * iqr or v > q3 + 3 * iqr)})
    return out


def isolation_forest_rows(matrix: np.ndarray, contamination: float = 0.02, seed: int = 0) -> list[tuple[int, float]]:
    """Multivariate outliers for wider tables. Deterministic for a fixed seed; scores are
    relative anomaly scores from the model, not probabilities."""
    from sklearn.ensemble import IsolationForest

    if matrix.shape[0] < 30 or matrix.shape[1] < 3:
        return []
    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=seed)
    labels = model.fit_predict(matrix)
    scores = -model.score_samples(matrix)
    return sorted(((int(i), round(float(scores[i]), 4)) for i in np.where(labels == -1)[0]), key=lambda t: -t[1])
