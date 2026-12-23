"""Single-request LabBio skill. No scoring code, dataset access, benchmark key or choice vocabulary.

call(role, packet, options) must return a public JSON object for the requested model.
This small adapter is provider-independent. The caller is responsible for the Native
model contract and for sandboxing any returned source. It never executes that source.
"""

from random import Random

from .questions import (
    attach,
    choose,
    implementation_input,
    question_input,
    questions,
    release,
    retrieve_input,
    with_lines,
)


def respond(interface, request, source, call, settings, randomizer=None, *, cite_lines=False):
    """Use only PRIOR answers. Set cite_lines=True to include valid source excerpts."""
    if randomizer is None:
        randomizer = Random(0)
    plan = questions(call("ask", question_input(interface, request), settings["ask"]), randomizer)
    kept = choose(plan)
    if kept is None:
        return dict(status="invalid_plan", questions=None, notes=None, program=None)
    memo = {}
    for q in kept:
        packet = retrieve_input(interface, source, q["question"])
        answer = call("answer", packet, settings["answer"])
        memo[q["id"]] = attach(q, answer, source)
    history = with_lines(kept, memo) if cite_lines else release(kept, memo)
    result = dict(questions=plan, notes=memo, program=None)
    if history is None:
        return dict(result, status="invalid_lookup")
    packet = implementation_input(interface, request, history)
    reply = call("implement", packet, settings["implement"])
    if (
        not isinstance(reply, dict)
        or not isinstance(reply.get("program"), str)
        or not reply["program"].strip()
    ):
        return dict(result, status="invalid_program")
    return dict(result, status="unverified_source", program=reply["program"])
