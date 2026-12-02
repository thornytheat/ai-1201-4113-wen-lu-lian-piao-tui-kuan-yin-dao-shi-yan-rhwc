from dataclasses import dataclass, field

from ..contracts import PassRefundRouteMatch


@dataclass(frozen=True)
class PassRefundRouteContext:
    refund_matches: tuple[PassRefundRouteMatch, ...]
    held: dict[str, int]
    refund_decision: dict = field(default_factory=dict)


@dataclass(frozen=True)
class PassRefundRouteReading:
    value: float
    observed_at: int
    refund_version: int
    marker: str


@dataclass(frozen=True)
class PassRefundRouteHold:
    code: str
