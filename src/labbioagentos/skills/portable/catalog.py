"""Ask whether a submitted edit already has an equivalent implementation in a skill.
The caller supplies an old_index and an evaluator of the source fixture. No label input.
"""

from .recovery import apply, member, same
from .reusable import Invalid
from .skill_update import install


def match_archive(index, answer, measure):
    try:
        if not isinstance(answer, dict):
            raise Invalid("empty")
        compiled = {h: install(member(index["bank"], h), answer) for h in index["order"]}
    except Invalid:
        return dict(why="unavailable", recipe=None)
    scores = {h: measure(v["program"]) for h, v in compiled.items()}
    ids = tuple(index["identify"](scores[h]) for h in index["order"])
    if None in ids:
        return dict(why="no_unique_match", recipe=None)
    options = index["recipes"].get(ids, [])
    if len(options) != 1:
        return dict(why="ambiguous" if options else "no_composition", recipe=None)
    recipe = options[0]
    proposed = apply(index, recipe)
    verified = all(
        same(measure(proposed[h]["program"]), scores[h], index["tolerance"]) for h in index["order"]
    )
    if not verified:
        return dict(why="replay_differs", recipe=None)
    return dict(why="recombined", recipe=recipe)
