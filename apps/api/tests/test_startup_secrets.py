"""The app refuses to start without a private JWT key, unless APP_ENV is development or test."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lumen_api.core.config import DEV_JWT_SECRET_KEY, PUBLIC_JWT_SECRET_KEYS, Settings

SRC = Path(__file__).resolve().parents[1] / "src"
EXAMPLE_KEY = "change-me-in-production-use-a-long-random-secret"
SHORT_KEY = "k" * 31
GOOD_KEY = "unit-test-private-key-0123456789abcdef"


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)


REFUSED = {
    "default": (DEV_JWT_SECRET_KEY, "public default"),
    "env-example-placeholder": (EXAMPLE_KEY, "public default"),
    "empty": ("", "is empty"),
    "blank": (" " * 40, "is empty"),
    "31-characters": (SHORT_KEY, "shorter than 32"),
}


@pytest.mark.parametrize("env", ["production", "staging", None], ids=lambda e: e or "unset")
@pytest.mark.parametrize("case", REFUSED)
def test_unsafe_key_is_refused_outside_development_and_test(case: str, env: str | None) -> None:
    key, reason = REFUSED[case]
    values = {"jwt_secret_key": key} | ({"app_env": env} if env else {})
    with pytest.raises(ValidationError, match=reason) as err:
        _settings(**values)
    if key.strip():
        assert key not in str(err.value)  # the message never shows the key


def test_missing_or_empty_variable_counts_as_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError, match="unset or still the public default"):
        _settings()
    monkeypatch.setenv("JWT_SECRET_KEY", "")  # what compose passes when .env has no key
    with pytest.raises(ValidationError, match="unset or still the public default"):
        _settings()


@pytest.mark.parametrize("env", ["development", "test"])
@pytest.mark.parametrize("case", REFUSED)
def test_development_and_test_may_run_without_a_private_key(case: str, env: str) -> None:
    assert _settings(app_env=env, jwt_secret_key=REFUSED[case][0]).app_env == env


@pytest.mark.parametrize("key", [GOOD_KEY, "x" * 32], ids=["38-characters", "32-characters"])
def test_private_key_is_accepted_everywhere(key: str) -> None:
    for env in ("production", "staging", "development"):
        assert _settings(app_env=env, jwt_secret_key=key).jwt_secret_key.get_secret_value() == key


def test_settings_never_print_the_key() -> None:
    settings = _settings(app_env="production", jwt_secret_key=GOOD_KEY)
    assert GOOD_KEY not in repr(settings) and GOOD_KEY not in str(settings.model_dump())


def test_example_env_file_uses_a_key_the_app_refuses() -> None:
    example = (SRC / "../../../.env.example").resolve()
    if not example.is_file():
        pytest.skip(".env.example is not mounted in the api container")
    line = next(
        ln for ln in example.read_text("utf-8").splitlines() if ln.startswith("JWT_SECRET_KEY=")
    )
    assert line.split("=", 1)[1] in PUBLIC_JWT_SECRET_KEYS


@pytest.mark.parametrize("module", ["lumen_api.main", "lumen_api.workers.celery_app"])
@pytest.mark.parametrize(("key", "starts"), [(SHORT_KEY, False), (GOOD_KEY, True)])
def test_api_and_worker_processes_refuse_to_start(
    tmp_path: Path, module: str, key: str, starts: bool
) -> None:
    env = {**os.environ, "PYTHONPATH": str(SRC), "APP_ENV": "production", "JWT_SECRET_KEY": key}
    proc = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert (proc.returncode == 0) is starts, proc.stderr[-2000:]
    if not starts:
        assert "Refusing to start" in proc.stderr
    assert key not in proc.stderr + proc.stdout
