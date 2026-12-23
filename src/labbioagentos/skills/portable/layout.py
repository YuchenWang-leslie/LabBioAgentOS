"""Render the analyst-designed function interfaces. No default body is supplied to the designer."""

import ast
import json
import keyword

from .reusable import ensure, layout, parse


def render(reply):
    ensure(isinstance(reply, dict) and set(reply) == {"operations", "main"}, "no_layout")
    src = reply["main"]
    tree = parse(src)
    ensure(
        len(tree.body) == 1
        and isinstance(tree.body[0], ast.FunctionDef)
        and tree.body[0].name == "run",
        "main",
    )
    names = []
    for part in reply["operations"]:
        name = part["name"]
        args = part["arguments"]
        ensure(
            name not in ("run", "np", "pd")
            and all(
                isinstance(n, str)
                and n.isidentifier()
                and not keyword.iskeyword(n)
                and not n.startswith("__")
                for n in [name] + args
            ),
            "identifier",
        )
        ensure(len(set(args)) == len(args) and part["contract"].strip(), "parameters")
        names.append(
            "def "
            + name
            + "("
            + ", ".join(args)
            + "):\n    "
            + json.dumps(part["contract"], ensure_ascii=False)
            + "\n    pass"
        )
    template = "\n\n".join(names + [src.strip()]) + "\n"
    _, defs = layout(template)
    ensure(len(defs) == len(names) and len(defs) > 0, "operations")
    return template
