"""User-owned local storage over the existing approved Gold lifecycle."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import UUID

from .contracts import RunStatus
from .run_state import RunRecoveryState
from .governance import AccessAction, AccessService, AuthorizationDenied, InMemoryProjectStore
from .skills import (
    GoldSkillService, SQLiteSkillStore, SkillCuratorDraft, SkillProcedureDraft, SkillProposalContext, SkillScope,
    SkillSourceProjector, SkillStoreError, SkillUserDecision,
)
from .skills.curator import ApprovedAdaptationView, SkillCurationChange, SkillCuratorPort, SkillEvolutionRecommendation
from .skills.models import SkillSourceUserRequest


class _PersonalSkillStore(SQLiteSkillStore):
    """Constrain this local composition, not the shared Gold contract."""

    def __init__(self, path: Path, user_id: str):
        self.user_id = user_id
        super().__init__(path)
        try:
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS local_gold_owner "
                "(singleton INTEGER PRIMARY KEY CHECK(singleton = 1), user_id TEXT NOT NULL)"
            )
            self._connection.execute("BEGIN IMMEDIATE")
            row = self._connection.execute(
                "SELECT user_id FROM local_gold_owner WHERE singleton = 1"
            ).fetchone()
            if row is None:
                # Existing populated stores require an explicit migration, never
                # reassignment to the user named by a new local configuration.
                if any(super()._load()._snapshot().model_dump().values()):
                    raise AuthorizationDenied("Existing Gold store has no local owner binding")
                self._connection.execute(
                    "INSERT INTO local_gold_owner(singleton, user_id) VALUES (1, ?)",
                    (user_id,),
                )
            elif row[0] != user_id:
                raise AuthorizationDenied("Gold store belongs to another local user")
            self._load()
            self._connection.execute("COMMIT")
        except Exception:
            if self._connection.in_transaction:
                self._connection.execute("ROLLBACK")
            self.close()
            raise

    def _require_personal(self, value) -> None:
        if value.scope is not SkillScope.PERSONAL or value.owner_user_id != self.user_id:
            raise AuthorizationDenied("Local Gold must be PERSONAL and owned by the current user")

    def _load(self):
        store = super()._load()
        snapshot = store._snapshot()
        for item in (*snapshot.proposals, *snapshot.gold):
            self._require_personal(item)
        return store

    def save_proposal(self, proposal) -> None:
        self._require_personal(proposal)
        super().save_proposal(proposal)

    def search(self, context):
        if context.user_id != self.user_id:
            raise AuthorizationDenied("Local Gold search requires its exact owner")
        return super().search(context)


def build_personal_gold_service(gold_root: Path, user_id: str) -> GoldSkillService:
    """Open an owned database; files placed beside it are not imported as Gold."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("A local Gold owner is required")
    root = Path(gold_root).expanduser().absolute()
    if any(part.is_symlink() for part in (root, *root.parents)):
        raise ValueError("Gold root must not traverse symlinks")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    database = root / "skills.sqlite"
    for path in (database, root / "skills.sqlite-wal", root / "skills.sqlite-shm",
                 root / "skills.sqlite-journal"):
        if path.is_symlink() or (
            path.exists() and (not path.is_file() or path.stat().st_nlink != 1)
        ):
            raise ValueError("Gold persistence targets must be unaliased regular files")
    if not database.exists():
        descriptor = os.open(database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
    return GoldSkillService(
        _PersonalSkillStore(database, user_id), SkillSourceProjector(),
        access_service=AccessService(InMemoryProjectStore()),
    )


def close_personal_gold(service: GoldSkillService) -> None:
    _personal_store(service).close()


def _personal_store(service: GoldSkillService) -> _PersonalSkillStore:
    if not isinstance(service.store, _PersonalSkillStore):
        raise SkillStoreError("A user-owned local Gold service is required")
    return service.store


def review_personal_gold(service: GoldSkillService, proposal_id: UUID, principal):
    """Read the exact candidate before an explicit approval or rejection."""
    store = _personal_store(service)
    if principal.user_id != store.user_id:
        raise AuthorizationDenied("Gold proposal belongs to another local user")
    proposal = store.get_proposal(proposal_id)
    if proposal.lab_id != principal.lab_id:
        raise AuthorizationDenied("Gold proposal belongs to another lab")
    return proposal


def decide_personal_gold(service, proposal_id, gate_id, approved, principal):
    """Apply the user's exact decision without manufacturing content or approval."""
    review_personal_gold(service, proposal_id, principal)
    return service.decide_proposal(
        proposal_id,
        SkillUserDecision(subject_id=proposal_id, gate_id=gate_id,
                          approved=approved, decided_by=principal.user_id),
        principal=principal,
    )


def gold_parent_version_status(service, skill_id, version, principal):
    """Verify the exact approved parent and current version without changing lineage."""
    parent = service.get_gold(skill_id, version, principal=principal)
    versions = service.store.lineage(parent.skill_id)
    latest = service.get_gold(parent.skill_id, max(item.version for item in versions),
                              principal=principal)
    stale = parent.version != latest.version
    return {
        "skill_id": str(parent.skill_id), "parent_version": parent.version,
        "latest_version": latest.version, "stale": stale, "update_allowed": not stale,
    }


def _require_current_update_parent(service, parent, kind, principal):
    if parent is None or kind != "UPDATE":
        return
    status = gold_parent_version_status(service, parent.skill_id, parent.version, principal)
    if status["stale"]:
        raise SkillStoreError(
            f"Cannot curate UPDATE from stale parent {parent.skill_id} v{parent.version}; "
            f"latest approved version is v{status['latest_version']}. "
            "Review the latest version or explicitly request FORK from this exact parent."
        )


async def propose_from_run(application, handle, principal, workspace,
                           curator: SkillCuratorPort):
    """Ask an injected Agent curator to summarize safe successful-run evidence."""
    result = application.result(handle)
    return await propose_from_completed_run(
        application, result.run_id, principal, workspace, curator,
    )


def completed_gold_source_record(application, run_id, principal, workspace):
    """Read a completed source without resuming it under a different runtime."""
    service = application.configuration.skill_service
    if service is None:
        raise SkillStoreError("This application has no local Gold service")
    store = _personal_store(service)
    record = application.run_state_store.get(run_id)
    if (
        principal.user_id != store.user_id
        or (principal.user_id, principal.lab_id) != (workspace.user_id, workspace.lab_id)
        or (workspace.user_id, workspace.project_id, workspace.lab_id)
        != (record.owner_user_id, record.project_id, record.lab_id)
    ):
        raise AuthorizationDenied("Gold source must belong to the current user and project")
    application.access_service.require_project(
        principal, workspace.project_id, AccessAction.READ_PROJECT, run_id=run_id,
    )
    if (record.workflow_run.status is not RunStatus.COMPLETED
            or record.recovery_state is not RunRecoveryState.STABLE):
        raise SkillStoreError("Only a stable completed run can be proposed as local Gold")
    return record


async def propose_from_completed_run(application, run_id, principal, workspace,
                                     curator: SkillCuratorPort, *, from_usage: UUID | None = None,
                                     evolution: str | None = None, feedback: str | None = None):
    """New curation over frozen evidence; never attach, execute or rewrite the source run."""
    record = completed_gold_source_record(application, run_id, principal, workspace)
    service = application.configuration.skill_service
    if evolution is not None and (from_usage is None or evolution not in {"update", "fork"}):
        raise ValueError("A Gold update or fork requires an ADAPT usage and a valid evolution kind")
    parent, use = (service.authorized_adaptation(from_usage, run_id=run_id, project_id=workspace.project_id,
                                                principal=principal) if from_usage is not None else (None, None))
    context = _proposal_context(principal, parent, from_usage, (evolution or "update").upper(), feedback)
    _require_current_update_parent(service, parent, context.evolution_kind, principal)
    bundle = _curation_bundle(application, run_id, principal, workspace, record)
    if parent is not None:
        review = await curator.assess_outcome(service.create_curation_view(bundle.bundle_id))
        context = context.model_copy(update={"outcome_review": review})
    change = _change_input(context, parent, use) if parent is not None or feedback is not None else None
    if change is None:
        return await service.curate_proposal(bundle.bundle_id, curator, context)
    return await _curate_change(service, bundle.bundle_id, curator, context, change)


def _curation_bundle(application, run_id, principal, workspace, record):
    from .local_gold_source import source_artifact_views, source_outcome_evidence, stage_context_from_results

    service = application.configuration.skill_service
    events = application.trace_recorder.events(run_id)
    stage_context = stage_context_from_results(record.runtime_results, events, run_id)
    outcome = source_outcome_evidence(application, record, run_id, principal, workspace)
    views = source_artifact_views(application, run_id, principal, workspace,
                                  selected_delivery=outcome.selected_delivery)
    if outcome.selected_report is None and not outcome.answered_clarifications:
        outcome = None
    if application.configuration.boundary_observer is not None:
        application.configuration.boundary_observer("curation_runtime", {
            "source_run_id": str(run_id), "source_runtime_revision": record.runtime_revision,
            "curation_runtime_revision": application.configuration.runtime_revision,
        })
    service.source_projector = SkillSourceProjector(application.artifact_store)
    return service.create_source_bundle(
        events, run_id=run_id, stage_context=stage_context, artifact_evidence_views=views,
        source_user_request=SkillSourceUserRequest.from_record(getattr(record, "task_text", None)),
        outcome_evidence=outcome,
    )


def _proposal_context(principal, parent, from_usage, kind, feedback):
    return SkillProposalContext(
        scope=SkillScope.PERSONAL, owner_user_id=principal.user_id, lab_id=principal.lab_id,
        parent_skill_id=parent.skill_id if parent else None,
        parent_version=parent.version if parent else None, source_usage_record_id=from_usage,
        evolution_kind=kind, review_feedback=feedback,
    )


async def propose_evolution_from_usage(application, run_id, principal, workspace, curator: SkillCuratorPort,
                                       *, from_usage: UUID, feedback: str | None = None):
    """Let the curator choose whether the completed ADAPT run warrants a pending proposal."""
    record = completed_gold_source_record(application, run_id, principal, workspace)
    service = application.configuration.skill_service
    parent, use = service.authorized_adaptation(from_usage, run_id=run_id, project_id=workspace.project_id,
                                                principal=principal)
    change = SkillCurationChange(evolution_kind="AUTO", parent_guidance=_guide_draft(parent, parent.name),
                                 approved_adaptation=ApprovedAdaptationView.from_proposal(use),
                                 review_feedback=feedback)
    bundle = _curation_bundle(application, run_id, principal, workspace, record)
    source = service.create_curation_view(bundle.bundle_id)
    recommendation = SkillEvolutionRecommendation.model_validate(await curator.recommend_evolution(
        source, change=change,
    ))
    if recommendation.action == "KEEP":
        return recommendation, None
    _require_current_update_parent(service, parent, recommendation.action, principal)
    context = _proposal_context(principal, parent, from_usage, recommendation.action, feedback)
    context = context.model_copy(update={"outcome_review": recommendation.outcome_review})
    change = SkillCurationChange.model_validate({
        **change.model_dump(), "evolution_kind": recommendation.action,
        "recommendation_reason": recommendation.reason,
        "outcome_review": recommendation.outcome_review,
    })
    candidate = await _curate_change(service, bundle.bundle_id, curator, context, change)
    return recommendation, candidate


def _guide_draft(record, name, review_notes=()):
    """Expose only authored guidance; host-only identifiers stay in their own records."""
    procedure = record.procedure.model_dump(include=set(SkillProcedureDraft.model_fields))
    return SkillCuratorDraft(proposed_name=name, description=record.description,
                            procedure=procedure, review_notes=review_notes)


def _change_input(context, parent, use, previous=None):
    return SkillCurationChange(
        evolution_kind=context.evolution_kind if parent else None,
        parent_guidance=_guide_draft(parent, parent.name) if parent else None,
        approved_adaptation=ApprovedAdaptationView.from_proposal(use) if use else None,
        previous_draft=_guide_draft(previous, previous.proposed_name, previous.review_notes)
        if previous else None,
        previous_review_feedback=previous.review_feedback if previous else None,
        review_feedback=context.review_feedback,
        outcome_review=context.outcome_review,
    )


async def _curate_change(service, bundle_id, curator, context, change):
    if not isinstance(curator, SkillCuratorPort):
        raise TypeError("curator must implement SkillCuratorPort")
    draft = await curator.propose_with_context(service.create_curation_view(bundle_id), change=change)
    return service.create_proposal(bundle_id, draft, context)


async def revise_personal_gold(application, run_id, principal, workspace, curator: SkillCuratorPort,
                               *, proposal_id: UUID, feedback: str):
    """Redraft against the original frozen source; supersede only on successful storage."""
    completed_gold_source_record(application, run_id, principal, workspace)
    service = application.configuration.skill_service
    previous = service.pending_proposal(proposal_id)
    if (previous.source_run_id, previous.owner_user_id, previous.lab_id) != (
        run_id, principal.user_id, principal.lab_id
    ):
        raise AuthorizationDenied("Gold revision must belong to the source run and its owner")
    parent = None
    use = None
    if previous.parent_skill_id is not None:
        if previous.source_usage_record_id is None:
            raise SkillStoreError("Gold evolution requires an exact successful ADAPT usage record")
        parent, use = service.authorized_adaptation(previous.source_usage_record_id, run_id=run_id,
                                                    project_id=workspace.project_id, principal=principal)
        if (parent.skill_id, parent.version) != (previous.parent_skill_id, previous.parent_version):
            raise SkillStoreError("Gold revision usage does not match its candidate's parent")
        _require_current_update_parent(service, parent, previous.evolution_kind, principal)
    context = SkillProposalContext(
        scope=previous.scope, owner_user_id=previous.owner_user_id, project_id=previous.project_id,
        lab_id=previous.lab_id, parent_skill_id=previous.parent_skill_id,
        parent_version=previous.parent_version, source_usage_record_id=previous.source_usage_record_id,
        evolution_kind=previous.evolution_kind, revises_proposal_id=proposal_id, review_feedback=feedback,
        outcome_review=previous.outcome_review,
    )
    change = _change_input(context, parent, use, previous)
    return await _curate_change(service, previous.source_bundle_id, curator, context, change)
