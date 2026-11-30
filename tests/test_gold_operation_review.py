"""Operation review keeps exact lineage visible and avoids stale update work."""

import asyncio
import json

import pytest

from labbioagentos import SkillStoreError, local_gold
from labbioagentos.local_workspace_cli import gold_review_comparison
from labbioagentos.skills.curator import TypedAuditedAdaptiveSkillCurator
from labbioagentos.skills.models import SkillCuratorDraft, SkillProposalContext
from test_gold_evolution_curation import RecordingInvoker, approved_use, source
from test_local_gold import _draft, _proposal, principal, service


def advance_parent(service, principal, parent):
    candidate = _proposal(service, principal, parent_skill_id=parent.skill_id,
                          parent_version=parent.version)
    return local_gold.decide_personal_gold(
        service, candidate.proposal_id, candidate.approval_gate_id, True, principal,
    )


@pytest.mark.parametrize("operation", ["explicit", "default", "revision"])
def test_stale_update_is_rejected_before_curator_invocation(source, operation):
    asyncio.run(_stale_update(source, operation))


async def _stale_update(source, operation):
    service = source[0].configuration.skill_service
    parent, usage = approved_use(source)
    invoker = RecordingInvoker()
    curator = TypedAuditedAdaptiveSkillCurator(invoker)
    pending = None
    if operation == "revision":
        pending = await local_gold.propose_from_completed_run(
            *source, curator, from_usage=usage.usage_id, evolution="update",
        )
    advance_parent(service, source[2], parent)
    calls = len(invoker.requests)
    with pytest.raises(SkillStoreError, match="stale.*UPDATE|UPDATE.*stale"):
        if operation == "revision":
            await local_gold.revise_personal_gold(
                *source, curator, proposal_id=pending.proposal_id, feedback="Clarify the scope.",
            )
        else:
            await local_gold.propose_from_completed_run(
                *source, curator, from_usage=usage.usage_id,
                evolution="update" if operation == "explicit" else None,
            )
    assert len(invoker.requests) == calls
    if pending is not None:
        assert service.pending_proposal(pending.proposal_id) == pending


def test_review_exposes_stale_parent_but_old_parent_fork_remains_legal(source):
    asyncio.run(_stale_review_and_fork(source))


async def _stale_review_and_fork(source):
    service = source[0].configuration.skill_service
    parent, usage = approved_use(source)
    curator = TypedAuditedAdaptiveSkillCurator(RecordingInvoker())
    pending = await local_gold.propose_from_completed_run(
        *source, curator, from_usage=usage.usage_id, evolution="update",
    )
    latest = advance_parent(service, source[2], parent)
    comparison = gold_review_comparison(service, pending, source[2])
    assert comparison["reference_kind"] == "APPROVED_PARENT"
    assert comparison["parent_status"] == {
        "skill_id": str(parent.skill_id), "parent_version": parent.version,
        "latest_version": latest.version, "stale": True, "update_allowed": False,
    }
    assert comparison["evolution"] == {
        "kind": "UPDATE", "parent_skill_id": str(parent.skill_id),
        "parent_version": parent.version, "source_usage_record_id": str(usage.usage_id),
    }
    fork = await local_gold.propose_from_completed_run(
        *source, curator, from_usage=usage.usage_id, evolution="fork",
    )
    revised = await local_gold.revise_personal_gold(
        *source, curator, proposal_id=fork.proposal_id, feedback="Clarify the scope.",
    )
    reviewed = gold_review_comparison(service, revised, source[2])
    assert reviewed["reference_kind"] == "PREVIOUS_DRAFT"
    assert reviewed["proposal_id"] == str(fork.proposal_id)
    approved = local_gold.decide_personal_gold(
        service, revised.proposal_id, revised.approval_gate_id, True, source[2],
    )
    assert approved.skill_id != parent.skill_id and approved.version == 1
    assert approved.parent_version == parent.version


@pytest.mark.parametrize("action", ["KEEP", "UPDATE", "FORK"])
def test_stale_auto_can_keep_or_fork_but_cannot_draft_update(source, action):
    asyncio.run(_stale_auto(source, action))


async def _stale_auto(source, action):
    service = source[0].configuration.skill_service
    parent, usage = approved_use(source)
    advance_parent(service, source[2], parent)

    class AutoInvoker(RecordingInvoker):
        async def invoke(self, *, instructions, request, response_model):
            if response_model.__name__ == "SkillEvolutionDecision":
                self.requests.append(json.loads(request))
                return response_model(action=action, reason="Fixture-only advice about the guide.")
            return await super().invoke(instructions=instructions, request=request,
                                        response_model=response_model)

    invoker = AutoInvoker()
    curator = TypedAuditedAdaptiveSkillCurator(invoker)
    if action == "UPDATE":
        with pytest.raises(SkillStoreError, match="stale.*parent.*latest approved version is v2"):
            await local_gold.propose_evolution_from_usage(
                *source, curator, from_usage=usage.usage_id,
            )
        assert len(invoker.requests) == 2  # Outcome and recommendation; no draft or audit.
    else:
        recommendation, candidate = await local_gold.propose_evolution_from_usage(
            *source, curator, from_usage=usage.usage_id,
        )
        assert recommendation.action == action
        if action == "KEEP":
            assert candidate is None
        else:
            assert candidate.evolution_kind == "FORK"
            assert candidate.parent_version == parent.version


def test_review_classifies_sections_and_rules_by_exact_identity(service, principal):
    root = _proposal(service, principal)

    def rule(identity, guidance):
        return {"rule_id": identity, "kind": "CONDITIONAL", "guidance": guidance,
                "applies_when": "Compatible current inputs.", "validation": "Check current evidence."}

    def revision(previous, rules, limitations, description):
        content = _draft().model_dump()
        content["description"] = description
        content["procedure"].update(decision_rules=rules, known_limitations=limitations)
        context = SkillProposalContext(
            scope=previous.scope, owner_user_id=previous.owner_user_id, lab_id=previous.lab_id,
            revises_proposal_id=previous.proposal_id, review_feedback="Same feedback is allowed.",
        )
        return service.create_proposal(previous.source_bundle_id,
                                       SkillCuratorDraft.model_validate(content), context)

    first = revision(root, (rule("keep", "Keep this advice."), rule("change", "Old advice."),
                            rule("remove", "Former advice.")), ("Former limitation.",), "First draft.")
    second = revision(first, (rule("added", "New advice."), rule("change", "Updated advice."),
                              rule("keep", "Keep this advice.")), (), "Second draft.")
    comparison = gold_review_comparison(service, second, principal)
    assert comparison["parent_status"] is None
    assert comparison["reference_kind"] == "PREVIOUS_DRAFT"
    assert comparison["fields"]["description"] == {"before": "First draft.", "after": "Second draft."}
    assert "applicability" in comparison["sections"]["preserved"]
    assert "description" in comparison["sections"]["changed"]
    assert comparison["sections"]["removed"] == ["known_limitations"]
    rules = comparison["decision_rules"]
    assert set(rules["added"]) == {"added"}
    assert set(rules["changed"]) == {"change"}
    assert set(rules["removed"]) == {"remove"}
    assert set(rules["preserved"]) == {"keep"}
    assert rules["changed"]["change"]["after"]["guidance"] == "Updated advice."
    assert service.pending_proposal(second.proposal_id) == second
