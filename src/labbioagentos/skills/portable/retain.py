"""Ask whether two earlier ways to set each choice still produce different measurements.
The caller supplies an isolated fixture evaluator returning {view: {mapped: int, scores: {label: float}}}.
No target labels, request text, specific calculations or number of choices are assumed.
"""

from __future__ import annotations

import ast
import math

from .reusable import Invalid, compile_skill, ensure
from .skill_update import install


def distinct(anchor, left, right, tolerance):
    if not anchor or set(left or {}) != set(anchor) or set(right or {}) != set(anchor):
        return False
    for view, base in anchor.items():
        x, y = left[view], right[view]
        if any(
            v.get("mapped") != base["mapped"] or v.get("scores", {}).keys() != base["scores"].keys()
            for v in (x, y)
        ):
            return False
        gaps = [abs(x["scores"][k] - y["scores"][k]) for k in base["scores"]]
        if not gaps or not all(math.isfinite(a) for a in gaps) or max(gaps) <= tolerance:
            return False
    return True


def substitute(code, old, new):
    ensure(code.count(old) == 1 and new.splitlines()[0] == old.splitlines()[0], "body")
    return code.replace(old, new, 1)


def contrasts(bank, measure, tolerance=1e-6):
    records = bank["records"]
    members = {
        h: compile_skill(bank["template"], records[h], dict(edits=[])) for h in sorted(records)
    }
    base = next(iter(members))
    start = members[base]
    anchor = measure(start["program"])
    found = {}
    for name, original in start["bodies"].items():
        for key, donor in members.items():
            other = donor["bodies"][name]
            if other == original:
                continue
            trial = substitute(start["program"], original, other)
            if distinct(anchor, anchor, measure(trial), tolerance):
                found[name] = dict(left=original, right=other, donor=key)
                break
    ensure(found, "no_historical_contrast")
    return dict(
        base=base,
        fixture=anchor,
        comparisons=found,
        tolerance=tolerance,
        skill=dict(interface=bank["interface"], template=bank["template"], defaults=records[base]),
    )


def probes(setup, change):
    ensure(isinstance(change, dict), "no_change")
    edited = install(setup["skill"], change)
    inputs = {}
    for name, contrast in setup["comparisons"].items():
        inputs[name] = tuple(
            substitute(edited["program"], edited["bodies"][name], contrast[side])
            for side in ("left", "right")
        )
    unused = []
    for name in edited["edited"]:
        node = ast.parse(edited["bodies"][name]).body[0]
        reads = {
            x.id for x in ast.walk(node) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)
        }
        if any(arg.arg not in reads for arg in node.args.args):
            unused.append(name)
    return edited["program"], inputs, sorted(unused)


def check(setup, change, measure):
    """A failure suggests review. Passing this check alone never authorizes writing back."""
    try:
        program, trials, unused = probes(setup, change)
    except Invalid as e:
        return dict(review=True, reason=str(e), lost=[], unused=[])
    lost = []
    for name, (p, q) in trials.items():
        if not distinct(setup["fixture"], measure(p), measure(q), setup["tolerance"]):
            lost.append(name)
    return dict(
        review=bool(lost), reason="check contrast" if lost else "", lost=lost, unused=unused
    )
