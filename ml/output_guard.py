"""Safe output handling for evaluation and training scripts.

Every script writes its outputs to ``ml/artifacts/_scratch/<run_name>/`` (mirroring the committed
path, e.g. ``_scratch/anomaly_eval/ml/config/anomaly_thresholds.yaml``). Committed configs, model
artifacts, reports and frozen data are only updated with ``--promote``, which prints a diff of the
config values / changed files and asks for confirmation before copying anything into place.

The guard also tracks the run in MLflow (see ``ml/tracking.py``): scripts declare their inputs
(``log_data``), settings (``log_params``) and results (``log_metrics``); ``finalize()`` logs them
with the git commit, input-file hashes and every output file as artifacts.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRATCH_ROOT = REPO_ROOT / "ml" / "artifacts" / "_scratch"

_CONFIG_SUFFIXES = {".yaml", ".yml", ".json"}
_TEXT_SUFFIXES = {".md", ".txt", ".csv", ".sha256"}


def ensure_utf8_stdout() -> None:
    """Make printing of non-ASCII text (e.g. the rupee sign) safe on Windows consoles/pipes.

    Without this, ``print("₹...")`` raises UnicodeEncodeError under the cp1252 codepage when
    stdout is redirected - the cause of the Phase 8b anomaly-evaluation crash.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def add_output_args(parser: argparse.ArgumentParser) -> None:
    """Register the standard --promote / --yes flags on a script's argument parser."""
    parser.add_argument(
        "--promote",
        action="store_true",
        help="After the run, show a diff and (on confirmation) overwrite the committed "
        "configs / artifacts / reports. Without it, outputs stay in ml/artifacts/_scratch/.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="With --promote: skip the interactive confirmation (explicit opt-in for automation).",
    )


def _flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return out
    return {prefix: obj}


def _load_config(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)


def config_value_diff(old: Any, new: Any) -> list[str]:
    """Human-readable per-key diff of two parsed config documents."""
    a, b = _flatten(old or {}), _flatten(new or {})
    lines: list[str] = []
    for key in sorted(set(a) | set(b)):
        if key not in b:
            lines.append(f"  - {key}: {a[key]!r} (removed)")
        elif key not in a:
            lines.append(f"  + {key}: {b[key]!r} (added)")
        elif a[key] != b[key]:
            lines.append(f"  ~ {key}: {a[key]!r} -> {b[key]!r}")
    return lines


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class OutputGuard:
    """Routes a script's outputs to scratch and promotes them only on explicit confirmation."""

    def __init__(
        self,
        run_name: str,
        *,
        promote: bool = False,
        assume_yes: bool = False,
        input_fn: Callable[[str], str] | None = None,
        scratch_root: Path | None = None,
        repo_root: Path | None = None,
    ) -> None:
        self.repo_root = (repo_root or REPO_ROOT).resolve()
        self.run_dir = (scratch_root or SCRATCH_ROOT) / run_name
        self.promote = promote
        self.assume_yes = assume_yes
        self._input = input_fn or (lambda prompt: input(prompt))
        self._planned: dict[Path, Path] = {}  # committed path -> scratch path
        self._planned_dirs: dict[Path, Path] = {}  # committed dir -> scratch dir
        self.run_name = run_name
        self._params: dict[str, Any] = {}
        self._metrics: dict[str, Any] = {}
        self._data: list[Path] = []
        self.mlflow_run_id: str | None = None
        self._manifests: list[Path] = []

    # --- MLflow tracking ------------------------------------------------------------------------

    def log_params(self, params: dict[str, Any] | None = None, **kwargs: Any) -> None:
        self._params.update(params or {})
        self._params.update(kwargs)

    def log_metrics(self, metrics: dict[str, Any], prefix: str = "") -> None:
        """Numeric leaves of ``metrics`` (nested dicts allowed) are logged as ``prefix.a.b``."""
        target = self._metrics.setdefault(prefix, {}) if prefix else self._metrics
        target.update(metrics)

    def log_data(self, *paths: Path | str) -> None:
        """Input files whose SHA-256 the run records."""
        self._data.extend(Path(p) for p in paths)

    def _track(self, written: dict[Path, Path]) -> None:
        from ml import tracking

        if not tracking.enabled():
            return
        artifacts = [
            (scratch, scratch.relative_to(self.run_dir).parent.as_posix())
            for scratch in written.values()
            if scratch.name != "mlflow.db" and "mlruns" not in scratch.parts
        ]
        try:
            self.mlflow_run_id = tracking.log_run(
                self.run_name,
                params={"promote": self.promote, **self._params},
                metrics=self._metrics,
                data=self._data,
                artifacts=artifacts,
            )
            print(f"MLflow run {self.mlflow_run_id} ({tracking.experiment_for(self.run_name)})")
        except Exception as exc:  # tracking must never lose a finished evaluation
            print(f"WARNING: MLflow tracking failed for {self.run_name}: {exc}", file=sys.stderr)

    @classmethod
    def from_args(cls, run_name: str, args: argparse.Namespace, **kwargs: Any) -> OutputGuard:
        return cls(run_name, promote=bool(args.promote), assume_yes=bool(args.yes), **kwargs)

    def _committed(self, path: Path | str) -> Path:
        p = Path(path)
        return (p if p.is_absolute() else self.repo_root / p).resolve()

    def path(self, committed: Path | str) -> Path:
        """Scratch location to write the output that would live at ``committed``."""
        target = self._committed(committed)
        try:
            rel = target.relative_to(self.repo_root)
        except ValueError:
            rel = Path(target.name)
        scratch = self.run_dir / rel
        scratch.parent.mkdir(parents=True, exist_ok=True)
        self._planned[target] = scratch
        return scratch

    def write_manifest(self, committed: Path | str, manifest: dict[str, Any]) -> Path:
        """Write a model manifest; ``finalize()`` fills in ``mlflow_run_id`` once the run exists."""
        scratch = self.path(committed)
        scratch.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
        self._manifests.append(scratch)
        return scratch

    def scratch_dir(self, committed_dir: Path | str) -> Path:
        """Scratch directory mirroring a committed directory (for multi-file outputs)."""
        target = self._committed(committed_dir)
        try:
            rel = target.relative_to(self.repo_root)
        except ValueError:
            rel = Path(target.name)
        d = self.run_dir / rel
        d.mkdir(parents=True, exist_ok=True)
        self._planned_dirs[target] = d
        return d

    def setup_mlflow(self, experiment_name: str) -> None:
        """Point MLflow at the shared local store (ml/mlflow/) and select ``experiment_name``."""
        import mlflow
        from ml import tracking

        if not tracking.enabled():  # tests: keep runs in this run's scratch dir
            self.run_dir.mkdir(parents=True, exist_ok=True)
            mlflow.set_tracking_uri(f"sqlite:///{(self.run_dir / 'mlflow.db').as_posix()}")
            if mlflow.get_experiment_by_name(experiment_name) is None:
                mlflow.create_experiment(
                    experiment_name, artifact_location=(self.run_dir / "mlruns").resolve().as_uri()
                )
        else:
            tracking.ensure_experiment(experiment_name)
        mlflow.set_experiment(experiment_name)

    def _describe_change(self, committed: Path, scratch: Path) -> list[str]:
        rel = (
            committed.relative_to(self.repo_root)
            if committed.is_relative_to(self.repo_root)
            else committed
        )
        if not committed.exists():
            return [f"* {rel} (new file, {scratch.stat().st_size} bytes)"]
        header = [f"* {rel}"]
        if committed.suffix in _CONFIG_SUFFIXES:
            diff = config_value_diff(_load_config(committed), _load_config(scratch))
            return header + (diff or ["  (formatting only; no value changes)"])
        if committed.suffix in _TEXT_SUFFIXES:
            old = committed.read_text(encoding="utf-8").splitlines()
            new = scratch.read_text(encoding="utf-8").splitlines()
            udiff = list(difflib.unified_diff(old, new, lineterm="", n=0))
            plus = sum(1 for x in udiff if x.startswith("+") and not x.startswith("+++"))
            minus = sum(1 for x in udiff if x.startswith("-") and not x.startswith("---"))
            return header + [f"  text: +{plus} / -{minus} lines"]
        return header + [
            f"  binary: sha256 {_sha256(committed)[:12]} -> {_sha256(scratch)[:12]} "
            f"({committed.stat().st_size} -> {scratch.stat().st_size} bytes)"
        ]

    def finalize(self) -> list[Path]:
        """Report outputs; with --promote show the diff, confirm, then copy into place."""
        written = {c: s for c, s in self._planned.items() if s.exists()}
        for committed_dir, scratch_dir in self._planned_dirs.items():
            for f in sorted(scratch_dir.rglob("*")):
                if f.is_file():
                    written.setdefault(committed_dir / f.relative_to(scratch_dir), f)
        print(f"\nOutputs written to scratch: {self.run_dir}")
        for scratch in written.values():
            print(f"  {scratch.relative_to(self.run_dir)}")
        self._track(written)
        for scratch in self._manifests:
            manifest = json.loads(scratch.read_text(encoding="utf-8"))
            manifest["mlflow_run_id"] = self.mlflow_run_id
            scratch.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        if not self.promote:
            print("Committed files untouched (re-run with --promote to update them).")
            return []

        changed = [
            (c, s) for c, s in written.items() if not c.exists() or c.read_bytes() != s.read_bytes()
        ]
        if not changed:
            print("Nothing to promote: committed files are already identical.")
            return []
        print("\nPromotion would overwrite these committed files:")
        for c, s in changed:
            for line in self._describe_change(c, s):
                print(line)
        if not self.assume_yes:
            answer = self._input(f"Promote {len(changed)} file(s) to committed paths? [y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                print("Promotion cancelled; committed files untouched.")
                return []
        for c, s in changed:
            c.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, c)
        print(f"Promoted {len(changed)} file(s).")
        return [c for c, _ in changed]


def standard_guard(
    run_name: str, argv: list[str] | None = None, description: str = ""
) -> OutputGuard:
    """For scripts without other CLI options: UTF-8 stdout + --promote/--yes parsing."""
    ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description=description)
    add_output_args(parser)
    return OutputGuard.from_args(run_name, parser.parse_args(argv))
