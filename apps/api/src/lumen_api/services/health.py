from lumen_api.domain.health import HealthStatus


def get_health_status(*, app_name: str, environment: str) -> HealthStatus:
    """Return the current liveness status of the API service."""
    return HealthStatus(
        status="ok",
        service=app_name.lower(),
        environment=environment,
    )
