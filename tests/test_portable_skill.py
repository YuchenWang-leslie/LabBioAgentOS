"""Offline interface checks using synthetic text and a closed table of outputs."""

import ast
from copy import deepcopy

import pytest

from labbioagentos.skills.portable import consult, skill_update
from labbioagentos.skills.portable.catalog import match_archive
from labbioagentos.skills.portable.layout import render
from labbioagentos.skills.portable.recovery import old_index, source_review
from labbioagentos.skills.portable.reusable import Invalid

INTERFACE = "Adjust an input by a configurable amount."
LAYOUT = {
    "main": "def run(x):\n    return adjust(x, amount())",
    "operations": [
        {"name": "amount", "arguments": [], "contract": "Return the amount."},
        {"name": "adjust", "arguments": ["x", "n"], "contract": "Combine x and n."},
    ],
}
SETTINGS = {k: {} for k in ("layout", "bind", "route", "single", "implement", "ask", "answer")}


def defaults(n):
    return {
        "edits": [
            {"name": "amount", "body": f"return {n}"},
            {"name": "adjust", "body": "return x + n"},
        ]
    }


def skill():
    return {"interface": INTERFACE, "template": render(LAYOUT), "defaults": defaults(1)}


def sender(answers, calls):
    def send(role, packet, config, model):
        calls.append((role, packet))
        assert config == SETTINGS[role]
        assert model == "mimo-v2.6-flash"
        return dict(
            requested_model=model,
            effective_model=model,
            returned_models=[model],
            answer=deepcopy(answers[role]),
        )

    return send


@pytest.mark.parametrize("cite", [True, False])
def test_ask_before_consulting_history(cite):
    calls = []

    def reply(role, packet, config):
        calls.append((role, packet))
        if role == "ask":
            return {
                "decisions": [
                    {"source": "CURRENT", "question": "Which label?"},
                    {"source": "PRIOR", "question": "Which amount?"},
                ]
            }
        if role == "answer":
            return {"value": "one", "lines": [2]}
        return {"program": "proposal only"}

    result = consult.respond(
        "public", "new label", "header\nreturn 1", reply, SETTINGS, cite_lines=cite
    )
    assert result["status"] == "unverified_source"
    assert [role for role, _ in calls] == ["ask", "answer", "implement"]
    assert calls[0][1] == {"interface": "public", "request": "new label"}
    assert set(calls[1][1]) == {"interface", "question", "previous_program"}
    note = {"question": "Which amount?", "value": "one"}
    if cite:
        note["cited_lines"] = ["return 1"]
    assert calls[2][1] == {"interface": "public", "request": "new label", "history": [note]}


def test_invalid_lookup_does_not_release_history():
    def reply(role, packet, config):
        if role == "ask":
            return {"decisions": [{"source": "PRIOR", "question": "Which unit?"}]}
        assert role == "answer"
        return None

    assert consult.respond("i", "r", "old", reply, SETTINGS)["status"] == "invalid_lookup"


def test_no_history_when_nothing_inherited():
    def reply(role, packet, config):
        if role == "ask":
            return {"decisions": []}
        assert role == "implement" and packet["history"] == []
        return {"program": "draft"}

    assert consult.respond("i", "r", "old", reply, SETTINGS)["program"] == "draft"


def test_design_and_binding_need_independent_verification():
    calls = []
    send = sender({"layout": LAYOUT, "bind": defaults(1)}, calls)
    design = skill_update.design(INTERFACE, send, SETTINGS)
    assert calls == [("layout", {"interface": INTERFACE})]
    with pytest.raises(Invalid, match="replay_failure"):
        skill_update.bind(design, "old", send, SETTINGS, lambda *_: False)

    def verify(program, prior):
        return "return x + n" in program and prior == "old"

    assert skill_update.bind(design, "old", send, SETTINGS, verify) == skill()


@pytest.mark.parametrize("field", ["requested_model", "effective_model", "returned_models"])
def test_model_mismatch_stops_before_assembly(field):
    def mismatch(*args):
        data = sender({"layout": LAYOUT}, [])(*args)
        data[field] = ["unexpected"] if field == "returned_models" else "unexpected"
        return data

    with pytest.raises(Invalid, match="model"):
        skill_update.design(INTERFACE, mismatch, SETTINGS)


def test_split_rewrites_only_selected_functions():
    calls = []
    old = skill()
    frozen = deepcopy(old)
    answers = {
        "route": {"replace": [{"name": "amount", "requirement": "Use two."}]},
        "implement": {"program": "def amount(): return 2"},
    }
    change = skill_update.propose(old, "change amount", sender(answers, calls), SETTINGS)
    out = skill_update.install(old, change)
    assert old == frozen
    assert out["edited"] == ["amount"] and out["retained"] == ["adjust"]
    assert out["bodies"]["adjust"] == "def adjust(x, n):\n    return x + n"
    assert [r for r, _ in calls] == ["route", "implement"]
    assert set(calls[0][1]) == {"background", "installed", "request", "task"}
    assert calls[1][1] == {"implement": [dict(calls[0][1]["installed"][0], requirement="Use two.")]}
    assert "return x + n" not in repr(calls)
    with pytest.raises(Invalid, match="plan_changed"):
        skill_update.install(old, dict(change, program="def adjust(x, n): return x"))


@pytest.mark.parametrize("mode,role", [("split", "route"), ("single", "single")])
def test_keep_requires_no_writer(mode, role):
    calls = []
    model = sender({"route": {"replace": []}, "single": {"program": "KEEP"}}, calls)
    proposal = skill_update.propose(skill(), "unchanged", model, SETTINGS, mode=mode)
    assert [r for r, _ in calls] == [role]
    assert skill_update.install(skill(), proposal)["edited"] == []


@pytest.mark.parametrize(
    "program",
    [
        "def run(x): return x",
        "def amount(x): return x",
        "def amount(): return adjust(1, 2)",
        "def amount(): return 1\ndef amount(): return 2",
        "def adjust(x, n): return x[1, 2, 3]",
    ],
)
def test_edits_cannot_change_the_caller_or_function_boundary(program):
    with pytest.raises(Invalid):
        skill_update.install(skill(), {"program": program})


def measure(program):
    # Only a closed set of literal expressions is recognized. No dynamic execution.
    bodies = {f.name: ast.unparse(f.body[0]) for f in ast.parse(program).body}
    n = {"return 1": 1, "return 2": 2, "return 3": 3}[bodies["amount"]]
    score = {"return x + n": 10 + n, "return x + 2": 12}[bodies["adjust"]]
    return {"fixture": {"mapped": 1, "scores": {"value": score}}}


def test_replay_distinguishes_reuse_from_lost_adjustability():
    bank = dict(
        interface=INTERFACE, template=render(LAYOUT), records={"a": defaults(1), "b": defaults(2)}
    )
    initial = deepcopy(bank)
    idx = old_index(bank, measure)
    local = {"program": "def amount(): return 2"}
    fixed = {"program": "def adjust(x, n): return x + 2"}
    assert source_review(idx, local, measure)["review"] is False
    repair = source_review(idx, fixed, measure)
    assert repair["review"] and repair["why"] == "recombined"
    assert repair["recipe"] == {"amount": "b"}
    assert match_archive(idx, local, measure)["recipe"] == {"amount": "b"}
    assert match_archive(idx, {"program": "def amount(): return 3"}, measure)["recipe"] is None
    assert bank == initial
