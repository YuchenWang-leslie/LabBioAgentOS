"""Opt-in requests over explicitly authorized pairs. No domain or study registry.

The caller supplies an explicit target, base definition and any approved notes.
No reading is silently selected from alternatives. Only descriptions are exposed
to the requested role. Source identities and signs remain local to resolution.
"""
from dataclasses import dataclass

from .comparison_context import OrderQuestion, RoleNotes
from .comparison_reuse import agreement
from .paired import Comparison, PairIndex
from .scale_assessment import ScaleAssessment


@dataclass(frozen=True, slots=True)
class ReviewNotes:
    scope: tuple[str, ...] = ()
    polarity: tuple[str, ...] = ()
    goal: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        RoleNotes(self.scope, self.goal)
        RoleNotes(self.polarity, ())


def _verified(votes: tuple[str, ...], choices: tuple[str, ...]) -> str:
    if type(votes) is not tuple or len(votes) not in (2, 3):
        raise ValueError("Two judgments and at most one deciding judgment required")
    if any(type(v) is not str or v not in choices for v in votes):
        raise ValueError("Invalid judgment")
    result = agreement(*votes)
    if result is None:
        raise ValueError("Unresolved judgment")
    return result


@dataclass(frozen=True, slots=True)
class ComparisonRequest:
    """Review a declared quantity on a single pre-authorized measurement.

    Views are request data, not authorization keys. Never share a response
    across users, studies, versions or differing model-visible contexts.
    """

    index: PairIndex
    source: str | None
    base: str
    target: str

    def __post_init__(self) -> None:
        if type(self.index) is not PairIndex:
            raise ValueError("Authorized index required")
        OrderQuestion("goal", self.base, self.target)
        options = self.index.options()
        if self.source is None:
            if options:
                raise ValueError("Selection required for an available measurement")
        elif type(self.source) is not str or not any(r.source == self.source for r in options):
            raise ValueError("Selected measurement does not match this pair")

    def views(self, notes: ReviewNotes = ReviewNotes()) -> dict[str, dict]:
        if type(notes) is not ReviewNotes:
            raise ValueError("Approved notes required")
        question = OrderQuestion("goal", self.base, self.target)
        result = {"goal": question.present(RoleNotes((), notes.goal))}
        row = next((r for r in self.index.options() if r.source == self.source), None)
        for name, text in (("scope", notes.scope), ("polarity", notes.polarity)):
            if row is None and name == "polarity":
                continue
            body = {"base": self.base, "measurement": (
                row.description if row is not None else "No matching report is available."
            )}
            if text:
                body["reference"] = list(text)
            result[name] = body
        return result

    def resolve(
        self, *, goal: str, scope: tuple[str, ...], polarity: tuple[str, ...] = ()
    ) -> Comparison:
        """Compile only concordant explicit declarations. Failure is not abstention."""
        linked = _verified(scope, ("ABSENT", "SHARED", "LOCAL"))
        if type(polarity) is not tuple or (self.source is None) != (not polarity):
            raise ValueError("Orientation judgments required only for a present measurement")
        direction = _verified(polarity, ("WITH", "AGAINST")) if polarity else None
        if type(goal) is not str or goal not in ("BASE", "OPPOSITE", "DIAL"):
            raise ValueError("Invalid target judgment")
        return ScaleAssessment(linked, direction).compare(self.index, self.source, goal)
