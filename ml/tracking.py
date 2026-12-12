"""MLflow experiment tracking for every Lumen training and evaluation run.

One local store: SQLite metadata at ``ml/mlflow/mlflow.db`` and file artifacts under
``ml/mlflow/artifacts/`` (both git-ignored). The ``mlflow`` compose service serves its UI. Override
with ``MLFLOW_TRACKING_URI`` / ``MLFLOW_ARTIFACT_ROOT``; set ``LUMEN_MLFLOW=off`` to disable
tracking (the test suite does).

Each run records params, numeric metrics, the SHA-256 of every input data file, the git commit and
the run's output files as artifacts. :class:`ml.output_guard.OutputGuard` drives this for scripts,
so a script only declares what it used and measured.

MLflow is imported lazily: modules that import this one do not need it installed.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
MLFLOW_DIR = REPO_ROOT / "ml" / "mlflow"

#: Run-name prefix -> experiment. Runs of one model family share an experiment.
EXPERIMENTS: tuple[tuple[str, str], ...] = (
    ("categorizer", "lumen-categorizer"),
    ("forecaster", "lumen-forecaster"),
    ("anomaly", "lumen-anomaly"),
    ("recurring", "lumen-recurring"),
)

_MAX_PARAM_CHARS = 6000
_KEY_RE = re.compile(r"[^0-9A-Za-z_\-. /]")


def enabled() -> bool:
    return os.environ.get("LUMEN_MLFLOW", "on").strip().lower() not in {"off", "0", "false", "no"}


def tracking_uri() -> str:
    env = os.environ.get("MLFLOW_TRACKING_URI")
    if env:
        return env
    return f"sqlite:///{(MLFLOW_DIR / 'mlflow.db').as_posix()}"


def artifact_root() -> Path:
    env = os.environ.get("MLFLOW_ARTIFACT_ROOT")
    return Path(env) if env else MLFLOW_DIR / "artifacts"


def experiment_for(run_name: str) -> str:
    for prefix, experiment in EXPERIMENTS:
        if run_name.startswith(prefix):
            return experiment
    return "lumen-misc"


def git_commit(repo_root: Path = REPO_ROOT) -> str:
    """HEAD commit, read from ``.git`` directly (the trainer image has no git binary)."""
    env = os.environ.get("GIT_COMMIT")
    if env:
        return env
    git_dir = repo_root / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        ref = head[5:]
        ref_file = git_dir / ref
        if ref_file.is_file():
            return ref_file.read_text(encoding="utf-8").strip()
        packed = git_dir / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0]
    except OSError:
        pass
    return "unknown"


_HASH_CACHE: dict[tuple[str, int, int], str] = {}


def file_sha256(path: Path) -> str:
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    cached = _HASH_CACHE.get(key)
    if cached is not None:
        return cached
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    _HASH_CACHE[key] = digest.hexdigest()
    return _HASH_CACHE[key]


def rel(path: Path, repo_root: Path = REPO_ROOT) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def data_hashes(paths: Iterable[Path | str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in paths:
        path = Path(p)
        if not path.is_absolute():
            path = REPO_ROOT / path
        if path.is_file():
            out[rel(path)] = file_sha256(path)
    return dict(sorted(out.items()))


def _key(name: str) -> str:
    return _KEY_RE.sub("_", name)[:250]


def flatten_metrics(obj: Any, prefix: str = "") -> dict[str, float]:
    """Numeric leaves of a nested result as ``a.b.c`` -> float (bools and NaN dropped)."""
    out: dict[str, float] = {}
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            out.update(flatten_metrics(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, bool) or obj is None:
        pass
    elif isinstance(obj, int | float):
        value = float(obj)
        if prefix and math.isfinite(value):
            out[_key(prefix)] = value
    else:
        item = getattr(obj, "item", None)  # numpy scalars
        if callable(item):
            out.update(flatten_metrics(item(), prefix))
    return out


def ensure_experiment(name: str) -> str:
    import mlflow

    mlflow.set_tracking_uri(tracking_uri())
    exp = mlflow.get_experiment_by_name(name)
    if exp is not None:
        return str(exp.experiment_id)
    location = (artifact_root() / name).resolve()
    location.mkdir(parents=True, exist_ok=True)
    return str(mlflow.create_experiment(name, artifact_location=location.as_uri()))


@contextmanager
def start_run(
    run_name: str,
    *,
    experiment: str | None = None,
    params: Mapping[str, Any] | None = None,
    data: Iterable[Path | str] = (),
    tags: Mapping[str, str] | None = None,
) -> Iterator[Any]:
    """MLflow run with git commit, data hashes and params logged up front. Yields the run."""
    import mlflow

    experiment_id = ensure_experiment(experiment or experiment_for(run_name))
    commit = git_commit()
    hashes = data_hashes(data)
    with mlflow.start_run(experiment_id=experiment_id, run_name=run_name) as run:
        mlflow.set_tags(
            {
                "mlflow.source.git.commit": commit,
                "lumen.run_name": run_name,
                **dict(tags or {}),
            }
        )
        log_params({"git_commit": commit, **dict(params or {})})
        if hashes:
            log_params({f"data_sha256.{k}": v for k, v in hashes.items()})
            mlflow.log_dict(hashes, "data_hashes.json")
        yield run


def log_params(params: Mapping[str, Any]) -> None:
    import mlflow

    clean = {_key(k): str(v)[:_MAX_PARAM_CHARS] for k, v in params.items()}
    if clean:
        mlflow.log_params(clean)


def log_metrics(metrics: Mapping[str, Any], prefix: str = "") -> None:
    import mlflow

    flat = flatten_metrics(metrics, prefix)
    if flat:
        mlflow.log_metrics(flat)


def log_run(
    run_name: str,
    *,
    params: Mapping[str, Any] | None = None,
    metrics: Mapping[str, Any] | None = None,
    data: Iterable[Path | str] = (),
    artifacts: Iterable[tuple[Path, str]] = (),
    tags: Mapping[str, str] | None = None,
    experiment: str | None = None,
) -> str | None:
    """Log one completed run. ``artifacts`` are (file, artifact sub-directory) pairs.

    Returns the run id, or None when tracking is disabled.
    """
    if not enabled():
        return None
    import mlflow

    with start_run(run_name, experiment=experiment, params=params, data=data, tags=tags) as run:
        log_metrics(metrics or {})
        for path, sub in artifacts:
            mlflow.log_artifact(str(path), artifact_path=sub or None)
        return str(run.info.run_id)
