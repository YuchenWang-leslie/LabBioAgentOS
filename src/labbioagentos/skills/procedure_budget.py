"""Fit curator-ranked quotations into a fixed display budget without cutting them.

The curator supplies disjoint ranges in priority order, most important first.
Only the curator can replace a mandatory first range. The caller must still
bind the returned spans to their exact, authorized source with Excerpt.
"""
from __future__ import annotations


def fit_ranked_spans(
    spans: tuple[tuple[int, int], ...],
    *,
    line_count: int,
    line_budget: int,
) -> tuple[tuple[int, int], ...]:
    """Return whole ranges in reading order, or fail on an invalid proposal."""
    if type(line_count) is not int or line_count < 1:
        raise ValueError("Invalid source length")
    if type(line_budget) is not int or not 1 <= line_budget <= 512:
        raise ValueError("Invalid line budget")
    if type(spans) is not tuple or len(spans) > 8:
        raise ValueError("Expected up to eight ranked spans")
    retained = []
    for i, pair in enumerate(spans):
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("Expected integral endpoints")
        start, stop = pair
        if type(start) is not int or type(stop) is not int or not 1 <= start <= stop <= line_count:
            raise ValueError("Invalid span")
        if any(start <= b and a <= stop for a, b in spans[:i]):
            raise ValueError("Overlapping spans")
        cost = stop - start + 1
        if cost <= line_budget:
            retained.append(pair)
            line_budget -= cost
        elif i == 0:
            raise ValueError("First span exceeds budget")
    return tuple(sorted(retained))
