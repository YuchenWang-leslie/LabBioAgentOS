"""Run a caller-supplied three-way assessment policy on an exact support set.

A policy is data, not code. No default action, classifier, domain assumptions,
or implicit installation. The caller owns the model, evidence and alternatives.
"""
from dataclasses import dataclass

from .claim_check import AgreementCounts
from .experience_review import Advice, AdviceDecision
from .experience_verdict import Assessment, Verdict


@dataclass(frozen=True, slots=True)
class ReviewPolicy:
    only_agreeing: Verdict
    only_conflicting: Verdict
    mixed: Verdict

    def __post_init__(self) -> None:
        for v in (self.only_agreeing, self.only_conflicting, self.mixed):
            if type(v) is not str or v not in ("SUPPORT", "UNRESOLVED", "REFUTE"):
                raise ValueError("Every evidence state requires an explicit decision")

    def choose(self, counts: AgreementCounts) -> Verdict:
        if type(counts) is not AgreementCounts or any(type(v) is not int or v < 0 for v in (
                counts.consistent, counts.incompatible)):
            raise ValueError("Invalid evidence counts")
        if counts.consistent and counts.incompatible:
            return self.mixed
        if counts.incompatible:
            return self.only_conflicting
        if counts.consistent:
            return self.only_agreeing
        raise ValueError("No possible alternatives supplied")

    def apply(self, item: Advice, fingerprint: str, counts: AgreementCounts,
              citations: tuple[str, ...]) -> AdviceDecision:
        return Assessment(fingerprint, self.choose(counts), citations).bind(item)
