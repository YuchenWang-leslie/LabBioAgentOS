"""Opt-in pair comparisons over already released evidence.

A caller supplies the comparison axis and any literal readouts explicitly
requested by the user. The agent decides which additional interpretations
are supported. No artifact access, authorization, knowledge-base access,
model routing or subject-specific decision is implemented here.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Literal

Number = int | float
Operation = Literal["DIRECT", "INVERSE", "DEFER"]


def _text(value: str, limit: int = 96) -> None:
    if type(value) is not str or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError("Invalid comparison text")


def _pair(keys: tuple[str, str]) -> None:
    if type(keys) is not tuple or len(keys) != 2 or keys[0] == keys[1]:
        raise ValueError("Two distinct labels required")
    for value in keys:
        _text(value)


@dataclass(frozen=True, slots=True)
class Reading:
    """One complete, pre-authorized measurement on two labels."""

    source: str
    scope: str
    keys: tuple[str, str]
    values: tuple[Number, Number]
    description: str

    def __post_init__(self) -> None:
        _text(self.source)
        _text(self.scope)
        _text(self.description, 1024)
        _pair(self.keys)
        if type(self.values) is not tuple or len(self.values) != 2:
            raise ValueError("A complete pair is required")
        for v in self.values:
            if not (type(v) is int and v.bit_length() <= 128 or type(v) is float and isfinite(v)):
                raise ValueError("Invalid measurement")


@dataclass(frozen=True, slots=True)
class Decision:
    """An explicit action. Abstention has no source and no numerical sign."""

    operation: Operation
    source: str | None

    def __post_init__(self) -> None:
        if type(self.operation) is not str or self.operation not in ("DIRECT", "INVERSE", "DEFER"):
            raise ValueError("Unknown comparison action")
        if self.operation == "DEFER":
            if self.source is not None:
                raise ValueError("Abstention cannot cite a source")
        else:
            if self.source is None:
                raise ValueError("A source is required")
            _text(self.source)


@dataclass(frozen=True, slots=True)
class Comparison:
    source: str | None
    operation: Operation
    signed_order: int | None
    input_order: tuple[str, str] | None
    requested_order: tuple[str, str]


@dataclass(frozen=True, slots=True)
class PairIndex:
    """Index by explicit identity and pair, without deciding scientific scope."""

    scope: str
    requested: tuple[str, str]
    records: tuple[Reading, ...]

    def __post_init__(self) -> None:
        _text(self.scope)
        _pair(self.requested)
        if type(self.records) is not tuple or len(self.records) > 64:
            raise ValueError("Invalid comparison table")
        if not all(type(row) is Reading for row in self.records):
            raise ValueError("Expected complete readings")
        ids = [r.source for r in self.records]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate source identifier")

    def options(self) -> tuple[Reading, ...]:
        return tuple(row for row in self.records if row.scope == self.scope
                     and set(row.keys) == set(self.requested))

    def describe(self) -> list[dict[str, str]]:
        """Measurements and row position are immaterial to the choice of method."""
        return [{"source": r.source, "measurement": r.description} for r in self.options()]

    def evaluate(self, decision: Decision) -> Comparison:
        if type(decision) is not Decision:
            raise ValueError("Explicit decision required")
        if decision.operation == "DEFER":
            return Comparison(None, "DEFER", None, None, self.requested)
        row = next((x for x in self.options() if x.source == decision.source), None)
        if row is None:
            raise ValueError("The chosen source is unavailable for this pair")
        by_key = dict(zip(row.keys, row.values, strict=True))
        a, b = (by_key[k] for k in self.requested)
        sign = (b > a) - (b < a)
        if decision.operation == "INVERSE":
            sign = -sign
        return Comparison(row.source, decision.operation, sign, row.keys, self.requested)


@dataclass(frozen=True, slots=True)
class ComparisonTask:
    """Keep an explicitly bound readout independent of optional interpretations."""

    literal: PairIndex
    source: str
    questions: tuple[tuple[str, str, PairIndex], ...]

    def __post_init__(self) -> None:
        if type(self.literal) is not PairIndex:
            raise ValueError("Missing literal reading")
        self.read()
        if type(self.questions) is not tuple or len(self.questions) > 16:
            raise ValueError("Invalid question list")
        seen = set()
        for item in self.questions:
            if type(item) is not tuple or len(item) != 3:
                raise ValueError("Invalid question")
            name, text, candidates = item
            _text(name)
            _text(text, 1024)
            if name in seen or type(candidates) is not PairIndex:
                raise ValueError("Invalid question binding")
            if (candidates.scope, candidates.requested) != (self.literal.scope, self.literal.requested):
                raise ValueError("Comparison axes differ")
            seen.add(name)

    def read(self) -> Comparison:
        """A requested literal comparison is available even if interpretation fails."""
        return self.literal.evaluate(Decision("DIRECT", self.source))

    def present(self) -> dict:
        return {name: {"target": text, "available": candidates.describe()}
                for name, text, candidates in self.questions}

    def extend(self, choices: dict[str, Decision]) -> dict[str, Comparison]:
        if type(choices) is not dict or set(choices) != {q[0] for q in self.questions}:
            raise ValueError("One choice per question required")
        return {key: index.evaluate(choices[key]) for key, _, index in self.questions}
