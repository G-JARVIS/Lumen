"""Model A: TF-IDF (char 2-5 grams + word 1-2 grams) + LR / LinearSVC with calibration."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import joblib
import numpy as np
from ml.models.categorizer.direction import (
    DetailedPrediction,
    Direction,
    as_direction,
    restrict_row,
)
from ml.models.categorizer.rules import RulesCategorizer
from scipy.special import softmax
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion
from sklearn.svm import LinearSVC


def _make_prefit_calibrator(
    estimator: LogisticRegression | LinearSVC,
    method: Literal["isotonic", "sigmoid"] = "isotonic",
) -> CalibratedClassifierCV:
    """Create a prefit CalibratedClassifierCV compatible with sklearn >=1.4."""
    try:
        from sklearn.frozen import FrozenEstimator  # sklearn >= 1.6

        return CalibratedClassifierCV(FrozenEstimator(estimator), method=method)
    except ImportError:
        return CalibratedClassifierCV(estimator, cv="prefit", method=method)


class TfidfCategorizer:
    """TF-IDF + Linear classifier with optional rules bypass and val-set calibration."""

    def __init__(
        self,
        classifier_type: Literal["lr", "svc"] = "lr",
        char_ngram_range: tuple[int, int] = (2, 5),
        word_ngram_range: tuple[int, int] = (1, 2),
        max_features_char: int = 50_000,
        max_features_word: int = 25_000,
        c_value: float = 1.0,
        class_weight: str | None = None,
        calibration_method: Literal["isotonic", "sigmoid"] = "isotonic",
        use_rules: bool = True,
        random_state: int = 42,
    ) -> None:
        self.classifier_type = classifier_type
        self.calibration_method = calibration_method
        self.use_rules = use_rules
        self.rules = RulesCategorizer() if use_rules else None

        self.vectorizer = FeatureUnion(
            [
                (
                    "char",
                    TfidfVectorizer(
                        analyzer="char_wb",
                        ngram_range=char_ngram_range,
                        max_features=max_features_char,
                        sublinear_tf=True,
                        lowercase=True,
                    ),
                ),
                (
                    "word",
                    TfidfVectorizer(
                        analyzer="word",
                        ngram_range=word_ngram_range,
                        max_features=max_features_word,
                        sublinear_tf=True,
                        lowercase=True,
                    ),
                ),
            ]
        )

        if classifier_type == "lr":
            self.base_clf: LogisticRegression | LinearSVC = LogisticRegression(
                C=c_value,
                class_weight=class_weight,
                max_iter=1000,
                random_state=random_state,
            )
        else:
            self.base_clf = LinearSVC(
                C=c_value,
                class_weight=class_weight,
                max_iter=2000,
                random_state=random_state,
            )

        self.calibrated_clf: CalibratedClassifierCV | None = None
        self.classes_: np.ndarray | None = None
        self._feature_names: np.ndarray | None = None

    def fit(
        self,
        train_texts: list[str],
        train_labels: list[str],
        val_texts: list[str] | None = None,
        val_labels: list[str] | None = None,
        sample_weight: np.ndarray | None = None,
    ) -> TfidfCategorizer:
        """Fit TF-IDF + base classifier on train, and calibrate on val if provided."""
        x_train = self.vectorizer.fit_transform(train_texts)
        self.base_clf.fit(x_train, train_labels, sample_weight=sample_weight)
        self.classes_ = self.base_clf.classes_
        self._feature_names = self.vectorizer.get_feature_names_out()

        if val_texts is not None and val_labels is not None:
            x_val = self.vectorizer.transform(val_texts)
            self.calibrated_clf = _make_prefit_calibrator(
                self.base_clf, method=self.calibration_method
            )
            self.calibrated_clf.fit(x_val, val_labels)
        return self

    def predict_proba_raw(self, texts: list[str]) -> np.ndarray:
        """Return uncalibrated probabilities (for ECE-before measurement)."""
        x = self.vectorizer.transform(texts)
        if isinstance(self.base_clf, LogisticRegression):
            return self.base_clf.predict_proba(x)
        scores = self.base_clf.decision_function(x)
        if scores.ndim == 1:
            scores = np.column_stack([-scores, scores])
        return softmax(scores, axis=1)

    def predict_proba_calibrated(self, texts: list[str]) -> np.ndarray:
        """Return calibrated probabilities (falls back to raw if not calibrated)."""
        if self.calibrated_clf is None:
            return self.predict_proba_raw(texts)
        x = self.vectorizer.transform(texts)
        return self.calibrated_clf.predict_proba(x)

    def _top_ngrams(self, x_row: np.ndarray, class_idx: int, top_k: int = 3) -> list[str]:
        """Return top contributing n-grams for a single sparse row and class."""
        if self._feature_names is None:
            return []
        coef = self.base_clf.coef_
        weights = (
            coef[class_idx] if coef.shape[0] > 1 else (coef[0] if class_idx == 1 else -coef[0])
        )
        nz_indices = x_row.nonzero()[1]
        if len(nz_indices) == 0:
            return []
        contributions = x_row[0, nz_indices].toarray().ravel() * weights[nz_indices]
        top_order = np.argsort(contributions)[::-1][:top_k]
        return [str(self._feature_names[nz_indices[i]]) for i in top_order]

    def predict_detailed(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
        directions: list[Direction | str | None] | None = None,
    ) -> list[DetailedPrediction]:
        """Rules bypass + calibrated ML, restricted to the labels each row's direction allows.

        ``directions`` (credit/debit, or the API's income/expense) is optional; without it the
        prediction is the unrestricted one, as before.
        """
        if self.classes_ is None:
            raise RuntimeError("Model must be fitted before calling predict().")
        dirs = [as_direction(d) for d in directions] if directions is not None else None

        results: list[DetailedPrediction | None] = [None] * len(texts)
        ml_indices: list[int] = []
        ml_texts: list[str] = []
        for idx, text in enumerate(texts):
            d = dirs[idx] if dirs is not None else None
            if self.rules is not None:
                hit = self.rules.match(text, d)
                if hit is not None:
                    results[idx] = DetailedPrediction(hit[0], 1.0, 1.0, hit[2], hit[0], 1.0, d)
                    continue
            ml_indices.append(idx)
            ml_texts.append(text)

        if ml_texts:
            x_ml = self.vectorizer.transform(ml_texts)
            probs = self.predict_proba_calibrated(ml_texts)
            for local_i, orig_i in enumerate(ml_indices):
                d = dirs[orig_i] if dirs is not None else None
                r = restrict_row(probs[local_i], self.classes_, d)
                results[orig_i] = DetailedPrediction(
                    label=str(self.classes_[r.label_idx]),
                    confidence=float(r.probs[r.label_idx]),
                    margin=r.margin,
                    top_features=self._top_ngrams(x_ml[local_i], r.label_idx, top_k=3),
                    unrestricted_label=str(self.classes_[r.unrestricted_idx]),
                    allowed_mass=r.allowed_mass,
                    direction=d,
                )
        return [r for r in results if r is not None]

    def predict(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
        directions: list[Direction | str | None] | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        """Predict (label, confidence, top_features) using rules bypass + calibrated ML."""
        return [p.as_tuple() for p in self.predict_detailed(texts, amounts, directions)]

    def save(self, path: Path) -> None:
        """Persist model to disk."""
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: Path) -> TfidfCategorizer:
        """Load persisted model from disk."""
        return joblib.load(path)
