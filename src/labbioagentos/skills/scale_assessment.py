"""Version-independent order assessments over pre-authorized paired summaries."""
from dataclasses import dataclass
from typing import Literal

from .comparison_context import RelationChoice
from .paired import Comparison, Decision, PairIndex


@dataclass(frozen=True, slots=True)
class ScaleAssessment:
    """The analyst declares linkage and orientation, even if only one is decisive."""

    scope: Literal["SHARED", "LOCAL", "ABSENT"]
    polarity: Literal["WITH", "AGAINST"] | None

    def __post_init__(self) -> None:
        if type(self.scope) is not str or self.scope not in ("SHARED", "LOCAL", "ABSENT"):
            raise ValueError("Unknown scale scope")
        if self.polarity is not None and (
            type(self.polarity) is not str or self.polarity not in ("WITH", "AGAINST")
        ):
            raise ValueError("Unknown scale orientation")
        if (self.scope == "ABSENT") != (self.polarity is None):
            raise ValueError("A recorded scale requires an orientation")

    def relation(self, goal: Literal["BASE", "OPPOSITE", "DIAL"]) -> RelationChoice:
        if self.scope == "SHARED":
            return RelationChoice("COMMON" if self.polarity == "WITH" else "REVERSED", goal)
        return RelationChoice("UNLINKED", goal)

    def compare(
        self, index: PairIndex, source: str | None, goal: Literal["BASE", "OPPOSITE", "DIAL"]
    ) -> Comparison:
        choice = self.relation(goal)
        options = index.options()
        if self.scope == "ABSENT":
            if options or source is not None:
                raise ValueError("Absence conflicts with the source binding")
            return index.evaluate(Decision("DEFER", None))
        if not any(row.source == source for row in options):
            raise ValueError("A matching source is required")
        return choice.compare(index, source)
