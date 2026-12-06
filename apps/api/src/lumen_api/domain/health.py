from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class HealthStatus:
    """Domain representation of service health."""

    status: str
    service: str
    environment: str
