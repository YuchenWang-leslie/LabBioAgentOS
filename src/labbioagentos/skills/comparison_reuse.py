"""Mechanical reuse guards. No scientific or relevance choices are made here."""
from dataclasses import dataclass
from uuid import UUID

from .paired import Comparison, Decision, PairIndex


def agreement(first: str, second: str, third: str | None = None) -> str | None:
    """Resolve two matching declarations, returning None when unresolved."""
    if any(type(v) is not str or not v.strip() or len(v) > 64 for v in (first, second)):
        raise ValueError("Two decisions required")
    if first == second:
        if third is not None:
            raise ValueError("A third decision is only permitted after disagreement")
        return first
    if third is None:
        return None
    if type(third) is not str or not third.strip() or len(third) > 64:
        raise ValueError("Invalid third decision")
    return third if third in (first, second) else None


@dataclass(frozen=True, slots=True)
class BoundField:
    """Opaque caller-assigned identity of one specific version of a reported field."""

    revision: UUID
    field: UUID

    def __post_init__(self) -> None:
        if type(self.revision) is not UUID or type(self.field) is not UUID:
            raise ValueError("Typed field and version identifiers required")


@dataclass(frozen=True, slots=True)
class LiteralRead:
    """Retain a requested literal read separately from downstream inferences.

    Callers supply authorized bindings. Identifiers are not access credentials.
    No alignment by names, no transfer across transformations or versions.
    """

    binding: BoundField
    index: PairIndex
    source: str

    def __post_init__(self) -> None:
        if type(self.binding) is not BoundField or type(self.index) is not PairIndex:
            raise ValueError("Missing literal binding")
        self.read(self.binding)

    def read(self, requested: BoundField) -> Comparison:
        if type(requested) is not BoundField or requested != self.binding:
            raise ValueError("Cannot reuse a different literal measurement")
        return self.index.evaluate(Decision("DIRECT", self.source))
