from dataclasses import dataclass

from ..contracts import PassRefundRouteMatch


@dataclass(frozen=True)
class PassRefundRouteScreening:
    refund_eligible: tuple[PassRefundRouteMatch, ...]
    refund_rejections: dict[str, int]


@dataclass(frozen=True)
class PassRefundRouteClearance:
    code: str | None = None
    quantity: float | None = None
    details: tuple[str, ...] = ()

    @property
    def usable(self):
        return self.code is None
