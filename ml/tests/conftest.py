"""Test-suite defaults: no test writes to the shared MLflow store (ml/mlflow/).

Tests that exercise tracking point MLFLOW_TRACKING_URI at a temporary store and switch it back on.
"""

import pytest


@pytest.fixture(autouse=True)
def _no_shared_mlflow_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMEN_MLFLOW", "off")
