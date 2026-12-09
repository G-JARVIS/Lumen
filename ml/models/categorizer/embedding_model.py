"""Model B (all-MiniLM-L6-v2 + LR/LinearSVC) and Model B+ (TF-IDF + Embeddings)."""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Literal

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from scipy.special import softmax
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion
from sklearn.svm import LinearSVC

from ml.models.categorizer.rules import RulesCategorizer


def _make_prefit_calibrator(
    estimator: LogisticRegression | LinearSVC,
    method: Literal["isotonic", "sigmoid"] = "isotonic",
) -> CalibratedClassifierCV:
    try:
        from sklearn.frozen import FrozenEstimator

        return CalibratedClassifierCV(FrozenEstimator(estimator), method=method)
    except ImportError:
        return CalibratedClassifierCV(estimator, cv="prefit", method=method)


class EmbeddingCategorizer:
    """Sentence-Transformers (all-MiniLM-L6-v2) + optional TF-IDF + LR/LinearSVC."""

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
        max_seq_length: int = 32,
        batch_size: int = 128,
        classifier_type: Literal["lr", "svc"] = "lr",
        use_tfidf: bool = False,
        c_value: float = 1.0,
        calibration_method: Literal["isotonic", "sigmoid"] = "isotonic",
        use_rules: bool = True,
        random_state: int = 42,
    ) -> None:
        self.model_name = model_name
        self.max_seq_length = max_seq_length
        self.batch_size = batch_size
        self.classifier_type = classifier_type
        self.use_tfidf = use_tfidf
        self.calibration_method = calibration_method
        self.use_rules = use_rules
        self.rules = RulesCategorizer() if use_rules else None

        self.vectorizer: FeatureUnion | None = (
            FeatureUnion(
                [
                    (
                        "char",
                        TfidfVectorizer(
                            analyzer="char_wb",
                            ngram_range=(2, 5),
                            max_features=50_000,
                            sublinear_tf=True,
                            lowercase=True,
                        ),
                    ),
                    (
                        "word",
                        TfidfVectorizer(
                            analyzer="word",
                            ngram_range=(1, 2),
                            max_features=25_000,
                            sublinear_tf=True,
                            lowercase=True,
                        ),
                    ),
                ]
            )
            if use_tfidf
            else None
        )

        if classifier_type == "lr":
            self.base_clf: LogisticRegression | LinearSVC = LogisticRegression(
                C=c_value,
                max_iter=1000,
                random_state=random_state,
            )
        else:
            self.base_clf = LinearSVC(
                C=c_value,
                max_iter=2000,
                random_state=random_state,
            )

        self.calibrated_clf: CalibratedClassifierCV | None = None
        self.classes_: np.ndarray | None = None
        self._embedder: object | None = None
        self.embedding_time_s: float = 0.0
        self._bank_embs: np.ndarray | None = None
        self._bank_texts: list[str] = []
        self._bank_labels: list[str] = []

    def _get_embedder(self):  # type: ignore[no-untyped-def]
        if self._embedder is None:
            import torch
            from sentence_transformers import SentenceTransformer

            torch.set_num_threads(os.cpu_count() or 4)
            embedder = SentenceTransformer(self.model_name, device="cpu")
            embedder.max_seq_length = self.max_seq_length
            self._embedder = embedder
        return self._embedder

    def _encode(
        self,
        texts: list[str],
        batch_size: int | None = None,
        show_progress_bar: bool = False,
    ) -> np.ndarray:
        """Encode texts by deduplicating unique strings first, then mapping back."""
        if not texts:
            return np.empty((0, 384), dtype=np.float32)

        bs = batch_size or self.batch_size
        unique_texts: list[str] = []
        text_to_idx: dict[str, int] = {}
        inverse_idx = np.empty(len(texts), dtype=np.int64)

        for i, t in enumerate(texts):
            idx = text_to_idx.get(t)
            if idx is None:
                idx = len(unique_texts)
                text_to_idx[t] = idx
                unique_texts.append(t)
            inverse_idx[i] = idx

        embedder = self._get_embedder()
        unique_embs = np.asarray(
            embedder.encode(
                unique_texts,
                batch_size=bs,
                show_progress_bar=show_progress_bar,
                normalize_embeddings=True,
            ),
            dtype=np.float32,
        )
        return unique_embs[inverse_idx]

    def encode_cached(
        self,
        split_name: str,
        texts: list[str],
        cache_dir: Path,
    ) -> tuple[np.ndarray, bool, float, int]:
        """Load or compute float16 cached embeddings for a split.

        Returns (embeddings_float32, cache_hit, elapsed_s, unique_count).
        """
        t0 = time.perf_counter()
        cache_dir.mkdir(parents=True, exist_ok=True)
        unique_count = len(set(texts))

        h = hashlib.sha256()
        h.update(f"{self.model_name}|{self.max_seq_length}|{len(texts)}|".encode("utf-8"))
        for t in texts:
            h.update(t.encode("utf-8"))
            h.update(b"\n")
        key = h.hexdigest()[:16]

        npy_path = cache_dir / f"{split_name}_{key}.npy"
        meta_path = cache_dir / f"{split_name}_{key}.json"

        if npy_path.exists() and meta_path.exists():
            embs = np.load(npy_path).astype(np.float32)
            elapsed = time.perf_counter() - t0
            print(
                f"[CACHE HIT] {split_name}: loaded {npy_path.name} shape={embs.shape} ({elapsed:.2f}s)"
            )
            return embs, True, elapsed, unique_count

        print(
            f"[CACHE MISS] {split_name}: encoding {unique_count} unique / {len(texts)} total texts (batch_size={self.batch_size}, max_seq_length={self.max_seq_length})..."
        )
        embs = self._encode(texts, batch_size=self.batch_size, show_progress_bar=True)
        np.save(npy_path, embs.astype(np.float16))
        meta = {
            "split": split_name,
            "key": key,
            "model_name": self.model_name,
            "max_seq_length": self.max_seq_length,
            "shape": list(embs.shape),
            "dtype": "float16",
            "unique_texts": unique_count,
            "total_texts": len(texts),
            "timestamp_utc": datetime.now(UTC).isoformat(),
        }
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        elapsed = time.perf_counter() - t0
        print(f"[CACHE SAVED] {split_name}: {npy_path.name} in {elapsed:.2f}s")
        return embs, False, elapsed, unique_count

    def _featurize(
        self,
        texts: list[str],
        embs: np.ndarray,
        fit_tfidf: bool = False,
    ) -> np.ndarray | csr_matrix:
        if self.vectorizer is None:
            return embs
        x_tfidf = (
            self.vectorizer.fit_transform(texts) if fit_tfidf else self.vectorizer.transform(texts)
        )
        return hstack([x_tfidf, csr_matrix(embs)]).tocsr()

    def fit(
        self,
        train_texts: list[str],
        train_labels: list[str],
        val_texts: list[str] | None = None,
        val_labels: list[str] | None = None,
        train_embs: np.ndarray | None = None,
        val_embs: np.ndarray | None = None,
        sample_weight: np.ndarray | None = None,
    ) -> EmbeddingCategorizer:
        t0 = time.perf_counter()
        if train_embs is None:
            train_embs = self._encode(train_texts)
        self.embedding_time_s = time.perf_counter() - t0

        x_train = self._featurize(train_texts, train_embs, fit_tfidf=True)
        self.base_clf.fit(x_train, train_labels, sample_weight=sample_weight)
        self.classes_ = self.base_clf.classes_

        step = max(1, len(train_texts) // 2000)
        self._bank_embs = train_embs[::step]
        self._bank_texts = train_texts[::step]
        self._bank_labels = train_labels[::step]

        if val_texts is not None and val_labels is not None:
            if val_embs is None:
                val_embs = self._encode(val_texts)
            x_val = self._featurize(val_texts, val_embs, fit_tfidf=False)
            self.calibrated_clf = _make_prefit_calibrator(
                self.base_clf, method=self.calibration_method
            )
            self.calibrated_clf.fit(x_val, val_labels)
        return self

    def predict_proba_raw(self, texts: list[str], embs: np.ndarray | None = None) -> np.ndarray:
        if embs is None:
            embs = self._encode(texts)
        x = self._featurize(texts, embs, fit_tfidf=False)
        if isinstance(self.base_clf, LogisticRegression):
            return self.base_clf.predict_proba(x)
        scores = self.base_clf.decision_function(x)
        if scores.ndim == 1:
            scores = np.column_stack([-scores, scores])
        return softmax(scores, axis=1)

    def predict_proba_calibrated(
        self, texts: list[str], embs: np.ndarray | None = None
    ) -> np.ndarray:
        if self.calibrated_clf is None:
            return self.predict_proba_raw(texts, embs=embs)
        if embs is None:
            embs = self._encode(texts)
        x = self._featurize(texts, embs, fit_tfidf=False)
        return self.calibrated_clf.predict_proba(x)

    def _nearest_examples(self, emb: np.ndarray, top_k: int = 2) -> list[str]:
        if self._bank_embs is None or len(self._bank_texts) == 0:
            return []
        sims = self._bank_embs @ emb
        top_idx = np.argsort(sims)[::-1][:top_k]
        return [f"nn:{self._bank_labels[i]}({self._bank_texts[i][:30]})" for i in top_idx]

    def predict(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
        embs: np.ndarray | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        if self.classes_ is None:
            raise RuntimeError("Model must be fitted before calling predict().")

        results: list[tuple[str, float, list[str]] | None] = [None] * len(texts)
        ml_indices: list[int] = []
        ml_texts: list[str] = []

        for idx, text in enumerate(texts):
            if self.rules is not None:
                hit = self.rules.match(text)
                if hit is not None:
                    results[idx] = hit
                    continue
            ml_indices.append(idx)
            ml_texts.append(text)

        if ml_texts:
            ml_embs = self._encode(ml_texts) if embs is None else embs[ml_indices]
            probs = self.predict_proba_calibrated(ml_texts, embs=ml_embs)
            pred_indices = np.argmax(probs, axis=1)
            for local_i, orig_i in enumerate(ml_indices):
                cls_idx = int(pred_indices[local_i])
                label = str(self.classes_[cls_idx])
                conf = float(probs[local_i, cls_idx])
                nn = self._nearest_examples(ml_embs[local_i], top_k=2)
                results[orig_i] = (label, conf, nn)

        return [r for r in results if r is not None]

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        embedder = self._embedder
        self._embedder = None
        try:
            joblib.dump(self, path)
        finally:
            self._embedder = embedder

    @classmethod
    def load(cls, path: Path) -> EmbeddingCategorizer:
        return joblib.load(path)
