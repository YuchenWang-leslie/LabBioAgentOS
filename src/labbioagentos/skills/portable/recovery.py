"""Recheck old settings and reuse the smallest verified combination that fits an edit.

The caller supplies synthetic measurements from an isolated environment.
No request content, labels, external data or generated tests are needed.
"""

import itertools
import math

from .retain import check, contrasts, substitute
from .reusable import Invalid, compile_skill, ensure
from .skill_update import install


def same(a, b, eps):
    if not a or not b or set(a) != set(b):
        return False
    for key, val in a.items():
        other = b[key]
        vals = val.get("scores") or {}
        rhs = other.get("scores") or {}
        if (
            not vals
            or set(vals) != set(rhs)
            or not val.get("mapped")
            or val["mapped"] != other.get("mapped")
        ):
            return False
        for k, v in vals.items():
            d = abs(v - rhs[k])
            if not math.isfinite(d) or d > eps:
                return False
    return True


def member(bank, h):
    return dict(template=bank["template"], interface=bank["interface"], defaults=bank["records"][h])


def old_index(bank, measure, tolerance=1e-6):
    setup = contrasts(bank, measure, tolerance)
    order = tuple(sorted(bank["records"]))
    originals = {
        h: compile_skill(bank["template"], bank["records"][h], dict(edits=[])) for h in order
    }
    scores = {h: measure(originals[h]["program"]) for h in order}

    def identify(y):
        found = [h for h, v in scores.items() if same(y, v, tolerance)]
        return found[0] if len(found) == 1 else None

    ensure(all(identify(scores[h]) == h for h in order), "nonunique_archive")
    varying = tuple(sorted(setup["comparisons"]))
    choices = []
    for name in varying:
        actions = {order: None}
        for donor in order:
            dest = []
            for h, old in originals.items():
                test = substitute(
                    old["program"], old["bodies"][name], originals[donor]["bodies"][name]
                )
                dest.append(identify(measure(test)))
            if None not in dest:
                actions.setdefault(tuple(dest), donor)
        choices.append(tuple((dict(zip(order, dest)), donor) for dest, donor in actions.items()))
    # An action is a measured transition, independent of the program spelling.
    # Predict which combinations fit and then verify their actual numerical behavior.
    recipes = {}
    for steps in itertools.product(*choices):
        now = order
        recipe = {}
        for name, (transition, donor) in zip(varying, steps):
            now = tuple(transition[k] for k in now)
            if donor is not None:
                recipe[name] = donor
        group = recipes.setdefault(now, [])
        if group and len(recipe) > len(group[0]):
            continue
        if group and len(recipe) < len(group[0]):
            group.clear()
        group.append(recipe)
    return dict(
        bank=bank,
        old=originals,
        scores=scores,
        setup=setup,
        order=order,
        varying=varying,
        identify=identify,
        recipes=recipes,
        tolerance=tolerance,
    )


def apply(index, recipe):
    bank = index["bank"]
    updates = []
    for name, h in recipe.items():
        (row,) = [z for z in bank["records"][h]["edits"] if z["name"] == name]
        updates.append(row)
    return {
        k: compile_skill(bank["template"], bank["records"][k], dict(edits=updates))
        for k in index["order"]
    }


def source_review(index, answer, measure):
    setup = index["setup"]
    result = check(setup, answer, measure)
    rec = dict(
        earlier=bool(result["review"]), restore=None, review=True, recipe=None, why="unavailable"
    )
    try:
        if not isinstance(answer, dict):
            raise Invalid("missing")
        edited = {h: install(member(index["bank"], h), answer) for h in index["order"]}
    except Invalid:
        return rec
    trouble = []
    for h, base in edited.items():
        src = base["program"]
        for name in index["varying"]:
            src = substitute(src, base["bodies"][name], index["old"][h]["bodies"][name])
        if not same(measure(src), index["scores"][h], index["tolerance"]):
            trouble.append(h)
    rec["restore"] = trouble
    if not (result["review"] or trouble):
        return dict(rec, review=False, why="unchanged")
    actual = {h: measure(z["program"]) for h, z in edited.items()}
    request = tuple(index["identify"](actual[k]) for k in index["order"])
    if None in request:
        return dict(rec, why="no_unique_match")
    matches = index["recipes"].get(request, [])
    if len(matches) != 1:
        return dict(rec, why="ambiguous" if matches else "no_composition")
    recipe = matches[0]
    proposals = apply(index, recipe)
    if not all(
        same(measure(z["program"]), actual[h], index["tolerance"]) for h, z in proposals.items()
    ):
        return dict(rec, why="replay_differs")
    return dict(rec, recipe=recipe, why="recombined")
