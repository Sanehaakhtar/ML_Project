"""Baselines the LightGBM model has to beat.

* `JensenWaterResponse`: the classic stage-wise multiplicative water-production function
  (Jensen 1968, FAO-33 style). RY = prod_s min(1, supply_s) ** lambda_s, with one sensitivity
  per growth stage fitted by non-negative least squares in log space. Supply_s is net water
  over reference ET in that stage, so it uses the same inputs as the main model.
* `linear`: ridge regression on every feature.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import nnls
from sklearn.linear_model import RidgeCV
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from aabflow.model import features

EPS = 0.02


class JensenWaterResponse:
    def __init__(self, cap: float = 1.0):
        self.cap = cap

    def _x(self, X: pd.DataFrame) -> np.ndarray:
        cols = [f"{s}_supply" for s in features.STAGES]
        return np.log(np.clip(X[cols].to_numpy() / self.cap, EPS, 1.0))

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> JensenWaterResponse:
        A = self._x(X)
        b = np.log(np.clip(y, EPS, 1.0))
        # Fit the cap (supply ratio that already gives full yield) on a coarse grid.
        best = None
        for cap in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
            self.cap = cap
            A = self._x(X)
            lam, _ = nnls(A, b)
            err = np.abs(np.exp(A @ lam) - y).mean()
            if best is None or err < best[0]:
                best = (err, cap, lam)
        _, self.cap, self.lam = best
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.exp(self._x(X) @ self.lam)


def linear():
    return make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-3, 3, 13)))
