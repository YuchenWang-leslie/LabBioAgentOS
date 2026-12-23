"""Compare explicit predictions with independently established alternatives.

This pure operation knows nothing about roles, eligibility, historical approval,
biological assays, or transfer. It never selects a hypothesis or issues a verdict.
"""
from dataclasses import dataclass


def _row(values: tuple[str, ...]) -> None:
    if type(values) is not tuple or not values or len(values) > 64:
        raise ValueError("Expected bounded alternatives")
    if any(type(x) is not str or not x.strip() or not x.isprintable() or len(x)>96 for x in values):
        raise ValueError("Invalid atom")


@dataclass(frozen=True, slots=True)
class AgreementCounts:
    consistent: int
    incompatible: int


def compare_alternatives(prediction: tuple[str, ...], possibilities: tuple[tuple[str, ...], ...]) -> AgreementCounts:
    """Check equality of entire categorical patterns, counting each possible pattern once."""
    _row(prediction)
    if type(possibilities) is not tuple or not 1 <= len(possibilities) <= 4096:
        raise ValueError("No consistent observations or too many alternatives")
    for row in possibilities:
        _row(row)
        if len(row) != len(prediction):
            raise ValueError("Inconsistent axes")
    choices = set(possibilities)
    matches = int(prediction in choices)
    return AgreementCounts(matches, len(choices)-matches)
