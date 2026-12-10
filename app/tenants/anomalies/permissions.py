"""Anomaly permission constants (ADR-0052 D9)."""

ANOMALY_READ = "anomaly.read"
ANOMALY_MANAGE = "anomaly.manage"
PLATFORM_ANOMALY_READ = "platform.anomaly.read"
PLATFORM_ANOMALY_MANAGE = "platform.anomaly.manage"


ALL = (
    ANOMALY_READ,
    ANOMALY_MANAGE,
    PLATFORM_ANOMALY_READ,
    PLATFORM_ANOMALY_MANAGE,
)
