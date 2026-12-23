"""Bind a curator's selection to an exact, already released procedure.

The caller checks execution status and access separately, chooses the visible
source and supplies a display budget. The module never proposes a method,
executes text, grants use or edits any persistent Skill.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json


@dataclass(frozen=True, slots=True)
class Procedure:
    record: str
    context: str
    text: str

    def __post_init__(self) -> None:
        for label, limit in ((self.record, 96), (self.context, 512)):
            if type(label) is not str or not label.strip() or not label.isprintable() or len(label) > limit:
                raise ValueError("Invalid source label")
        if type(self.text) is not str or not self.text.strip() or len(self.text) > 64000:
            raise ValueError("Expected released text")
        if any(not c.isprintable() and c not in "\t\n" for c in self.text):
            raise ValueError("Require printable text with LF line endings")

    @property
    def fingerprint(self) -> str:
        body = json.dumps([self.record, self.context, self.text], ensure_ascii=False, separators=(",", ":"))
        return sha256(body.encode()).hexdigest()

    def lines(self) -> list[str]:
        return self.text.removesuffix("\n").split("\n")

    def numbered(self) -> str:
        return "\n".join(f"{i} {line}" for i, line in enumerate(self.lines(), 1))


@dataclass(frozen=True, slots=True)
class Excerpt:
    fingerprint: str
    spans: tuple[tuple[int, int], ...]

    def project(self, source: Procedure, *, line_budget: int) -> dict | None:
        """An explicit empty selection declines. Malformed selections fail as a unit."""
        if type(source) is not Procedure or type(self.fingerprint) is not str or self.fingerprint != source.fingerprint:
            raise ValueError("Stale source binding")
        if type(line_budget) is not int or not 1 <= line_budget <= 512:
            raise ValueError("Invalid budget")
        if type(self.spans) is not tuple or len(self.spans) > 8:
            raise ValueError("Expected explicit ranges")
        if not self.spans:
            return None
        lines = source.lines()
        last = used = 0
        cuts = []
        for pair in self.spans:
            if type(pair) is not tuple or len(pair) != 2 or any(type(n) is not int for n in pair):
                raise ValueError("Expected integral endpoints")
            start, stop = pair
            if not last < start <= stop <= len(lines):
                raise ValueError("Ranges must be ordered, disjoint and in bounds")
            used += stop - start + 1
            if used > line_budget:
                raise ValueError("Selection exceeds line budget")
            content = "\n".join(lines[start - 1:stop])
            if not content.strip():
                raise ValueError("Blank selection")
            cuts.append(content)
            last = stop
        return {"record": source.record, "context": source.context, "extracts": cuts}
