#!/usr/bin/env python3
"""Validate panel reviews and produce/validate reviewer-repairer handoffs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any


REVIEWERS = ["R1", "R2", "R3"]
SEVERITIES = {"fatal", "major", "moderate", "minor"}
STATUSES = {
    "confirmed_error",
    "unsupported_or_overstated_claim",
    "missing_disclosure",
    "external_novelty_risk",
    "unverified_missing_material",
}
CONFIDENCES = {"high", "medium", "low"}
VERDICTS = {"confirmed", "revised", "unverified", "rejected"}
RETAINED_VERDICTS = {"confirmed", "revised"}
PRIORITIES = {"P0", "P1", "P2"}
SUPPORT_LEVELS = {1: "isolated", 2: "majority", 3: "unanimous"}
COMMAND_KINDS = {"build", "test", "static_check"}
SHELLS = {"bash", "sh", "zsh", "fish", "cmd", "powershell", "pwsh"}
INLINE_INTERPRETERS = {"python", "python3", "node", "ruby", "perl"}
REREVIEW_STATUSES = {"completed", "unavailable", "failed", "partial"}
STAGE_STATUSES = {"completed", "unavailable", "failed"}
FULL_REVIEW_STATUSES = {"completed", "not_run_gate_failed", "unavailable", "failed"}
CLOSURE_VERDICTS = {"resolved", "partially_resolved", "unresolved", "unverifiable"}
GATES = {"passed", "failed", "not_run"}
HEX_RE = re.compile(r"[0-9a-f]{64}")
FINDING_RE = re.compile(r"F-(\d{3})")
CANDIDATE_RE = re.compile(r"Candidate ID:\s*(C-\d{3})")
LOCATOR_RE = re.compile(
    r"(PDF\s+pp?\.|§|Section|Figure|Table|Eq\.|Algorithm|"
    r"(?:^|[\s(])[^:\s()]+:\d+(?:-\d+)?(?:$|[\s,;)])|https?://)",
    re.IGNORECASE,
)


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def string_list(value: object, *, allow_empty: bool = True) -> bool:
    return (
        isinstance(value, list)
        and (allow_empty or bool(value))
        and all(nonempty(item) for item in value)
    )


def iso_date(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def iso_datetime(value: object) -> bool:
    if not nonempty(value):
        return False
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def read_json(path: Path, label: str, errors: list[str]) -> dict[str, Any] | None:
    if path.is_symlink():
        errors.append(f"{label}: symbolic links are not allowed")
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        errors.append(f"{label}: cannot read JSON: {exc}")
        return None
    if not isinstance(value, dict):
        errors.append(f"{label}: top level must be an object")
        return None
    return value


def write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def relative_posix(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        return False
    pure = PurePosixPath(value)
    return str(pure) == value and bool(pure.parts) and not pure.is_absolute() and all(
        part not in {"", ".", ".."} for part in pure.parts
    )


def safe_path(root: Path, value: object, label: str, errors: list[str]) -> Path | None:
    if not relative_posix(value):
        errors.append(f"{label}: must be a non-empty relative POSIX path without '..'")
        return None
    if root.is_symlink():
        errors.append(f"{label}: declared root must not be symbolic")
        return None
    candidate = root
    for part in PurePosixPath(str(value)).parts:
        candidate = candidate / part
        if candidate.is_symlink():
            errors.append(f"{label}: symbolic path components are not allowed")
            return None
    resolved_root = root.resolve()
    path = (resolved_root / str(value)).resolve()
    try:
        path.relative_to(resolved_root)
    except ValueError:
        errors.append(f"{label}: path escapes its declared root")
        return None
    return path


def artifact_path(root: Path, value: object, label: str, errors: list[str]) -> Path | None:
    path = safe_path(root, value, label, errors)
    if path is not None and not path.is_file():
        errors.append(f"{label}: artifact does not exist: {value}")
        return None
    return path


def exact_decisions(
    verifier: dict[str, Any], field: str, expected_ids: list[str], errors: list[str]
) -> dict[str, str]:
    rows = verifier.get(field)
    if not isinstance(rows, list):
        errors.append(f"verifier.{field} must be a list")
        return {}
    decisions: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            errors.append(f"verifier.{field} contains a non-object")
            continue
        item_id, verdict = row.get("id"), row.get("verdict")
        if not nonempty(item_id):
            errors.append(f"verifier.{field} contains an invalid id")
            continue
        if item_id in decisions:
            errors.append(f"verifier.{field} duplicates {item_id}")
        if verdict not in VERDICTS:
            errors.append(f"verifier.{field} has invalid verdict for {item_id}")
        decisions[str(item_id)] = str(verdict)
    if set(decisions) != set(expected_ids):
        errors.append(
            f"verifier.{field} IDs differ: expected={sorted(expected_ids)} "
            f"actual={sorted(decisions)}"
        )
    return decisions


def validate_panel_data(
    review: str,
    ledger: dict[str, Any],
    *,
    artifact_root: Path | None,
    check_artifacts: bool,
    require_bundle_fields: bool,
    report_mode: str | None,
) -> list[str]:
    errors: list[str] = []
    if require_bundle_fields and ledger.get("schema_version") != "paper-review-ledger/v1":
        errors.append("schema_version must equal paper-review-ledger/v1")
    if ledger.get("requested_reviewers") != 3:
        errors.append("requested_reviewers must equal 3")
    if ledger.get("completed_reviewers") != REVIEWERS:
        errors.append("completed_reviewers must equal [R1, R2, R3]")
    if ledger.get("failed_reviewers") != []:
        errors.append("failed_reviewers must be explicitly empty")

    prompt_hash = ledger.get("reviewer_prompt_sha256")
    if not isinstance(prompt_hash, str) or not HEX_RE.fullmatch(prompt_hash):
        errors.append("reviewer_prompt_sha256 must be 64 lowercase hex characters")

    reviewer_runs = ledger.get("reviewer_runs")
    candidate_ids: dict[str, set[str]] = {}
    provenance_paths: list[str] = []
    if not isinstance(reviewer_runs, list) or len(reviewer_runs) != 3:
        errors.append("reviewer_runs must contain exactly three entries")
    else:
        run_ids = [run.get("reviewer") for run in reviewer_runs if isinstance(run, dict)]
        if run_ids != REVIEWERS:
            errors.append("reviewer_runs must be ordered R1, R2, R3")
        for run in reviewer_runs:
            if not isinstance(run, dict):
                errors.append("reviewer_runs contains a non-object")
                continue
            reviewer = str(run.get("reviewer"))
            if run.get("prompt_sha256") != prompt_hash:
                errors.append(f"{reviewer}: prompt hash differs from panel hash")
            if not relative_posix(run.get("artifact")):
                errors.append(f"{reviewer}: artifact must be a relative POSIX path")
            else:
                provenance_paths.append(run["artifact"])
            artifact_hash = run.get("artifact_sha256")
            if not isinstance(artifact_hash, str) or not HEX_RE.fullmatch(artifact_hash):
                errors.append(f"{reviewer}: invalid artifact hash")
            if check_artifacts:
                if artifact_root is None:
                    errors.append("artifact_root is required when checking panel artifacts")
                    continue
                path = artifact_path(artifact_root, run.get("artifact"), reviewer, errors)
                if path is None:
                    continue
                if artifact_hash != file_hash(path):
                    errors.append(f"{reviewer}: artifact hash mismatch")
                candidate_ids[reviewer] = set(CANDIDATE_RE.findall(path.read_text("utf-8")))

    verifier = ledger.get("verifier")
    if not isinstance(verifier, dict):
        return errors + ["verifier must be an object"]
    if verifier.get("status") != "completed":
        errors.append("verifier.status must be completed")
    if not relative_posix(verifier.get("artifact")):
        errors.append("verifier artifact must be a relative POSIX path")
    else:
        provenance_paths.append(verifier["artifact"])
    verifier_hash = verifier.get("artifact_sha256")
    if not isinstance(verifier_hash, str) or not HEX_RE.fullmatch(verifier_hash):
        errors.append("verifier artifact hash must be 64 lowercase hex characters")
    if check_artifacts and artifact_root is not None:
        verifier_path = artifact_path(artifact_root, verifier.get("artifact"), "verifier", errors)
        if verifier_path is not None and verifier_hash != file_hash(verifier_path):
            errors.append("verifier artifact hash mismatch")
    if len(provenance_paths) != 4 or len(set(provenance_paths)) != 4:
        errors.append("R1, R2, R3, and verifier provenance artifact paths must be distinct")

    canonical_ids = ledger.get("canonical_finding_ids")
    if (
        not isinstance(canonical_ids, list)
        or len(canonical_ids) != len(set(canonical_ids))
        or any(not isinstance(item, str) or not FINDING_RE.fullmatch(item) for item in canonical_ids)
    ):
        errors.append("canonical_finding_ids must contain unique F-nnn IDs")
        canonical_ids = []
    finding_decisions = exact_decisions(verifier, "finding_decisions", canonical_ids, errors)
    for source_field, decision_field in (
        ("strength_ids", "strength_decisions"),
        ("venue_rule_ids", "venue_rule_decisions"),
        ("score_fields", "score_decisions"),
    ):
        expected = ledger.get(source_field)
        if (
            not isinstance(expected, list)
            or len(expected) != len(set(expected))
            or any(not nonempty(item) for item in expected)
        ):
            errors.append(f"{source_field} must contain unique non-empty strings")
            expected = []
        exact_decisions(verifier, decision_field, expected, errors)

    rejected = {item for item, verdict in finding_decisions.items() if verdict == "rejected"}
    unverified = {item for item, verdict in finding_decisions.items() if verdict == "unverified"}
    if set(ledger.get("rejected_finding_ids", [])) != rejected:
        errors.append("rejected_finding_ids differs from verifier decisions")
    if set(ledger.get("unverified_finding_ids", [])) != unverified:
        errors.append("unverified_finding_ids differs from verifier decisions")

    findings = ledger.get("findings")
    if not isinstance(findings, list):
        return errors + ["findings must be a list"]
    retained_ids: set[str] = set()
    for finding in findings:
        if not isinstance(finding, dict):
            errors.append("findings contains a non-object")
            continue
        finding_id = finding.get("id")
        if not isinstance(finding_id, str) or not FINDING_RE.fullmatch(finding_id):
            errors.append(f"invalid finding ID: {finding_id!r}")
            continue
        if finding_id in retained_ids:
            errors.append(f"duplicate retained finding ID: {finding_id}")
        retained_ids.add(finding_id)
        verdict = finding_decisions.get(finding_id)
        if verdict not in RETAINED_VERDICTS or finding.get("verifier_verdict") != verdict:
            errors.append(f"{finding_id}: retained finding lacks matching accepted verdict")
        if finding.get("severity") not in SEVERITIES:
            errors.append(f"{finding_id}: invalid severity")
        if finding.get("status") not in STATUSES:
            errors.append(f"{finding_id}: invalid status")
        confidence = finding.get("evidence_confidence")
        if confidence not in CONFIDENCES:
            errors.append(f"{finding_id}: invalid evidence confidence")
        if finding.get("severity") in {"fatal", "major"} and confidence == "low":
            errors.append(f"{finding_id}: Fatal/Major cannot have low evidence confidence")
        if require_bundle_fields and finding.get("revision_priority") not in PRIORITIES:
            errors.append(f"{finding_id}: invalid or missing revision_priority")

        sources = finding.get("source_candidates")
        pairs: set[tuple[str, str]] = set()
        source_reviewers: set[str] = set()
        if not isinstance(sources, list) or not sources:
            errors.append(f"{finding_id}: source_candidates must be non-empty")
        else:
            for source in sources:
                if not isinstance(source, dict):
                    errors.append(f"{finding_id}: invalid source candidate")
                    continue
                reviewer, candidate = source.get("reviewer"), source.get("candidate_id")
                if reviewer not in REVIEWERS or not isinstance(candidate, str) or not re.fullmatch(r"C-\d{3}", candidate):
                    errors.append(f"{finding_id}: invalid source candidate reference")
                    continue
                pair = (str(reviewer), candidate)
                if pair in pairs:
                    errors.append(f"{finding_id}: duplicate source candidate {pair}")
                pairs.add(pair)
                source_reviewers.add(str(reviewer))
                if check_artifacts and candidate not in candidate_ids.get(str(reviewer), set()):
                    errors.append(f"{finding_id}: source {pair} absent from reviewer artifact")

        support = finding.get("panel_support")
        match = re.fullmatch(r"([1-3])/3", support) if isinstance(support, str) else None
        support_count = int(match.group(1)) if match else 0
        if not match:
            errors.append(f"{finding_id}: invalid panel_support")
        else:
            if support_count != len(source_reviewers):
                errors.append(f"{finding_id}: panel support differs from distinct reviewers")
            if finding.get("support_level") != SUPPORT_LEVELS[support_count]:
                errors.append(f"{finding_id}: support_level differs from panel support")
        votes = finding.get("severity_votes")
        if (
            not isinstance(votes, dict)
            or not votes
            or any(key not in SEVERITIES for key in votes)
            or any(type(value) is not int or value < 0 for value in votes.values())
            or sum(votes.values()) != support_count
        ):
            errors.append(f"{finding_id}: invalid severity_votes")
        anchors = finding.get("evidence_anchors")
        if (
            not isinstance(anchors, list)
            or not anchors
            or any(not isinstance(anchor, str) or not LOCATOR_RE.search(anchor) for anchor in anchors)
        ):
            errors.append(f"{finding_id}: evidence_anchors lack resolvable locator syntax")
        for field in (
            "dimension",
            "affected_claim",
            "counter_evidence_checked",
            "issue",
            "why_it_matters",
            "minimal_fix",
        ):
            if not nonempty(finding.get(field)):
                errors.append(f"{finding_id}: missing {field}")
        if finding_id not in review:
            errors.append(f"{finding_id}: absent from final review")

    expected_retained = {
        item for item, verdict in finding_decisions.items() if verdict in RETAINED_VERDICTS
    }
    if retained_ids != expected_retained:
        errors.append("retained finding IDs differ from verifier decisions")
    for removed_id in rejected | unverified:
        if removed_id in review:
            errors.append(f"{removed_id}: removed finding remains in author-facing review")

    if require_bundle_fields:
        priority_ids = {
            priority: sorted(
                (
                    finding["id"]
                    for finding in findings
                    if isinstance(finding, dict)
                    and finding.get("revision_priority") == priority
                    and isinstance(finding.get("id"), str)
                    and FINDING_RE.fullmatch(finding["id"])
                ),
                key=lambda item: int(item[2:]),
            )
            for priority in sorted(PRIORITIES)
        }
        expected_projection = "Priority projection: " + "; ".join(
            f"{priority}=[{','.join(priority_ids[priority])}]"
            for priority in ("P0", "P1", "P2")
        )
        report_lines = review.splitlines()
        projection_lines = [
            line for line in report_lines if line.strip().startswith("Priority projection:")
        ]
        if projection_lines != [expected_projection]:
            errors.append(
                "final review must contain exactly one ledger-derived priority projection: "
                + expected_projection
            )

        ledger_priorities = {
            finding["id"]: finding.get("revision_priority")
            for finding in findings
            if isinstance(finding, dict) and isinstance(finding.get("id"), str)
        }
        annotation_re = re.compile(
            r"\b(F-\d{3})\s*(?:\(\s*(P[012])\s*\)|=\s*(P[012]))"
        )
        for line in report_lines:
            for match in annotation_re.finditer(line):
                finding_id = match.group(1)
                stated = match.group(2) or match.group(3)
                if ledger_priorities.get(finding_id) != stated:
                    errors.append(
                        f"final review priority annotation conflicts with ledger: "
                        f"{finding_id}={stated}"
                    )

        if report_mode in {"full", "offline", "re-review"}:
            headings = list(
                re.finditer(r"^(#{1,6})\s+(.+?)\s*$", review, re.MULTILINE)
            )
            priority_sections: dict[str, set[str]] = {}
            for index, heading in enumerate(headings):
                match = re.match(
                    r"^(?:\d+\.\s*)?(P[012])(?:\s|—|-|:|$)",
                    heading.group(2),
                    re.IGNORECASE,
                )
                if match is None:
                    continue
                priority = match.group(1).upper()
                if priority in priority_sections:
                    errors.append(f"final review contains duplicate {priority} sections")
                    continue
                level = len(heading.group(1))
                end = len(review)
                for later in headings[index + 1:]:
                    if len(later.group(1)) <= level:
                        end = later.start()
                        break
                priority_sections[priority] = set(
                    re.findall(r"F-\d{3}", review[heading.end():end])
                )
            for priority in ("P0", "P1", "P2"):
                if priority not in priority_sections:
                    errors.append(f"final review missing independent {priority} section")
                    continue
                section_ids = priority_sections[priority]
                if section_ids != set(priority_ids[priority]):
                    errors.append(
                        f"final review {priority} section IDs differ from ledger: "
                        f"expected={priority_ids[priority]} actual={sorted(section_ids)}"
                    )

    marker_groups = [
        ("first/formal layer", ("第一层", "Paper Summary")),
        ("panel support", ("Panel support",)),
        ("evidence confidence", ("Evidence confidence", "证据置信度")),
    ]
    if report_mode != "formal-review-only":
        marker_groups.extend([
            ("second/evidence layer", ("第二层", "Issue Register")),
            ("third/revision layer", ("第三层", "P0 —", "P0 -")),
        ])
    lowered = review.lower()
    for label, alternatives in marker_groups:
        if not any(marker.lower() in lowered for marker in alternatives):
            errors.append(f"final review missing marker group: {label}")
    if isinstance(prompt_hash, str) and prompt_hash not in review:
        errors.append("final review does not disclose the full reviewer prompt hash")
    if not re.search(r"requested\s*=\s*3.*completed\s*=\s*3.*failed\s*=\s*0", review, re.I):
        errors.append("final review panel counts do not equal ledger counts")
    if not re.search(r"verifier[^\n]*completed", review, re.I):
        errors.append("final review does not report completed verifier")
    counts = {verdict: list(finding_decisions.values()).count(verdict) for verdict in VERDICTS}
    for verdict, count in counts.items():
        if not re.search(rf"{verdict}\s*=\s*{count}\b", review, re.I):
            errors.append(f"final review lacks exact {verdict}={count} count")
    return errors


def validate_review(
    review_path: Path,
    ledger_path: Path,
    artifact_root: Path | None = None,
    *,
    require_bundle_fields: bool = False,
    report_mode: str | None = None,
) -> list[str]:
    errors: list[str] = []
    if review_path.is_symlink() or ledger_path.is_symlink():
        return ["review and ledger control files must not be symbolic links"]
    try:
        review = review_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        errors.append(f"review: cannot read UTF-8 text: {exc}")
        return errors
    ledger = read_json(ledger_path, "ledger", errors)
    if ledger is None:
        return errors
    return validate_panel_data(
        review,
        ledger,
        artifact_root=(artifact_root or ledger_path.parent).resolve(),
        check_artifacts=True,
        require_bundle_fields=require_bundle_fields,
        report_mode=report_mode,
    )


def validate_command(command: object, label: str, errors: list[str]) -> str | None:
    if not isinstance(command, dict):
        errors.append(f"{label}: must be an object")
        return None
    command_id = command.get("id")
    if not nonempty(command_id):
        errors.append(f"{label}: invalid id")
        return None
    if command.get("kind") not in COMMAND_KINDS:
        errors.append(f"{command_id}: invalid command kind")
    argv = command.get("argv")
    if not string_list(argv, allow_empty=False):
        errors.append(f"{command_id}: argv must be a non-empty string list")
    elif Path(argv[0]).name.lower() in SHELLS:
        errors.append(f"{command_id}: shell interpreters are not allowed")
    elif Path(argv[0]).name.lower() in INLINE_INTERPRETERS and len(argv) >= 2 and argv[1] in {"-c", "-e", "/c"}:
        errors.append(f"{command_id}: inline interpreter commands are not allowed")
    if not relative_posix(command.get("cwd")) and command.get("cwd") != ".":
        errors.append(f"{command_id}: cwd must be a relative POSIX path")
    timeout = command.get("timeout_seconds", 300)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 3600:
        errors.append(f"{command_id}: timeout_seconds must be an integer from 1 to 3600")
    return str(command_id)


def validate_manifest(
    manifest: dict[str, Any],
    bundle: Path,
    paper_root: Path | None,
    *,
    check_paper_hashes: bool,
) -> list[str]:
    errors: list[str] = []
    if manifest.get("schema_version") != "paper-review-bundle/v1":
        errors.append("manifest: unsupported schema_version")
    if not nonempty(manifest.get("review_run_id")):
        errors.append("manifest: review_run_id must be non-empty")
    if not iso_datetime(manifest.get("created_at")):
        errors.append("manifest: created_at must be a timezone-aware ISO-8601 timestamp")
    mode = manifest.get("mode")
    if mode not in {"full", "formal-review-only", "offline", "re-review"}:
        errors.append(
            "manifest: mode must be full, formal-review-only, offline, or re-review"
        )
    if mode == "re-review":
        for field in ("parent_review_run_id", "source_repair_run_id"):
            if not nonempty(manifest.get(field)):
                errors.append(f"manifest: re-review requires {field}")
        if manifest.get("review_run_id") == manifest.get("parent_review_run_id"):
            errors.append("manifest: re-review must use a new review_run_id")

    venue = manifest.get("venue")
    if not isinstance(venue, dict):
        errors.append("manifest: venue must be an object")
    else:
        if not nonempty(venue.get("name")):
            errors.append("manifest: venue.name must be non-empty")
        year = venue.get("year")
        if not isinstance(year, int) or isinstance(year, bool) or year < 2000:
            errors.append("manifest: venue.year must be an integer from 2000")
        if not nonempty(venue.get("track")):
            errors.append("manifest: venue.track must be non-empty")
        if not iso_date(venue.get("search_cutoff")):
            errors.append("manifest: venue.search_cutoff must be YYYY-MM-DD")

    for key, filename in (("review", "review.md"), ("ledger", "panel-ledger.json")):
        meta = manifest.get(key)
        if not isinstance(meta, dict) or meta.get("path") != filename:
            errors.append(f"manifest: {key}.path must be {filename}")
            continue
        path = bundle / filename
        expected = meta.get("sha256")
        if not isinstance(expected, str) or not HEX_RE.fullmatch(expected):
            errors.append(f"manifest: {key}.sha256 is invalid")
        elif not path.is_file() or path.is_symlink():
            errors.append(f"manifest: {filename} is missing or symbolic")
        elif file_hash(path) != expected:
            errors.append(f"manifest: {filename} hash mismatch")

    paper = manifest.get("paper")
    artifacts = paper.get("artifacts") if isinstance(paper, dict) else None
    if not isinstance(paper, dict) or not nonempty(paper.get("root_name")):
        errors.append("manifest: paper.root_name must be non-empty")
    if not isinstance(artifacts, list) or not artifacts:
        errors.append("manifest: paper.artifacts must be a non-empty list")
        artifacts = []
    seen_paths: set[str] = set()
    for index, artifact in enumerate(artifacts):
        label = f"paper.artifacts[{index}]"
        if not isinstance(artifact, dict):
            errors.append(f"{label}: must be an object")
            continue
        value = artifact.get("path")
        if isinstance(value, str) and value in seen_paths:
            errors.append(f"{label}: duplicate artifact path {value}")
        elif isinstance(value, str):
            seen_paths.add(value)
        if not nonempty(artifact.get("role")):
            errors.append(f"{label}: role must be non-empty")
        if not isinstance(artifact.get("editable"), bool):
            errors.append(f"{label}: editable must be boolean")
        expected = artifact.get("sha256")
        if not isinstance(expected, str) or not HEX_RE.fullmatch(expected):
            errors.append(f"{label}: invalid sha256")
        if paper_root is not None:
            path = safe_path(paper_root, value, label, errors)
            if check_paper_hashes and path is not None:
                if not path.is_file():
                    errors.append(f"{label}: source file does not exist")
                elif isinstance(expected, str) and HEX_RE.fullmatch(expected) and file_hash(path) != expected:
                    errors.append(f"{label}: source sha256 mismatch; review bundle is stale")

    commands = manifest.get("allowed_commands", [])
    if not isinstance(commands, list):
        errors.append("manifest: allowed_commands must be a list")
        commands = []
    command_ids: set[str] = set()
    for index, command in enumerate(commands):
        command_id = validate_command(command, f"allowed_commands[{index}]", errors)
        if command_id in command_ids:
            errors.append(f"manifest: duplicate command id {command_id}")
        elif command_id:
            command_ids.add(command_id)
        if paper_root is not None and isinstance(command, dict):
            cwd = safe_path(paper_root, command.get("cwd"), f"{command_id}.cwd", errors) if command.get("cwd") != "." else paper_root.resolve()
            if cwd is not None and check_paper_hashes and not cwd.is_dir():
                errors.append(f"{command_id}: cwd does not exist")
    return errors


def validate_bundle(
    bundle: Path, paper_root: Path | None, *, check_paper_hashes: bool = True
) -> tuple[list[str], dict[str, Any] | None, dict[str, Any] | None]:
    errors: list[str] = []
    if bundle.is_symlink() or (paper_root is not None and paper_root.is_symlink()):
        return ["bundle and paper roots must not be symbolic links"], None, None
    if not bundle.is_dir():
        return ["bundle directory does not exist"], None, None
    controls = [bundle / name for name in ("manifest.json", "review.md", "panel-ledger.json")]
    if any(path.is_symlink() for path in controls):
        return ["bundle control files must not be symbolic links"], None, None
    names = {path.name for path in bundle.iterdir()}
    expected_names = {"manifest.json", "review.md", "panel-ledger.json"}
    if names != expected_names:
        errors.append(
            f"bundle must contain exactly {sorted(expected_names)}; actual={sorted(names)}"
        )
    manifest = read_json(bundle / "manifest.json", "manifest.json", errors)
    ledger = read_json(bundle / "panel-ledger.json", "panel-ledger.json", errors)
    try:
        review = (bundle / "review.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        errors.append(f"review.md: cannot read UTF-8 text: {exc}")
        review = ""
    if manifest is None or ledger is None:
        return errors, manifest, ledger
    errors.extend(validate_manifest(manifest, bundle, paper_root, check_paper_hashes=check_paper_hashes))
    errors.extend(
        validate_panel_data(
            review,
            ledger,
            artifact_root=None,
            check_artifacts=False,
            require_bundle_fields=True,
            report_mode=manifest.get("mode"),
        )
    )
    return errors, manifest, ledger


def finalize_bundle(
    paper_root: Path,
    review_path: Path,
    ledger_path: Path,
    spec_path: Path,
    output: Path,
    artifact_root: Path | None,
) -> list[str]:
    errors: list[str] = []
    if output.exists() or output.is_symlink():
        return ["output already exists; refusing to overwrite it"]
    if paper_root.is_symlink() or not paper_root.is_dir():
        return ["paper root must be an existing non-symbolic directory"]
    if review_path.is_symlink():
        return ["review control file must not be symbolic"]
    selected_artifact_root = artifact_root or ledger_path.parent
    if selected_artifact_root.is_symlink() or not selected_artifact_root.is_dir():
        return ["artifact root must be an existing non-symbolic directory"]
    spec = read_json(spec_path, "finalizer spec", errors)
    ledger = read_json(ledger_path, "panel ledger", errors)
    try:
        review = review_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        errors.append(f"review: cannot read UTF-8 text: {exc}")
        review = ""
    if spec is None or ledger is None:
        return errors
    if spec.get("mode") not in {"full", "formal-review-only", "offline", "re-review"}:
        errors.append(
            "finalizer spec: mode must be full, formal-review-only, offline, or re-review"
        )
    final_ledger = dict(ledger)
    final_ledger["schema_version"] = "paper-review-ledger/v1"
    errors.extend(
        validate_panel_data(
            review,
            final_ledger,
            artifact_root=selected_artifact_root.resolve(),
            check_artifacts=True,
            require_bundle_fields=True,
            report_mode=spec.get("mode"),
        )
    )
    manifest = dict(spec)
    manifest["schema_version"] = "paper-review-bundle/v1"
    manifest.setdefault("allowed_commands", [])
    manifest["review"] = {"path": "review.md", "sha256": "0" * 64}
    manifest["ledger"] = {"path": "panel-ledger.json", "sha256": "0" * 64}
    # Validate the start snapshot against current bytes before creating output.
    errors.extend(validate_manifest(manifest, output, paper_root, check_paper_hashes=True))
    errors = [
        error for error in errors
        if not error.startswith("manifest: review.md")
        and not error.startswith("manifest: panel-ledger.json")
    ]
    if errors:
        return errors

    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    except OSError as exc:
        return [f"cannot create bundle staging directory: {exc}"]
    try:
        try:
            (temp / "review.md").write_text(review, encoding="utf-8")
            write_json(temp / "panel-ledger.json", final_ledger)
            manifest["review"]["sha256"] = file_hash(temp / "review.md")
            manifest["ledger"]["sha256"] = file_hash(temp / "panel-ledger.json")
            write_json(temp / "manifest.json", manifest)
            final_errors, _, _ = validate_bundle(temp, paper_root)
            if final_errors:
                return final_errors
            os.replace(temp, output)
        except OSError as exc:
            return [f"cannot finalize bundle: {exc}"]
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return []


def validate_new_finding(value: object, label: str, errors: list[str]) -> str | None:
    if not isinstance(value, dict):
        errors.append(f"{label}: must be an object")
        return None
    finding_id = value.get("id")
    if not isinstance(finding_id, str) or not FINDING_RE.fullmatch(finding_id):
        errors.append(f"{label}: invalid id")
        return None
    for key, allowed in (
        ("revision_priority", PRIORITIES),
        ("severity", SEVERITIES),
        ("status", STATUSES),
        ("evidence_confidence", CONFIDENCES),
    ):
        if value.get(key) not in allowed:
            errors.append(f"{finding_id}: invalid {key}")
    if value.get("severity") in {"fatal", "major"} and value.get("evidence_confidence") == "low":
        errors.append(f"{finding_id}: Fatal/Major cannot have low evidence confidence")
    anchors = value.get("evidence_anchors")
    if (
        not string_list(anchors, allow_empty=False)
        or any(not LOCATOR_RE.search(anchor) for anchor in anchors)
    ):
        errors.append(f"{finding_id}: evidence_anchors must contain resolvable locators")
    for key in (
        "dimension",
        "affected_claim",
        "counter_evidence_checked",
        "issue",
        "why_it_matters",
        "minimal_fix",
    ):
        if not nonempty(value.get(key)):
            errors.append(f"{finding_id}: missing {key}")
    return finding_id


def validate_rereview(
    result_path: Path,
    prior_bundle: Path,
    revised_root: Path,
    repair_ledger_path: Path,
) -> list[str]:
    errors: list[str] = []
    artifacts_root = result_path.parent.parent
    expected_result = artifacts_root / "rereview" / "rereview-result.json"
    if result_path.resolve() != expected_result.resolve():
        errors.append("rereview result: must use artifacts/rereview/rereview-result.json")
    if revised_root.is_symlink() or not revised_root.is_dir():
        errors.append("revised paper root must be an existing non-symbolic directory")
    prior_errors, manifest, ledger = validate_bundle(
        prior_bundle, None, check_paper_hashes=False
    )
    errors.extend(f"prior bundle: {error}" for error in prior_errors)
    result = read_json(result_path, "rereview result", errors)
    repair = read_json(repair_ledger_path, "repair ledger", errors)
    if result is None or repair is None or manifest is None or ledger is None:
        return errors
    if repair.get("schema_version") != "paper-review-repair/v1":
        errors.append("repair ledger: unsupported schema_version")
    if result.get("schema_version") != "paper-rereview-result/v1":
        errors.append("rereview result: unsupported schema_version")
    for field in ("repair_run_id", "source_review_run_id"):
        if not nonempty(result.get(field)):
            errors.append(f"rereview result: {field} must be non-empty")
    for result_field, repair_field in (
        ("repair_run_id", "repair_run_id"),
        ("source_review_run_id", "source_review_run_id"),
    ):
        if result.get(result_field) != repair.get(repair_field):
            errors.append(f"rereview result: {result_field} differs from repair ledger")
    if result.get("source_review_run_id") != manifest.get("review_run_id"):
        errors.append("rereview result: source_review_run_id differs from prior bundle")
    expected_manifest_hash = file_hash(prior_bundle / "manifest.json")
    if result.get("source_manifest_sha256") != expected_manifest_hash:
        errors.append("rereview result: source_manifest_sha256 mismatch")
    if repair.get("source_manifest_sha256") != expected_manifest_hash:
        errors.append("repair ledger: source_manifest_sha256 mismatch")
    if result.get("repair_ledger_sha256") != file_hash(repair_ledger_path):
        errors.append("rereview result: repair_ledger_sha256 mismatch")
    changes_patch = artifacts_root / "changes.patch"
    if changes_patch.is_symlink() or not changes_patch.is_file():
        errors.append("rereview result: changes.patch is missing or symbolic")
    elif result.get("changes_patch_sha256") != file_hash(changes_patch):
        errors.append("rereview result: changes_patch_sha256 mismatch")

    prior_artifacts = manifest.get("paper", {}).get("artifacts", [])
    expected_paths = {
        item.get("path") for item in prior_artifacts if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    for finding in repair.get("findings", []):
        if isinstance(finding, dict):
            for file_row in finding.get("files", []):
                if isinstance(file_row, dict) and isinstance(file_row.get("path"), str):
                    expected_paths.add(file_row["path"])
    revised = result.get("revised_materials")
    actual_paths: list[str] = []
    if not isinstance(revised, list) or not revised:
        errors.append("rereview result: revised_materials must be a non-empty list")
        revised = []
    for index, row in enumerate(revised):
        if not isinstance(row, dict):
            errors.append(f"revised_materials[{index}]: must be an object")
            continue
        path_value = row.get("path")
        path = safe_path(revised_root, path_value, f"revised_materials[{index}]", errors)
        if isinstance(path_value, str):
            actual_paths.append(path_value)
        expected_hash = row.get("sha256")
        if not isinstance(expected_hash, str) or not HEX_RE.fullmatch(expected_hash):
            errors.append(f"revised_materials[{index}]: invalid sha256")
        elif path is None or not path.is_file() or file_hash(path) != expected_hash:
            errors.append(f"revised_materials[{index}]: current material hash mismatch")
    if actual_paths != sorted(set(actual_paths)):
        errors.append("rereview result: revised_materials must be unique and sorted")
    if set(actual_paths) != expected_paths:
        errors.append("rereview result: revised_material paths differ from repaired materials")

    old_findings = {
        item["id"]: item
        for item in ledger.get("findings", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    repair_findings = {
        item["id"]: item
        for item in repair.get("findings", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    if set(repair_findings) != set(old_findings):
        errors.append("repair ledger: finding IDs differ from prior retained findings")
    rereview = result.get("rereview")
    if not isinstance(rereview, dict):
        return errors + ["rereview result: rereview must be an object"]
    status, gate = rereview.get("status"), rereview.get("closure_gate")
    if status not in REREVIEW_STATUSES:
        errors.append("rereview: invalid status")
    if gate not in GATES:
        errors.append("rereview: invalid closure_gate")
    reasons = rereview.get("gate_reasons")
    if not string_list(reasons) or (gate != "passed" and not reasons):
        errors.append("rereview: gate_reasons must explain every non-passed gate")

    focused, blind, full = (
        rereview.get("focused_closure"),
        rereview.get("blind_scan"),
        rereview.get("final_full_review"),
    )
    if not all(isinstance(value, dict) for value in (focused, blind, full)):
        return errors + ["rereview: all three stage objects are required"]
    focused_status, blind_status, full_status = (
        focused.get("status"), blind.get("status"), full.get("status")
    )
    if focused_status not in STAGE_STATUSES:
        errors.append("focused_closure: invalid status")
    if blind_status not in STAGE_STATUSES:
        errors.append("blind_scan: invalid status")
    if full_status not in FULL_REVIEW_STATUSES:
        errors.append("final_full_review: invalid status")

    closure: dict[str, str] = {}
    rows = focused.get("findings", [])
    if not isinstance(rows, list):
        errors.append("focused_closure.findings must be a list")
        rows = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or row.get("id") not in old_findings:
            errors.append(f"focused_closure.findings[{index}]: unknown or invalid finding")
            continue
        finding_id = row["id"]
        if finding_id in closure:
            errors.append(f"focused_closure: duplicate finding {finding_id}")
        verdict = row.get("verdict")
        if verdict not in CLOSURE_VERDICTS:
            errors.append(f"{finding_id}: invalid closure verdict")
        closure[finding_id] = str(verdict)
        if verdict == "resolved" and repair_findings.get(finding_id, {}).get("repair_status") not in {"applied", "not_applicable"}:
            errors.append(f"{finding_id}: repair status cannot support resolved")
        if not string_list(row.get("evidence_anchors"), allow_empty=False) or not nonempty(row.get("reason")):
            errors.append(f"{finding_id}: closure needs anchors and reason")
    if focused_status == "completed" and set(closure) != set(old_findings):
        errors.append("focused_closure: IDs must exactly match old retained findings")
    if focused_status != "completed" and closure:
        errors.append("focused_closure: incomplete stage cannot claim decisions")

    matched_rows = blind.get("matched_findings")
    if not isinstance(matched_rows, list):
        errors.append("blind_scan.matched_findings must be a list")
        matched_rows = []
    matched_ids: set[str] = set()
    for index, row in enumerate(matched_rows):
        if not isinstance(row, dict):
            errors.append(f"blind_scan.matched_findings[{index}]: must be an object")
            continue
        finding_id = row.get("id")
        if finding_id not in old_findings:
            errors.append(f"blind_scan.matched_findings[{index}]: id must be an old finding")
            continue
        if finding_id in matched_ids:
            errors.append(f"blind_scan.matched_findings: duplicate id {finding_id}")
        matched_ids.add(finding_id)
        if not string_list(row.get("evidence_anchors"), allow_empty=False):
            errors.append(f"{finding_id}: blind match needs evidence_anchors")
        if not nonempty(row.get("reason")):
            errors.append(f"{finding_id}: blind match needs a reason")

    new_rows = blind.get("new_findings", [])
    if not isinstance(new_rows, list):
        errors.append("blind_scan.new_findings must be a list")
        new_rows = []
    max_old = max((int(FINDING_RE.fullmatch(item).group(1)) for item in old_findings), default=0)
    new_ids: list[str] = []
    for index, row in enumerate(new_rows):
        finding_id = validate_new_finding(row, f"blind_scan.new_findings[{index}]", errors)
        if finding_id:
            new_ids.append(finding_id)
            if finding_id in old_findings or int(FINDING_RE.fullmatch(finding_id).group(1)) != max_old + len(new_ids):
                errors.append("blind_scan: new IDs must be unique and consecutive after old IDs")
    if blind_status != "completed" and (matched_rows or new_rows):
        errors.append("blind_scan: incomplete stage cannot claim matched or new findings")

    command_rows = repair.get("command_results", [])
    command_ids = {item.get("id") for item in manifest.get("allowed_commands", []) if isinstance(item, dict)}
    result_ids = [item.get("id") for item in command_rows if isinstance(item, dict)]
    if set(result_ids) != command_ids or len(result_ids) != len(set(result_ids)):
        errors.append("repair ledger: command results differ from manifest commands")
    if any(
        not isinstance(item, dict) or item.get("status") not in {"passed", "failed", "not_run"}
        for item in command_rows
    ):
        errors.append("repair ledger: invalid command result status")
    commands_clear = all(isinstance(row, dict) and row.get("status") == "passed" for row in command_rows)
    old_clear = all(
        closure.get(item_id) == "resolved"
        for item_id, item in old_findings.items()
        if item.get("revision_priority") in {"P0", "P1"}
    )
    matched_clear = all(
        old_findings[item_id].get("revision_priority") == "P2" for item_id in matched_ids
    )
    new_clear = all(isinstance(item, dict) and item.get("revision_priority") == "P2" for item in new_rows)
    provisional_clear = old_clear and matched_clear and new_clear and commands_clear

    final_p01: list[str] = []
    if full_status == "completed":
        artifact_dir = safe_path(artifacts_root, full.get("artifact_dir"), "final_full_review.artifact_dir", errors)
        if artifact_dir is None:
            errors.append("final_full_review: invalid artifact_dir")
        else:
            final_errors, final_manifest, final_ledger = validate_bundle(artifact_dir, revised_root)
            errors.extend(f"final_full_review: {error}" for error in final_errors)
            if isinstance(final_manifest, dict):
                if final_manifest.get("review_run_id") == manifest.get("review_run_id"):
                    errors.append("final_full_review: review_run_id must identify a new run")
                if final_manifest.get("mode") != "re-review":
                    errors.append("final_full_review: manifest.mode must be re-review")
                if final_manifest.get("parent_review_run_id") != manifest.get("review_run_id"):
                    errors.append("final_full_review: parent_review_run_id mismatch")
                if final_manifest.get("source_repair_run_id") != repair.get("repair_run_id"):
                    errors.append("final_full_review: source_repair_run_id mismatch")
                if final_manifest.get("venue") != manifest.get("venue"):
                    errors.append("final_full_review: venue differs from prior review")
                final_paths = {
                    item.get("path") for item in final_manifest.get("paper", {}).get("artifacts", [])
                    if isinstance(item, dict)
                }
                if final_paths != expected_paths:
                    errors.append("final_full_review: material paths differ from revised materials")
                prior_rows = {
                    item.get("path"): item for item in prior_artifacts if isinstance(item, dict)
                }
                final_rows = {
                    item.get("path"): item
                    for item in final_manifest.get("paper", {}).get("artifacts", [])
                    if isinstance(item, dict)
                }
                for path, prior_row in prior_rows.items():
                    for field in ("role", "editable"):
                        if final_rows.get(path, {}).get(field) != prior_row.get(field):
                            errors.append(f"final_full_review: {path} changed manifest field {field}")
            if isinstance(final_ledger, dict):
                final_findings = [
                    item for item in final_ledger.get("findings", []) if isinstance(item, dict)
                ]
                final_p01 = [
                    item.get("id") for item in final_findings
                    if isinstance(item, dict) and item.get("revision_priority") in {"P0", "P1"}
                ]
                known_ids = set(old_findings) | set(new_ids)
                final_ids = {
                    item_id for item_id in final_ledger.get("canonical_finding_ids", [])
                    if isinstance(item_id, str)
                }
                stage_c_only = sorted(
                    int(match.group(1))
                    for item_id in final_ids - known_ids
                    if (match := FINDING_RE.fullmatch(item_id))
                )
                known_numbers = [
                    int(match.group(1))
                    for item_id in known_ids
                    if (match := FINDING_RE.fullmatch(item_id))
                ]
                first_stage_c = max(known_numbers, default=0) + 1
                if stage_c_only != list(
                    range(first_stage_c, first_stage_c + len(stage_c_only))
                ):
                    errors.append(
                        "final_full_review: Stage-C-only finding IDs must continue "
                        "consecutively after old and Stage-B new IDs"
                    )
    if focused_status == "completed" and blind_status == "completed" and not provisional_clear and full_status != "not_run_gate_failed":
        errors.append("final_full_review: Stage C must be skipped after early failure")
    dependency_failed = (
        focused_status in {"unavailable", "failed"}
        or blind_status in {"unavailable", "failed"}
        or full_status in {"unavailable", "failed"}
    )
    known_failure = not provisional_clear or bool(final_p01)
    if gate == "passed":
        if status != "completed" or focused_status != "completed" or blind_status != "completed" or full_status != "completed":
            errors.append("closure_gate passed requires all stages completed")
        if known_failure:
            errors.append("closure_gate passed despite unresolved P0/P1 or command failure")
    elif gate == "failed":
        if status not in {"completed", "partial"} or focused_status != "completed" or blind_status != "completed":
            errors.append("closure_gate failed requires completed focused and blind stages")
        if full_status not in {"completed", "not_run_gate_failed"} or not known_failure:
            errors.append("closure_gate failed is inconsistent with stage results")
    elif gate == "not_run":
        if status not in {"unavailable", "failed", "partial"} or not dependency_failed:
            errors.append("closure_gate not_run requires an unavailable or failed dependency")
        if full_status == "not_run_gate_failed":
            errors.append("closure_gate not_run cannot use not_run_gate_failed")
    if dependency_failed and gate != "not_run":
        errors.append("rereview: dependency failure requires closure_gate not_run")
    return errors


def sample_panel(
    root: Path, *, priority: str = "P0", finding_id: str = "F-001"
) -> tuple[Path, Path]:
    reviewer_text = "Candidate ID: C-001\n"
    for reviewer in REVIEWERS:
        (root / f"{reviewer}.md").write_text(reviewer_text, encoding="utf-8")
    (root / "verifier.md").write_text("complete\n", encoding="utf-8")
    prompt_hash = "a" * 64
    ledger = {
        "schema_version": "paper-review-ledger/v1",
        "requested_reviewers": 3,
        "completed_reviewers": REVIEWERS,
        "failed_reviewers": [],
        "reviewer_prompt_sha256": prompt_hash,
        "reviewer_runs": [
            {
                "reviewer": reviewer,
                "prompt_sha256": prompt_hash,
                "artifact": f"{reviewer}.md",
                "artifact_sha256": file_hash(root / f"{reviewer}.md"),
            }
            for reviewer in REVIEWERS
        ],
        "canonical_finding_ids": [finding_id],
        "strength_ids": ["S-001"],
        "venue_rule_ids": ["V-001"],
        "score_fields": ["overall"],
        "verifier": {
            "status": "completed",
            "artifact": "verifier.md",
            "artifact_sha256": file_hash(root / "verifier.md"),
            "finding_decisions": [{"id": finding_id, "verdict": "confirmed"}],
            "strength_decisions": [{"id": "S-001", "verdict": "confirmed"}],
            "venue_rule_decisions": [{"id": "V-001", "verdict": "confirmed"}],
            "score_decisions": [{"id": "overall", "verdict": "confirmed"}],
        },
        "rejected_finding_ids": [],
        "unverified_finding_ids": [],
        "findings": [{
            "id": finding_id,
            "revision_priority": priority,
            "dimension": "experiments",
            "severity": "major",
            "status": "missing_disclosure",
            "evidence_confidence": "high",
            "panel_support": "3/3",
            "support_level": "unanimous",
            "source_candidates": [
                {"reviewer": reviewer, "candidate_id": "C-001"} for reviewer in REVIEWERS
            ],
            "severity_votes": {"major": 3},
            "verifier_verdict": "confirmed",
            "affected_claim": "C-01",
            "evidence_anchors": ["main.tex:1"],
            "counter_evidence_checked": "Complete source",
            "issue": "Claim is too broad",
            "why_it_matters": "Evidence supports a narrower scope",
            "minimal_fix": "Narrow the claim",
        }],
    }
    ledger_path = root / "ledger.json"
    write_json(ledger_path, ledger)
    review_path = root / "review-source.md"
    priority_values = {
        item: [finding_id] if item == priority else [] for item in ("P0", "P1", "P2")
    }
    projection = "Priority projection: " + "; ".join(
        f"{item}=[{','.join(priority_values[item])}]" for item in ("P0", "P1", "P2")
    )
    sections = "".join(
        f"### {11 + index}. {item} — Revision tasks\n"
        + (f"- [{finding_id}] Fix the verified issue.\n" if priority_values[item] else "- None.\n")
        for index, item in enumerate(("P0", "P1", "P2"))
    )
    review_path.write_text(
        "第一层 第二层 第三层 Panel support Evidence confidence\n"
        "Review panel: requested=3; completed=3; failed=0\n"
        f"Reviewer prompt SHA-256: {prompt_hash}\n"
        "Verifier: completed; confirmed=1; revised=0; unverified=0; rejected=0\n"
        f"{projection}\n"
        f"{sections}",
        encoding="utf-8",
    )
    return review_path, ledger_path


def self_test() -> None:
    assert LOCATOR_RE.search("conference.sty:33-36")
    with tempfile.TemporaryDirectory() as temp_name:
        root = Path(temp_name)
        paper = root / "paper"
        paper.mkdir()
        (paper / "main.tex").write_text("Original claim.\n", encoding="utf-8")
        review, ledger = sample_panel(root)
        assert validate_review(review, ledger, root, require_bundle_fields=True) == []
        original_ledger_text = ledger.read_text("utf-8")
        duplicate_provenance = json.loads(original_ledger_text)
        duplicate_provenance["verifier"]["artifact"] = "R1.md"
        duplicate_provenance["verifier"]["artifact_sha256"] = file_hash(root / "R1.md")
        write_json(ledger, duplicate_provenance)
        assert any("must be distinct" in error for error in validate_review(
            review, ledger, root, require_bundle_fields=True
        ))
        ledger.write_text(original_ledger_text, encoding="utf-8")
        review_text = review.read_text("utf-8")
        bad_review = root / "bad-review.md"
        bad_review.write_text(
            review_text.replace(
                "Priority projection: P0=[F-001]; P1=[]; P2=[]",
                "Priority projection: P0=[]; P1=[F-001]; P2=[]",
            ),
            encoding="utf-8",
        )
        assert any("priority projection" in error for error in validate_review(
            bad_review, ledger, root, require_bundle_fields=True, report_mode="full"
        ))
        bad_review.write_text(
            review_text.replace("### 11.", "Priority projection: P0=[]; P1=[]; P2=[]\n### 11."),
            encoding="utf-8",
        )
        assert any("priority projection" in error for error in validate_review(
            bad_review, ledger, root, require_bundle_fields=True, report_mode="full"
        ))
        bad_review.write_text(
            review_text.replace("- [F-001]", "- [F-999]"), encoding="utf-8"
        )
        assert any("section IDs differ" in error for error in validate_review(
            bad_review, ledger, root, require_bundle_fields=True, report_mode="full"
        ))
        bad_review.write_text(
            review_text.replace("### 11.", "F-001 (P2)\n### 11."), encoding="utf-8"
        )
        assert any("annotation conflicts" in error for error in validate_review(
            bad_review, ledger, root, require_bundle_fields=True, report_mode="full"
        ))
        formal_review = root / "formal-review.md"
        formal_review.write_text(review_text.split("### 11.", 1)[0], encoding="utf-8")
        assert validate_review(
            formal_review,
            ledger,
            root,
            require_bundle_fields=True,
            report_mode="formal-review-only",
        ) == []
        spec = {
            "review_run_id": "RVW-TEST-001",
            "created_at": "2026-08-01T00:00:00Z",
            "mode": "full",
            "venue": {"name": "TestConf", "year": 2027, "track": "main", "search_cutoff": "2027-01-01"},
            "paper": {"root_name": "paper", "artifacts": [{
                "path": "main.tex", "sha256": file_hash(paper / "main.tex"), "role": "main_tex", "editable": True,
            }]},
            "allowed_commands": [],
        }
        spec_path = root / "spec.json"
        write_json(spec_path, spec)
        bundle = root / "bundle"
        assert finalize_bundle(paper, review, ledger, spec_path, bundle, root) == []
        assert validate_bundle(bundle, paper)[0] == []
        symlink_bundle = root / "symlink-bundle"
        symlink_bundle.mkdir()
        (symlink_bundle / "manifest.json").symlink_to(bundle / "manifest.json")
        shutil.copy2(bundle / "review.md", symlink_bundle / "review.md")
        shutil.copy2(bundle / "panel-ledger.json", symlink_bundle / "panel-ledger.json")
        assert any("symbolic" in error for error in validate_bundle(symlink_bundle, paper)[0])
        missing_mode = dict(spec)
        missing_mode.pop("mode")
        write_json(spec_path, missing_mode)
        assert any("mode must be" in error for error in finalize_bundle(
            paper, review, ledger, spec_path, root / "missing-mode-bundle", root
        ))
        (paper / "linked.tex").symlink_to(paper / "main.tex")
        linked_spec = dict(spec)
        linked_spec["paper"] = {"root_name": "paper", "artifacts": [{
            "path": "linked.tex", "sha256": file_hash(paper / "main.tex"), "role": "main_tex", "editable": True,
        }]}
        write_json(spec_path, linked_spec)
        assert any("symbolic path" in error for error in finalize_bundle(
            paper, review, ledger, spec_path, root / "linked-bundle", root
        ))
        write_json(spec_path, spec)

        revised = root / "revised"
        revised.mkdir()
        (revised / "main.tex").write_text("Narrow claim.\n", encoding="utf-8")
        repair = {
            "schema_version": "paper-review-repair/v1",
            "repair_run_id": "RPR-TEST-001",
            "source_review_run_id": "RVW-TEST-001",
            "source_manifest_sha256": file_hash(bundle / "manifest.json"),
            "command_results": [],
            "findings": [{
                "id": "F-001", "repair_status": "applied",
                "files": [{"path": "main.tex"}],
            }],
        }
        artifacts = root / "artifacts"
        artifacts.mkdir()
        rereview_dir = artifacts / "rereview"
        rereview_dir.mkdir()
        repair_path = rereview_dir / "repair-ledger.pre-rereview.json"
        write_json(repair_path, repair)
        changes_patch = artifacts / "changes.patch"
        changes_patch.write_text("--- a/main.tex\n+++ b/main.tex\n", encoding="utf-8")
        new_finding_errors: list[str] = []
        validate_new_finding({
            "id": "F-002",
            "revision_priority": "P0",
            "severity": "major",
            "status": "confirmed_error",
            "evidence_confidence": "low",
            "evidence_anchors": ["vague location"],
            "affected_claim": "C-02",
            "issue": "Bad result",
            "why_it_matters": "Changes the conclusion",
            "minimal_fix": "Correct it",
        }, "new finding", new_finding_errors)
        assert any("cannot have low" in item for item in new_finding_errors)
        assert any("resolvable locators" in item for item in new_finding_errors)
        assert any("missing dimension" in item for item in new_finding_errors)
        assert any("missing counter_evidence_checked" in item for item in new_finding_errors)
        final_root = rereview_dir / "final-src"
        final_root.mkdir(parents=True)
        final_review, final_ledger = sample_panel(
            final_root, priority="P2", finding_id="F-002"
        )
        final_spec = dict(spec)
        final_spec.update({
            "review_run_id": "RVW-TEST-002",
            "mode": "re-review",
            "parent_review_run_id": "RVW-TEST-001",
            "source_repair_run_id": "RPR-TEST-001",
            "paper": {"root_name": "paper", "artifacts": [{
                "path": "main.tex", "sha256": file_hash(revised / "main.tex"), "role": "main_tex", "editable": True,
            }]},
        })
        final_spec_path = root / "final-spec.json"
        write_json(final_spec_path, final_spec)
        final_bundle = rereview_dir / "final"
        assert finalize_bundle(revised, final_review, final_ledger, final_spec_path, final_bundle, final_root) == []
        wrapper = {
            "schema_version": "paper-rereview-result/v1",
            "repair_run_id": "RPR-TEST-001",
            "source_review_run_id": "RVW-TEST-001",
            "source_manifest_sha256": file_hash(bundle / "manifest.json"),
            "repair_ledger_sha256": file_hash(repair_path),
            "changes_patch_sha256": file_hash(changes_patch),
            "revised_materials": [{"path": "main.tex", "sha256": file_hash(revised / "main.tex")}],
            "rereview": {
                "status": "completed",
                "focused_closure": {"status": "completed", "findings": [{
                    "id": "F-001", "verdict": "resolved", "evidence_anchors": ["main.tex:1"], "reason": "Claim narrowed.",
                }]},
                "blind_scan": {
                    "status": "completed",
                    "matched_findings": [],
                    "new_findings": [],
                },
                "final_full_review": {"status": "completed", "artifact_dir": "rereview/final"},
                "closure_gate": "passed",
                "gate_reasons": [],
            },
        }
        result_path = rereview_dir / "rereview-result.json"
        write_json(result_path, wrapper)
        assert validate_rereview(result_path, bundle, revised, repair_path) == []

        gap_ledger = json.loads((final_bundle / "panel-ledger.json").read_text("utf-8"))
        gap_ledger["canonical_finding_ids"] = ["F-003"]
        gap_ledger["verifier"]["finding_decisions"][0]["id"] = "F-003"
        gap_ledger["findings"][0]["id"] = "F-003"
        write_json(final_bundle / "panel-ledger.json", gap_ledger)
        (final_bundle / "review.md").write_text(
            (final_bundle / "review.md").read_text("utf-8").replace("F-002", "F-003"),
            encoding="utf-8",
        )
        gap_manifest = json.loads((final_bundle / "manifest.json").read_text("utf-8"))
        gap_manifest["review"]["sha256"] = file_hash(final_bundle / "review.md")
        gap_manifest["ledger"]["sha256"] = file_hash(final_bundle / "panel-ledger.json")
        write_json(final_bundle / "manifest.json", gap_manifest)
        assert any("Stage-C-only" in error for error in validate_rereview(
            result_path, bundle, revised, repair_path
        ))

        blind_match = {
            "id": "F-001",
            "evidence_anchors": ["main.tex:1"],
            "reason": "The blind scan independently reproduced the old root cause.",
        }
        wrapper["rereview"]["blind_scan"]["matched_findings"] = [blind_match]
        wrapper["rereview"]["final_full_review"] = {"status": "not_run_gate_failed"}
        wrapper["rereview"]["closure_gate"] = "failed"
        wrapper["rereview"]["gate_reasons"] = ["Stage B reproduced P0 finding F-001."]
        write_json(result_path, wrapper)
        assert validate_rereview(result_path, bundle, revised, repair_path) == []
        wrapper["rereview"]["blind_scan"]["matched_findings"] = [blind_match, blind_match]
        write_json(result_path, wrapper)
        assert any("duplicate id" in error for error in validate_rereview(
            result_path, bundle, revised, repair_path
        ))
        wrapper["rereview"]["blind_scan"]["matched_findings"] = [blind_match]
        wrapper["changes_patch_sha256"] = "0" * 64
        write_json(result_path, wrapper)
        assert any("changes_patch_sha256" in error for error in validate_rereview(result_path, bundle, revised, repair_path))
        wrapper["changes_patch_sha256"] = file_hash(changes_patch)
        wrapper["rereview"] = {
            "status": "failed",
            "focused_closure": {"status": "failed", "findings": []},
            "blind_scan": {
                "status": "unavailable",
                "matched_findings": [],
                "new_findings": [],
            },
            "final_full_review": {"status": "unavailable"},
            "closure_gate": "not_run",
            "gate_reasons": ["Reverse patch reconstruction did not match the prior manifest."],
        }
        write_json(result_path, wrapper)
        assert validate_rereview(result_path, bundle, revised, repair_path) == []

        stale_output = root / "stale-bundle"
        (paper / "main.tex").write_text("Changed during review.\n", encoding="utf-8")
        assert any("stale" in error for error in finalize_bundle(paper, review, ledger, spec_path, stale_output, root))
        bad_spec = dict(spec)
        bad_spec["paper"] = {"root_name": "paper", "artifacts": [{
            "path": "../escape.tex", "sha256": "0" * 64, "role": "main_tex", "editable": True,
        }]}
        write_json(spec_path, bad_spec)
        assert any("relative POSIX" in error for error in finalize_bundle(paper, review, ledger, spec_path, root / "escape-bundle", root))


def result(errors: list[str], **extra: object) -> int:
    print(json.dumps({"passed": not errors, "errors": errors, **extra}, indent=2))
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--review", type=Path, help="legacy validate-review interface")
    parser.add_argument("--ledger", type=Path, help="legacy validate-review interface")
    parser.add_argument("--artifact-root", type=Path, help="legacy artifact root")
    subparsers = parser.add_subparsers(dest="command")

    validate_parser = subparsers.add_parser("validate-review")
    validate_parser.add_argument("--review", type=Path, required=True)
    validate_parser.add_argument("--ledger", type=Path, required=True)
    validate_parser.add_argument("--artifact-root", type=Path)

    bundle_parser = subparsers.add_parser("validate-bundle")
    bundle_parser.add_argument("--bundle", type=Path, required=True)
    bundle_parser.add_argument("--paper-root", type=Path, required=True)

    finalize_parser = subparsers.add_parser("finalize-bundle")
    finalize_parser.add_argument("--paper-root", type=Path, required=True)
    finalize_parser.add_argument("--review", type=Path, required=True)
    finalize_parser.add_argument("--ledger", type=Path, required=True)
    finalize_parser.add_argument("--spec", type=Path, required=True)
    finalize_parser.add_argument("--output", type=Path, required=True)
    finalize_parser.add_argument("--artifact-root", type=Path)

    rereview_parser = subparsers.add_parser("validate-rereview")
    rereview_parser.add_argument("--result", type=Path, required=True)
    rereview_parser.add_argument("--prior-bundle", type=Path, required=True)
    rereview_parser.add_argument("--revised-paper-root", type=Path, required=True)
    rereview_parser.add_argument("--repair-ledger", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        print("self-test passed")
        return 0
    if args.command == "validate-review":
        return result(validate_review(args.review, args.ledger, args.artifact_root))
    if args.command == "validate-bundle":
        errors, _, _ = validate_bundle(args.bundle, args.paper_root)
        return result(errors)
    if args.command == "finalize-bundle":
        errors = finalize_bundle(
            args.paper_root, args.review, args.ledger, args.spec, args.output, args.artifact_root
        )
        return result(errors, output=str(args.output) if not errors else None)
    if args.command == "validate-rereview":
        return result(validate_rereview(
            args.result, args.prior_bundle, args.revised_paper_root, args.repair_ledger
        ))
    if args.review and args.ledger:
        return result(validate_review(args.review, args.ledger, args.artifact_root))
    parser.error("select a subcommand, --self-test, or legacy --review/--ledger")
    return 2


if __name__ == "__main__":
    sys.exit(main())
