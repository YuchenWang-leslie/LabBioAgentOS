"""Opt-in review of released advice, with no persistence or automatic Skill edits.

The caller supplies authorized statements, observations and the agent's choices.
A review binds one exact statement and its evidence. It does not establish truth.
An active list is a proposal within that context, never a Gold authorization.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

Disposition = Literal["LEARN", "REUSE", "HOLD", "REJECT"]


def _validate(value: str, size: int) -> None:
    if type(value) is not str or not value.strip() or len(value) > size or not value.isprintable():
        raise ValueError("Expected bounded text")


@dataclass(frozen=True, slots=True)
class Advice:
    key: str
    context: str
    claim: str
    retained: bool
    evidence: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        _validate(self.key, 96)
        _validate(self.context, 512)
        _validate(self.claim, 1024)
        if type(self.retained) is not bool or type(self.evidence) is not tuple or len(self.evidence) > 16:
            raise ValueError("Invalid statement history")
        seen = set()
        for row in self.evidence:
            if type(row) is not tuple or len(row) != 2:
                raise ValueError("Expected a reference and observation")
            ref, text = row
            _validate(ref, 96)
            _validate(text, 1024)
            if ref in seen:
                raise ValueError("Duplicate evidence reference")
            seen.add(ref)

    def note(self) -> dict[str, str]:
        """No source events, authority flags, judgments or inferred conclusions."""
        return {"key": self.key, "context": self.context, "claim": self.claim}

    def present(self) -> dict:
        return {**self.note(), "history": "retained" if self.retained else "proposed",
                "observations": dict(self.evidence)}

    @property
    def fingerprint(self) -> str:
        # Preserve evidence order as part of the reviewed presentation.
        data = json.dumps(self.present(), ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(data.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class AdviceDecision:
    fingerprint: str
    disposition: Disposition
    citations: tuple[str, ...]

    def __post_init__(self) -> None:
        if (type(self.fingerprint) is not str or len(self.fingerprint) != 64 or
                any(c not in "0123456789abcdef" for c in self.fingerprint)):
            raise ValueError("Invalid evidence fingerprint")
        if type(self.disposition) is not str or self.disposition not in ("LEARN", "REUSE", "HOLD", "REJECT"):
            raise ValueError("Unknown disposition")
        if type(self.citations) is not tuple or len(self.citations) > 16:
            raise ValueError("Expected explicit evidence references")
        for ref in self.citations:
            _validate(ref, 96)
        if len(set(self.citations)) != len(self.citations):
            raise ValueError("Duplicate citation")
        if self.disposition != "HOLD" and not self.citations:
            raise ValueError("An evidentiary claim needs support")

    def check(self, item: Advice) -> None:
        if type(item) is not Advice or self.fingerprint != item.fingerprint:
            raise ValueError("Stale or unrelated review")
        if not set(self.citations).issubset(dict(item.evidence)):
            raise ValueError("Unbound evidence")
        if (self.disposition == "REUSE" and not item.retained) or (
                self.disposition == "LEARN" and item.retained):
            raise ValueError("Disposition inconsistent with history")


@dataclass(frozen=True, slots=True)
class AdviceReview:
    """Review one authorized set. Missing votes are failures, not abstentions."""

    entries: tuple[tuple[Advice, AdviceDecision], ...]

    def __post_init__(self) -> None:
        if type(self.entries) is not tuple or not 1 <= len(self.entries) <= 64:
            raise ValueError("Expected a bounded review")
        keys = set()
        for pair in self.entries:
            if type(pair) is not tuple or len(pair) != 2 or type(pair[1]) is not AdviceDecision:
                raise ValueError("Expected a decision for each submitted statement")
            item, decision = pair
            decision.check(item)
            if item.key in keys:
                raise ValueError("Duplicate claim identifier")
            keys.add(item.key)

    def active(self) -> tuple[Advice, ...]:
        return tuple(item for item, d in self.entries if d.disposition in ("LEARN", "REUSE"))

    def present(self) -> list[dict[str, str]]:
        return [item.note() for item in self.active()]
