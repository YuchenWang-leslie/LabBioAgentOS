"""Select a whole declaration, never a new mixture of separately popular fields.

The caller binds the authorized request schedule and converts absent or rejected
declarations to None. Every scheduled slot stays in the denominator. No retry,
interpretation of free text, default direction, authority or domain vocabulary.
"""
from dataclasses import dataclass
from collections import Counter

from .experience_review import Advice, AdviceDecision
from .claim_check import compare_alternatives
from .review_policy import ReviewPolicy


@dataclass(frozen=True, slots=True)
class Prediction:
    values: tuple[str, ...]
    citations: tuple[str, ...]

    def __post_init__(self) -> None:
        for seq, n in ((self.values, 64), (self.citations, 16)):
            if type(seq) is not tuple or not 1 <= len(seq) <= n:
                raise ValueError("Expected a bounded declaration")
            if any(type(s) is not str or not s.strip() or not s.isprintable() or len(s)>96 for s in seq):
                raise ValueError("Malformed atom")
        if len(set(self.citations)) != len(self.citations):
            raise ValueError("Repeated reference")


def majority(requests: tuple[str, ...], votes: tuple[Prediction | None, ...]) -> Prediction | None:
    if type(requests) is not tuple or type(votes) is not tuple or not 1 <= len(votes) == len(requests) <= 64:
        raise ValueError("Incomplete prediction schedule")
    if any(type(k) is not str or not k.strip() or not k.isprintable() or len(k)>256 for k in requests):
        raise ValueError("Invalid request identifier")
    if len(set(requests)) != len(requests):
        raise ValueError("Repeated request")
    seen = Counter()
    first = {}
    for vote in votes:
        if vote is None:
            continue
        if type(vote) is not Prediction:
            raise ValueError("Unvalidated declaration")
        key = (vote.values, tuple(sorted(vote.citations)))
        first.setdefault(key, vote)
        seen[key] += 1
    for key, count in seen.items():
        if count * 2 > len(requests):
            return first[key]
    return None


def review_prediction(item: Advice, fingerprint: str, prediction: Prediction,
                      alternatives: tuple[tuple[str, ...], ...], policy: ReviewPolicy) -> AdviceDecision:
    """Caller supplies the same coordinate order for the claim and admissible alternatives."""
    if type(prediction) is not Prediction or type(policy) is not ReviewPolicy:
        raise ValueError("Require explicit proposal and policy")
    counts = compare_alternatives(prediction.values, alternatives)
    return policy.apply(item, fingerprint, counts, prediction.citations)
