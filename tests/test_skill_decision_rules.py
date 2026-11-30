"""Structured authored rules survive curation, approval and governed on-demand reading."""

import asyncio
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from labbioagentos import SQLiteSkillStore
from labbioagentos.skills.curator import TypedAuditedAdaptiveSkillCurator
from labbioagentos.skills.models import (
    SkillAdaptiveCuratorDraft, SkillCuratorAudit, SkillCuratorDraft, SkillDecisionRule,
    SkillSearchContext,
)
from labbioagentos.skills.updates import SkillUpdatePatch
from test_c9_gold_skill_lifecycle import (
    _context, _create_gold, _decide_use, _draft, _governed, _source_bundle, _submit_use, _toolset,
)
from test_gold_evolution_curation import RecordingInvoker, source
from test_local_gold import principal, service


def rule(identifier='identity', kind='PRESERVE'):
    return SkillDecisionRule(rule_id=identifier, kind=kind,
        guidance='Retain the input identities when exporting the current results.',
        applies_when='The work order requests an identity-aligned export.',
        validation='Compare exported identities with the permitted input evidence.')


def authored(rules):
    return SkillAdaptiveCuratorDraft(proposed_name='Identity-aware export',
        description='A compact reference for aligned exports.', procedure={
            'applicability':'Current tasks requiring identity-aligned exports.',
            'workflow_guidance':('Inspect current inputs and export a reviewable table.',),
            'decision_rules':tuple(rules),
        })


def test_structured_rules_do_not_require_duplicating_legacy_guidance():
    draft = authored((rule(), rule('choose', 'ADAPT'))).to_curator_draft()
    assert not draft.procedure.reusable_principles and not draft.procedure.adaptation_points
    assert draft.procedure.decision_rules[1].kind == 'ADAPT'
    assert SkillCuratorDraft.model_validate_json(draft.model_dump_json()) == draft


def test_rule_ids_and_nonempty_transfer_guidance_are_validated():
    with pytest.raises(ValidationError, match='unique'):
        authored((rule(), rule()))
    with pytest.raises(ValidationError):
        rule('not a stable identifier')
    with pytest.raises(ValidationError, match='structured decision rules'):
        authored(())


def test_rule_patch_preserves_all_unaffected_authored_content():
    before = authored((rule(), rule('choose', 'ADAPT'))).to_curator_draft()
    changed = rule('choose', 'CONDITIONAL')
    patch = SkillUpdatePatch.model_validate_json(json.dumps({'edits': [{
        'field':'decision_rules','value':[rule().model_dump(), changed.model_dump()],
    }]}))
    after = patch.apply(before)
    assert after.procedure.decision_rules == (rule(), changed)
    assert after.procedure.model_dump(exclude={'decision_rules'}) == before.procedure.model_dump(
        exclude={'decision_rules'})


def test_authorized_rule_pages_deliver_originals_with_explicit_bounds(tmp_path):
    asyncio.run(_authorized_rule_pages(tmp_path))


async def _authorized_rule_pages(tmp_path):
    principal, workspace, artifacts, exposure, store, service, _, recorder = _governed(tmp_path)
    rules = tuple(rule(f'identity_{i}') for i in range(20))
    _, _, gold = _create_gold(service, store, principal, artifacts, draft=authored(rules).to_curator_draft())
    run_id = uuid4()
    tools = _toolset(principal, workspace, artifacts, exposure, service, run_id, ('skill_view',), recorder)
    authorization = _decide_use(service, principal, _submit_use(service, principal, workspace, gold, run_id))
    auth = str(authorization.authorization_id)
    early = await tools.skill_view(auth, section='decision_rules')
    assert not early['success'] and early['error']['error_code'] == 'SKILL_FULL_VIEW_REQUIRED'
    full = await tools.skill_view(auth)
    assert full['success'] and len(full['data']['decision_rules']) == 16
    assert 'decision_rules' in full['data']['truncated_fields']
    page = await tools.skill_view(auth, section='decision_rules', offset=16, limit=4)
    assert page['success'] and page['data']['next_offset'] is None
    assert page['data']['items'] == [r.model_dump(mode='json') for r in rules[16:]]
    assert page['data']['authority'] == 'MODEL_CONTEXT'
    wrong = await tools.skill_view(str(uuid4()), section='decision_rules')
    assert not wrong['success']
    from labbioagentos import RuntimeStageInput, RuntimeWorkspaceIdentifiers
    from labbioagentos.runtime.contracts import RuntimePriorResultView
    from labbioagentos.runtime.gold_handoff import gold_context_for_stage

    plan = RuntimePriorResultView.model_validate({
        'result_id': str(uuid4()), 'stage_id': 'PLAN', 'model_summary': 'Selected reference.',
        'body_kind': 'PLAN', 'model_body': {'kind':'PLAN', 'procedure_steps':['Fixture.'],
            'skill_assessment': {'status':'USE_PROPOSED',
                'proposal_id':str(authorization.use_proposal_id)}},
    })
    stage = RuntimeStageInput(run_id=run_id, stage_id=tools.binding.stage_id,
        invocation_id=tools.binding.invocation_id, instruction='Inspect authorized reference.',
        workspace=RuntimeWorkspaceIdentifiers(**workspace.model_dump()),
        allowed_capabilities=('skill_view',), prior_results=(plan,))
    handoff = gold_context_for_stage(stage, service, principal, workspace)[0]
    assert handoff['guidance']['decision_rules'] == full['data']['decision_rules']
    assert handoff['section_catalog']['decision_rules'] == 20
    assert 'decision_rules' in handoff['guidance']['truncated_fields']


def test_large_multibyte_rules_preserve_original_items_and_signal_partial_context(tmp_path):
    from labbioagentos import LabBioRuntimeToolSet

    principal, _, artifacts, _, store, service, _, _ = _governed(tmp_path)
    rules = tuple(rule(f'large_{i}').model_copy(update={
        'guidance':'核对授权身份。' * 120,
        'applies_when':'当前任务需要身份对应。' * 100,
        'validation':'核对可用证据并记录未核实事项。' * 100,
    }) for i in range(20))
    _, _, gold = _create_gold(service, store, principal, artifacts,
        draft=authored(rules).to_curator_draft())
    view = LabBioRuntimeToolSet.skill_detail(gold, uuid4()).model_dump(mode='json')
    encoded = json.dumps(view, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    assert len(encoded) <= 40_000
    assert 0 < len(view['decision_rules']) < 16
    assert view['decision_rules'] == [item.model_dump(mode='json') for item in rules[:len(view['decision_rules'])]]
    assert 'decision_rules' in view['truncated_fields']


def test_empty_exact_filter_is_diagnosed_without_selecting_or_broadening(tmp_path):
    asyncio.run(_empty_filter(tmp_path))


async def _empty_filter(tmp_path):
    principal, workspace, artifacts, exposure, store, service, _, recorder = _governed(tmp_path)
    draft = _draft()
    draft = draft.model_copy(update={'procedure':draft.procedure.model_copy(update={
        'tags':frozenset(), 'artifact_types':frozenset(),
    })})
    _, _, gold = _create_gold(service, store, principal, artifacts, draft=draft)
    tools = _toolset(principal, workspace, artifacts, exposure, service, uuid4(), ('skill_search',), recorder)
    filtered = (await tools.skill_search(required_tags=['current-task']))['data']
    assert filtered['items'] == []
    assert filtered['filter_diagnostics']['visible_latest_before_filters'] == 1
    assert filtered['filter_diagnostics']['missing_requested_metadata'] == 1
    broad = (await tools.skill_search())['data']
    assert [item['skill_id'] for item in broad['items']] == [str(gold.skill_id)]
    assert broad['filter_diagnostics'] == {}
    assert service.store.accesses_for_run(tools.binding.run_id) == ()


def test_structured_advisory_survives_store_reload_and_is_not_approval(tmp_path):
    path = tmp_path / 'skills.sqlite'
    store = SQLiteSkillStore(path)
    try:
        principal, _, artifacts, _, store, service, _, _ = _governed(tmp_path, store=store)
        audit = SkillCuratorAudit.model_validate_json(json.dumps({
            'summary':'Advice requires researcher review.', 'findings':[], 'checks':[{
                'draft_field':'procedure.decision_rules.identity', 'evidence_ids':[],
                'rationale':'The available source does not establish execution.', 'resolution':'UNRESOLVED',
            }],
        }))
        draft = authored((rule(),)).to_curator_draft().model_copy(update={'advisory_review':audit})
        bundle = _source_bundle(artifacts)
        store.save_source_bundle(bundle)
        proposal = service.create_proposal(bundle.bundle_id, draft, _context())
        assert store.get_pending_proposal(proposal.proposal_id) == proposal
        assert store.search(SkillSearchContext(user_id=principal.user_id, lab_id=principal.lab_id)) == ()
    finally:
        store.close()
    reopened = SQLiteSkillStore(path)
    try:
        persisted = reopened.get_proposal(proposal.proposal_id)
        assert persisted.advisory_review == audit
        assert persisted.advisory_review.checks[0].resolution == 'UNRESOLVED'
        assert reopened.get_pending_proposal(proposal.proposal_id) == persisted
    finally:
        reopened.close()


def test_unresolved_structured_check_requests_one_refinement_and_keeps_final_audit(source):
    asyncio.run(_review_with_resolution(source))


async def _review_with_resolution(source):
    from labbioagentos import local_gold

    class Invoker(RecordingInvoker):
        def __init__(self):
            super().__init__()
            self.audits = 0

        async def invoke(self, *, instructions, request, response_model):
            if response_model is SkillCuratorAudit:
                self.audits += 1
                return SkillCuratorAudit.model_validate_json(json.dumps({
                    'summary':'Bounded advisory check.', 'findings':[], 'checks':[{
                        'draft_field':'procedure.applicability','evidence_ids':[],
                        'rationale':'Check the current requested wording.',
                        'resolution':'UNRESOLVED' if self.audits == 1 else 'RESOLVED',
                    }],
                }))
            return await super().invoke(instructions=instructions, request=request, response_model=response_model)

    invoker = Invoker()
    proposal = await local_gold.propose_from_completed_run(*source, TypedAuditedAdaptiveSkillCurator(invoker))
    assert invoker.audits == 2
    assert proposal.advisory_review.checks[0].resolution == 'RESOLVED'
    assert source[0].configuration.skill_service.pending_proposal(proposal.proposal_id) == proposal
