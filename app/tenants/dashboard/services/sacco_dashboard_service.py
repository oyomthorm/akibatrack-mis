"""Dashboard aggregator for SACCO edition (Phase 5.5).

Thin wrapper around KpiService, kept as its own class so future
panels (recent transactions, arrears summary, month-to-date) can
extend summary() without touching KpiService (which stays the
single-metric computer).
"""

from __future__ import annotations

from .kpi_service import KpiService


class SaccoDashboardService:
    """Compose the pieces the dashboard template renders."""

    @classmethod
    def summary(cls) -> dict:
        return {"kpis": KpiService.compute()}
