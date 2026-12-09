"""Evaluation metrics, calibration (ECE), and plotting for transaction categorizers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)

from ml.models.categorizer.interface import Categorizer, ConfidenceBand, assign_confidence_band


@dataclass
class SplitMetrics:
    """Evaluation metrics for a single dataset split."""

    macro_f1: float
    weighted_f1: float
    accuracy: float
    macro_f1_no_others: float
    acc_no_others: float
    ci_low: float
    ci_high: float


def compute_ece(
    y_true: list[str], probs: np.ndarray, classes: np.ndarray, n_bins: int = 10
) -> float:
    """Compute Expected Calibration Error (ECE) using top-1 predicted probabilities."""
    class_to_idx = {str(c): i for i, c in enumerate(classes)}
    true_idx = np.array([class_to_idx.get(y, -1) for y in y_true])
    pred_idx = np.argmax(probs, axis=1)
    confidences = np.max(probs, axis=1)
    accuracies = (pred_idx == true_idx).astype(float)

    bin_edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    if n == 0:
        return 0.0

    for i in range(n_bins):
        lo, hi = bin_edges[i], bin_edges[i + 1]
        mask = (
            (confidences > lo) & (confidences <= hi)
            if i > 0
            else (confidences >= lo) & (confidences <= hi)
        )
        if np.any(mask):
            bin_acc = float(np.mean(accuracies[mask]))
            bin_conf = float(np.mean(confidences[mask]))
            ece += (float(np.sum(mask)) / n) * abs(bin_acc - bin_conf)
    return ece


def bootstrap_macro_f1_ci(
    y_true: list[str],
    y_pred: list[str],
    n_bootstrap: int = 200,
    seed: int = 42,
) -> tuple[float, float]:
    """Compute 95% bootstrap confidence interval for macro-F1."""
    n = len(y_true)
    if n == 0:
        return (0.0, 0.0)
    rng = np.random.default_rng(seed)
    yt = np.asarray(y_true)
    yp = np.asarray(y_pred)
    scores = np.empty(n_bootstrap, dtype=float)
    for b in range(n_bootstrap):
        idx = rng.integers(0, n, size=n)
        scores[b] = f1_score(yt[idx], yp[idx], average="macro", zero_division=0)
    return (float(np.percentile(scores, 2.5)), float(np.percentile(scores, 97.5)))


def evaluate_predictions(
    y_true: list[str],
    y_pred: list[str],
    compute_ci: bool = False,
) -> SplitMetrics:
    """Compute macro-F1, weighted-F1, accuracy, and non-Others metrics."""
    macro_f1 = float(f1_score(y_true, y_pred, average="macro", zero_division=0))
    weighted_f1 = float(f1_score(y_true, y_pred, average="weighted", zero_division=0))
    accuracy = float(accuracy_score(y_true, y_pred))

    non_others_idx = [i for i, y in enumerate(y_true) if y != "Others"]
    if non_others_idx:
        yt_no = [y_true[i] for i in non_others_idx]
        yp_no = [y_pred[i] for i in non_others_idx]
        macro_f1_no = float(f1_score(yt_no, yp_no, average="macro", zero_division=0))
        acc_no = float(accuracy_score(yt_no, yp_no))
    else:
        macro_f1_no = 0.0
        acc_no = 0.0

    ci_low, ci_high = bootstrap_macro_f1_ci(y_true, y_pred) if compute_ci else (macro_f1, macro_f1)
    return SplitMetrics(
        macro_f1=macro_f1,
        weighted_f1=weighted_f1,
        accuracy=accuracy,
        macro_f1_no_others=macro_f1_no,
        acc_no_others=acc_no,
        ci_low=ci_low,
        ci_high=ci_high,
    )


def confidence_band_shares(confidences: list[float]) -> dict[str, float]:
    """Return percentage of predictions in each confidence band."""
    n = len(confidences)
    if n == 0:
        return {"auto_apply": 0.0, "review": 0.0, "suggest_only": 0.0}
    counts = {
        ConfidenceBand.AUTO_APPLY: 0,
        ConfidenceBand.REVIEW: 0,
        ConfidenceBand.SUGGEST_ONLY: 0,
    }
    for c in confidences:
        counts[assign_confidence_band(c)] += 1
    return {
        "auto_apply": 100.0 * counts[ConfidenceBand.AUTO_APPLY] / n,
        "review": 100.0 * counts[ConfidenceBand.REVIEW] / n,
        "suggest_only": 100.0 * counts[ConfidenceBand.SUGGEST_ONLY] / n,
    }


def measure_latency_ms(model: Categorizer, texts: list[str], sample_size: int = 500) -> float:
    """Measure average inference latency in milliseconds per prediction."""
    subset = texts[:sample_size]
    if not subset:
        return 0.0
    t0 = time.perf_counter()
    model.predict(subset)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return elapsed_ms / len(subset)


def save_confusion_matrix_plot(
    y_true: list[str],
    y_pred: list[str],
    labels: list[str],
    out_path: Path,
    title: str = "Confusion Matrix (Best Model A)",
) -> None:
    """Save a normalized confusion matrix heatmap."""
    cm = confusion_matrix(y_true, y_pred, labels=labels, normalize="true")
    fig, ax = plt.subplots(figsize=(10, 8))
    im = ax.imshow(cm, interpolation="nearest", cmap="Blues", vmin=0.0, vmax=1.0)
    ax.figure.colorbar(im, ax=ax)
    ax.set(
        xticks=np.arange(len(labels)),
        yticks=np.arange(len(labels)),
        xticklabels=labels,
        yticklabels=labels,
        title=title,
        ylabel="True label",
        xlabel="Predicted label",
    )
    plt.setp(ax.get_xticklabels(), rotation=45, ha="right", rotation_mode="anchor")
    for i in range(len(labels)):
        for j in range(len(labels)):
            val = cm[i, j]
            ax.text(
                j,
                i,
                f"{val:.2f}",
                ha="center",
                va="center",
                color="white" if val > 0.5 else "black",
                fontsize=8,
            )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def save_reliability_curve_plot(
    y_true: list[str],
    probs_before: np.ndarray,
    probs_after: np.ndarray,
    classes: np.ndarray,
    ece_before: float,
    ece_after: float,
    out_path: Path,
    n_bins: int = 10,
) -> None:
    """Save reliability curve comparing before vs. after calibration."""
    class_to_idx = {str(c): i for i, c in enumerate(classes)}
    true_idx = np.array([class_to_idx.get(y, -1) for y in y_true])

    def _bin_stats(probs: np.ndarray) -> tuple[list[float], list[float]]:
        pred_idx = np.argmax(probs, axis=1)
        confs = np.max(probs, axis=1)
        accs = (pred_idx == true_idx).astype(float)
        edges = np.linspace(0.0, 1.0, n_bins + 1)
        xs, ys = [], []
        for i in range(n_bins):
            lo, hi = edges[i], edges[i + 1]
            mask = (confs > lo) & (confs <= hi) if i > 0 else (confs >= lo) & (confs <= hi)
            if np.any(mask):
                xs.append(float(np.mean(confs[mask])))
                ys.append(float(np.mean(accs[mask])))
        return xs, ys

    xb, yb = _bin_stats(probs_before)
    xa, ya = _bin_stats(probs_after)

    fig, ax = plt.subplots(figsize=(7, 6))
    ax.plot([0, 1], [0, 1], "k--", label="Perfectly calibrated")
    ax.plot(xb, yb, "o-", label=f"Before calibration (ECE={ece_before:.4f})")
    ax.plot(xa, ya, "s-", label=f"After calibration (ECE={ece_after:.4f})")
    ax.set_xlabel("Mean predicted confidence")
    ax.set_ylabel("Empirical accuracy")
    ax.set_title("Reliability Curve (Model A)")
    ax.legend(loc="lower right")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def per_class_report_markdown(y_true: list[str], y_pred: list[str], labels: list[str]) -> str:
    """Return a markdown table of per-class precision, recall, F1, and support."""
    report: dict[str, dict[str, float]] = classification_report(
        y_true, y_pred, labels=labels, output_dict=True, zero_division=0
    )
    lines = [
        "| Category | Precision | Recall | F1-Score | Support |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for lbl in labels:
        row = report.get(lbl, {})
        lines.append(
            f"| {lbl} | {row.get('precision', 0.0):.4f} | {row.get('recall', 0.0):.4f} | "
            f"{row.get('f1-score', 0.0):.4f} | {int(row.get('support', 0))} |"
        )
    return "\n".join(lines)
