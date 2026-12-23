"""Compose ordinal relationships declared by the agent, independent of subject matter."""
from typing import Literal

ReadingOrder = Literal["RISE", "FALL", "FREE"]
TargetOrder = Literal["RISE", "FALL", "DISPLAY"]


def relative_order(
    reading: ReadingOrder, target: TargetOrder
) -> Literal["DIRECT", "INVERSE", "DEFER"]:
    """Return the comparison implied by two relations to a common quantity.

    RISE and FALL assert strict monotonicity across both observations. FREE
    supplies no order for the underlying variable. DISPLAY requests the reading
    itself. An execution layer must separately require a source for any read.
    This function cannot access a request, inspect values or choose a relation.
    """
    if type(reading) is not str or reading not in ("RISE", "FALL", "FREE"):
        raise ValueError("Unknown measurement relation")
    if type(target) is not str or target not in ("RISE", "FALL", "DISPLAY"):
        raise ValueError("Unknown target relation")
    if target == "DISPLAY":
        return "DIRECT"
    if reading == "FREE":
        return "DEFER"
    return "DIRECT" if reading == target else "INVERSE"
