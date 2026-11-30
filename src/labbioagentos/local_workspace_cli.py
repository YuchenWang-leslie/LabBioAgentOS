"""Local account/project adapter; the workflow and scientific runtime stay unchanged."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from .governance import WorkspaceContext
from .local_workspace import WorkspaceRegistry


ADMIN_COMMANDS = {"workspace-init", "user-create", "project-create"}
GOLD_RUN_COMMANDS = {"gold-propose", "gold-review", "gold-revise", "gold-decide", "gold-usage"}
GOLD_COMMANDS = GOLD_RUN_COMMANDS | {"gold-list", "gold-export"}


def add_commands(commands) -> None:
    for name in sorted(ADMIN_COMMANDS):
        command = commands.add_parser(name, help="Trusted local workspace administration")
        command.add_argument("--workspace-root", type=Path, required=True)
        if name != "workspace-init":
            command.add_argument("--user", required=True)
        if name == "user-create":
            command.add_argument("--credential-file", type=Path, required=True)
        if name == "project-create":
            command.add_argument("--project", required=True)
    for name in ("gate", "decide", *sorted(GOLD_COMMANDS)):
        command = commands.add_parser(name, help="Inspect or explicitly authorize governed state")
        if name not in {"gold-list", "gold-export"}:
            command.add_argument("--run-dir", type=Path, required=True)
        if name == "gold-propose":
            command.add_argument("--from-usage", type=UUID,
                                 help="ID of this run's completed ADAPT use of the parent Skill")
            command.add_argument("--evolution", choices=("auto", "update", "fork"),
                                 help="Ask the Agent to recommend keep/update/fork (default with usage), "
                                      "or explicitly request an update or independent branch")
        if name in {"gold-propose", "gold-revise"}:
            command.add_argument("--feedback", required=name == "gold-revise",
                                 help="Reviewer's change request for the Agent-authored draft")
        if name in {"gold-review", "gold-revise", "gold-decide"}:
            command.add_argument("--proposal-id", type=UUID, required=True)
        if name in {"decide", "gold-decide"}:
            command.add_argument("--gate-id", required=True)
            command.add_argument("--decision", choices=("approve", "reject"), required=True)
        if name == "decide":
            command.add_argument("--domain-reference-id")
        if name == "gold-list":
            command.add_argument("--offset", type=int, default=0)
            command.add_argument("--limit", type=int, default=20)
            command.add_argument("--tag", action="append", default=[],
                                 help="Exact tag; repeated filters must all match")
            command.add_argument("--artifact-type", action="append", default=[],
                                 help="Exact artifact type; repeated filters must all match")
            command.add_argument("--all-versions", action="store_true",
                                 help="Include approved history, not just each Skill's latest version")
    for name, command in commands.choices.items():
        if name not in ADMIN_COMMANDS and name != "replay":
            command.add_argument("--workspace-root", type=Path)
            command.add_argument("--user")
            command.add_argument("--project")
            command.add_argument("--credential-file", type=Path)


def administer(args) -> dict:
    """Only the trusted local operator may expose these management commands."""
    if args.command == "workspace-init":
        with WorkspaceRegistry.initialize(args.workspace_root):
            return {"event": "workspace_initialized", "root": str(args.workspace_root.absolute())}
    with WorkspaceRegistry(args.workspace_root) as registry:
        if args.command == "user-create":
            registry.create_user(args.user, args.credential_file)
            return {"event": "user_created", "user_id": args.user,
                    "credential_file": str(args.credential_file.expanduser().absolute())}
        registry.create_project(args.user, args.project)
        return {"event": "project_created", "user_id": args.user, "project_id": args.project}


def scoped_settings(args, settings):
    root = args.workspace_root or settings.managed_root
    if root is None:
        if any((args.user, args.project, args.credential_file)) or args.command in GOLD_COMMANDS:
            raise ValueError("Managed identity requires a configured workspace registry")
        return settings
    if not args.user or not args.project:
        raise ValueError("Managed commands require user and project")
    credential = args.credential_file or (
        Path.home() / ".config" / "labbioagent" / "users" / f"{args.user}.token"
    )
    with WorkspaceRegistry(root) as registry:
        workspace = registry.resolve(args.user, args.project, credential)
    if args.command in {"run", "revise"}:
        if args.command == "run":
            args.data = [workspace.check_input(path) for path in args.data]
        if args.output is not None:
            workspace.validate_run(args.output)
    elif hasattr(args, "run_dir"):
        workspace.validate_run(args.run_dir)
    # Runtime identity and roots come from the authenticated registry, not task
    # prose, a caller's project owner claim, or the legacy TOML identity.
    return settings.model_copy(update={
        "identity": WorkspaceContext(user_id=workspace.user_id,
            project_id=workspace.project_id, lab_id=workspace.lab_id),
        "input_roots": (workspace.data_root,), "result_root": workspace.result_root,
        "managed_root": Path(root).expanduser().absolute(), "gold_root": workspace.gold_root,
        "environment": settings.environment.model_copy(update={
            "root": workspace.user_root / "Environments",
        }) if settings.environment is not None else None,
    })


def gold_catalog(args, settings) -> dict:
    from .local_gold import build_personal_gold_service, close_personal_gold
    from .local_gold_library import list_gold_library

    if settings.gold_root is None:
        raise ValueError("Gold catalog requires an authenticated managed workspace")
    service = build_personal_gold_service(settings.gold_root, settings.principal.user_id)
    try:
        return list_gold_library(service, settings.principal,
            project_id=settings.workspace.project_id, offset=args.offset, limit=args.limit,
            tags=args.tag, artifact_types=args.artifact_type, all_versions=args.all_versions)
    finally:
        close_personal_gold(service)


def gold_export(settings) -> dict:
    from .local_gold import build_personal_gold_service, close_personal_gold
    from .local_gold_library import export_gold_library

    if settings.gold_root is None:
        raise ValueError("Gold export requires an authenticated managed workspace")
    service = build_personal_gold_service(settings.gold_root, settings.principal.user_id)
    try:
        return export_gold_library(service, settings.principal)
    finally:
        close_personal_gold(service)


def gold_review_comparison(service, proposal, principal) -> dict | None:
    """Compare the pending text with the exact draft or approved version it derives from."""
    from .local_gold import gold_parent_version_status, review_personal_gold
    from .skills import SkillProcedureDraft

    if proposal.revises_proposal_id is not None:
        previous = review_personal_gold(service, proposal.revises_proposal_id, principal)
        reference = {"proposal_id": str(previous.proposal_id)}
        reference_kind = "PREVIOUS_DRAFT"
        previous_name = previous.proposed_name
    elif proposal.parent_skill_id is not None:
        previous = service.get_gold(proposal.parent_skill_id, proposal.parent_version,
                                    principal=principal)
        reference = {"skill_id": str(previous.skill_id), "skill_version": previous.version}
        reference_kind = "APPROVED_PARENT"
        previous_name = previous.name
    else:
        return None
    fields = set(SkillProcedureDraft.model_fields)
    before = previous.procedure.model_dump(mode="json", include=fields)
    after = proposal.procedure.model_dump(mode="json", include=fields)
    before.update(name=previous_name, description=previous.description)
    after.update(name=proposal.proposed_name, description=proposal.description)
    changes = {
        key: {"before": before[key], "after": value}
        for key, value in after.items() if value != before[key]
    }
    removed = sorted(key for key in changes if before[key] and not after[key])
    result = {
        **reference, "reference_kind": reference_kind, "fields": changes,
        "sections": {
            "preserved": sorted(key for key in after if key not in changes),
            "changed": sorted(key for key in changes if key not in removed),
            "removed": removed,
        },
        "evolution": {
            "kind": proposal.evolution_kind,
            "parent_skill_id": str(proposal.parent_skill_id) if proposal.parent_skill_id else None,
            "parent_version": proposal.parent_version,
            "source_usage_record_id": (str(proposal.source_usage_record_id)
                                       if proposal.source_usage_record_id else None),
        },
        "parent_status": (gold_parent_version_status(
            service, proposal.parent_skill_id, proposal.parent_version, principal,
        ) if proposal.parent_skill_id is not None else None),
    }
    if "decision_rules" in after:
        old_rules = {rule["rule_id"]: rule for rule in before["decision_rules"]}
        new_rules = {rule["rule_id"]: rule for rule in after["decision_rules"]}
        result["decision_rules"] = {
            "added": {key: new_rules[key] for key in sorted(new_rules.keys() - old_rules.keys())},
            "changed": {key: {"before": old_rules[key], "after": new_rules[key]}
                        for key in sorted(new_rules.keys() & old_rules.keys())
                        if old_rules[key] != new_rules[key]},
            "removed": {key: old_rules[key] for key in sorted(old_rules.keys() - new_rules.keys())},
            "preserved": {key: new_rules[key] for key in sorted(new_rules.keys() & old_rules.keys())
                          if old_rules[key] == new_rules[key]},
        }
    return result


def configured_curator(application):
    """Compose Agent-authored advisory guidance and review, without task answers."""
    from .application import RuntimeBackend
    from .runtime.native_stage import NativeRuntimeFactory, NativeTypedModelInvoker
    from .skills import TypedAuditedAdaptiveSkillCurator

    if application.configuration.runtime_backend is not RuntimeBackend.NATIVE:
        raise ValueError(
            "Gold curation requires the Native Kernel; start a fresh native application"
        )
    model = application.configuration.profile_catalog.models["runtime-default"]
    factory = application.runtime_factory
    if not isinstance(factory, NativeRuntimeFactory) or factory.provider_builder is None:
        raise ValueError("Native runtime factory is unavailable")
    return TypedAuditedAdaptiveSkillCurator(
        NativeTypedModelInvoker(model=model, provider_builder=factory.provider_builder,
                                boundary_observer=application.configuration.boundary_observer),
        boundary_observer=application.configuration.boundary_observer,
    )
