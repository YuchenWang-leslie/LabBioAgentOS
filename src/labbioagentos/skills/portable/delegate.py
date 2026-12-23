"""Task-independent, local edit protocol. No program is executed here."""

import ast

from .reusable import compile_skill, ensure, layout, parse


def public_contracts(template):
    _, funcs = layout(template)
    return [
        dict(
            name=k,
            signature="def " + k + "(" + ", ".join(x.arg for x in f.args.args) + "):",
            contract=ast.get_docstring(f),
        )
        for k, f in funcs.items()
    ]


def describe(interface, template, request):
    return dict(measurement=interface, installed=public_contracts(template), request=request)


def assign(template, reply):
    parts = {z["name"]: z for z in public_contracts(template)}
    ensure(isinstance(reply, dict) and isinstance(reply.get("replace"), list), "no_plan")
    subset = {}
    for z in reply["replace"]:
        name = z["name"]
        ensure(name in parts and name not in subset, "unknown_or_duplicate")
        ensure(isinstance(z["requirement"], str) and z["requirement"].strip(), "no_requirement")
        subset[name] = z["requirement"]
    return dict(
        implement=[row | dict(requirement=subset[k]) for k, row in parts.items() if k in subset]
    )


def extract(template, reply, plan=None):
    _, funcs = layout(template)
    ensure(isinstance(reply, dict) and isinstance(reply.get("program"), str), "no_program")
    code = reply["program"].strip()
    edits = []
    if code != "KEEP":
        for f in parse(code).body:
            ensure(
                isinstance(f, ast.FunctionDef) and f.name in funcs and not f.decorator_list,
                "unknown_code",
            )
            ensure(
                ast.dump(f.args) == ast.dump(funcs[f.name].args) and f.returns is None, "signature"
            )
            body = "\n".join(ast.unparse(s) for s in f.body)
            edits.append(dict(name=f.name, body=body))
    if plan is not None:
        wanted = assign(template, plan)["implement"]
        ensure(
            sorted(x["name"] for x in wanted) == sorted(x["name"] for x in edits), "plan_changed"
        )
    return dict(edits=edits)


def deploy(template, defaults, reply, plan=None):
    return compile_skill(template, defaults, extract(template, reply, plan))


def delegate(skill, request, route, implement):
    """Each callback must verify the configured and returned project model. The
    skill's implementation stays local. Only the enumerated contracts leave it."""
    tpl = skill["template"]
    plan = route(describe(skill["interface"], tpl, request))
    batch = assign(tpl, plan)
    patch = implement(batch) if batch["implement"] else dict(program="KEEP")
    return dict(plan=plan, patch=patch, **deploy(tpl, skill["defaults"], patch, plan))
