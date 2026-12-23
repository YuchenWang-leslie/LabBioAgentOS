"""Bind a reviewer's scientific verdict to the exact proposal or prior note.

Status and evidence are provided by the authorized caller, not inferred from
the words used to present the claim. This module has no scientific rule set.
"""
from dataclasses import dataclass
from typing import Literal

from .experience_review import Advice, AdviceDecision

Verdict = Literal["SUPPORT", "UNRESOLVED", "REFUTE"]


@dataclass(frozen=True, slots=True)
class Assessment:
    fingerprint: str
    verdict: Verdict
    references: tuple[str, ...]

    def bind(self, item: Advice) -> AdviceDecision:
        if type(self.verdict) is not str or self.verdict not in ("SUPPORT", "UNRESOLVED", "REFUTE"):
            raise ValueError("Missing or unknown verdict")
        if type(item) is not Advice:
            raise ValueError("An exact reviewed item is required")
        if self.verdict == "SUPPORT":
            action = "REUSE" if item.retained else "LEARN"
        elif self.verdict == "UNRESOLVED":
            action = "HOLD"
        else:
            action = "REJECT"
        decision = AdviceDecision(self.fingerprint, action, self.references)
        decision.check(item)
        return decision
