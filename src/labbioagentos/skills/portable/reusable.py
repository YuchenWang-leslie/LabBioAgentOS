"""One stored skill, independently changeable decisions. Source construction only.
No task keys, data, evaluation feedback or analysis-specific terms are used here.
Do not execute code returned by a model outside an independent restricted worker.
"""

import ast
import textwrap


class Invalid(ValueError):
    pass


def ensure(test, reason):
    if not test:
        raise Invalid(reason)


def parse(src):
    ensure(type(src) is str and 0 < len(src) < 13000, "source")
    try:
        tree = ast.parse(src)
        compile(tree, "<submission>", "exec")
    except (ValueError, SyntaxError, TypeError) as ex:
        raise Invalid("syntax") from ex
    return tree


def layout(src):
    tree = parse(src)
    parts = {}
    for f in tree.body:
        ensure(
            isinstance(f, ast.FunctionDef) and f.name not in parts and not f.decorator_list,
            "structure",
        )
        ensure(
            not (
                f.args.vararg
                or f.args.kwarg
                or f.args.kwonlyargs
                or f.args.defaults
                or f.args.posonlyargs
            ),
            "signature",
        )
        ensure(f.returns is None and all(a.annotation is None for a in f.args.args), "annotation")
        parts[f.name] = f
    ensure("run" in parts, "run")
    main = parts.pop("run")
    called = {
        n.func.id
        for n in ast.walk(main)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    for name, f in parts.items():
        ensure(
            name in called
            and ast.get_docstring(f)
            and len(f.body) == 2
            and isinstance(f.body[-1], ast.Pass),
            "open_function",
        )
    return main, parts


def check_edits(template, answer, initial=False):
    main, parts = layout(template)
    ensure(
        isinstance(answer, dict) and set(answer) == {"edits"} and type(answer["edits"]) is list,
        "no_edits_field",
    )
    changes = {}
    for entry in answer["edits"]:
        ensure(isinstance(entry, dict) and set(entry) == {"name", "body"}, "item")
        name = entry["name"]
        ensure(isinstance(name, str) and name in parts and name not in changes, "name")
        body = entry["body"]
        ensure(isinstance(body, str) and body.strip(), "body")
        block = textwrap.dedent(body.strip("\n")).rstrip()
        node = parts[name]
        code = (
            "def "
            + name
            + "("
            + ", ".join(t.arg for t in node.args.args)
            + "):\n"
            + textwrap.indent(block, "    ")
        )
        tree = parse(code)
        ensure(len(tree.body) == 1 and tree.body[0].name == name, "escape")
        ensure(any(isinstance(t, ast.Return) for t in ast.walk(tree)), "no_return")
        ensure(
            not any(
                isinstance(t, ast.Name) and t.id in set(parts) | {"run"} for t in ast.walk(tree)
            ),
            "cross_call",
        )
        changes[name] = block
    if initial:
        ensure(set(changes) == set(parts), "incomplete")
    return changes


def compile_skill(template, stored, response):
    base = check_edits(template, stored, True)
    current = check_edits(template, response)
    merged = {**base, **current}
    main, defs = layout(template)
    funcs = {}
    for name, node in defs.items():
        args = ", ".join(a.arg for a in node.args.args)
        funcs[name] = "def " + name + "(" + args + "):\n" + textwrap.indent(merged[name], "    ")
    src = "\n\n".join([*funcs.values(), ast.get_source_segment(template, main)]) + "\n"
    parse(src)
    return dict(
        program=src,
        edited=list(current),
        retained=[k for k in defs if k not in current],
        bodies=funcs,
    )


def card(interface, template, request, defaults=None):
    packet = dict(interface=interface, template=template, request=request)
    if defaults is not None:
        packet["defaults"] = defaults
    return packet


def adapt(skill, request, call, settings, visible=False):
    """Use a provider callback. It must enforce the project's model and reply checks."""
    packet = card(
        skill["interface"], skill["template"], request, skill["defaults"] if visible else None
    )
    edits = call(packet, settings)
    return compile_skill(skill["template"], skill["defaults"], edits)
