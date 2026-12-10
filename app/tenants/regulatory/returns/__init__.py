"""Return generator registry (ADR-0046 D5, D6, D8).

Generators are the per-definition producers of Return.body. Registered
via the @register decorator at module scope. The registry is EMPTY by
default — no generator ships in 1a. `get_generator(code)` returns None
for unregistered codes, matching D5's fail-closed seeding gate: a
definition row without a generator cannot be generated against.

Adding a generator (1b, once D5 verification lands):
  1. Write app/tenants/regulatory/returns/<code>.py
  2. Decorate the class with @register
  3. Import the module somewhere (explicit import in __init__.py, or
     a plugin-style loader) so the decorator fires at app startup

Tests register a test-only generator in a fixture and pop it after;
no test generator pollutes production.
"""

from abc import ABC, abstractmethod
from typing import ClassVar

from app.tenants.regulatory.service import RegulatoryError


class ReturnGenerator(ABC):
    """Protocol for per-definition return generators (ADR-0046 D5, D8).

    `code` must match a `ReturnDefinition.code` row. `generate` is a
    pure function of tenant state + period; writes nothing to the DB
    (the service layer persists via create_draft/regenerate).

    `applies_to` filtering (D8) is the caller's responsibility — a
    generator may assume the tenant is applicable.
    """

    code: ClassVar[str]

    @abstractmethod
    def generate(self, tenant, period_start, period_end) -> dict:
        """Return a JSONB-serializable dict for Return.body."""
        ...


_REGISTRY: dict[str, type[ReturnGenerator]] = {}


def register(generator_cls: type[ReturnGenerator]) -> type[ReturnGenerator]:
    """Register a generator class under its `.code`. Decorator form.

    Duplicate registration raises — two generators with the same code
    would silently shadow each other. Fail loud.
    """
    code = getattr(generator_cls, "code", None)
    if not code or not isinstance(code, str):
        raise RegulatoryError(
            "generator_missing_code",
            f"{generator_cls.__name__} has no `code` class attribute",
        )
    if code in _REGISTRY:
        raise RegulatoryError(
            "duplicate_generator",
            f"generator code {code!r} already registered by " f"{_REGISTRY[code].__name__}",
        )
    _REGISTRY[code] = generator_cls
    return generator_cls


def get_generator(code: str) -> ReturnGenerator | None:
    """Return a fresh generator instance for `code`, or None if unregistered.

    None is the D5 fail-closed signal: no generator -> definition not
    yet shipping. Callers (service, routes) must raise on None; do not
    default to a no-op generator.
    """
    cls = _REGISTRY.get(code)
    return cls() if cls else None


def registered_codes() -> tuple[str, ...]:
    """Read-only snapshot of registered codes — for tests and diagnostics."""
    return tuple(sorted(_REGISTRY))


# --- Built-in generator registration ---------------------------------------
# Import each shipped generator module so its @register decorator fires at
# import time. Adding a generator (per the module docstring step 3) means
# adding one import here. Alphabetical order by code.

# --- Moneylender generators (Phase 10.5a, ADR-0053 D8) ------------------
from .ml_interest_income import MlInterestIncomeGenerator  # noqa: E402, F401
from .ml_loan_products_rates import MlLoanProductsRatesGenerator  # noqa: E402, F401
from .ml_portfolio_summary import MlPortfolioSummaryGenerator  # noqa: E402, F401
from .ml_write_offs import MlWriteOffsGenerator  # noqa: E402, F401
from .sacco_balance_sheet import (  # noqa: E402, F401
    SaccoBalanceSheetGenerator,
)
from .sacco_capital_adequacy import (  # noqa: E402, F401
    SaccoCapitalAdequacyGenerator,
)
from .sacco_income_statement import (  # noqa: E402, F401
    SaccoIncomeStatementGenerator,
)
from .sacco_investment import (  # noqa: E402, F401
    SaccoInvestmentGenerator,
)
from .sacco_liquidity import SaccoLiquidityGenerator  # noqa: E402, F401
from .sacco_other_disclosures import (  # noqa: E402, F401
    SaccoOtherDisclosuresGenerator,
)
from .sacco_risk_classification import (  # noqa: E402, F401
    SaccoRiskClassificationGenerator,
)
from .sacco_savings_statement import (  # noqa: E402, F401
    SaccoSavingsStatementGenerator,
)
