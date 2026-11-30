"""A revision cannot silently skip structure or the provided feedback record."""

import asyncio
import json

import pytest

from labbioagentos import local_gold
from labbioagentos.skills.curator import SkillCuratorError, TypedAuditedAdaptiveSkillCurator, _feedback_catalog
from labbioagentos.skills.models import SkillAdaptiveCuratorDraft, SkillCuratorAudit, SkillFeedbackAudit, skill_feedback_audit_model
from pydantic import ValidationError
from labbioagentos.skills.updates import SkillUpdatePatch
from test_gold_evolution_curation import RecordingInvoker, source, fixture_audit_response
from test_local_gold import principal, service


def fixture_rule():
    return {'rule_id':'identity', 'kind':'PRESERVE',
            'guidance':'Retain authorized identity alignment.',
            'applies_when':'The current export requires identity alignment.',
            'validation':'Compare the permitted input and output identities.'}


class LegacySourceInvoker(RecordingInvoker):
    async def invoke(self, **kwargs):
        value=await super().invoke(**kwargs)
        if isinstance(value, SkillAdaptiveCuratorDraft):
            value=value.model_copy(update={'procedure':value.procedure.model_copy(update={'decision_rules':()})})
        return value


class UnstructuredInvoker(RecordingInvoker):
    async def invoke(self, *, instructions, request, response_model):
        if issubclass(response_model, SkillUpdatePatch):
            return response_model.model_validate_json(json.dumps({
                'edits':[{'field':'description','value':'Revised wording.'}],
            }))
        return await super().invoke(instructions=instructions, request=request, response_model=response_model)


class UncheckedInvoker(RecordingInvoker):
    async def invoke(self, *, instructions, request, response_model):
        if issubclass(response_model, SkillUpdatePatch):
            return response_model.model_validate_json(json.dumps({
                'edits':[{'field':'decision_rules','value':[fixture_rule()]}],
            }))
        if issubclass(response_model, SkillCuratorAudit):
            return response_model.model_validate_json(json.dumps({'summary':'Advice.', 'findings':[], 'checks':[]}))
        return await super().invoke(instructions=instructions, request=request, response_model=response_model)


@pytest.mark.parametrize('invoker_type',[UnstructuredInvoker, UncheckedInvoker])
def test_revision_rejects_missing_structure_or_feedback_checks_before_supersession(source, invoker_type):
    async def run():
        first = await local_gold.propose_from_completed_run(*source,
            TypedAuditedAdaptiveSkillCurator(LegacySourceInvoker()))
        with pytest.raises(SkillCuratorError):
            await local_gold.revise_personal_gold(*source,
                TypedAuditedAdaptiveSkillCurator(invoker_type()), proposal_id=first.proposal_id,
                feedback='Keep valid identity alignment.\nRemove unrelated repeated checks.')
        assert source[0].configuration.skill_service.pending_proposal(first.proposal_id) == first
    asyncio.run(run())


class MappedInvoker(UncheckedInvoker):
    def __init__(self, *, violation=None, resolution='RESOLVED', refine=False):
        super().__init__()
        self.violation = violation
        self.resolution = resolution
        self.refine = refine
        self.audit_count = 0
        self.models = []

    async def invoke(self, *, instructions, request, response_model):
        payload = json.loads(request)
        self.models.append(response_model.__name__)
        if issubclass(response_model, SkillUpdatePatch):
            edits = ([{'field':'decision_rules','value':[]}] if self.violation=='clear_rules' and self.audit_count
                     else [{'field':'description','value':'Updated guide.'}] if self.audit_count
                     else [{'field':'decision_rules','value':[fixture_rule()]}])
            return response_model.model_validate_json(json.dumps({'edits':edits}))
        if issubclass(response_model, SkillFeedbackAudit):
            self.audit_count += 1
            checks = [{'feedback_id':item['feedback_id'], 'draft_field':'procedure.decision_rules',
                       'evidence_ids':[], 'rule_ids':['identity'], 'feedback_quote':'A fake quote to be replaced.',
                       'resolution':('UNRESOLVED' if self.refine and self.audit_count==1 else self.resolution),
                       'rationale':'Retain valid identity alignment; adjust only the requested wording.'}
                      for item in payload['feedback_catalog']]
            if self.violation=='missing':checks=checks[:-1]
            if self.violation=='duplicate':checks[-1]=checks[0]
            if self.violation=='unknown_id':checks[-1]['feedback_id']='invented'
            if self.violation=='unknown_rule':checks[-1]['rule_ids']=['invented']
            return fixture_audit_response(response_model, {'summary':'Review.', 'findings':[], 'checks':checks})
        return await super().invoke(instructions=instructions, request=request, response_model=response_model)


def test_revision_migrates_once_preserves_rules_on_local_edit_and_binds_each_original_feedback(source):
    async def run():
        first = await local_gold.propose_from_completed_run(*source,
            TypedAuditedAdaptiveSkillCurator(LegacySourceInvoker()))
        invoker = MappedInvoker(refine=True)
        feedback = 'Keep valid identity alignment.\n\nRemove unrelated repeated checks.'
        revised = await local_gold.revise_personal_gold(*source,
            TypedAuditedAdaptiveSkillCurator(invoker), proposal_id=first.proposal_id, feedback=feedback)
        assert invoker.models == ['SkillStructuredUpdatePatch','SkillFeedbackAudit',
                                  'SkillUpdatePatch','SkillFeedbackAudit']
        assert revised.procedure.decision_rules[0].rule_id=='identity'
        assert revised.procedure.workflow_outline==first.procedure.workflow_outline
        checks = revised.advisory_review.checks
        assert [c.feedback_quote for c in checks]==['Keep valid identity alignment.','Remove unrelated repeated checks.']
        assert [c.feedback_id for c in checks]==['feedback.001','feedback.002']
        assert all(c.resolution=='RESOLVED' and c.rule_ids==('identity',) for c in checks)
        stored=source[0].configuration.skill_service.pending_proposal(revised.proposal_id)
        assert stored.advisory_review==revised.advisory_review
    asyncio.run(run())


@pytest.mark.parametrize('violation',['missing','duplicate','unknown_id','unknown_rule','clear_rules'])
def test_incomplete_feedback_maps_or_removed_rule_set_cannot_replace_pending_draft(source, violation):
    async def run():
        first=await local_gold.propose_from_completed_run(*source,
            TypedAuditedAdaptiveSkillCurator(LegacySourceInvoker()))
        with pytest.raises(SkillCuratorError):
            await local_gold.revise_personal_gold(*source,
                TypedAuditedAdaptiveSkillCurator(MappedInvoker(violation=violation,refine=violation=='clear_rules')),
                proposal_id=first.proposal_id, feedback='Preserve valid alignment.\nRemove irrelevant work.')
        assert source[0].configuration.skill_service.pending_proposal(first.proposal_id)==first
    asyncio.run(run())


@pytest.mark.parametrize('resolution',['UNRESOLVED','DISAGREED','NOT_ASSESSED'])
def test_feedback_status_is_not_automatically_promoted_to_resolved(source, resolution):
    async def run():
        first=await local_gold.propose_from_completed_run(*source,
            TypedAuditedAdaptiveSkillCurator(LegacySourceInvoker()))
        invoker=MappedInvoker(resolution=resolution)
        revised=await local_gold.revise_personal_gold(*source,
            TypedAuditedAdaptiveSkillCurator(invoker),proposal_id=first.proposal_id,feedback='Keep a reviewable identity mapping.')
        assert revised.advisory_review.checks[0].resolution==resolution
        assert invoker.audit_count==(2 if resolution=='UNRESOLVED' else 1)
        assert source[0].configuration.skill_service.pending_proposal(revised.proposal_id)==revised
    asyncio.run(run())


def test_many_feedback_lines_are_anchored_without_silent_loss_or_scientific_classification():
    feedback='\n'.join(f'Line {i}: retain its literal meaning.' for i in range(60))
    catalog=_feedback_catalog(feedback)
    assert len(catalog)<=32
    covered=set()
    for item in catalog:
        start,end=item['start_offset'],item['end_offset']
        assert feedback[start:end]==item['text']
        covered.update(range(start,end))
    assert all(i in covered for i,c in enumerate(feedback) if not c.isspace())


def test_explicit_unassessed_feedback_check_roundtrips_through_typed_finalization():
    value={'summary':'Context is not a correction.','findings':[], 'checks':[{
        'feedback_id':'feedback.001','draft_field':'procedure.applicability',
        'evidence_ids':[],'rule_ids':[],'resolution':'NOT_ASSESSED','rationale':'No scientific verdict.'}]}
    parsed=SkillFeedbackAudit.model_validate_json(json.dumps(value))
    assert SkillFeedbackAudit.model_validate_json(parsed.model_dump_json())==parsed


@pytest.mark.parametrize('violation',['missing_slot','extra_slot','unknown_rule','empty_rule_location','compound_field'])
def test_feedback_wire_schema_requires_each_fixed_slot_and_exact_locations(violation):
    catalog=_feedback_catalog('Context.\nA requested change.')
    model=skill_feedback_audit_model(catalog,('identity',))
    check={'draft_field':'procedure.decision_rules','rule_ids':['identity'],
           'resolution':'RESOLVED','evidence_ids':[],'rationale':'Retained current valid guidance.'}
    value={'summary':'Review.','findings':[], 'checks':{'feedback_001':dict(check),'feedback_002':dict(check)}}
    if violation=='missing_slot':del value['checks']['feedback_001']
    elif violation=='extra_slot':value['checks']['invented']=dict(check)
    elif violation=='unknown_rule':value['checks']['feedback_002']['rule_ids']=['invented']
    elif violation=='empty_rule_location':value['checks']['feedback_002']['rule_ids']=[]
    elif violation=='compound_field':value['checks']['feedback_002']['draft_field']='procedure.applicability + decision_rules'
    with pytest.raises(ValidationError):model.model_validate_json(json.dumps(value))


def test_fixed_feedback_slots_survive_native_json_roundtrip_without_model_written_ids():
    model=skill_feedback_audit_model(_feedback_catalog('Header.\nChange.'),('identity',))
    value={'summary':'Review.','findings':[], 'checks':{
        'feedback_001':{'draft_field':'description','rule_ids':[], 'resolution':'NOT_ASSESSED',
                        'evidence_ids':[],'rationale':'Context only.'},
        'feedback_002':{'draft_field':'procedure.decision_rules','rule_ids':['identity'],'resolution':'UNRESOLVED',
                        'evidence_ids':[],'rationale':'A requested change remains unverified.'}}}
    parsed=model.model_validate_json(json.dumps(value))
    assert model.model_validate_json(parsed.model_dump_json())==parsed
    schema=model.model_json_schema()
    slots=next(v for k,v in schema['$defs'].items() if k=='SkillFeedbackSlots')
    assert set(slots['required'])=={'feedback_001','feedback_002'}


def test_optional_refinement_budget_failure_retains_the_actual_audited_draft_pending(source):
    from labbioagentos.kernel.errors import BudgetExceededError
    class BudgetInvoker(MappedInvoker):
        async def invoke(self, **kwargs):
            if issubclass(kwargs['response_model'], SkillUpdatePatch) and self.audit_count:
                raise BudgetExceededError(dimension='tokens',limit=65536,consumed=46586,requested=47854)
            return await super().invoke(**kwargs)
    async def run():
        first=await local_gold.propose_from_completed_run(*source,
            TypedAuditedAdaptiveSkillCurator(LegacySourceInvoker()))
        invoker=BudgetInvoker(refine=True)
        revised=await local_gold.revise_personal_gold(*source,
            TypedAuditedAdaptiveSkillCurator(invoker),proposal_id=first.proposal_id,
            feedback='Keep valid identity alignment.')
        assert revised.procedure.decision_rules[0].rule_id=='identity'
        assert revised.advisory_review.checks[0].resolution=='UNRESOLVED'
        assert 'budget' in revised.review_notes[0]
        assert invoker.audit_count==1
        assert source[0].configuration.skill_service.pending_proposal(revised.proposal_id)==revised
    asyncio.run(run())


def test_current_operational_audit_and_edit_context_exclude_stale_review_annotations(source):
    class CapturingInvoker(MappedInvoker):
        def __init__(self):super().__init__(refine=True);self.seen=[]
        async def invoke(self, **kwargs):
            self.seen.append(json.loads(kwargs['request']))
            return await super().invoke(**kwargs)
    async def run():
        first=await local_gold.propose_from_completed_run(*source,
            TypedAuditedAdaptiveSkillCurator(LegacySourceInvoker()))
        invoker=CapturingInvoker()
        await local_gold.revise_personal_gold(*source,TypedAuditedAdaptiveSkillCurator(invoker),
            proposal_id=first.proposal_id,feedback='Keep alignment, change only current guidance.')
        for payload in invoker.seen:
            for guide in [payload.get('draft'),payload.get('requested_change',{}).get('previous_draft'),
                          payload.get('source',{}).get('requested_change',{}).get('previous_draft')]:
                if guide is not None:
                    assert 'review_notes' not in guide and 'advisory_review' not in guide
    asyncio.run(run())
