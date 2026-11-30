"""Owned Gold catalog and derived Markdown views; SQLite remains authoritative."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
from pathlib import Path
import stat
import tempfile

from .governance import AuthorizationDenied
from .local_gold import _personal_store
from .skills import SkillSearchContext


class GoldExportConflict(ValueError):
    """A derived file was edited or does not belong to this exporter."""


def _slugify(text: str, max_length: int = 60) -> str:
    """Convert a skill name into a filesystem-safe human-readable slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug or "unnamed"


def _export_dirname(skill) -> str:
    """Build a readable directory name with full immutable Skill identity."""
    slug = _slugify(skill.name)
    return f"{slug}_v{skill.version}_{skill.skill_id}"


def _owned_skills(service, principal, project_id=None):
    store = _personal_store(service)
    if store.user_id != principal.user_id:
        raise AuthorizationDenied("Gold library requires its exact local owner")
    return service.search(SkillSearchContext(
        user_id=principal.user_id, project_id=project_id, lab_id=principal.lab_id,
        include_lab=False,
    ), principal=principal)


def list_gold_library(service, principal, *, project_id=None, offset=0, limit=20,
                      tags=(), artifact_types=(), all_versions=False) -> dict:
    """Catalog only, without relevance ranking or authorization to use a Skill."""
    if not 0 <= offset or not 1 <= limit <= 100:
        raise ValueError("Invalid personal Gold catalog page")
    skills = _owned_skills(service, principal, project_id)
    if not all_versions:
        latest = {}
        for skill in skills:
            if skill.skill_id not in latest or latest[skill.skill_id].version < skill.version:
                latest[skill.skill_id] = skill
        skills = tuple(latest.values())
    # Filter after latest-version selection: never revive superseded guidance
    # merely because an old version matches a tag that the current one removed.
    skills = sorted((skill for skill in skills
                     if set(tags).issubset(skill.procedure.tags)
                     and set(artifact_types).issubset(skill.procedure.artifact_types)),
                    key=lambda skill: (skill.name.casefold(), str(skill.skill_id), skill.version))
    selected = skills[offset:offset + limit]
    next_offset = offset + len(selected)
    truncated = next_offset < len(skills)
    return {
        "user_id": principal.user_id, "available_count": len(skills),
        "offset": offset, "returned_count": len(selected), "truncated": truncated,
        "next_offset": next_offset if truncated else None, "all_versions": all_versions,
        "items": [{
            "skill_id": str(skill.skill_id), "version": skill.version, "name": skill.name,
            "description": skill.description, "scope": skill.scope.value,
            "evolution_kind": skill.evolution_kind,
            "parent_skill_id": str(skill.parent_skill_id) if skill.parent_skill_id else None,
            "parent_version": skill.parent_version,
            "source_run_id": str(skill.source_run_id),
            "source_usage_record_id": (str(skill.source_usage_record_id)
                                       if skill.source_usage_record_id else None),
            "tags": sorted(skill.procedure.tags),
            "artifact_types": sorted(skill.procedure.artifact_types),
            "applicability": skill.procedure.applicability,
            "known_limitations": list(skill.procedure.known_limitations),
            "input_contract_ids": list(skill.procedure.input_contract_ids),
            "output_contract_ids": list(skill.procedure.output_contract_ids),
        } for skill in selected],
    }


def _content_hash(skill) -> str:
    value = skill.model_dump(mode="json")
    # UPDATE is the implicit value in pre-fork stores and their export receipts.
    if value["evolution_kind"] == "UPDATE":
        del value["evolution_kind"]
    # Optional structured guidance must not change historical content identities.
    if not value["procedure"].get("decision_rules"):
        value["procedure"].pop("decision_rules", None)
    for field in ("tags", "artifact_types"):
        value["procedure"][field] = sorted(value["procedure"][field])
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _metadata(value) -> str:
    """Keep metadata literal and on one Markdown table row."""
    escaped = html.escape(str(value), quote=False).replace("\\", "\\\\")
    for character in ("`", "*", "_", "[", "]", "|"):
        escaped = escaped.replace(character, "\\" + character)
    return escaped.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def _list_items(values) -> str:
    return "\n".join("- " + value.replace("\n", "\n  ") for value in values) + "\n\n"


def _reference_details(title: str, content: str) -> str:
    if not content:
        return ""
    return f"<details>\n<summary>{title}</summary>\n\n{content}</details>\n\n"


def _parent_reference(skill) -> str:
    if skill.parent_skill_id is None:
        return ""
    return f"**{skill.evolution_kind} from** `{skill.parent_skill_id}` v{skill.parent_version}\n\n"


def _decision_rules(procedure) -> str:
    rules = getattr(procedure, "decision_rules", ())
    if not rules:
        return ("## Decision Rules\n\n"
                "_No structured decision rules recorded. The guidance below has not been "
                "automatically classified as preserve, adapt, conditional, or example._\n\n")
    text = "## Decision Rules\n\n"
    titles = (("PRESERVE", "Preserve"), ("ADAPT", "Adapt to the Current Task"),
              ("CONDITIONAL", "Conditional Guidance"), ("EXAMPLE", "Reference Examples"))
    for kind, title in titles:
        selected = [rule for rule in rules if rule.kind == kind]
        if not selected:
            continue
        text += f"### {title}\n\n"
        for rule in selected:
            text += (f"#### `{rule.rule_id}`\n\n{rule.guidance}\n\n"
                     f"**Applies when:** {rule.applies_when}\n\n"
                     f"**Validation:** {rule.validation}\n\n")
    return text


def _advisory_review(review) -> str:
    if review is None:
        return ""
    text = ("## Advisory Review\n\n"
            "Agent-authored advice for human review; this is not scientific certification.\n\n"
            f"{review.summary}\n\n")
    if review.findings:
        text += "### Recorded Findings\n\n"
        for finding in review.findings:
            category = getattr(finding.category, "value", finding.category)
            statement = finding.statement.replace("\n", "\n  ")
            rationale = finding.rationale.replace("\n", "\n  ")
            text += (f"- **{_metadata(category)} · {_metadata(finding.draft_field)}:** "
                     f"{statement}\n  **Rationale:** {rationale}\n\n")
    if review.checks:
        def has_feedback_details(check):
            return (getattr(check, "feedback_id", None) is not None
                    or getattr(check, "feedback_quote", None) is not None
                    or bool(getattr(check, "rule_ids", ())))

        if any(has_feedback_details(check) for check in review.checks):
            text += "### Recorded Feedback and Evidence Checks\n\n"
            for index, check in enumerate(review.checks, 1):
                text += f"#### Check {index}\n\n| Field | Value |\n|---|---|\n"
                fields = []
                if has_feedback_details(check):
                    fields.extend((
                        ("Feedback ID", getattr(check, "feedback_id", None) or "None recorded"),
                        ("Original feedback quote", getattr(check, "feedback_quote", None) or "None recorded"),
                        ("Rule IDs", ", ".join(getattr(check, "rule_ids", ())) or "None recorded"),
                    ))
                fields.extend((
                    ("Draft field", check.draft_field),
                    ("Resolution", getattr(check, "resolution", "NOT_ASSESSED")),
                    ("Rationale", check.rationale),
                    ("Evidence IDs", ", ".join(check.evidence_ids) or "None recorded"),
                ))
                text += "".join(f"| {label} | {_metadata(value)} |\n" for label, value in fields)
                text += "\n"
        else:
            # Preserve the compact historical view when no feedback links exist.
            text += "### Recorded Evidence Checks\n\n"
            text += "| Field | Resolution | Evidence IDs | Rationale |\n|---|---|---|---|\n"
            for check in review.checks:
                resolution = getattr(check, "resolution", "NOT_ASSESSED")
                values = (check.draft_field, resolution, ", ".join(check.evidence_ids) or "None recorded",
                          check.rationale)
                text += "| " + " | ".join(_metadata(value) for value in values) + " |\n"
            text += "\n"
    return text


def _markdown(skill, *, advisory_review=None) -> bytes:
    procedure = skill.procedure
    short_id = str(skill.skill_id)[:8]

    text = (
        f"# {skill.name}\n\n"
        f"> **WF+Skills Gold** · v{skill.version} · `{short_id}` · {skill.scope.value}\n"
        "> Read-only derived view; SQLite is authoritative.\n\n"
        f"{skill.description}\n\n"
    )
    text += _parent_reference(skill)

    if procedure.tags:
        text += "**Tags:** " + " · ".join(_metadata(t) for t in sorted(procedure.tags)) + "\n\n"
    if procedure.artifact_types:
        text += "**Artifact types:** " + " · ".join(_metadata(t) for t in sorted(procedure.artifact_types)) + "\n\n"

    text += f"## When to Use\n\n{procedure.applicability}\n\n"
    text += _decision_rules(procedure)

    text += "## Workflow Guide\n\n"
    if procedure.workflow_outline:
        for i, step in enumerate(procedure.workflow_outline, 1):
            text += f"### Step {i}\n\n{step}\n\n"
    else:
        text += "_No workflow outline recorded._\n\n"

    hint_sections = [
        ("Execution Guidance", procedure.execution_guidance),
        ("Parameter Guidance", procedure.parameter_guidance),
        ("Collaboration Guidance", procedure.agent_collaboration_guidance),
    ]
    hints = [(title, items) for title, items in hint_sections if items]
    supplemental = ""
    if hints:
        supplemental += "## Recorded Direction Hints\n\n"
        for title, items in hints:
            supplemental += f"### {title}\n\n" + _list_items(items)

    if procedure.reusable_principles:
        supplemental += "## Reusable Principles\n\n"
        supplemental += _list_items(procedure.reusable_principles)

    if procedure.validation_expectations:
        supplemental += "## Validation Expectations\n\n"
        supplemental += _list_items(procedure.validation_expectations)

    if procedure.known_failure_modes:
        supplemental += "## Known Failure Modes\n\n"
        supplemental += _list_items(procedure.known_failure_modes)

    if procedure.debug_lessons:
        supplemental += "## Debug Lessons\n\n"
        supplemental += _list_items(procedure.debug_lessons)

    text += (_reference_details("Supplemental guidance (original recorded content)", supplemental)
             if procedure.decision_rules else supplemental)

    if procedure.known_limitations:
        text += "## Known Limitations\n\n"
        text += _list_items(procedure.known_limitations)

    if procedure.adaptation_points:
        adaptation = "## Adaptation Points\n\n"
        adaptation += "These decisions belong to the future task; the Gold does not prescribe them.\n\n"
        for index, point in enumerate(procedure.adaptation_points, 1):
            adaptation += f"### Decision {index}\n\n**{point.decision}**\n\n"
            if point.evidence_requirements:
                adaptation += "**Required evidence:**\n"
                adaptation += _list_items(point.evidence_requirements)
            if point.selection_considerations:
                adaptation += "**Selection considerations:**\n"
                adaptation += _list_items(point.selection_considerations)
            if point.revalidation_requirements:
                adaptation += "**Revalidation after choice:**\n"
                adaptation += _list_items(point.revalidation_requirements)
        text += (_reference_details("Adaptation points (original recorded content)", adaptation)
                 if procedure.decision_rules else adaptation)

    if procedure.input_contract_ids or procedure.output_contract_ids:
        text += "## Contracts\n\n"
        if procedure.input_contract_ids:
            text += "**Input:** " + ", ".join(f"`{c}`" for c in procedure.input_contract_ids) + "\n\n"
        if procedure.output_contract_ids:
            text += "**Output:** " + ", ".join(f"`{c}`" for c in procedure.output_contract_ids) + "\n\n"

    text += _advisory_review(advisory_review)
    text += "## Evidence and Version\n\n"
    text += ("Approval records acceptance of this Skill version. Source completion alone "
             "does not establish scientific validity; apply the recorded checks to the current task.\n\n")
    fields = [
        ("Skill ID", skill.skill_id), ("Version", skill.version),
        ("Owner", skill.owner_user_id or "—"), ("Scope", skill.scope.value),
        ("Approved by", skill.approved_by), ("Approved at", skill.approved_at.isoformat()),
        ("Source run", skill.source_run_id), ("Source bundle", skill.source_bundle_id),
    ]
    if skill.source_usage_record_id is not None:
        fields.append(("Source usage record", skill.source_usage_record_id))
    fields.append(("Content SHA256", _content_hash(skill)))
    text += "| Field | Value |\n|---|---|\n"
    text += "".join(f"| {label} | {_metadata(value)} |\n" for label, value in fields)
    text += "\nFull provenance and original approved content remain in `skills.sqlite`.\n"

    return text.encode("utf-8")


def _directory(path: Path) -> None:
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("Gold export directories must not traverse symlinks")
    if not path.is_dir() or path.stat().st_mode & 0o077:
        raise ValueError("Gold export requires private directories")


def _file_hash(path: Path) -> str | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GoldExportConflict("Gold export target is not an unaliased file") from exc
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
            raise GoldExportConflict("Gold export requires private, unaliased regular files")
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _write_new(path: Path, body: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())


def _replace_generated(path: Path, body: bytes, expected_hash: str | None) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".export-", suffix=".tmp",
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        _directory(path.parent)
        if _file_hash(path) != expected_hash:
            raise GoldExportConflict("Gold export changed during export")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def export_gold_library(service, principal) -> dict:
    """Export approved versions only; preserve edits instead of silently repairing them."""
    store = _personal_store(service)
    root = store.path.parent
    _directory(root)
    with store._lock:
        skills = sorted(_owned_skills(service, principal),
                        key=lambda skill: (skill.name.casefold(), str(skill.skill_id), skill.version))
        snapshot = store._load()._snapshot()
        if any(item.lab_id != principal.lab_id for item in (*snapshot.gold, *snapshot.proposals)):
            raise AuthorizationDenied("Gold export requires the library's exact lab")
        rendered = {}
        proposals = {proposal.proposal_id: proposal for proposal in snapshot.proposals}
        index = (
            "# Gold Skills\n\n"
            "Generated catalog of approved Agent-authored versions. "
            "SQLite is authoritative. Do not edit generated files; edits are not imported "
            "and a conflicting file stops export.\n\n"
            "Each Gold is a **WF+Skills** record: workflow structure + per-step direction hints "
            "for the runtime model to adapt.\n\n"
        )
        if not skills:
            index += "No approved Gold Skills.\n"
        for skill in skills:
            dirname = _export_dirname(skill)
            relative = f"{dirname}/skill.md"
            proposal = proposals.get(skill.source_proposal_id)
            review = getattr(proposal, "advisory_review", None)
            rendered[relative] = (_markdown(skill, advisory_review=review)
                                  if review is not None else _markdown(skill))
            short_id = str(skill.skill_id)[:8]
            tags_str = ", ".join(sorted(skill.procedure.tags)) if skill.procedure.tags else "(none)"
            index += (
                f"## {skill.name}\n\n"
                f"**v{skill.version}** · `{short_id}` · [{dirname}/skill.md]({relative})\n\n"
                f"{skill.description}\n\n"
                f"{_parent_reference(skill)}"
                f"**Tags:** {_metadata(tags_str)}\n\n"
                f"**When to use:** {skill.procedure.applicability}\n\n"
            )
        index_body = index.encode("utf-8")
        index_hash = hashlib.sha256(index_body).hexdigest()
        connection = store._connection
        connection.execute("CREATE TABLE IF NOT EXISTS local_gold_export "
                           "(path TEXT PRIMARY KEY, sha256 TEXT NOT NULL)")
        connection.execute("BEGIN IMMEDIATE")
        try:
            previous = connection.execute(
                "SELECT sha256 FROM local_gold_export WHERE path = 'INDEX.md'"
            ).fetchone()
            existing_index = _file_hash(root / "INDEX.md")
            if existing_index is not None and (previous is None or existing_index != previous[0]):
                raise GoldExportConflict("Gold catalog was modified or is not exporter-owned")
            migrations = {}
            for relative, body in rendered.items():
                path = root / relative
                if path.parent.exists() or path.parent.is_symlink():
                    _directory(path.parent)
                existing = _file_hash(path)
                if existing is not None and existing != hashlib.sha256(body).hexdigest():
                    previous = connection.execute(
                        "SELECT sha256 FROM local_gold_export WHERE path = ?", (relative,)
                    ).fetchone()
                    if previous is None or existing != previous[0]:
                        raise GoldExportConflict("An approved Gold version export was modified")
                    migrations[relative] = existing
            for relative, body in rendered.items():
                path = root / relative
                path.parent.mkdir(mode=0o700, exist_ok=True)
                _directory(path.parent)
                if relative in migrations:
                    _replace_generated(path, body, migrations[relative])
                elif _file_hash(path) is None:
                    _write_new(path, body)
            if existing_index != index_hash:
                _replace_generated(root / "INDEX.md", index_body, existing_index)
            # Receipts identify exact generated bytes across renderer changes.
            # Older stores can enroll files only if they match the current view.
            connection.executemany(
                "INSERT OR REPLACE INTO local_gold_export(path, sha256) VALUES (?, ?)",
                ((relative, hashlib.sha256(body).hexdigest()) for relative, body in rendered.items()),
            )
            connection.execute("INSERT OR REPLACE INTO local_gold_export(path, sha256) VALUES (?, ?)",
                               ("INDEX.md", index_hash))
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
    return {"event": "gold_exported", "user_id": principal.user_id,
            "exported_versions": len(skills), "index": str(root / "INDEX.md"),
            "authority": "skills.sqlite", "export_status": "complete"}
