from dataclasses import dataclass, field

from ..contracts import PassRefundRouteMatch


@dataclass(frozen=True)
class PassRefundRouteSelection:
    found: tuple[PassRefundRouteMatch, ...]
    holds: dict[str, int] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    route: dict = field(default_factory=dict)


@dataclass(frozen=True)
class PassRefundRouteMerit:
    relevance: float
    situation: float
    available: float

    @classmethod
    def of(cls, refund_match):
        return cls(refund_match.refund_score, refund_match.refund_signals['continue_observed_value'], refund_match.refund_signals.get('continue_clearance_quantity') or 0.0)
