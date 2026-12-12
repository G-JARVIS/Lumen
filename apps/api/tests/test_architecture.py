import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "lumen_api"

FORBIDDEN_DOMAIN_IMPORTS = {
    "fastapi",
    "sqlalchemy",
    "pydantic",
    "pydantic_settings",
    "alembic",
    "redis",
    "httpx",
}

FORBIDDEN_API_IMPORTS = {
    "sqlalchemy",
    "asyncpg",
    "lumen_api.repositories",
}


def _imported_roots(file_path: Path) -> set[str]:
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
                roots.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module.split(".")[0])
            roots.add(node.module)
    return roots


def test_domain_has_no_framework_imports() -> None:
    """Domain layer must remain pure Python with zero framework dependencies."""
    domain_dir = SRC_ROOT / "domain"
    for py_file in domain_dir.rglob("*.py"):
        imports = _imported_roots(py_file)
        violations = imports & FORBIDDEN_DOMAIN_IMPORTS
        assert not violations, f"Forbidden imports {violations} in {py_file}"


def test_api_routers_do_not_touch_db_or_repositories() -> None:
    """API routers must never import SQLAlchemy or repository modules directly."""
    api_dir = SRC_ROOT / "api"
    for py_file in api_dir.rglob("*.py"):
        imports = _imported_roots(py_file)
        violations = {
            imp
            for imp in imports
            if any(imp == bad or imp.startswith(f"{bad}.") for bad in FORBIDDEN_API_IMPORTS)
        }
        assert not violations, f"Forbidden DB/repository imports {violations} in {py_file}"


#: Modules that fit models. The forecast read path must never import them (ADR-0015).
FITTING_MODULES = {
    "lightgbm",
    "statsmodels",
    "ml.models.forecaster.lgbm_model",
    "ml.models.forecaster.sarima_model",
}


def test_forecast_read_path_cannot_fit_models() -> None:
    """GET /ml/forecast and /ml/budget-risk serve stored results only: neither the routers nor
    the read service may import a fitting forecaster (precompute lives in its own service)."""
    read_path = [SRC_ROOT / "services" / "forecast_service.py", *(SRC_ROOT / "api").rglob("*.py")]
    for py_file in read_path:
        imports = _imported_roots(py_file)
        violations = {
            imp
            for imp in imports
            if any(imp == bad or imp.startswith(f"{bad}.") for bad in FITTING_MODULES)
        }
        assert not violations, f"Fitting-model imports {violations} in {py_file}"
