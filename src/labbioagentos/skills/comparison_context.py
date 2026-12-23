"""Make role-local requests from authorized, user-supplied comparison metadata.

These functions neither fetch data nor authorize a Skill. A caller must bind all
scope, method and role choices before supplying released material. Do not share
responses between authorization scopes.
"""
from dataclasses import dataclass
from typing import Literal

from .order_relation import relative_order
from .paired import Comparison, Decision, PairIndex

Role = Literal["scale", "goal"]


@dataclass(frozen=True, slots=True)
class RoleNotes:
    """Role bindings are explicit, never inferred from the text."""

    scale: tuple[str, ...]
    goal: tuple[str, ...]

    def __post_init__(self) -> None:
        for lines in (self.scale, self.goal):
            if type(lines) is not tuple or len(lines) > 8:
                raise ValueError("Invalid comparison notes")
            for s in lines:
                if type(s) is not str or not s.strip() or not s.isprintable() or len(s) > 512:
                    raise ValueError("Invalid comparison note")


@dataclass(frozen=True, slots=True)
class OrderQuestion:
    """A shareable definition within one authorized comparison batch."""

    role: Role
    base: str
    description: str | None

    def __post_init__(self) -> None:
        if type(self.role) is not str or self.role not in ("scale", "goal"):
            raise ValueError("Unknown comparison role")
        for text in (self.base, self.description):
            if text is None and self.role == "scale" and self.base is not None:
                continue
            if type(text) is not str or not text.strip() or len(text) > 1024 or not text.isprintable():
                raise ValueError("Invalid comparison context")

    def present(self, notes: RoleNotes | None = None) -> dict:
        view = {"base": self.base, self.role: self.description}
        if notes is not None:
            if type(notes) is not RoleNotes:
                raise ValueError("Invalid notes")
            lines = notes.scale if self.role == "scale" else notes.goal
            if lines:
                view["reference"] = list(lines)
        return view


@dataclass(frozen=True, slots=True)
class RelationChoice:
    """Both qualitative relations are agent decisions, never parsed from text."""

    scale: Literal["COMMON", "REVERSED", "UNLINKED"]
    goal: Literal["BASE", "OPPOSITE", "DIAL"]

    def __post_init__(self) -> None:
        if type(self.scale) is not str or self.scale not in ("COMMON", "REVERSED", "UNLINKED"):
            raise ValueError("Invalid scale")
        if type(self.goal) is not str or self.goal not in ("BASE", "OPPOSITE", "DIAL"):
            raise ValueError("Invalid goal")

    def decision(self, source: str | None) -> Decision:
        reading = {"COMMON": "RISE", "REVERSED": "FALL", "UNLINKED": "FREE"}[self.scale]
        target = {"BASE": "RISE", "OPPOSITE": "FALL", "DIAL": "DISPLAY"}[self.goal]
        operation = relative_order(reading, target)
        return Decision(operation, None if operation == "DEFER" else source)

    def compare(self, index: PairIndex, source: str | None) -> Comparison:
        return index.evaluate(self.decision(source))
