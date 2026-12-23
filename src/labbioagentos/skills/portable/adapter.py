"""Generic editing and replay adapters. Parsing never executes generated code."""

import ast
import textwrap

from .reusable import card, compile_skill, ensure, layout, parse


def unwrap(template, result):
    # Some callers echo an immutable main. Accept exactly the same statements only.
    if not isinstance(result, dict) or not isinstance(result.get("edits"), list):
        return result, False
    extra = [x for x in result["edits"] if x.get("name") == "run"]
    if not extra:
        return result, False
    ensure(len(extra) == 1, "duplicate_main")
    main = layout(template)[0]
    args = ", ".join(a.arg for a in main.args.args)
    echo = parse(
        "def run("
        + args
        + "):\n"
        + textwrap.indent(textwrap.dedent(extra[0]["body"].strip("\n")), "    ")
    ).body
    ensure(len(echo) == 1 and ast.dump(echo[0]) == ast.dump(main), "changed_main")
    return dict(edits=[x for x in result["edits"] if x.get("name") != "run"]), True


def request_packet(interface, template, request, stored, visible=False):
    return card(interface, template, request, stored if visible else None)


def adapt(skill, request, call, settings, visible=False):
    packet = request_packet(
        skill["interface"], skill["template"], request, skill["defaults"], visible
    )
    answer = call(packet, settings)
    clean, echo = unwrap(skill["template"], answer)
    out = compile_skill(skill["template"], skill["defaults"], clean)
    out["echo"] = echo
    return out


def substitute(source, proposal):
    ensure(
        isinstance(proposal, dict) and type(proposal.get("replacements")) is list, "patch_format"
    )
    spans = []
    for z in proposal["replacements"]:
        a, b = z["old"], z["new"]
        ensure(
            isinstance(a, str) and isinstance(b, str) and a and source.count(a) == 1, "not_unique"
        )
        i = source.index(a)
        spans.append((i, i + len(a), b))
    last = len(source)
    out = source
    for i, j, b in sorted(spans, reverse=True):
        ensure(j <= last, "overlap")
        out = out[:i] + b + out[j:]
        last = i
    return out
