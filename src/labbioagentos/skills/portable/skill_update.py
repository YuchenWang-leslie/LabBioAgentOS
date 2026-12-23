"""Portable API for a verified skill and a local edit. Model I/O is provided by the caller.
No program text is executed. A verifier must run in a separately restricted environment.
No dataset, method name, task inventory or default count is embedded in the driver.
"""

import ast

from .adapter import unwrap
from .delegate import assign, deploy, public_contracts
from .layout import render
from .reusable import compile_skill, ensure, parse

MODEL = "mimo-v2.6-flash"


def checked(send, role, packet, config):
    """send takes a role, packet, settings and model. Verify raw service metadata in the callback."""
    r = send(role, packet, dict(config), MODEL)
    ensure(
        r["effective_model"] == r["requested_model"] == MODEL and r["returned_models"] == [MODEL],
        "model",
    )
    return r["answer"]


def design(interface, send, settings):
    x = checked(send, "layout", dict(interface=interface), settings["layout"])
    return dict(interface=interface, template=render(x))


def bind(design, prior_source, send, settings, verify_source):
    proposal = checked(send, "bind", dict(**design, program=prior_source), settings["bind"])
    defaults, echo = unwrap(design["template"], proposal)
    code = compile_skill(design["template"], defaults, dict(edits=[]))["program"]
    ensure(shape_allowed(code), "array_dimensions")
    ensure(verify_source(code, prior_source) is True, "replay_failure")
    return dict(**design, defaults=defaults)


def shape_allowed(program):
    return all(
        not isinstance(n, ast.Subscript)
        or not isinstance(n.slice, ast.Tuple)
        or len(n.slice.elts) < 3
        for n in ast.walk(parse(program))
    )


def request_packet(skill, request, mode="split"):
    ensure(mode in ("split", "single"), "mode")
    text = skill["interface"]
    first, sep, details = text.partition(". ")
    background = details if sep and "def run(" in first else text
    task = (
        "List only the replacements in replace. Empty list for no change."
        if mode == "split"
        else "Return only the replacement definitions in program. Use KEEP alone if none. The caller is fixed."
    )
    return dict(
        background=background,
        installed=public_contracts(skill["template"]),
        request=request,
        task=task,
    )


def propose(skill, request, send, settings, mode="split"):
    packet = request_packet(skill, request, mode)
    if mode == "single":
        return checked(send, "single", packet, settings["single"])
    plan = checked(send, "route", packet, settings["route"])
    batch = assign(skill["template"], plan)
    answer = (
        checked(send, "implement", batch, settings["implement"])
        if batch["implement"]
        else dict(program="KEEP")
    )
    return dict(plan=plan, program=answer["program"])


def install(skill, change):
    ensure(not change.get("issue"), "missing_output")
    assembled = deploy(skill["template"], skill["defaults"], change, change.get("plan"))
    ensure(shape_allowed(assembled["program"]), "array_dimensions")
    prior = compile_skill(skill["template"], skill["defaults"], dict(edits=[]))
    unchanged = assembled["retained"]
    ensure(
        all(assembled["bodies"][f] == prior["bodies"][f] for f in unchanged), "unexpected_change"
    )
    return assembled
