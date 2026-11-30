"""Synthetic catalog/export cases; no scientific Skill content or provider calls."""

import hashlib
import json
import os
import re
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from labbioagentos import (
    AuthorizationDenied, Principal, RunStatus, SkillCuratorDraft, SkillProcedureDraft,
    SkillProposalContext, SkillScope, SkillSourceBundle, SkillUserDecision,
)
from labbioagentos.local_gold import build_personal_gold_service, close_personal_gold
from labbioagentos.local_gold_library import (
    GoldExportConflict, _export_dirname, _slugify, export_gold_library, list_gold_library,
)


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "USER1" / "GoldSkills"
    service = build_personal_gold_service(root, "USER1")
    principal = Principal(user_id="USER1", lab_id="fixture-lab")
    yield root, service, principal
    close_personal_gold(service)


def _propose(service, principal, name="Fixture notes", tags=("review",), parent=None,
             decision_rules=(), advisory_review=None, procedure=None):
    source = SkillSourceBundle(source_run_id=uuid4(), final_status=RunStatus.COMPLETED,
                               workflow_stage_path=(), trace_event_ids=(uuid4(),))
    service.store.save_source_bundle(source)
    return service.create_proposal(source.bundle_id, SkillCuratorDraft(
        proposed_name=name, description="Synthetic catalog fixture, not scientific guidance.",
        procedure=procedure or SkillProcedureDraft(
            applicability="Applies only to this test fixture.",
            workflow_outline=("Read the fixture statement.", "Record its supplied label."),
            reusable_principles=("Preserve the fixture label.",),
            known_limitations=("No real task was performed.",),
            parameter_guidance=("The current fixture defines the label.",),
            debug_lessons=("No external execution was involved.",),
            tags=frozenset(tags), artifact_types=frozenset({"fixture-text"}),
            decision_rules=decision_rules,
        ), advisory_review=advisory_review), SkillProposalContext(scope=SkillScope.PERSONAL,
            owner_user_id=principal.user_id, lab_id=principal.lab_id,
            parent_skill_id=parent.skill_id if parent else None,
            parent_version=parent.version if parent else None))


def _approve(service, principal, **kwargs):
    proposal = _propose(service, principal, **kwargs)
    return service.decide_proposal(proposal.proposal_id, SkillUserDecision(
        subject_id=proposal.proposal_id, gate_id=proposal.approval_gate_id,
        approved=True, decided_by=principal.user_id), principal=principal)


def test_catalog_multiple_ids_versions_metadata_and_exact_filters(library):
    _, service, principal = library
    first = _approve(service, principal, name="Zulu", tags=("old-tag",))
    latest = _approve(service, principal, name="Zulu", tags=("new-tag",), parent=first)
    alpha = _approve(service, principal, name="Alpha")
    duplicate = _approve(service, principal, name="Alpha")
    result = list_gold_library(service, principal, project_id="P1")
    assert [(item["name"], item["skill_id"]) for item in result["items"]] == sorted(
        [("Zulu", str(latest.skill_id)), ("Alpha", str(alpha.skill_id)),
         ("Alpha", str(duplicate.skill_id))], key=lambda item: (item[0].casefold(), item[1]))
    assert result["available_count"] == 3
    assert result["items"][-1]["version"] == 2
    assert result["items"][-1]["tags"] == ["new-tag"]
    assert result["items"][0]["applicability"] == "Applies only to this test fixture."
    assert result["items"][0]["known_limitations"] == ["No real task was performed."]
    assert list_gold_library(service, principal, project_id="P2", tags=("old-tag",))["items"] == []
    assert list_gold_library(service, principal, project_id="P2", tags=("old-tag",),
                             all_versions=True)["items"][0]["version"] == 1
    assert list_gold_library(service, principal, artifact_types=("unknown",))["items"] == []
    page = list_gold_library(service, principal, offset=1, limit=1)
    assert page["truncated"] and page["next_offset"] == 2
    assert list_gold_library(service, principal, all_versions=True)["available_count"] == 4


def test_empty_and_pending_and_arbitrary_markdown_are_not_gold(library):
    root, service, principal = library
    _propose(service, principal)
    (root / "unapproved.md").write_text("Fixture file, never approval authority.")
    assert list_gold_library(service, principal)["items"] == []
    result = export_gold_library(service, principal)
    assert result["exported_versions"] == 0
    assert "No approved Gold Skills" in (root / "INDEX.md").read_text()
    assert (root / "unapproved.md").read_text() == "Fixture file, never approval authority."


@pytest.mark.parametrize("names", [
    ("Same guide", "Same guide"),
    ("A/B", "A B"),
    ("质控指南", "表达概览"),
    ("a" * 60 + " first", "a" * 60 + " second"),
])
def test_export_full_identity_survives_name_and_uuid_prefix_collisions(library, monkeypatch, names):
    root, service, principal = library
    identifiers = iter((UUID("12345678-0000-4000-8000-000000000001"),
                        UUID("12345678-0000-4000-8000-000000000002")))
    monkeypatch.setattr("labbioagentos.skills.store.uuid4", lambda: next(identifiers))
    first, second = (_approve(service, principal, name=name) for name in names)
    assert _slugify(first.name) == _slugify(second.name)
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    result = export_gold_library(service, principal)
    assert result["exported_versions"] == len(list(root.glob("*/skill.md"))) == 2
    index = (root / "INDEX.md").read_text()
    for gold, other in ((first, second), (second, first)):
        relative = f"{_slugify(gold.name)}_v{gold.version}_{gold.skill_id}/skill.md"
        body = (root / relative).read_text()
        assert str(gold.skill_id) in body and str(other.skill_id) not in body
        assert index.count(f"]({relative})") == 1
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before
    files = {path.relative_to(root): path.read_bytes() for path in root.rglob("*.md")}
    reopened = build_personal_gold_service(root, principal.user_id)
    try:
        export_gold_library(reopened, principal)
        assert files == {path.relative_to(root): path.read_bytes() for path in root.rglob("*.md")}
    finally:
        close_personal_gold(reopened)


@pytest.mark.parametrize("edited", [False, True])
def test_export_preserves_old_short_uuid_directory(library, monkeypatch, edited):
    from labbioagentos import local_gold_library as exports

    root, service, principal = library
    gold = _approve(service, principal)
    short_dir = f"{_slugify(gold.name)}_v{gold.version}_{str(gold.skill_id)[:8]}"
    with monkeypatch.context() as old_export:
        old_export.setattr(exports, "_export_dirname", lambda skill: short_dir)
        export_gold_library(service, principal)
    old_path = root / short_dir / "skill.md"
    if edited:
        old_path.write_bytes(old_path.read_bytes() + b"\nHuman note: preserve me.\n")
    old_body = old_path.read_bytes()
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    result = export_gold_library(service, principal)
    relative = f"{_slugify(gold.name)}_v{gold.version}_{gold.skill_id}/skill.md"
    assert result["exported_versions"] == 1
    assert (root / relative).read_bytes() == exports._markdown(gold)
    assert old_path.read_bytes() == old_body
    index = (root / "INDEX.md").read_text()
    assert f"]({relative})" in index and f"]({short_dir}/skill.md)" not in index
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before
    assert service.get_gold(gold.skill_id, gold.version, principal=principal) == gold
    export_gold_library(service, principal)
    assert old_path.read_bytes() == old_body


def test_export_preserves_text_identity_versions_and_restarts(library):
    root, service, principal = library
    first = _approve(service, principal)
    second = _approve(service, principal, parent=first)
    duplicate = _approve(service, principal)
    result = export_gold_library(service, principal)
    assert result["exported_versions"] == 3
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*.md")}
    for gold in (first, second, duplicate):
        path = root / _export_dirname(gold) / "skill.md"
        body = path.read_text()
        assert gold.name in body and gold.procedure.workflow_outline[0] in body
        assert gold.procedure.parameter_guidance[0] in body
        assert gold.procedure.debug_lessons[0] in body
        assert str(gold.source_run_id) in body and "Content SHA256" in body
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700
    assert (root / "INDEX.md").stat().st_mode & 0o777 == 0o600
    reopened = build_personal_gold_service(root, principal.user_id)
    try:
        export_gold_library(reopened, principal)
        assert before == {path.relative_to(root): path.read_bytes() for path in root.rglob("*.md")}
        third = _approve(reopened, principal, parent=second)
        export_gold_library(reopened, principal)
        assert (root / _export_dirname(third) / "skill.md").exists()
        assert (root / _export_dirname(first) / "skill.md").read_bytes() == before[
            root.joinpath(_export_dirname(first), "skill.md").relative_to(root)]
    finally:
        close_personal_gold(reopened)


def test_readable_guide_omits_trace_inventory_without_changing_gold(library):
    root, service, principal = library
    gold = _approve(service, principal)
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    export_gold_library(service, principal)
    body = (root / _export_dirname(gold) / "skill.md").read_text()
    assert "Trace event:" not in body and "Script Artifact:" not in body
    assert "Instruction:" not in body
    source = service.store.get_source_bundle(gold.source_bundle_id)
    assert str(source.trace_event_ids[0]) not in body
    assert str(gold.source_run_id) in body and "skills.sqlite" in body
    assert all(text in body for text in gold.procedure.workflow_outline)
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before


def test_legacy_guide_is_readable_without_inferred_decision_rules(library):
    root, service, principal = library
    first = _approve(service, principal)
    gold = _approve(service, principal, parent=first)
    export_gold_library(service, principal)
    body = (root / _export_dirname(gold) / "skill.md").read_text()
    assert "No structured decision rules recorded" in body
    assert "### Preserve" not in body and "### Conditional Guidance" not in body
    assert body.count(gold.procedure.applicability) == 1
    assert body.count(gold.procedure.parameter_guidance[0]) == 1
    assert f"**UPDATE from** `{first.skill_id}` v1" in body
    assert str(gold.source_bundle_id) in body
    assert "Source completion alone does not establish scientific validity" in body


def test_decision_rules_preserve_authored_kinds_conditions_and_checks(library):
    from labbioagentos.skills.models import SkillDecisionRule

    root, service, principal = library
    kinds = ("EXAMPLE", "CONDITIONAL", "ADAPT", "PRESERVE")
    rules = tuple(SkillDecisionRule(
        rule_id=f"fixture-{kind.lower()}", kind=kind,
        guidance=f"Supplied {kind} fixture guidance.",
        applies_when=f"Only in the {kind} fixture condition.",
        validation=f"Check the supplied {kind} fixture label.",
    ) for kind in kinds)
    gold = _approve(service, principal, decision_rules=rules)
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    export_gold_library(service, principal)
    path = root / _export_dirname(gold) / "skill.md"
    body = path.read_text()
    headings = ("### Preserve", "### Adapt to the Current Task", "### Conditional Guidance",
                "### Reference Examples")
    assert [body.index(heading) for heading in headings] == sorted(body.index(h) for h in headings)
    for rule in rules:
        assert body.count(f"#### `{rule.rule_id}`") == 1
        assert body.count(rule.guidance) == 1
        assert f"**Applies when:** {rule.applies_when}" in body
        assert f"**Validation:** {rule.validation}" in body
    assert "No structured decision rules recorded" not in body
    export_gold_library(service, principal)
    assert path.read_text() == body
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before


def _supplemental_procedure(*, decision_rules=()):
    from labbioagentos.skills.models import SkillAdaptationPoint

    return SkillProcedureDraft(
        applicability="Synthetic presentation fixture only.", workflow_outline=("Read the fixture.",),
        execution_guidance=("Execution fixture, line one.\nLine two remains in the same item.",),
        parameter_guidance=("Parameter fixture guidance.",),
        agent_collaboration_guidance=("Collaboration fixture guidance.",),
        reusable_principles=("Reusable fixture principle.",),
        validation_expectations=("Supplemental fixture validation.",),
        known_failure_modes=("Supplemental fixture failure mode.",),
        debug_lessons=("Supplemental fixture debug lesson.",),
        known_limitations=("Visible fixture limitation.",),
        adaptation_points=(SkillAdaptationPoint(
            decision="Original fixture decision.", evidence_requirements=("Original fixture evidence.",),
            selection_considerations=("Original fixture consideration.",),
            revalidation_requirements=("Original fixture revalidation.",),
        ),),
        input_contract_ids=("fixture-input",), output_contract_ids=("fixture-output",),
        decision_rules=decision_rules,
    )


def test_structured_guide_folds_original_references_but_keeps_decisions_and_limits_visible(library):
    from labbioagentos.local_gold_library import _content_hash, _markdown
    from labbioagentos.skills.models import SkillCuratorAudit, SkillDecisionRule

    root, service, principal = library
    rule = SkillDecisionRule(rule_id="fixture-conditional", kind="CONDITIONAL",
                             guidance="Visible fixture rule.", applies_when="Visible fixture condition.",
                             validation="Visible fixture rule validation.")
    gold = _approve(service, principal, procedure=_supplemental_procedure(decision_rules=(rule,)),
                    advisory_review=SkillCuratorAudit(summary="Visible fixture review.", findings=()))
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    content_hash = _content_hash(gold)
    export_gold_library(service, principal)
    path = root / _export_dirname(gold) / "skill.md"
    body = path.read_text()
    details = re.findall(r"<details>\n<summary>[^\n]*</summary>\n\n(.*?)</details>\n\n", body, re.S)
    assert len(details) == 2
    # The folded sections retain the exact prior rendered content, including continuation indentation.
    legacy = _markdown(gold.model_copy(update={
        "procedure": gold.procedure.model_copy(update={"decision_rules": ()}),
    })).decode()
    assert details[0] == "## Recorded Direction Hints" + legacy.split(
        "## Recorded Direction Hints", 1)[1].split("## Known Limitations", 1)[0]
    assert details[1] == "## Adaptation Points" + legacy.split(
        "## Adaptation Points", 1)[1].split("## Contracts", 1)[0]
    visible = re.sub(r"<details>.*?</details>\n\n", "", body, flags=re.S)
    for value in (rule.guidance, rule.applies_when, rule.validation, gold.procedure.applicability,
                  gold.procedure.workflow_outline[0], gold.procedure.known_limitations[0],
                  "## Contracts", "fixture-input", "fixture-output", "Visible fixture review.",
                  "## Evidence and Version", str(gold.source_run_id)):
        assert value in visible
    assert "## Recorded Direction Hints" not in visible and "## Adaptation Points" not in visible
    assert _content_hash(gold) == content_hash
    assert f"| Content SHA256 | {content_hash} |" in body
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before
    export_gold_library(service, principal)
    assert path.read_text() == body


def test_structured_guide_with_no_original_reference_sections_has_no_empty_details(library):
    from labbioagentos.local_gold_library import _markdown
    from labbioagentos.skills.models import SkillDecisionRule

    _, service, principal = library
    rule = SkillDecisionRule(rule_id="fixture-rule", kind="PRESERVE", guidance="Visible rule.",
                             applies_when="Fixture only.", validation="Check fixture.")
    procedure = SkillProcedureDraft(applicability="Fixture only.", workflow_outline=("Fixture step.",),
                                    known_limitations=("Visible limitation.",), decision_rules=(rule,))
    body = _markdown(_approve(service, principal, procedure=procedure)).decode()
    assert "<details>" not in body
    assert "Visible limitation." in body and "Visible rule." in body


def test_no_rule_guide_retains_exact_legacy_rendered_bytes():
    from datetime import datetime, timezone
    from labbioagentos.local_gold_library import _markdown
    from labbioagentos.skills.models import GoldSkill, SkillProcedure

    gold = GoldSkill(
        skill_id=UUID(int=1), version=1, name="Synthetic presentation fixture",
        description="No scientific task or result.", scope=SkillScope.PERSONAL,
        source_run_id=UUID(int=2), source_bundle_id=UUID(int=3), source_proposal_id=UUID(int=4),
        owner_user_id="USER1", lab_id="fixture-lab", approved_by="USER1",
        approved_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        procedure=SkillProcedure(**_supplemental_procedure().model_dump()),
    )
    body = _markdown(gold)
    assert b"<details>" not in body
    assert hashlib.sha256(body).hexdigest() == "2c6507b860ec0a09c92122ad2401265774fa12ece8f304c455cab3bdf41c536a"


def test_renderer_escapes_table_metadata_and_keeps_multiline_guidance(library):
    from labbioagentos.local_gold_library import _markdown

    _, service, principal = library
    gold = _approve(service, principal)
    procedure = gold.procedure.model_copy(update={
        "execution_guidance": ("Read the fixture.\nKeep the continuation with this item.",),
    })
    rendered = _markdown(gold.model_copy(update={
        "approved_by": "Reviewer | label\nAdditional metadata", "procedure": procedure,
    })).decode()
    assert "| Approved by | Reviewer \\| label<br>Additional metadata |" in rendered
    assert "- Read the fixture.\n  Keep the continuation with this item." in rendered
    assert sum(line.startswith("| Approved by |") for line in rendered.splitlines()) == 1


def test_empty_decision_rules_keep_historical_content_hash(library):
    from labbioagentos.local_gold_library import _content_hash

    _, service, principal = library
    gold = _approve(service, principal)
    historical = gold.model_dump(mode="json")
    historical.pop("evolution_kind")
    historical["procedure"].pop("decision_rules", None)
    for field in ("tags", "artifact_types"):
        historical["procedure"][field] = sorted(historical["procedure"][field])
    expected = hashlib.sha256(json.dumps(
        historical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    assert _content_hash(gold) == expected


def test_export_uses_only_exact_originating_proposal_advisory_review(library):
    from labbioagentos.skills.models import (
        SkillCuratorAudit, SkillCuratorAuditCategory, SkillCuratorAuditFinding,
        SkillCuratorEvidenceCheck,
    )

    root, service, principal = library
    review = SkillCuratorAudit(
        summary="Synthetic review: fixture correspondence remains unassessed.",
        findings=(SkillCuratorAuditFinding(
            category=SkillCuratorAuditCategory.UNSUPPORTED_BY_SOURCE,
            draft_field="procedure.workflow_outline", statement="Synthetic correspondence concern.",
            rationale="Only a fixture is available.\nNo source execution was assessed.",
        ),),
        checks=(SkillCuratorEvidenceCheck(
            draft_field="procedure.workflow_outline", evidence_ids=("fixture-evidence-1",),
            rationale="Fixture rationale | with a continuation.\nNo scientific task occurred.",
            resolution="NOT_ASSESSED",
        ),),
    )
    reviewed = _approve(service, principal, advisory_review=review)
    other = _approve(service, principal)
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    export_gold_library(service, principal)
    body = (root / _export_dirname(reviewed) / "skill.md").read_text()
    other_body = (root / _export_dirname(other) / "skill.md").read_text()
    assert review.summary in body and review.summary not in other_body
    assert "Agent-authored advice for human review; this is not scientific certification." in body
    assert "Synthetic correspondence concern." in body
    assert "**Rationale:** Only a fixture is available.\n  No source execution was assessed." in body
    assert "| procedure.workflow\\_outline | NOT\\_ASSESSED | fixture-evidence-1 |" in body
    assert "Fixture rationale \\| with a continuation.<br>No scientific task occurred." in body
    assert "## Advisory Review" not in other_body
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before


def test_advisory_checks_without_feedback_keep_historical_rendering():
    from labbioagentos.local_gold_library import _advisory_review
    from labbioagentos.skills.models import SkillCuratorAudit, SkillCuratorEvidenceCheck

    check = SkillCuratorEvidenceCheck(
        draft_field="procedure.workflow_outline", evidence_ids=(), rationale="Fixture check only.",
    )
    review = SkillCuratorAudit(summary="Synthetic legacy review.", findings=(), checks=(check,))
    assert _advisory_review(review) == (
        "## Advisory Review\n\n"
        "Agent-authored advice for human review; this is not scientific certification.\n\n"
        "Synthetic legacy review.\n\n"
        "### Recorded Evidence Checks\n\n"
        "| Field | Resolution | Evidence IDs | Rationale |\n|---|---|---|---|\n"
        "| procedure.workflow\\_outline | NOT\\_ASSESSED | None recorded | Fixture check only. |\n\n"
    )


@pytest.mark.parametrize("resolution", ["RESOLVED", "UNRESOLVED", "DISAGREED", "NOT_ASSESSED"])
def test_export_preserves_feedback_quote_rule_links_resolution_and_rationale(library, resolution):
    from labbioagentos.skills.models import SkillCuratorAudit, SkillCuratorEvidenceCheck

    root, service, principal = library
    quote = "Preserve | this **literal** request.\r\nDo not reinterpret <sample> or `value`."
    review = SkillCuratorAudit(
        summary="Synthetic feedback review, not a scientific result.", findings=(),
        checks=(SkillCuratorEvidenceCheck(
            feedback_id="feedback-1", feedback_quote=quote,
            rule_ids=("keep_fixture", "adapt-fixture"), draft_field="procedure.decision_rules",
            evidence_ids=("fixture-evidence-1",), resolution=resolution,
            rationale="Fixture rationale | line 1.\nLine 2.",
        ),),
    )
    gold = _approve(service, principal, advisory_review=review)
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    export_gold_library(service, principal)
    path = root / _export_dirname(gold) / "skill.md"
    body = path.read_text()
    assert "### Recorded Feedback and Evidence Checks" in body
    assert "| Feedback ID | feedback-1 |" in body
    assert (
        "| Original feedback quote | Preserve \\| this \\*\\*literal\\*\\* request.<br>"
        "Do not reinterpret &lt;sample&gt; or \\`value\\`. |"
    ) in body
    assert "| Rule IDs | keep\\_fixture, adapt-fixture |" in body
    expected_resolution = resolution.replace("_", "\\_")
    assert f"| Resolution | {expected_resolution} |" in body
    assert "| Rationale | Fixture rationale \\| line 1.<br>Line 2. |" in body
    assert "| Evidence IDs | fixture-evidence-1 |" in body
    assert service.store.get_proposal(gold.source_proposal_id).advisory_review.checks[0].feedback_quote == quote
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before
    reopened = build_personal_gold_service(root, principal.user_id)
    try:
        export_gold_library(reopened, principal)
        assert path.read_text() == body
    finally:
        close_personal_gold(reopened)


def test_mixed_feedback_and_legacy_checks_keep_order_without_invented_links():
    from labbioagentos.local_gold_library import _advisory_review
    from labbioagentos.skills.models import SkillCuratorAudit, SkillCuratorEvidenceCheck

    checks = (
        SkillCuratorEvidenceCheck(draft_field="workflow_outline", evidence_ids=(),
                                  rationale="Legacy check before feedback."),
        SkillCuratorEvidenceCheck(draft_field="decision_rules", evidence_ids=(),
                                  rationale="Linked feedback check.", feedback_id="feedback-2",
                                  feedback_quote="Retain the supplied fixture rule.", rule_ids=("fixture-rule",),
                                  resolution="DISAGREED"),
        SkillCuratorEvidenceCheck(draft_field="known_limitations", evidence_ids=(),
                                  rationale="Legacy check after feedback."),
    )
    body = _advisory_review(SkillCuratorAudit(summary="Synthetic mixed review.", findings=(), checks=checks))
    first, linked, last = [body.index(check.rationale) for check in checks]
    assert first < linked < last
    assert body.count("| Feedback ID |") == body.count("| Original feedback quote |") == 1
    assert body.count("| Rule IDs |") == 1
    assert body.count("| Resolution | NOT\\_ASSESSED |") == 2
    assert "| Resolution | DISAGREED |" in body
    assert "| Rule IDs | fixture-rule |" in body


@pytest.mark.parametrize("edited", [False, True])
def test_legacy_export_upgrade_requires_exact_original_bytes(library, monkeypatch, edited):
    from labbioagentos import local_gold_library as exports

    root, service, principal = library
    gold = _approve(service, principal)
    before = service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0]
    legacy = b"# Previous generated fixture format\n\nTrace event: synthetic-fixture\n"
    with monkeypatch.context() as old_export:
        old_export.setattr(exports, "_markdown", lambda skill: legacy)
        export_gold_library(service, principal)
    path = root / _export_dirname(gold) / "skill.md"
    original = legacy + (b"\nHuman note: preserve me.\n" if edited else b"")
    path.write_bytes(original)
    if edited:
        with pytest.raises(GoldExportConflict):
            export_gold_library(service, principal)
        assert path.read_bytes() == original
    else:
        reopened = build_personal_gold_service(root, principal.user_id)
        try:
            export_gold_library(reopened, principal)
        finally:
            close_personal_gold(reopened)
        assert path.read_bytes() == exports._markdown(gold)
        assert path.stat().st_mode & 0o777 == 0o600
        export_gold_library(service, principal)
        assert path.read_bytes() == exports._markdown(gold)
    expected = legacy if edited else exports._markdown(gold)
    assert service.store._connection.execute(
        "SELECT sha256 FROM local_gold_export WHERE path = ?", (str(path.relative_to(root)),)
    ).fetchone() == (hashlib.sha256(expected).hexdigest(),)
    assert service.store._connection.execute("SELECT payload FROM skill_store_state").fetchone()[0] == before
    assert service.get_gold(gold.skill_id, 1, principal=principal) == gold


@pytest.mark.parametrize("edited", [False, True])
def test_export_without_file_receipt_requires_exact_current_bytes(library, edited):
    root, service, principal = library
    gold = _approve(service, principal)
    export_gold_library(service, principal)
    path = root / _export_dirname(gold) / "skill.md"
    relative = str(path.relative_to(root))
    # Before per-file receipts, only INDEX.md had an ownership hash.
    service.store._connection.execute("DELETE FROM local_gold_export WHERE path = ?", (relative,))
    if edited:
        path.write_bytes(b"Unknown or human-edited historical content.\n")
        with pytest.raises(GoldExportConflict):
            export_gold_library(service, principal)
        assert path.read_bytes() == b"Unknown or human-edited historical content.\n"
        assert service.store._connection.execute(
            "SELECT sha256 FROM local_gold_export WHERE path = ?", (relative,)
        ).fetchone() is None
    else:
        before = path.read_bytes()
        export_gold_library(service, principal)
        assert path.read_bytes() == before
        assert service.store._connection.execute(
            "SELECT sha256 FROM local_gold_export WHERE path = ?", (relative,)
        ).fetchone() == (hashlib.sha256(before).hexdigest(),)


@pytest.mark.parametrize("target", ["version", "index"])
def test_human_edits_are_not_overwritten_or_imported(library, target):
    root, service, principal = library
    gold = _approve(service, principal)
    export_gold_library(service, principal)
    path = root / "INDEX.md" if target == "index" else root / _export_dirname(gold) / "skill.md"
    path.write_text("Human fixture edit: do not overwrite.")
    with pytest.raises(GoldExportConflict):
        export_gold_library(service, principal)
    assert path.read_text() == "Human fixture edit: do not overwrite."
    assert service.get_gold(gold.skill_id, 1, principal=principal) == gold


def test_legacy_upgrade_rechecks_file_before_replacement(library, monkeypatch):
    from labbioagentos import local_gold_library as exports

    root, service, principal = library
    gold = _approve(service, principal)
    legacy = b"# Previous generated fixture format\n"
    with monkeypatch.context() as old_export:
        old_export.setattr(exports, "_markdown", lambda skill: legacy)
        export_gold_library(service, principal)
    path = root / _export_dirname(gold) / "skill.md"
    old_index = (root / "INDEX.md").read_bytes()
    original_replace = exports._replace_generated

    def concurrent_edit(path, body, expected_hash):
        path.write_text("Concurrent human edit.")
        original_replace(path, body, expected_hash)

    monkeypatch.setattr(exports, "_replace_generated", concurrent_edit)
    with pytest.raises(GoldExportConflict):
        export_gold_library(service, principal)
    assert path.read_text() == "Concurrent human edit."
    assert list(path.parent.glob(".export-*.tmp")) == []
    assert (root / "INDEX.md").read_bytes() == old_index
    assert service.store._connection.execute(
        "SELECT sha256 FROM local_gold_export WHERE path = ?", (str(path.relative_to(root)),)
    ).fetchone() == (hashlib.sha256(legacy).hexdigest(),)


def test_unmanaged_index_is_preserved(library):
    root, service, principal = library
    path = root / "INDEX.md"
    path.write_text("Existing user catalog.")
    path.chmod(0o600)
    with pytest.raises(GoldExportConflict):
        export_gold_library(service, principal)
    assert path.read_text() == "Existing user catalog."


@pytest.mark.parametrize("target", ["version", "index", "directory", "root"])
def test_export_rejects_symlinks(library, tmp_path, target):
    root, service, principal = library
    gold = _approve(service, principal)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    source = outside / "fixture"
    source.write_text("untouched")
    if target == "root":
        moved = root.with_name("owned-original")
        root.rename(moved)
        root.symlink_to(outside, target_is_directory=True)
    elif target == "directory":
        (root / _export_dirname(gold)).symlink_to(outside, target_is_directory=True)
    elif target == "index":
        (root / "INDEX.md").symlink_to(source)
    else:
        directory = root / _export_dirname(gold)
        directory.mkdir(mode=0o700)
        (directory / "skill.md").symlink_to(source)
    with pytest.raises((ValueError, GoldExportConflict)):
        export_gold_library(service, principal)
    assert source.read_text() == "untouched"


@pytest.mark.parametrize("target", ["version", "index"])
def test_export_rejects_hardlinks(library, tmp_path, target):
    root, service, principal = library
    gold = _approve(service, principal)
    source = tmp_path / "outside-file"
    source.write_text("untouched")
    source.chmod(0o600)
    directory = root / _export_dirname(gold)
    directory.mkdir(mode=0o700)
    os.link(source, root / "INDEX.md" if target == "index" else directory / "skill.md")
    with pytest.raises((ValueError, GoldExportConflict)):
        export_gold_library(service, principal)
    assert source.read_text() == "untouched"


def test_other_user_and_lab_cannot_list_or_export(library):
    root, service, principal = library
    _approve(service, principal)
    other = Principal(user_id="USER2", lab_id=principal.lab_id)
    for operation in (list_gold_library, export_gold_library):
        with pytest.raises(AuthorizationDenied):
            operation(service, other)
    assert not (root / "INDEX.md").exists()
    with pytest.raises(AuthorizationDenied):
        export_gold_library(service, Principal(user_id=principal.user_id, lab_id="other-lab"))


def test_catalog_parser_has_no_run_dependency_and_retains_filters():
    from labbioagentos.cli import _parser
    args = _parser().parse_args(["gold-list", "--tag", "fixture", "--artifact-type", "text",
                                "--all-versions"])
    assert args.tag == ["fixture"] and args.artifact_type == ["text"] and args.all_versions
    assert not hasattr(_parser().parse_args(["gold-export"]), "run_dir")


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", [False, True])
async def test_cli_approval_remains_successful_when_export_conflicts(
        library, tmp_path, monkeypatch, capsys, conflict):
    from labbioagentos import cli

    root, service, principal = library
    proposal = _propose(service, principal)
    directory = tmp_path / "runs" / "one"
    directory.mkdir(parents=True)
    (directory / "RUN.json").write_text(json.dumps({"run_id": str(proposal.source_run_id)}))
    (directory / "state.sqlite").write_bytes(b"fixture run marker, not a runtime database")
    if conflict:
        (root / "INDEX.md").write_text("Existing owner notes, preserve them.")
        (root / "INDEX.md").chmod(0o600)
    application = SimpleNamespace(
        configuration=SimpleNamespace(skill_service=service),
        run_state_store=SimpleNamespace(close=lambda: None),
        recover_run=lambda *_args, **_kwargs: proposal.source_run_id,
        result=lambda _handle: SimpleNamespace(),
    )
    # This fixture covers export handling; archive scope/status checks have their
    # own tests and must not attempt runtime recovery here.
    monkeypatch.setattr("labbioagentos.local_gold.completed_gold_source_record",
                        lambda *_args: None)
    monkeypatch.setattr(cli, "build_application", lambda *_args, **_kwargs: application)
    settings = SimpleNamespace(gold_root=root, result_root=directory.parent,
                               principal=principal, workspace=SimpleNamespace(project_id="P1"))
    args = SimpleNamespace(command="gold-decide", run_dir=directory,
                           proposal_id=proposal.proposal_id, gate_id=proposal.approval_gate_id,
                           decision="approve")
    assert await cli._governance(args, settings) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["approved"] is True
    assert result["export_status"] == ("conflict" if conflict else "complete")
    reopened = build_personal_gold_service(root, principal.user_id)
    try:
        from uuid import UUID
        assert reopened.get_gold(UUID(result["skill_id"]), 1, principal=principal)
    finally:
        close_personal_gold(reopened)
    if conflict:
        assert (root / "INDEX.md").read_text() == "Existing owner notes, preserve them."


def test_cli_library_commands_authenticate_without_runtime_or_provider(tmp_path, monkeypatch, capsys):
    from labbioagentos import cli
    from labbioagentos.local_config import LocalSettings
    from labbioagentos.local_workspace import WorkspaceRegistry

    root = tmp_path / "managed"
    with WorkspaceRegistry.initialize(root) as registry:
        for user in ("USER1", "USER2"):
            registry.create_user(user, tmp_path / f"{user}.token")
            registry.create_project(user, "P1")
    settings = LocalSettings.model_validate({
        "result_root": tmp_path / "unused", "input_roots": [tmp_path],
        "identity": {"user_id": "unused", "project_id": "unused", "lab_id": "unused"},
        "provider": {"env_file": tmp_path / "no-provider.env", "api_key_env": "TEST_KEY",
                     "endpoint": "https://provider.invalid/v1", "model_identifier": "offline-fixture"},
        "execution": {"backend": "docker", "image_key": "python", "image_reference": "sha256:" + "1" * 64,
                      "resources": {"cpus": 1.0, "memory_mb": 512,
                                    "pids_limit": 32, "timeout_seconds": 30.0}},
    })
    monkeypatch.setattr(cli, "load_settings", lambda _path: settings)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Catalog/export must not compose or call runtime")

    monkeypatch.setattr(cli, "build_application", forbidden)
    scope = ["--workspace-root", str(root), "--user", "USER1", "--project", "P1"]
    for command in ("gold-list", "gold-export"):
        assert cli.main([command, *scope, "--credential-file", str(tmp_path / "USER2.token")]) == 1
        assert not (root / "USER1/GoldSkills/skills.sqlite").exists()
    capsys.readouterr()
    for command in ("gold-list", "gold-export"):
        assert cli.main([command, *scope, "--credential-file", str(tmp_path / "USER1.token")]) == 0
        output = json.loads(capsys.readouterr().out)
        assert output["user_id"] == "USER1"
    index = root / "USER1/GoldSkills/INDEX.md"
    index.write_text("Preserve this edited catalog.")
    assert cli.main(["gold-export", *scope, "--credential-file", str(tmp_path / "USER1.token")]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "GOLD_EXPORT_CONFLICT"
    assert index.read_text() == "Preserve this edited catalog."
