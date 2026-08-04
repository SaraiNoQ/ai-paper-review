#!/usr/bin/env python3
"""Validate repair handoffs, merge re-review results, and resolve command requests."""

from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any


HEX_RE = re.compile(r"[0-9a-f]{64}")
FINDING_RE = re.compile(r"F-(\d{3})")
PLAN_RE = re.compile(r"EXP-(\d{3})")
HUNK_RE = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
PRIORITIES = {"P0", "P1", "P2"}
VERIFIER_VERDICTS = {"confirmed", "revised"}
ALL_VERIFIER_VERDICTS = VERIFIER_VERDICTS | {"unverified", "rejected"}
SEVERITIES = {"fatal", "major", "moderate", "minor"}
FINDING_STATUSES = {
    "confirmed_error",
    "unsupported_or_overstated_claim",
    "missing_disclosure",
    "external_novelty_risk",
    "unverified_missing_material",
}
EVIDENCE_CONFIDENCE = {"high", "medium", "low"}
REVIEWERS = ["R1", "R2", "R3"]
SUPPORT_LEVELS = {1: "isolated", 2: "majority", 3: "unanimous"}
LOCATOR_RE = re.compile(
    r"(PDF\s+pp?\.|§|Section|Figure|Table|Eq\.|Algorithm|"
    r"(?:^|[\s(])[^:\s()]+:\d+(?:-\d+)?(?:$|[\s,;)])|https?://)",
    re.IGNORECASE,
)
MARKDOWN_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
INLINE_PRIORITY_RE = re.compile(
    r"\b(F-\d{3})\s*(?:\(\s*(P[012])\s*\)|=\s*(P[012]))"
)
REPAIR_STATUSES = {
    "applied",
    "partially_applied",
    "blocked_experiment",
    "blocked_evidence",
    "not_applicable",
}
CLOSURE_VERDICTS = {
    "resolved",
    "partially_resolved",
    "unresolved",
    "unverifiable",
}
REREVIEW_STATUSES = {"completed", "unavailable", "failed", "partial"}
FULL_REVIEW_STATUSES = {"completed", "not_run_gate_failed", "unavailable", "failed"}
COMMAND_KINDS = {"build", "test", "static_check"}
COMMAND_STATUSES = {"passed", "failed", "not_run"}
GATES = {"passed", "failed", "not_run"}
ISOLATION = {"git_worktree", "manifest_copy"}
SHELLS = {"sh", "bash", "zsh", "fish", "pwsh", "powershell", "cmd", "cmd.exe"}
INLINE_INTERPRETERS = {"python", "python3", "node", "ruby", "perl"}
EXPERIMENT_FIELDS = {
    "id",
    "finding_ids",
    "objective",
    "hypothesis",
    "datasets",
    "baselines",
    "controls",
    "metrics",
    "seeds_and_statistics",
    "minimum_design",
    "expected_artifacts",
    "paper_update_rule",
    "blocking_reason",
}
EXPERIMENT_RESULT_FIELDS = {
    "result",
    "results",
    "observed_result",
    "observed_results",
    "measured_result",
    "measured_results",
    "actual_result",
    "actual_results",
    "result_values",
    "observed_values",
    "measured_values",
    "scores",
    "p_values",
}


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_hash(path: Path) -> str:
    return file_hash(path)


def tree_state(root: Path) -> dict[str, tuple[str, str]]:
    # ponytail: full-tree hashing favors integrity; replace with a trusted Git
    # diff receipt only if large repositories make this measurably expensive.
    state: dict[str, tuple[str, str]] = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if ".git" in relative.parts:
            continue
        key = relative.as_posix()
        if path.is_symlink():
            state[key] = ("symlink", str(path.readlink()))
        elif path.is_file():
            state[key] = ("file", file_hash(path))
    return state


def read_json(path: Path, label: str, errors: list[str]) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"{label}: cannot read valid UTF-8 JSON: {exc}")
        return None
    if not isinstance(value, dict):
        errors.append(f"{label}: top level must be an object")
        return None
    return value


def safe_path(root: Path, value: object, label: str, errors: list[str]) -> Path | None:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        errors.append(f"{label}: must be a non-empty relative path")
        return None
    candidate_rel = Path(value)
    if "\\" in value or candidate_rel.as_posix() != value:
        errors.append(f"{label}: must be a normalized POSIX path")
        return None
    if ".." in candidate_rel.parts:
        errors.append(f"{label}: path traversal is not allowed")
        return None
    unresolved = root / candidate_rel
    current = root
    for part in candidate_rel.parts:
        current /= part
        if current.is_symlink():
            errors.append(f"{label}: symbolic links are not allowed")
            return None
    candidate = unresolved.resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        errors.append(f"{label}: escapes its declared root")
        return None
    return candidate


def patch_paths(text: str, errors: list[str]) -> set[str]:
    lines = text.splitlines()
    paths: set[str] = set()
    candidates: list[tuple[str, str]] = []
    for line in lines:
        if not line.startswith("diff --git "):
            continue
        try:
            fields = shlex.split(line)
        except ValueError:
            errors.append("changes.patch: malformed diff --git header")
            continue
        if len(fields) != 4:
            errors.append("changes.patch: malformed diff --git header")
            continue
        candidates.append((fields[2], fields[3]))
    for index in range(len(lines) - 1):
        if not lines[index].startswith("--- ") or not lines[index + 1].startswith("+++ "):
            continue
        candidates.append(
            (
                lines[index][4:].split("\t", 1)[0],
                lines[index + 1][4:].split("\t", 1)[0],
            )
        )
    for old_value, new_value in candidates:
        pair: list[str] = []
        for value in (old_value, new_value):
            if value == "/dev/null":
                continue
            if value.startswith(("a/", "b/")):
                value = value[2:]
            candidate = Path(value)
            if (
                not value
                or candidate.is_absolute()
                or ".." in candidate.parts
                or "\\" in value
                or candidate.as_posix() != value
            ):
                errors.append(f"changes.patch: invalid path {value!r}")
                continue
            pair.append(value)
            paths.add(value)
        if len(set(pair)) > 1:
            errors.append(f"changes.patch: old/new paths differ: {pair}")
    return paths


def canonical_patch(
    original_root: Path,
    source_root: Path,
    paths: set[str],
    errors: list[str],
) -> str | None:
    chunks: list[str] = []
    for value in sorted(paths):
        original_path = original_root / value
        repaired_path = source_root / value
        try:
            before = original_path.read_bytes().decode("utf-8") if original_path.is_file() else ""
            after = repaired_path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"changes.patch: {value} must be readable UTF-8 text: {exc}")
            return None
        chunks.extend(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"a/{value}" if original_path.is_file() else "/dev/null",
                tofile=f"b/{value}",
            )
        )
    return "".join(chunks)


def apply_unified_patch(
    text: str,
    original_root: Path,
    errors: list[str],
) -> dict[str, bytes]:
    lines = text.splitlines(keepends=True)
    patched: dict[str, bytes] = {}
    index = 0
    metadata = (
        "diff --git ",
        "index ",
        "new file mode ",
        "deleted file mode ",
        "old mode ",
        "new mode ",
        "similarity index ",
        "rename from ",
        "rename to ",
    )

    while index < len(lines):
        if lines[index].startswith(metadata) or not lines[index].strip():
            index += 1
            continue
        if not (
            lines[index].startswith("--- ")
            and index + 1 < len(lines)
            and lines[index + 1].startswith("+++ ")
        ):
            errors.append(f"changes.patch: unexpected content at line {index + 1}")
            return patched

        raw_paths = [
            lines[index][4:].rstrip("\r\n").split("\t", 1)[0],
            lines[index + 1][4:].rstrip("\r\n").split("\t", 1)[0],
        ]
        normalized: list[str] = []
        for value in raw_paths:
            if value == "/dev/null":
                continue
            normalized.append(value[2:] if value.startswith(("a/", "b/")) else value)
        if not normalized or len(set(normalized)) != 1:
            errors.append(f"changes.patch: invalid old/new file pair {raw_paths}")
            return patched
        path = normalized[0]
        candidate = Path(path)
        if (
            candidate.is_absolute()
            or ".." in candidate.parts
            or "\\" in path
            or candidate.as_posix() != path
        ):
            errors.append(f"changes.patch: invalid path {path!r}")
            return patched
        if path in patched:
            errors.append(f"changes.patch: duplicate file diff {path}")
            return patched

        original_path = original_root / path
        try:
            original_bytes = original_path.read_bytes() if raw_paths[0] != "/dev/null" else b""
            original = original_bytes.decode("utf-8").splitlines(keepends=True)
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"changes.patch: {path} must be readable UTF-8 text: {exc}")
            return patched

        output: list[str] = []
        old_cursor = 0
        saw_hunk = False
        index += 2
        while index < len(lines) and lines[index].startswith("@@ "):
            match = HUNK_RE.match(lines[index].rstrip("\r\n"))
            if match is None:
                errors.append(f"changes.patch: malformed hunk header at line {index + 1}")
                return patched
            saw_hunk = True
            old_start, old_count, new_start, new_count = (
                int(match.group(1)),
                int(match.group(2) or 1),
                int(match.group(3)),
                int(match.group(4) or 1),
            )
            old_target = old_start - 1 if old_count else old_start
            new_target = new_start - 1 if new_count else new_start
            if old_target < old_cursor or old_target > len(original):
                errors.append(f"changes.patch: invalid source position for {path}")
                return patched
            output.extend(original[old_cursor:old_target])
            old_cursor = old_target
            if len(output) != new_target:
                errors.append(f"changes.patch: invalid repaired position for {path}")
                return patched

            old_seen = new_seen = 0
            index += 1
            while old_seen < old_count or new_seen < new_count:
                if index >= len(lines) or not lines[index] or lines[index][0] not in " +-":
                    errors.append(f"changes.patch: incomplete hunk for {path}")
                    return patched
                prefix = lines[index][0]
                payload = lines[index][1:]
                has_no_newline = (
                    index + 1 < len(lines)
                    and lines[index + 1].startswith("\\ No newline at end of file")
                )
                if has_no_newline:
                    payload = payload.removesuffix("\n").removesuffix("\r")

                if prefix in " -":
                    old_seen += 1
                    if old_cursor >= len(original) or original[old_cursor] != payload:
                        errors.append(f"changes.patch: source text mismatch for {path}")
                        return patched
                    old_cursor += 1
                if prefix in " +":
                    new_seen += 1
                    output.append(payload)
                if old_seen > old_count or new_seen > new_count:
                    errors.append(f"changes.patch: hunk counts exceeded for {path}")
                    return patched
                index += 2 if has_no_newline else 1

        if not saw_hunk:
            errors.append(f"changes.patch: {path} has no content hunk")
            return patched
        output.extend(original[old_cursor:])
        patched[path] = "".join(output).encode("utf-8")

    return patched


def result_field_paths(value: object, prefix: str = "") -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, nested in value.items():
            current = f"{prefix}.{key}" if prefix else str(key)
            normalized = str(key).lower()
            if (
                normalized in EXPERIMENT_RESULT_FIELDS
                or normalized.startswith(("observed_", "measured_", "actual_", "achieved_"))
                or normalized.endswith(("_result", "_results"))
            ):
                found.add(current)
            found.update(result_field_paths(nested, current))
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            found.update(result_field_paths(nested, f"{prefix}[{index}]"))
    return found


def require_file(
    root: Path,
    value: object,
    expected_hash: object,
    label: str,
    errors: list[str],
) -> Path | None:
    path = safe_path(root, value, label, errors)
    if path is None:
        return None
    if not path.is_file():
        errors.append(f"{label}: file does not exist")
        return None
    if not isinstance(expected_hash, str) or not HEX_RE.fullmatch(expected_hash):
        errors.append(f"{label}: invalid sha256")
    elif file_hash(path) != expected_hash:
        errors.append(f"{label}: sha256 mismatch")
    return path


def nonempty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def iso_date(value: object) -> bool:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def iso_datetime(value: object) -> bool:
    if not nonempty_string(value):
        return False
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def string_list(value: object, *, allow_empty: bool = True) -> bool:
    return (
        isinstance(value, list)
        and (allow_empty or bool(value))
        and all(nonempty_string(item) for item in value)
    )


def relative_posix(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        return False
    pure = PurePosixPath(value)
    return str(pure) == value and bool(pure.parts) and not pure.is_absolute() and all(
        part not in {"", ".", ".."} for part in pure.parts
    )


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
        if not nonempty_string(item_id):
            errors.append(f"verifier.{field} contains an invalid id")
            continue
        if item_id in decisions:
            errors.append(f"verifier.{field} duplicates {item_id}")
        if verdict not in ALL_VERIFIER_VERDICTS:
            errors.append(f"verifier.{field} has invalid verdict for {item_id}")
        decisions[str(item_id)] = str(verdict)
    if set(decisions) != set(expected_ids):
        errors.append(
            f"verifier.{field} IDs differ: expected={sorted(expected_ids)} "
            f"actual={sorted(decisions)}"
        )
    return decisions


def validate_panel_data(review: str, ledger: dict[str, Any], report_mode: object) -> list[str]:
    """Validate the repair-ready, non-artifact portion of the reviewer v1 ledger."""
    errors: list[str] = []
    if ledger.get("schema_version") != "paper-review-ledger/v1":
        errors.append("panel-ledger.json: unsupported schema_version")
    if ledger.get("requested_reviewers") != 3:
        errors.append("requested_reviewers must equal 3")
    if ledger.get("completed_reviewers") != REVIEWERS:
        errors.append("completed_reviewers must equal [R1, R2, R3]")
    if ledger.get("failed_reviewers") != []:
        errors.append("failed_reviewers must be explicitly empty")

    prompt_hash = ledger.get("reviewer_prompt_sha256")
    if not isinstance(prompt_hash, str) or not HEX_RE.fullmatch(prompt_hash):
        errors.append("reviewer_prompt_sha256 must be 64 lowercase hex characters")

    provenance_paths: list[str] = []
    reviewer_runs = ledger.get("reviewer_runs")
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
            artifact = run.get("artifact")
            if relative_posix(artifact):
                provenance_paths.append(str(artifact))
            else:
                errors.append(f"{reviewer}: artifact must be a relative POSIX path")
            artifact_hash = run.get("artifact_sha256")
            if not isinstance(artifact_hash, str) or not HEX_RE.fullmatch(artifact_hash):
                errors.append(f"{reviewer}: invalid artifact hash")

    verifier = ledger.get("verifier")
    if not isinstance(verifier, dict):
        return errors + ["verifier must be an object"]
    if verifier.get("status") != "completed":
        errors.append("verifier.status must be completed")
    verifier_artifact = verifier.get("artifact")
    if relative_posix(verifier_artifact):
        provenance_paths.append(str(verifier_artifact))
    else:
        errors.append("verifier artifact must be a relative POSIX path")
    verifier_hash = verifier.get("artifact_sha256")
    if not isinstance(verifier_hash, str) or not HEX_RE.fullmatch(verifier_hash):
        errors.append("verifier artifact hash must be 64 lowercase hex characters")
    if len(provenance_paths) != 4 or len(set(provenance_paths)) != 4:
        errors.append("R1, R2, R3, and verifier provenance artifact paths must be distinct")

    canonical_ids = ledger.get("canonical_finding_ids")
    if (
        not isinstance(canonical_ids, list)
        or any(not isinstance(item, str) or not FINDING_RE.fullmatch(item) for item in canonical_ids)
        or len(canonical_ids) != len(set(canonical_ids))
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
            or any(not nonempty_string(item) for item in expected)
            or len(expected) != len(set(expected))
        ):
            errors.append(f"{source_field} must contain unique non-empty strings")
            expected = []
        exact_decisions(verifier, decision_field, expected, errors)

    rejected = {item for item, verdict in finding_decisions.items() if verdict == "rejected"}
    unverified = {item for item, verdict in finding_decisions.items() if verdict == "unverified"}
    rejected_rows = ledger.get("rejected_finding_ids")
    if not string_list(rejected_rows) or len(rejected_rows) != len(set(rejected_rows)):
        errors.append("rejected_finding_ids must contain unique non-empty strings")
        rejected_rows = []
    unverified_rows = ledger.get("unverified_finding_ids")
    if not string_list(unverified_rows) or len(unverified_rows) != len(set(unverified_rows)):
        errors.append("unverified_finding_ids must contain unique non-empty strings")
        unverified_rows = []
    if set(rejected_rows) != rejected:
        errors.append("rejected_finding_ids differs from verifier decisions")
    if set(unverified_rows) != unverified:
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
        if verdict not in VERIFIER_VERDICTS or finding.get("verifier_verdict") != verdict:
            errors.append(f"{finding_id}: retained finding lacks matching accepted verdict")
        if finding.get("revision_priority") not in PRIORITIES:
            errors.append(f"{finding_id}: invalid or missing revision_priority")
        if finding.get("severity") not in SEVERITIES:
            errors.append(f"{finding_id}: invalid severity")
        if finding.get("status") not in FINDING_STATUSES:
            errors.append(f"{finding_id}: invalid status")
        confidence = finding.get("evidence_confidence")
        if confidence not in EVIDENCE_CONFIDENCE:
            errors.append(f"{finding_id}: invalid evidence confidence")
        if finding.get("severity") in {"fatal", "major"} and confidence == "low":
            errors.append(f"{finding_id}: Fatal/Major cannot have low evidence confidence")

        sources = finding.get("source_candidates")
        source_reviewers: set[str] = set()
        pairs: set[tuple[str, str]] = set()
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
            if not nonempty_string(finding.get(field)):
                errors.append(f"{finding_id}: missing {field}")
        if finding_id not in review:
            errors.append(f"{finding_id}: absent from final review")

    expected_retained = {
        item for item, verdict in finding_decisions.items() if verdict in VERIFIER_VERDICTS
    }
    if retained_ids != expected_retained:
        errors.append("retained finding IDs differ from verifier decisions")
    for removed_id in rejected | unverified:
        if removed_id in review:
            errors.append(f"{removed_id}: removed finding remains in author-facing review")

    priorities = {
        priority: sorted(
            (
                finding["id"]
                for finding in findings
                if isinstance(finding, dict)
                and FINDING_RE.fullmatch(str(finding.get("id", "")))
                and finding.get("revision_priority") == priority
            ),
            key=lambda value: int(FINDING_RE.fullmatch(value).group(1)),
        )
        for priority in ("P0", "P1", "P2")
    }
    expected_projection = "Priority projection: " + "; ".join(
        f"{priority}=[{','.join(priorities[priority])}]"
        for priority in ("P0", "P1", "P2")
    )
    projection_lines = [
        line for line in review.splitlines() if line.startswith("Priority projection:")
    ]
    if projection_lines != [expected_projection]:
        errors.append(
            "final review priority projection differs from ledger; "
            f"expected={expected_projection!r}"
        )

    ledger_priorities = {
        finding_id: priority
        for priority, finding_ids in priorities.items()
        for finding_id in finding_ids
    }
    for match in INLINE_PRIORITY_RE.finditer(review):
        finding_id = match.group(1)
        stated = match.group(2) or match.group(3)
        if finding_id not in ledger_priorities:
            errors.append(f"final review priority annotation references unknown {finding_id}")
        elif stated != ledger_priorities[finding_id]:
            errors.append(
                f"final review priority annotation conflicts for {finding_id}: "
                f"ledger={ledger_priorities[finding_id]} report={stated}"
            )

    if report_mode in {"full", "offline", "re-review"}:
        headings = list(MARKDOWN_HEADING_RE.finditer(review))
        priority_sections: dict[str, set[str]] = {}
        for index, heading in enumerate(headings):
            title_match = re.match(
                r"^(?:\d+\.\s*)?(P[012])(?:\s|—|-|:|$)", heading.group(2)
            )
            if title_match is None:
                continue
            priority = title_match.group(1)
            if priority in priority_sections:
                errors.append(f"final review has multiple {priority} markdown sections")
                continue
            level = len(heading.group(1))
            end = len(review)
            for later in headings[index + 1:]:
                if len(later.group(1)) <= level:
                    end = later.start()
                    break
            priority_sections[priority] = set(re.findall(r"F-\d{3}", review[heading.end():end]))
        for priority in ("P0", "P1", "P2"):
            expected_ids = set(priorities[priority])
            if priority not in priority_sections:
                errors.append(f"final review missing independent {priority} markdown section")
            elif priority_sections[priority] != expected_ids:
                errors.append(
                    f"final review {priority} section IDs differ from ledger: "
                    f"expected={sorted(expected_ids)} actual={sorted(priority_sections[priority])}"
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
    counts = {verdict: list(finding_decisions.values()).count(verdict) for verdict in ALL_VERIFIER_VERDICTS}
    for verdict, count in counts.items():
        if not re.search(rf"{verdict}\s*=\s*{count}\b", review, re.I):
            errors.append(f"final review lacks exact {verdict}={count} count")
    return errors


def validate_new_finding(finding: object, label: str, errors: list[str]) -> str | None:
    if not isinstance(finding, dict):
        errors.append(f"{label}: must be an object")
        return None
    finding_id = finding.get("id")
    if not isinstance(finding_id, str) or not FINDING_RE.fullmatch(finding_id):
        errors.append(f"{label}: invalid id")
        return None
    if finding.get("revision_priority") not in PRIORITIES:
        errors.append(f"{finding_id}: invalid new finding priority")
    if finding.get("severity") not in SEVERITIES:
        errors.append(f"{finding_id}: invalid new finding severity")
    if finding.get("status") not in FINDING_STATUSES:
        errors.append(f"{finding_id}: invalid new finding status")
    if finding.get("evidence_confidence") not in EVIDENCE_CONFIDENCE:
        errors.append(f"{finding_id}: invalid new finding evidence_confidence")
    if finding.get("severity") in {"fatal", "major"} and finding.get("evidence_confidence") == "low":
        errors.append(f"{finding_id}: Fatal/Major new finding cannot have low evidence confidence")
    anchors = finding.get("evidence_anchors")
    if (
        not isinstance(anchors, list)
        or not anchors
        or any(not isinstance(anchor, str) or not LOCATOR_RE.search(anchor) for anchor in anchors)
    ):
        errors.append(f"{finding_id}: new finding evidence_anchors lack resolvable locator syntax")
    for field in (
        "dimension",
        "affected_claim",
        "counter_evidence_checked",
        "issue",
        "why_it_matters",
        "minimal_fix",
    ):
        if not nonempty_string(finding.get(field)):
            errors.append(f"{finding_id}: missing new finding {field}")
    return finding_id


def validate_command(command: object, label: str, errors: list[str]) -> str | None:
    if not isinstance(command, dict):
        errors.append(f"{label}: must be an object")
        return None
    command_id = command.get("id")
    if not nonempty_string(command_id):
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
    if not nonempty_string(command.get("cwd")):
        errors.append(f"{command_id}: cwd must be a relative path")
    timeout = command.get("timeout_seconds", 300)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 3600:
        errors.append(f"{command_id}: timeout_seconds must be an integer from 1 to 3600")
    return str(command_id)


def validate_bundle(bundle: Path, paper_root: Path, *, check_paper_hashes: bool = True) -> tuple[list[str], dict[str, Any] | None, dict[str, Any] | None]:
    errors: list[str] = []
    manifest_path = bundle / "manifest.json"
    ledger_path = bundle / "panel-ledger.json"
    review_path = bundle / "review.md"
    if bundle.is_symlink() or paper_root.is_symlink():
        errors.append("review bundle and paper roots must not be symbolic links")
        return errors, None, None
    if not bundle.is_dir():
        errors.append("review bundle directory does not exist")
        return errors, None, None
    expected_names = {"manifest.json", "review.md", "panel-ledger.json"}
    actual_names = {path.name for path in bundle.iterdir()}
    if actual_names != expected_names:
        errors.append(
            f"review bundle must contain exactly {sorted(expected_names)}; "
            f"actual={sorted(actual_names)}"
        )
    symlinked_controls = [path.name for path in (manifest_path, ledger_path, review_path) if path.is_symlink()]
    if symlinked_controls:
        errors.append(f"review bundle control files must not be symbolic links: {sorted(symlinked_controls)}")
        return errors, None, None
    manifest = read_json(manifest_path, "manifest.json", errors)
    ledger = read_json(ledger_path, "panel-ledger.json", errors)
    try:
        review = review_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        errors.append(f"review.md: cannot read UTF-8 text: {exc}")
        review = ""
    if manifest is None or ledger is None:
        return errors, manifest, ledger

    if manifest.get("schema_version") != "paper-review-bundle/v1":
        errors.append("manifest.json: unsupported schema_version")
    if not nonempty_string(manifest.get("review_run_id")):
        errors.append("manifest.json: review_run_id must be non-empty")
    if not iso_datetime(manifest.get("created_at")):
        errors.append("manifest.json: created_at must be a timezone-aware ISO-8601 timestamp")
    mode = manifest.get("mode")
    if mode not in {"full", "formal-review-only", "offline", "re-review"}:
        errors.append(
            "manifest.json: mode must be full, formal-review-only, offline, or re-review"
        )
    if mode == "re-review":
        for field in ("parent_review_run_id", "source_repair_run_id"):
            if not nonempty_string(manifest.get(field)):
                errors.append(f"manifest.json: re-review requires {field}")
        if manifest.get("parent_review_run_id") == manifest.get("review_run_id"):
            errors.append("manifest.json: re-review must use a new review_run_id")

    venue = manifest.get("venue")
    if not isinstance(venue, dict):
        errors.append("manifest.json: venue must be an object")
    else:
        if not nonempty_string(venue.get("name")):
            errors.append("manifest.json: venue.name must be non-empty")
        year = venue.get("year")
        if not isinstance(year, int) or isinstance(year, bool) or year < 2000:
            errors.append("manifest.json: venue.year must be an integer from 2000")
        if not nonempty_string(venue.get("track")):
            errors.append("manifest.json: venue.track must be non-empty")
        if not iso_date(venue.get("search_cutoff")):
            errors.append("manifest.json: venue.search_cutoff must be a valid YYYY-MM-DD date")

    review_meta = manifest.get("review")
    ledger_meta = manifest.get("ledger")
    if not isinstance(review_meta, dict):
        errors.append("manifest.json: review must be an object")
    else:
        require_file(bundle, review_meta.get("path"), review_meta.get("sha256"), "review", errors)
        if review_meta.get("path") != "review.md":
            errors.append("manifest.json: review.path must be review.md")
    if not isinstance(ledger_meta, dict):
        errors.append("manifest.json: ledger must be an object")
    else:
        require_file(bundle, ledger_meta.get("path"), ledger_meta.get("sha256"), "ledger", errors)
        if ledger_meta.get("path") != "panel-ledger.json":
            errors.append("manifest.json: ledger.path must be panel-ledger.json")
    if not review_path.is_file():
        errors.append("review.md: required file is missing")

    paper = manifest.get("paper")
    artifacts = paper.get("artifacts") if isinstance(paper, dict) else None
    if not isinstance(paper, dict) or not nonempty_string(paper.get("root_name")):
        errors.append("manifest.json: paper.root_name must be non-empty")
    if not isinstance(artifacts, list) or not artifacts:
        errors.append("manifest.json: paper.artifacts must be a non-empty list")
        artifacts = []
    artifact_paths: set[str] = set()
    for index, artifact in enumerate(artifacts):
        label = f"paper.artifacts[{index}]"
        if not isinstance(artifact, dict):
            errors.append(f"{label}: must be an object")
            continue
        value = artifact.get("path")
        if isinstance(value, str) and value in artifact_paths:
            errors.append(f"{label}: duplicate artifact path {value}")
        elif isinstance(value, str):
            artifact_paths.add(value)
        if not nonempty_string(artifact.get("role")):
            errors.append(f"{label}: role must be non-empty")
        if not isinstance(artifact.get("editable"), bool):
            errors.append(f"{label}: editable must be boolean")
        path = safe_path(paper_root, value, label, errors)
        expected_hash = artifact.get("sha256")
        if not isinstance(expected_hash, str) or not HEX_RE.fullmatch(expected_hash):
            errors.append(f"{label}: invalid sha256")
        if check_paper_hashes and path is not None:
            if not path.is_file():
                errors.append(f"{label}: source file does not exist")
            elif isinstance(expected_hash, str) and HEX_RE.fullmatch(expected_hash) and file_hash(path) != expected_hash:
                errors.append(f"{label}: source sha256 mismatch; review bundle is stale")

    errors.extend(validate_panel_data(review, ledger, mode))

    commands = manifest.get("allowed_commands", [])
    if not isinstance(commands, list):
        errors.append("manifest.json: allowed_commands must be a list")
        commands = []
    command_ids: set[str] = set()
    for index, command in enumerate(commands):
        command_id = validate_command(command, f"allowed_commands[{index}]", errors)
        if command_id in command_ids:
            errors.append(f"manifest.json: duplicate command id {command_id}")
        elif command_id:
            command_ids.add(command_id)
        if isinstance(command, dict):
            cwd = safe_path(paper_root, command.get("cwd"), f"{command_id}.cwd", errors)
            if cwd is not None and check_paper_hashes and not cwd.is_dir():
                errors.append(f"{command_id}: cwd does not exist")

    return errors, manifest, ledger


def validate_experiment_plans(
    path: Path,
    repair_findings: dict[str, dict[str, Any]],
    repair_run_id: object,
    errors: list[str],
) -> tuple[set[str], dict[str, set[str]]]:
    payload = read_json(path, "experiment-plans.json", errors)
    if payload is None:
        return set(), {}
    if payload.get("schema_version") != "paper-experiment-handoff/v1":
        errors.append("experiment-plans.json: unsupported schema_version")
    if payload.get("repair_run_id") != repair_run_id:
        errors.append("experiment-plans.json: repair_run_id mismatch")
    plans = payload.get("plans")
    if not isinstance(plans, list):
        errors.append("experiment-plans.json: plans must be a list")
        return set(), {}
    plan_ids: set[str] = set()
    plan_findings: dict[str, set[str]] = {}
    for index, plan in enumerate(plans):
        label = f"plans[{index}]"
        if not isinstance(plan, dict):
            errors.append(f"{label}: must be an object")
            continue
        missing = EXPERIMENT_FIELDS - set(plan)
        if missing:
            errors.append(f"{label}: missing fields {sorted(missing)}")
        unexpected = set(plan) - EXPERIMENT_FIELDS
        if unexpected:
            errors.append(f"{label}: unexpected fields {sorted(unexpected)}")
        forbidden = result_field_paths(plan)
        if forbidden:
            errors.append(f"{label}: result-bearing fields are forbidden: {sorted(forbidden)}")
        plan_id = plan.get("id")
        if not isinstance(plan_id, str) or not PLAN_RE.fullmatch(plan_id):
            errors.append(f"{label}: invalid plan id")
            continue
        if plan_id in plan_ids:
            errors.append(f"experiment-plans.json: duplicate plan id {plan_id}")
        plan_ids.add(plan_id)
        finding_ids = plan.get("finding_ids")
        if not string_list(finding_ids, allow_empty=False):
            errors.append(f"{plan_id}: finding_ids must be non-empty")
            finding_ids = []
        elif len(set(finding_ids)) != len(finding_ids):
            errors.append(f"{plan_id}: finding_ids must be unique")
        plan_findings[plan_id] = set(finding_ids)
        for finding_id in finding_ids:
            finding = repair_findings.get(finding_id)
            if finding is None:
                errors.append(f"{plan_id}: unknown finding id {finding_id}")
            elif finding.get("repair_status") not in {"blocked_experiment", "partially_applied"}:
                errors.append(f"{plan_id}: {finding_id} is not experiment-blocked or partial")
        for field in EXPERIMENT_FIELDS - {"id", "finding_ids", "datasets", "baselines", "controls", "metrics", "expected_artifacts"}:
            if not nonempty_string(plan.get(field)):
                errors.append(f"{plan_id}: {field} must be non-empty")
        for field in ("datasets", "baselines", "controls", "metrics", "expected_artifacts"):
            if not string_list(plan.get(field), allow_empty=False):
                errors.append(f"{plan_id}: {field} must be a non-empty string list")
    return plan_ids, plan_findings


def validate_run(
    bundle: Path,
    original_root: Path,
    run_dir: Path,
    *,
    rereview_override: dict[str, Any] | None = None,
) -> list[str]:
    errors, manifest, ledger = validate_bundle(bundle, original_root, check_paper_hashes=True)
    if errors or manifest is None or ledger is None:
        return errors
    if manifest.get("mode") not in {"full", "formal-review-only", "offline"}:
        errors.append("input review bundle mode must be full, formal-review-only, or offline")
        return errors

    artifacts_dir = run_dir / "artifacts"
    source_root = run_dir / "source"
    repair_path = artifacts_dir / "repair-ledger.json"
    plans_path = artifacts_dir / "experiment-plans.json"
    report_path = artifacts_dir / "repair-report.md"
    patch_path = artifacts_dir / "changes.patch"
    if run_dir.is_symlink() or source_root.is_symlink() or artifacts_dir.is_symlink():
        errors.append("repair run, source, and artifacts roots must not be symbolic links")
        return errors
    control_paths = (repair_path, plans_path, report_path, patch_path)
    symlinked_controls = [path.name for path in control_paths if path.is_symlink()]
    if symlinked_controls:
        errors.append(f"repair control files must not be symbolic links: {sorted(symlinked_controls)}")
        return errors
    repair = read_json(repair_path, "repair-ledger.json", errors)
    for path, label in ((report_path, "repair-report.md"), (patch_path, "changes.patch")):
        if not path.is_file():
            errors.append(f"{label}: required output is missing")
        elif label == "repair-report.md" and path.stat().st_size == 0:
            errors.append("repair-report.md: must not be empty")
    if repair is None:
        return errors
    if repair.get("schema_version") != "paper-review-repair/v1":
        errors.append("repair-ledger.json: unsupported schema_version")
    if not nonempty_string(repair.get("repair_run_id")):
        errors.append("repair-ledger.json: repair_run_id must be non-empty")
    if repair.get("source_review_run_id") != manifest.get("review_run_id"):
        errors.append("repair-ledger.json: source_review_run_id mismatch")
    if repair.get("source_manifest_sha256") != json_hash(bundle / "manifest.json"):
        errors.append("repair-ledger.json: source_manifest_sha256 mismatch")

    workspace = repair.get("workspace")
    if not isinstance(workspace, dict):
        errors.append("repair-ledger.json: workspace must be an object")
    else:
        if workspace.get("isolation") not in ISOLATION:
            errors.append("repair-ledger.json: invalid workspace isolation")
        if workspace.get("source_root") != "source":
            errors.append("repair-ledger.json: workspace.source_root must be source")
        if workspace.get("isolation") == "git_worktree" and not nonempty_string(workspace.get("branch")):
            errors.append("repair-ledger.json: git_worktree requires branch")
    if not source_root.is_dir():
        errors.append("repair run: source directory is missing")
    else:
        source_resolved = source_root.resolve()
        original_resolved = original_root.resolve()
        if (
            source_resolved == original_resolved
            or source_resolved in original_resolved.parents
            or original_resolved in source_resolved.parents
        ):
            errors.append("repair run: source and original roots must not overlap")

    input_findings = {finding["id"]: finding for finding in ledger.get("findings", []) if isinstance(finding, dict) and isinstance(finding.get("id"), str)}
    rows = repair.get("findings")
    if not isinstance(rows, list):
        errors.append("repair-ledger.json: findings must be a list")
        rows = []
    repair_findings: dict[str, dict[str, Any]] = {}
    manifest_artifacts = {
        artifact["path"]: artifact
        for artifact in manifest.get("paper", {}).get("artifacts", [])
        if isinstance(artifact, dict) and isinstance(artifact.get("path"), str)
    }
    declared_changes: dict[str, str] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f"repair findings[{index}]: must be an object")
            continue
        finding_id = row.get("id")
        if finding_id not in input_findings:
            errors.append(f"repair findings[{index}]: unknown finding id {finding_id}")
            continue
        if finding_id in repair_findings:
            errors.append(f"repair-ledger.json: duplicate finding id {finding_id}")
            continue
        repair_findings[finding_id] = row
        if row.get("revision_priority") != input_findings[finding_id].get("revision_priority"):
            errors.append(f"{finding_id}: revision_priority differs from review ledger")
        status = row.get("repair_status")
        if status not in REPAIR_STATUSES:
            errors.append(f"{finding_id}: invalid repair_status")
        if not nonempty_string(row.get("summary")):
            errors.append(f"{finding_id}: summary must be non-empty")
        validation = row.get("validation")
        if not string_list(validation):
            errors.append(f"{finding_id}: validation must be a string list")
        elif status in {"applied", "partially_applied", "not_applicable"} and not validation:
            errors.append(f"{finding_id}: {status} requires validation evidence")
        plan_refs = row.get("experiment_plan_ids")
        if not string_list(plan_refs):
            errors.append(f"{finding_id}: experiment_plan_ids must be a string list")
            plan_refs = []
        if status == "blocked_experiment" and not plan_refs:
            errors.append(f"{finding_id}: blocked_experiment requires an experiment plan")
        files = row.get("files")
        if not isinstance(files, list):
            errors.append(f"{finding_id}: files must be a list")
            files = []
        if status in {"applied", "partially_applied"} and not files:
            errors.append(f"{finding_id}: applied repair must list changed files")
        if status in {"blocked_experiment", "blocked_evidence", "not_applicable"} and files:
            errors.append(f"{finding_id}: {status} must not list changed files; use partially_applied for a mixed repair")
        seen_paths: set[str] = set()
        for file_index, file_row in enumerate(files):
            label = f"{finding_id}.files[{file_index}]"
            if not isinstance(file_row, dict):
                errors.append(f"{label}: must be an object")
                continue
            value = file_row.get("path")
            if isinstance(value, str) and value in seen_paths:
                errors.append(f"{finding_id}: duplicate changed file {value}")
            elif isinstance(value, str):
                seen_paths.add(value)
            repaired_path = safe_path(source_root, value, label, errors)
            if repaired_path is None or not repaired_path.is_file():
                errors.append(f"{label}: repaired file does not exist")
                continue
            after_hash = file_row.get("after_sha256")
            if not isinstance(after_hash, str) or not HEX_RE.fullmatch(after_hash) or file_hash(repaired_path) != after_hash:
                errors.append(f"{label}: after_sha256 mismatch")
            original = manifest_artifacts.get(value)
            before_hash = file_row.get("before_sha256")
            if original is None:
                if before_hash is not None:
                    errors.append(f"{label}: new file must use null before_sha256")
            elif before_hash != original.get("sha256"):
                errors.append(f"{label}: before_sha256 differs from frozen source")
            if isinstance(value, str) and isinstance(after_hash, str):
                previous = declared_changes.get(value)
                if previous is not None and previous != after_hash:
                    errors.append(f"{label}: changed file has inconsistent after_sha256 across findings")
                declared_changes[value] = after_hash

    if set(repair_findings) != set(input_findings):
        errors.append("repair-ledger.json: repair finding IDs must exactly match retained input findings")

    for value, artifact in manifest_artifacts.items():
        repaired_path = safe_path(source_root, value, f"repaired artifact {value}", errors)
        if repaired_path is None or not repaired_path.is_file():
            errors.append(f"repaired artifact {value}: file is missing")
            continue
        changed = file_hash(repaired_path) != artifact.get("sha256")
        if changed and artifact.get("editable") is False:
            errors.append(f"repaired artifact {value}: editable=false artifact was modified")
        if changed and value not in declared_changes:
            errors.append(f"repaired artifact {value}: changed but absent from repair finding files")
        if not changed and value in declared_changes:
            errors.append(f"repaired artifact {value}: listed as changed but bytes are unchanged")

    if isinstance(workspace, dict) and workspace.get("isolation") == "manifest_copy" and source_root.is_dir():
        symlinks = [path.relative_to(source_root).as_posix() for path in source_root.rglob("*") if path.is_symlink()]
        if symlinks:
            errors.append(f"manifest_copy source contains symbolic links: {sorted(symlinks)}")
        expected_files = set(manifest_artifacts) | (set(declared_changes) - set(manifest_artifacts))
        actual_files = {
            path.relative_to(source_root).as_posix()
            for path in source_root.rglob("*")
            if path.is_file()
        }
        if actual_files != expected_files:
            errors.append(
                "manifest_copy source files differ from frozen artifacts plus declared new files: "
                f"missing={sorted(expected_files - actual_files)}, extra={sorted(actual_files - expected_files)}"
            )
    elif isinstance(workspace, dict) and workspace.get("isolation") == "git_worktree" and source_root.is_dir():
        original_state = tree_state(original_root)
        repaired_state = tree_state(source_root)
        declared_paths = set(manifest_artifacts) | (set(declared_changes) - set(manifest_artifacts))
        undeclared_differences = sorted(
            path
            for path in set(original_state) | set(repaired_state)
            if path not in declared_paths and original_state.get(path) != repaired_state.get(path)
        )
        if undeclared_differences:
            errors.append(f"git_worktree has undeclared changed paths: {undeclared_differences}")

    if declared_changes:
        if not patch_path.is_file() or patch_path.stat().st_size == 0:
            errors.append("changes.patch: changed files require a non-empty patch")
        else:
            try:
                patch_text = patch_path.read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"changes.patch: must be readable UTF-8 text: {exc}")
                patch_text = ""
            listed_paths = patch_paths(patch_text, errors)
            if listed_paths != set(declared_changes):
                errors.append(
                    "changes.patch: paths differ from declared changes; "
                    f"missing={sorted(set(declared_changes) - listed_paths)}, "
                    f"extra={sorted(listed_paths - set(declared_changes))}"
                )
            patched = apply_unified_patch(patch_text, original_root, errors)
            if set(patched) != set(declared_changes):
                errors.append(
                    "changes.patch: complete file diffs differ from declared changes; "
                    f"missing={sorted(set(declared_changes) - set(patched))}, "
                    f"extra={sorted(set(patched) - set(declared_changes))}"
                )
            for value in set(declared_changes):
                repaired_path = source_root / value
                if value in patched and patched[value] != repaired_path.read_bytes():
                    errors.append(f"changes.patch: {value} does not reproduce repaired bytes")
    elif patch_path.is_file() and patch_path.stat().st_size:
        errors.append("changes.patch: must be empty when no files changed")

    plan_ids, plan_findings = validate_experiment_plans(plans_path, repair_findings, repair.get("repair_run_id"), errors)
    if repair.get("experiment_plan_ids") != sorted(plan_ids, key=lambda value: int(PLAN_RE.fullmatch(value).group(1))):
        errors.append("repair-ledger.json: experiment_plan_ids differ from experiment-plans.json")
    for finding_id, row in repair_findings.items():
        plan_refs = row.get("experiment_plan_ids", [])
        if not isinstance(plan_refs, list):
            plan_refs = []
        for plan_id in plan_refs:
            if plan_id not in plan_ids:
                errors.append(f"{finding_id}: unknown experiment plan {plan_id}")
            elif finding_id not in plan_findings.get(plan_id, set()):
                errors.append(f"{finding_id}: experiment plan {plan_id} does not link back to the finding")
    for plan_id, finding_ids in plan_findings.items():
        for finding_id in finding_ids:
            row = repair_findings.get(finding_id, {})
            refs = row.get("experiment_plan_ids", []) if isinstance(row, dict) else []
            if not isinstance(refs, list) or plan_id not in refs:
                errors.append(f"{plan_id}: finding {finding_id} does not link back to the plan")

    allowed = {
        command["id"]: command
        for command in manifest.get("allowed_commands", [])
        if isinstance(command, dict) and isinstance(command.get("id"), str)
    }
    command_rows = repair.get("command_results")
    if not isinstance(command_rows, list):
        errors.append("repair-ledger.json: command_results must be a list")
        command_rows = []
    seen_commands: set[str] = set()
    for index, row in enumerate(command_rows):
        if not isinstance(row, dict):
            errors.append(f"command_results[{index}]: must be an object")
            continue
        command_id = row.get("id")
        command = allowed.get(command_id)
        if command is None:
            errors.append(f"command_results[{index}]: command is not approved")
            continue
        if command_id in seen_commands:
            errors.append(f"repair-ledger.json: duplicate command result {command_id}")
        seen_commands.add(command_id)
        for field in ("kind", "argv", "cwd"):
            if row.get(field) != command.get(field):
                errors.append(f"{command_id}: recorded {field} differs from allowlist")
        if row.get("status") not in COMMAND_STATUSES:
            errors.append(f"{command_id}: invalid command status")
        exit_code = row.get("exit_code")
        if row.get("status") == "passed" and exit_code != 0:
            errors.append(f"{command_id}: passed command must have exit_code 0")
        if row.get("status") == "failed" and (not isinstance(exit_code, int) or exit_code == 0):
            errors.append(f"{command_id}: failed command must have non-zero exit_code")
        if row.get("status") == "not_run":
            if exit_code is not None:
                errors.append(f"{command_id}: not_run command must use null exit_code")
            if not nonempty_string(row.get("reason")):
                errors.append(f"{command_id}: not_run command requires a reason")

    if seen_commands != set(allowed):
        errors.append(
            "repair-ledger.json: command_results must contain every allowlisted command exactly once; "
            f"missing={sorted(set(allowed) - seen_commands)}"
        )

    repair_for_rereview = copy.deepcopy(repair)
    if rereview_override is not None:
        repair_for_rereview["rereview"] = rereview_override
    validate_rereview(
        repair_for_rereview,
        input_findings,
        repair_findings,
        command_rows,
        manifest,
        manifest_artifacts,
        set(declared_changes) - set(manifest_artifacts),
        run_dir,
        source_root,
        errors,
    )
    return errors


def validate_rereview_result(
    bundle: Path,
    original_root: Path,
    run_dir: Path,
) -> tuple[list[str], dict[str, Any] | None]:
    """Validate a reviewer-owned result without changing the repair ledger."""
    errors: list[str] = []
    artifacts_dir = run_dir / "artifacts"
    safe_result = safe_path(
        artifacts_dir,
        "rereview/rereview-result.json",
        "rereview-result.json",
        errors,
    )
    if safe_result is None or not safe_result.is_file():
        errors.append("rereview-result.json: required result is missing")
        return errors, None
    payload = read_json(safe_result, "rereview-result.json", errors)
    repair_path = artifacts_dir / "repair-ledger.json"
    repair = read_json(repair_path, "repair-ledger.json", errors)
    bundle_errors, manifest, ledger = validate_bundle(bundle, original_root)
    errors.extend(bundle_errors)
    if errors or payload is None or repair is None or manifest is None or ledger is None:
        return errors, payload

    if payload.get("schema_version") != "paper-rereview-result/v1":
        errors.append("rereview-result.json: unsupported schema_version")
    if payload.get("repair_run_id") != repair.get("repair_run_id"):
        errors.append("rereview-result.json: repair_run_id mismatch")
    if payload.get("source_review_run_id") != manifest.get("review_run_id"):
        errors.append("rereview-result.json: source_review_run_id mismatch")
    manifest_hash = file_hash(bundle / "manifest.json")
    if payload.get("source_manifest_sha256") != manifest_hash:
        errors.append("rereview-result.json: source_manifest_sha256 mismatch")
    if repair.get("source_manifest_sha256") != manifest_hash:
        errors.append("repair-ledger.json: source_manifest_sha256 mismatch")
    if payload.get("repair_ledger_sha256") != file_hash(repair_path):
        errors.append("rereview-result.json: repair_ledger_sha256 mismatch")
    patch_path = artifacts_dir / "changes.patch"
    if not patch_path.is_file():
        errors.append("changes.patch: required output is missing")
    elif payload.get("changes_patch_sha256") != file_hash(patch_path):
        errors.append("rereview-result.json: changes_patch_sha256 mismatch")

    source_root = run_dir / "source"
    manifest_items = manifest.get("paper", {}).get("artifacts", [])
    expected_paths = {
        item["path"]
        for item in manifest_items
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    for row in repair.get("findings", []):
        if not isinstance(row, dict):
            continue
        for file_row in row.get("files", []):
            if (
                isinstance(file_row, dict)
                and file_row.get("before_sha256") is None
                and isinstance(file_row.get("path"), str)
            ):
                expected_paths.add(file_row["path"])

    material_rows = payload.get("revised_materials")
    if not isinstance(material_rows, list) or not material_rows:
        errors.append("rereview-result.json: revised_materials must be a non-empty list")
        material_rows = []
    result_paths: set[str] = set()
    result_path_order: list[str] = []
    for index, row in enumerate(material_rows):
        label = f"rereview-result.json.revised_materials[{index}]"
        if not isinstance(row, dict):
            errors.append(f"{label}: must be an object")
            continue
        value = row.get("path")
        path = safe_path(source_root, value, f"{label}.path", errors)
        if isinstance(value, str) and value in result_paths:
            errors.append(f"{label}: duplicate path {value}")
        elif isinstance(value, str):
            result_paths.add(value)
            result_path_order.append(value)
        expected_hash = row.get("sha256")
        if not isinstance(expected_hash, str) or not HEX_RE.fullmatch(expected_hash):
            errors.append(f"{label}: invalid sha256")
        elif path is None or not path.is_file():
            errors.append(f"{label}: revised material does not exist")
        elif file_hash(path) != expected_hash:
            errors.append(f"{label}: sha256 mismatch; re-review result is stale")
    if result_paths != expected_paths:
        errors.append(
            "rereview-result.json: revised material paths differ from the repair workspace; "
            f"missing={sorted(expected_paths - result_paths)}, "
            f"extra={sorted(result_paths - expected_paths)}"
        )
    elif result_path_order != sorted(expected_paths):
        errors.append("rereview-result.json: revised_materials must be sorted by path")

    rereview = payload.get("rereview")
    if not isinstance(rereview, dict):
        errors.append("rereview-result.json: rereview must be an object")
        return errors, payload
    errors.extend(
        validate_run(
            bundle,
            original_root,
            run_dir,
            rereview_override=rereview,
        )
    )
    return errors, payload


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Replace one JSON file atomically without exposing a partial ledger."""
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, path.stat().st_mode)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def atomic_create_bytes(path: Path, payload: bytes, mode: int) -> None:
    """Atomically create one immutable snapshot name; never replace it."""
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, mode)
        os.link(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def merge_rereview_result(
    bundle: Path,
    original_root: Path,
    run_dir: Path,
) -> list[str]:
    """Validate reviewer output, then atomically merge only its rereview object."""
    repair_path = run_dir / "artifacts" / "repair-ledger.json"
    try:
        initial_bytes = repair_path.read_bytes()
        repair_mode = repair_path.stat().st_mode
    except OSError as exc:
        return [f"repair-ledger.json: cannot read pre-merge bytes: {exc}"]
    errors, payload = validate_rereview_result(bundle, original_root, run_dir)
    if errors or payload is None:
        return errors

    snapshot_path = run_dir / "artifacts" / "rereview" / "repair-ledger.pre-rereview.json"
    if snapshot_path.is_symlink():
        return ["repair-ledger.pre-rereview.json must not be a symbolic link"]
    if snapshot_path.exists():
        if not snapshot_path.is_file():
            return ["repair-ledger.pre-rereview.json must be a regular file"]
        if snapshot_path.read_bytes() != initial_bytes:
            return ["repair-ledger.pre-rereview.json differs from current pre-merge ledger"]
    else:
        try:
            atomic_create_bytes(snapshot_path, initial_bytes, repair_mode)
        except FileExistsError:
            if snapshot_path.is_symlink() or not snapshot_path.is_file() or snapshot_path.read_bytes() != initial_bytes:
                return ["repair-ledger.pre-rereview.json was concurrently created with different bytes"]
        except OSError as exc:
            return [f"cannot create repair-ledger.pre-rereview.json: {exc}"]

    # Revalidate hashes and stage invariants after snapshot creation to close the
    # validation/write gap before replacing the sole repairer-owned ledger.
    errors, payload = validate_rereview_result(bundle, original_root, run_dir)
    if errors or payload is None:
        return errors
    repair_errors: list[str] = []
    repair = read_json(repair_path, "repair-ledger.json", repair_errors)
    errors.extend(repair_errors)
    if repair is None:
        return errors
    if repair_path.read_bytes() != initial_bytes:
        errors.append("repair-ledger.json changed while the re-review result was being validated")
        return errors
    repair["rereview"] = copy.deepcopy(payload["rereview"])
    atomic_write_json(repair_path, repair)
    return errors


def validate_rereview(
    repair: dict[str, Any],
    input_findings: dict[str, dict[str, Any]],
    repair_findings: dict[str, dict[str, Any]],
    command_rows: list[object],
    manifest: dict[str, Any],
    manifest_artifacts: dict[str, dict[str, Any]],
    new_paths: set[str],
    run_dir: Path,
    source_root: Path,
    errors: list[str],
) -> None:
    rereview = repair.get("rereview")
    if not isinstance(rereview, dict):
        errors.append("repair-ledger.json: rereview must be an object")
        return
    status = rereview.get("status")
    gate = rereview.get("closure_gate")
    if status not in REREVIEW_STATUSES:
        errors.append("rereview: invalid status")
    if gate not in GATES:
        errors.append("rereview: invalid closure_gate")
    gate_reasons = rereview.get("gate_reasons")
    if not string_list(gate_reasons):
        errors.append("rereview: gate_reasons must be a string list")
    elif gate != "passed" and not gate_reasons:
        errors.append("rereview: a non-passed gate requires at least one reason")

    focused = rereview.get("focused_closure")
    blind = rereview.get("blind_scan")
    full = rereview.get("final_full_review")
    for value, label in ((focused, "focused_closure"), (blind, "blind_scan"), (full, "final_full_review")):
        if not isinstance(value, dict):
            errors.append(f"rereview.{label}: must be an object")
            return
    focused_status = focused.get("status")
    blind_status = blind.get("status")
    full_status = full.get("status")
    if focused_status not in {"completed", "unavailable", "failed"}:
        errors.append("focused_closure: invalid status")
    if blind_status not in {"completed", "unavailable", "failed"}:
        errors.append("blind_scan: invalid status")
    if full_status not in FULL_REVIEW_STATUSES:
        errors.append("final_full_review: invalid status")

    closure_rows = focused.get("findings", [])
    closure: dict[str, str] = {}
    invalid_resolutions: set[str] = set()
    if not isinstance(closure_rows, list):
        errors.append("focused_closure.findings must be a list")
        closure_rows = []
    for index, row in enumerate(closure_rows):
        if not isinstance(row, dict):
            errors.append(f"focused_closure.findings[{index}]: must be an object")
            continue
        finding_id = row.get("id")
        verdict = row.get("verdict")
        if finding_id not in input_findings:
            errors.append(f"focused_closure: unknown finding id {finding_id}")
            continue
        if finding_id in closure:
            errors.append(f"focused_closure: duplicate finding id {finding_id}")
        if verdict not in CLOSURE_VERDICTS:
            errors.append(f"{finding_id}: invalid closure verdict")
        closure[finding_id] = verdict
        repair_status = repair_findings.get(finding_id, {}).get("repair_status")
        if verdict == "resolved" and repair_status not in {"applied", "not_applicable"}:
            invalid_resolutions.add(finding_id)
            errors.append(f"{finding_id}: repair status {repair_status} cannot be resolved")
        if not string_list(row.get("evidence_anchors"), allow_empty=False):
            errors.append(f"{finding_id}: closure evidence_anchors must be non-empty")
        if not nonempty_string(row.get("reason")):
            errors.append(f"{finding_id}: closure reason must be non-empty")
    if focused_status == "completed" and set(closure) != set(input_findings):
        errors.append("focused_closure: IDs must exactly match old retained findings")
    elif focused_status != "completed" and closure:
        errors.append("focused_closure: non-completed stage must not claim finding verdicts")

    matched_rows = blind.get("matched_findings")
    if not isinstance(matched_rows, list):
        errors.append("blind_scan.matched_findings must be a list")
        matched_rows = []
    matched_ids: set[str] = set()
    for index, row in enumerate(matched_rows):
        label = f"blind_scan.matched_findings[{index}]"
        if not isinstance(row, dict):
            errors.append(f"{label}: must be an object")
            continue
        finding_id = row.get("id")
        if finding_id not in input_findings:
            errors.append(f"{label}: id must reference an old retained finding")
            continue
        if finding_id in matched_ids:
            errors.append(f"blind_scan: duplicate matched finding id {finding_id}")
        matched_ids.add(str(finding_id))
        if not string_list(row.get("evidence_anchors"), allow_empty=False):
            errors.append(f"{label}: evidence_anchors must be a non-empty string list")
        if not nonempty_string(row.get("reason")):
            errors.append(f"{label}: reason must be non-empty")

    new_rows = blind.get("new_findings", [])
    if not isinstance(new_rows, list):
        errors.append("blind_scan.new_findings must be a list")
        new_rows = []
    old_numbers = [int(FINDING_RE.fullmatch(item).group(1)) for item in input_findings]
    next_number = max(old_numbers, default=0) + 1
    new_ids: list[str] = []
    for index, row in enumerate(new_rows):
        finding_id = validate_new_finding(row, f"blind_scan.new_findings[{index}]", errors)
        match = FINDING_RE.fullmatch(finding_id) if isinstance(finding_id, str) else None
        if match is None:
            continue
        if finding_id in input_findings or finding_id in new_ids:
            errors.append(f"blind_scan: duplicate or reused new id {finding_id}")
        new_ids.append(finding_id)
        if int(match.group(1)) != next_number + len(new_ids) - 1:
            errors.append("blind_scan: new finding IDs must continue consecutively after old IDs")
    if blind_status != "completed" and (matched_rows or new_rows):
        errors.append("blind_scan: non-completed stage must not claim matched or new findings")

    old_p01_clear = all(
        closure.get(finding_id) == "resolved" and finding_id not in invalid_resolutions
        for finding_id, finding in input_findings.items()
        if finding.get("revision_priority") in {"P0", "P1"}
    )
    matched_p01_clear = all(
        input_findings[finding_id].get("revision_priority") == "P2"
        for finding_id in matched_ids
    )
    new_p01_clear = all(
        isinstance(row, dict) and row.get("revision_priority") == "P2"
        for row in new_rows
    )
    commands_clear = all(isinstance(row, dict) and row.get("status") == "passed" for row in command_rows)
    provisional_clear = old_p01_clear and matched_p01_clear and new_p01_clear and commands_clear
    if (
        focused_status == "completed"
        and blind_status == "completed"
        and not provisional_clear
        and full_status != "not_run_gate_failed"
    ):
        errors.append("final_full_review: Stage C must be skipped when focused/blind/command checks fail")
    final_p01: list[object] = []

    if full_status == "completed":
        if full.get("artifact_dir") != "rereview/final":
            errors.append("final_full_review: artifact_dir must be rereview/final")
        artifact_dir = safe_path(run_dir / "artifacts", full.get("artifact_dir"), "final_full_review.artifact_dir", errors)
        if artifact_dir is None or not artifact_dir.is_dir():
            errors.append("final_full_review: artifact_dir does not exist")
        else:
            final_errors, final_manifest, final_ledger = validate_bundle(artifact_dir, source_root, check_paper_hashes=True)
            errors.extend(f"final_full_review: {error}" for error in final_errors)
            if isinstance(final_manifest, dict):
                if final_manifest.get("review_run_id") == manifest.get("review_run_id"):
                    errors.append("final_full_review: review_run_id must identify a new review run")
                if final_manifest.get("mode") != "re-review":
                    errors.append("final_full_review: manifest.mode must be re-review")
                if final_manifest.get("parent_review_run_id") != manifest.get("review_run_id"):
                    errors.append("final_full_review: parent_review_run_id mismatch")
                if final_manifest.get("source_repair_run_id") != repair.get("repair_run_id"):
                    errors.append("final_full_review: source_repair_run_id mismatch")
                if final_manifest.get("venue") != manifest.get("venue"):
                    errors.append("final_full_review: venue or search cutoff differs from the source review")
                final_paper = final_manifest.get("paper")
                final_items = final_paper.get("artifacts", []) if isinstance(final_paper, dict) else []
                final_artifacts = {
                    item.get("path"): item
                    for item in final_items
                    if isinstance(item, dict) and isinstance(item.get("path"), str)
                }
                expected_paths = set(manifest_artifacts) | new_paths
                if set(final_artifacts) != expected_paths:
                    errors.append(
                        "final_full_review: material paths differ from the repaired source; "
                        f"missing={sorted(expected_paths - set(final_artifacts))}, "
                        f"extra={sorted(set(final_artifacts) - expected_paths)}"
                    )
                for path, original in manifest_artifacts.items():
                    final_item = final_artifacts.get(path, {})
                    for field in ("role", "editable"):
                        if final_item.get(field) != original.get(field):
                            errors.append(f"final_full_review: {path} changed manifest field {field}")
            if isinstance(final_ledger, dict):
                if final_ledger.get("requested_reviewers") != 3:
                    errors.append("final_full_review: requested_reviewers must equal 3")
                completed = final_ledger.get("completed_reviewers")
                if not string_list(completed, allow_empty=False) or len(completed) != 3 or len(set(completed)) != 3:
                    errors.append("final_full_review: exactly three distinct reviewers must complete")
                if final_ledger.get("failed_reviewers") != []:
                    errors.append("final_full_review: failed_reviewers must be empty")
                final_findings = final_ledger.get("findings")
                if not isinstance(final_findings, list):
                    final_findings = []
                final_ids = {
                    finding.get("id")
                    for finding in final_findings
                    if (
                        isinstance(finding, dict)
                        and isinstance(finding.get("id"), str)
                        and FINDING_RE.fullmatch(finding["id"])
                    )
                }
                reusable_ids = set(input_findings) | set(new_ids)
                stage_c_only = sorted(
                    final_ids - reusable_ids,
                    key=lambda value: int(FINDING_RE.fullmatch(value).group(1)),
                )
                used_numbers = [
                    int(FINDING_RE.fullmatch(value).group(1))
                    for value in reusable_ids
                    if FINDING_RE.fullmatch(value)
                ]
                expected_stage_c = [
                    f"F-{number:03d}"
                    for number in range(
                        max(used_numbers, default=0) + 1,
                        max(used_numbers, default=0) + 1 + len(stage_c_only),
                    )
                ]
                if stage_c_only != expected_stage_c:
                    errors.append(
                        "final_full_review: Stage-C-only finding IDs must continue "
                        "consecutively after old and Stage-B IDs"
                    )
                final_p01 = [
                    finding.get("id")
                    for finding in final_findings
                    if isinstance(finding, dict) and finding.get("revision_priority") in {"P0", "P1"}
                ]

    dependency_incomplete = (
        focused_status in {"unavailable", "failed"}
        or blind_status in {"unavailable", "failed"}
        or full_status in {"unavailable", "failed"}
    )
    known_failure = (
        not old_p01_clear
        or not matched_p01_clear
        or not new_p01_clear
        or not commands_clear
        or bool(final_p01)
    )
    if full_status == "not_run_gate_failed" and gate != "failed":
        errors.append("final_full_review: not_run_gate_failed requires a failed closure gate")
    if dependency_incomplete and gate != "not_run":
        errors.append("rereview: an unavailable or failed dependency requires closure_gate not_run")

    if gate == "passed":
        if status != "completed" or focused_status != "completed" or blind_status != "completed":
            errors.append("closure_gate passed requires completed re-review stages")
        if not old_p01_clear:
            errors.append("closure_gate passed with unresolved old P0/P1")
        if not matched_p01_clear:
            errors.append("closure_gate passed with a blind rediscovery of an old P0/P1")
        if not new_p01_clear:
            errors.append("closure_gate passed with new P0/P1")
        if not commands_clear:
            errors.append("closure_gate passed with a failed or unrun approved command")
        if full_status != "completed":
            errors.append("closure_gate passed requires completed final full review")
        if final_p01:
            errors.append(f"closure_gate passed but final full review retains P0/P1: {final_p01}")
    elif gate == "failed":
        if status not in {"completed", "partial"} or focused_status != "completed" or blind_status != "completed":
            errors.append("closure_gate failed requires completed focused and blind stages")
        if full_status not in {"completed", "not_run_gate_failed"}:
            errors.append("closure_gate failed has an invalid final full review state")
        if not known_failure:
            errors.append("closure_gate failed without an old/new/final P0/P1 or failed command")
    elif gate == "not_run":
        if status not in {"unavailable", "failed", "partial"}:
            errors.append("closure_gate not_run requires unavailable, failed, or partial re-review status")
        if full_status == "not_run_gate_failed":
            errors.append("closure_gate not_run is inconsistent with not_run_gate_failed")


def resolve_command(bundle: Path, paper_root: Path, command_id: str) -> tuple[list[str], dict[str, Any] | None]:
    errors, manifest, _ = validate_bundle(bundle, paper_root, check_paper_hashes=False)
    if errors or manifest is None:
        return errors, None
    matches = [
        command
        for command in manifest.get("allowed_commands", [])
        if isinstance(command, dict) and command.get("id") == command_id
    ]
    if len(matches) != 1:
        errors.append(f"command {command_id!r} is not uniquely allowlisted")
        return errors, None
    command = matches[0]
    cwd = safe_path(paper_root, command.get("cwd"), f"{command_id}.cwd", errors)
    if cwd is not None and not cwd.is_dir():
        errors.append(f"{command_id}: cwd does not exist")
    return errors, command


def print_command(bundle: Path, paper_root: Path, command_id: str) -> int:
    errors, command = resolve_command(bundle, paper_root, command_id)
    if errors or command is None:
        for error in errors:
            print(error, file=sys.stderr)
        return 2
    print(json.dumps(command, ensure_ascii=False, indent=2))
    return 0


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def self_test() -> list[str]:
    assert LOCATOR_RE.search("conference.sty:33-36")
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        paper = root / "paper"
        bundle = root / "bundle"
        run = root / "run"
        paper.mkdir()
        bundle.mkdir()
        (run / "source").mkdir(parents=True)
        (run / "artifacts" / "rereview" / "final").mkdir(parents=True)

        original = "\\documentclass{article}\n\\begin{document}\nWorks everywhere.\n\\end{document}\n"
        revised = original.replace("Works everywhere.", "Works on the evaluated dataset.")
        (paper / "main.tex").write_text(original, encoding="utf-8")
        (run / "source" / "main.tex").write_text(revised, encoding="utf-8")
        prompt_hash = "a" * 64
        initial_review = (
            "# Paper Summary\n\nSynthetic scope check.\n\n"
            "## Issue Register\n\nF-001 is overstated. Panel support: 1/3. "
            "Evidence confidence: high.\n\n"
            "Priority projection: P0=[F-001]; P1=[]; P2=[]\n\n"
            "## 1. P0 — Revision Plan\n\nNarrow F-001.\n\n"
            "## 2. P1 — Revision Plan\n\nNone.\n\n"
            "## 3. P2 — Revision Plan\n\nNone.\n\n"
            f"Reviewer prompt SHA-256: {prompt_hash}\n"
            "Panel: requested=3 completed=3 failed=0\nVerifier: completed\n"
            "Verdicts: confirmed=1 revised=0 unverified=0 rejected=0\n"
        )
        (bundle / "review.md").write_text(initial_review, encoding="utf-8")
        ledger = {
            "schema_version": "paper-review-ledger/v1",
            "requested_reviewers": 3,
            "completed_reviewers": ["R1", "R2", "R3"],
            "failed_reviewers": [],
            "reviewer_prompt_sha256": prompt_hash,
            "reviewer_runs": [
                {"reviewer": reviewer, "prompt_sha256": prompt_hash,
                 "artifact": f"panel/{reviewer}.md", "artifact_sha256": str(index) * 64}
                for index, reviewer in enumerate(REVIEWERS, start=1)
            ],
            "canonical_finding_ids": ["F-001"],
            "strength_ids": [],
            "venue_rule_ids": [],
            "score_fields": [],
            "rejected_finding_ids": [],
            "unverified_finding_ids": [],
            "findings": [{
                "id": "F-001",
                "revision_priority": "P0",
                "severity": "major",
                "status": "unsupported_or_overstated_claim",
                "evidence_confidence": "high",
                "verifier_verdict": "confirmed",
                "dimension": "claims_and_evidence",
                "source_candidates": [{"reviewer": "R1", "candidate_id": "C-001"}],
                "panel_support": "1/3",
                "support_level": "isolated",
                "severity_votes": {"major": 1},
                "evidence_anchors": ["main.tex:3"],
                "affected_claim": "C-01",
                "counter_evidence_checked": "The supplied evaluation covers one dataset.",
                "issue": "The scope is overstated.",
                "why_it_matters": "The evidence covers one dataset.",
                "minimal_fix": "Narrow the claim.",
            }],
            "verifier": {
                "status": "completed",
                "artifact": "panel/verifier.md",
                "artifact_sha256": "4" * 64,
                "finding_decisions": [{"id": "F-001", "verdict": "confirmed"}],
                "strength_decisions": [],
                "venue_rule_decisions": [],
                "score_decisions": [],
            },
        }
        write_json(bundle / "panel-ledger.json", ledger)
        manifest = {
            "schema_version": "paper-review-bundle/v1",
            "review_run_id": "RVW-SELFTEST",
            "created_at": "2026-08-01T00:00:00Z",
            "mode": "offline",
            "venue": {"name": "TestConf", "year": 2027, "track": "main", "search_cutoff": "2027-01-01"},
            "paper": {"root_name": "paper", "artifacts": [{
                "path": "main.tex",
                "sha256": file_hash(paper / "main.tex"),
                "role": "main_tex",
                "editable": True,
            }]},
            "review": {"path": "review.md", "sha256": file_hash(bundle / "review.md")},
            "ledger": {"path": "panel-ledger.json", "sha256": file_hash(bundle / "panel-ledger.json")},
            "allowed_commands": [],
        }
        write_json(bundle / "manifest.json", manifest)

        final = run / "artifacts" / "rereview" / "final"
        (final / "review.md").write_text(
            "# Paper Summary\n\nNo retained findings.\n\n## Issue Register\n\nNone.\n\n"
            "Priority projection: P0=[]; P1=[]; P2=[]\n\n"
            "## P0 — Revision Plan\n\nNone.\n\n"
            "## P1 — Revision Plan\n\nNone.\n\n"
            "## P2 — Revision Plan\n\nNone.\n\nPanel support: none. "
            "Evidence confidence: high.\n"
            f"Reviewer prompt SHA-256: {prompt_hash}\n"
            "Panel: requested=3 completed=3 failed=0\nVerifier: completed\n"
            "Verdicts: confirmed=0 revised=0 unverified=0 rejected=0\n",
            encoding="utf-8",
        )
        final_ledger = {
            "schema_version": "paper-review-ledger/v1",
            "requested_reviewers": 3,
            "completed_reviewers": ["R1", "R2", "R3"],
            "failed_reviewers": [],
            "reviewer_prompt_sha256": prompt_hash,
            "reviewer_runs": [
                {"reviewer": reviewer, "prompt_sha256": prompt_hash,
                 "artifact": f"panel/{reviewer}.md", "artifact_sha256": str(index) * 64}
                for index, reviewer in enumerate(REVIEWERS, start=1)
            ],
            "canonical_finding_ids": [],
            "strength_ids": [],
            "venue_rule_ids": [],
            "score_fields": [],
            "rejected_finding_ids": [],
            "unverified_finding_ids": [],
            "findings": [],
            "verifier": {
                "status": "completed",
                "artifact": "panel/verifier.md",
                "artifact_sha256": "4" * 64,
                "finding_decisions": [],
                "strength_decisions": [],
                "venue_rule_decisions": [],
                "score_decisions": [],
            },
        }
        write_json(final / "panel-ledger.json", final_ledger)
        final_manifest = copy.deepcopy(manifest)
        final_manifest["review_run_id"] = "RVW-SELFTEST-FINAL"
        final_manifest["mode"] = "re-review"
        final_manifest["parent_review_run_id"] = "RVW-SELFTEST"
        final_manifest["source_repair_run_id"] = "RPR-SELFTEST"
        final_manifest["paper"]["artifacts"][0]["sha256"] = file_hash(run / "source" / "main.tex")
        final_manifest["review"]["sha256"] = file_hash(final / "review.md")
        final_manifest["ledger"]["sha256"] = file_hash(final / "panel-ledger.json")
        write_json(final / "manifest.json", final_manifest)

        repair = {
            "schema_version": "paper-review-repair/v1",
            "repair_run_id": "RPR-SELFTEST",
            "source_review_run_id": "RVW-SELFTEST",
            "source_manifest_sha256": file_hash(bundle / "manifest.json"),
            "workspace": {"isolation": "manifest_copy", "source_root": "source", "branch": None},
            "command_results": [],
            "findings": [{
                "id": "F-001",
                "revision_priority": "P0",
                "repair_status": "applied",
                "summary": "Narrowed the claim.",
                "files": [{
                    "path": "main.tex",
                    "before_sha256": file_hash(paper / "main.tex"),
                    "after_sha256": file_hash(run / "source" / "main.tex"),
                }],
                "validation": ["main.tex:3 matches the evaluated scope"],
                "experiment_plan_ids": [],
            }],
            "experiment_plan_ids": [],
            "rereview": {
                "status": "completed",
                "focused_closure": {"status": "completed", "findings": [{
                    "id": "F-001",
                    "verdict": "resolved",
                    "evidence_anchors": ["main.tex:3"],
                    "reason": "The claim now matches the evidence.",
                }]},
                "blind_scan": {"status": "completed", "matched_findings": [], "new_findings": []},
                "final_full_review": {"status": "completed", "artifact_dir": "rereview/final"},
                "closure_gate": "passed",
                "gate_reasons": [],
            },
        }
        write_json(run / "artifacts" / "repair-ledger.json", repair)
        write_json(run / "artifacts" / "experiment-plans.json", {
            "schema_version": "paper-experiment-handoff/v1",
            "repair_run_id": "RPR-SELFTEST",
            "plans": [],
        })
        (run / "artifacts" / "repair-report.md").write_text("# Repair report\nGate: passed\n", encoding="utf-8")
        valid_patch = canonical_patch(paper, run / "source", {"main.tex"}, failures)
        (run / "artifacts" / "changes.patch").write_text(valid_patch or "", encoding="utf-8")

        errors = validate_run(bundle, paper, run)
        if errors:
            failures.append(f"valid run rejected: {errors}")

        premerge = copy.deepcopy(repair)
        premerge["rereview"] = {
            "status": "unavailable",
            "focused_closure": {"status": "unavailable", "findings": []},
            "blind_scan": {"status": "unavailable", "matched_findings": [], "new_findings": []},
            "final_full_review": {"status": "unavailable"},
            "closure_gate": "not_run",
            "gate_reasons": ["Awaiting reviewer-owned result."],
        }
        write_json(run / "artifacts" / "repair-ledger.json", premerge)
        premerge_bytes = (run / "artifacts" / "repair-ledger.json").read_bytes()
        result_path = run / "artifacts" / "rereview" / "rereview-result.json"
        rereview_result = {
            "schema_version": "paper-rereview-result/v1",
            "repair_run_id": "RPR-SELFTEST",
            "source_review_run_id": "RVW-SELFTEST",
            "source_manifest_sha256": file_hash(bundle / "manifest.json"),
            "repair_ledger_sha256": file_hash(run / "artifacts" / "repair-ledger.json"),
            "changes_patch_sha256": file_hash(run / "artifacts" / "changes.patch"),
            "revised_materials": [{
                "path": "main.tex",
                "sha256": file_hash(run / "source" / "main.tex"),
            }],
            "rereview": copy.deepcopy(repair["rereview"]),
        }
        write_json(result_path, rereview_result)
        result_errors, _ = validate_rereview_result(bundle, paper, run)
        if result_errors:
            failures.append(f"valid rereview result rejected: {result_errors}")
        merge_errors = merge_rereview_result(bundle, paper, run)
        if merge_errors:
            failures.append(f"valid rereview result could not be merged: {merge_errors}")
        snapshot = run / "artifacts" / "rereview" / "repair-ledger.pre-rereview.json"
        if not snapshot.is_file() or snapshot.read_bytes() != premerge_bytes:
            failures.append("merge did not preserve the exact pre-merge repair-ledger bytes")
        merged = json.loads((run / "artifacts" / "repair-ledger.json").read_text(encoding="utf-8"))
        if merged.get("rereview") != rereview_result["rereview"]:
            failures.append("merge did not install the validated rereview object")
        if {key: value for key, value in merged.items() if key != "rereview"} != {
            key: value for key, value in premerge.items() if key != "rereview"
        }:
            failures.append("merge changed repair-ledger fields owned by the repairer")

        wrong_result = copy.deepcopy(rereview_result)
        wrong_result["repair_run_id"] = "RPR-WRONG"
        write_json(result_path, wrong_result)
        wrong_result_errors, _ = validate_rereview_result(bundle, paper, run)
        if not any("repair_run_id mismatch" in error for error in wrong_result_errors):
            failures.append("rereview result for another repair run was accepted")
        ledger_before_rejected_merge = (run / "artifacts" / "repair-ledger.json").read_bytes()
        rejected_merge_errors = merge_rereview_result(bundle, paper, run)
        if not rejected_merge_errors:
            failures.append("invalid rereview result was merged")
        if (run / "artifacts" / "repair-ledger.json").read_bytes() != ledger_before_rejected_merge:
            failures.append("rejected rereview result changed the repair ledger")

        stale_result = copy.deepcopy(rereview_result)
        stale_result["revised_materials"][0]["sha256"] = "0" * 64
        write_json(result_path, stale_result)
        stale_result_errors, _ = validate_rereview_result(bundle, paper, run)
        if not any("re-review result is stale" in error for error in stale_result_errors):
            failures.append("rereview result with stale repaired-material hashes was accepted")
        write_json(result_path, rereview_result)

        fabricated_patch = (valid_patch or "").replace(
            "+Works on the evaluated dataset.", "+Fabricated replacement text."
        )
        (run / "artifacts" / "changes.patch").write_text(fabricated_patch, encoding="utf-8")
        fabricated_errors = validate_run(bundle, paper, run)
        if not any("does not reproduce repaired bytes" in error for error in fabricated_errors):
            failures.append("changes.patch accepted fabricated hunk contents")
        (run / "artifacts" / "changes.patch").write_text(valid_patch or "", encoding="utf-8")

        (run / "artifacts" / "changes.patch").write_text(
            "diff --git a/main.tex b/main.tex\n", encoding="utf-8"
        )
        header_only_errors = validate_run(bundle, paper, run)
        if not any("complete file diffs differ" in error for error in header_only_errors):
            failures.append("changes.patch accepted a diff header without hunks")
        (run / "artifacts" / "changes.patch").write_text(valid_patch or "", encoding="utf-8")

        stale = (paper / "main.tex").read_text(encoding="utf-8")
        (paper / "main.tex").write_text(stale + "% changed\n", encoding="utf-8")
        stale_errors, _, _ = validate_bundle(bundle, paper)
        if not any("stale" in error for error in stale_errors):
            failures.append("stale source was not rejected")
        (paper / "main.tex").write_text(stale, encoding="utf-8")

        escaped = copy.deepcopy(manifest)
        escaped["paper"]["artifacts"][0]["path"] = "../main.tex"
        write_json(bundle / "manifest.json", escaped)
        escaped_errors, _, _ = validate_bundle(bundle, paper)
        if not any("traversal" in error for error in escaped_errors):
            failures.append("path traversal was not rejected")
        write_json(bundle / "manifest.json", manifest)

        duplicate = copy.deepcopy(ledger)
        duplicate["findings"].append(copy.deepcopy(duplicate["findings"][0]))
        write_json(bundle / "panel-ledger.json", duplicate)
        duplicate_manifest = copy.deepcopy(manifest)
        duplicate_manifest["ledger"]["sha256"] = file_hash(bundle / "panel-ledger.json")
        write_json(bundle / "manifest.json", duplicate_manifest)
        duplicate_errors, _, _ = validate_bundle(bundle, paper)
        if not any("duplicate retained finding" in error for error in duplicate_errors):
            failures.append("duplicate finding ID was not rejected")
        write_json(bundle / "panel-ledger.json", ledger)
        write_json(bundle / "manifest.json", manifest)

        bad_review = initial_review.replace(
            "Priority projection: P0=[F-001]; P1=[]; P2=[]",
            "Priority projection: P0=[]; P1=[F-001]; P2=[]",
        ) + "\nF-001 (P2)\n"
        (bundle / "review.md").write_text(bad_review, encoding="utf-8")
        bad_review_manifest = copy.deepcopy(manifest)
        bad_review_manifest["review"]["sha256"] = file_hash(bundle / "review.md")
        write_json(bundle / "manifest.json", bad_review_manifest)
        bad_review_errors, _, _ = validate_bundle(bundle, paper)
        if not any("priority projection differs" in error for error in bad_review_errors):
            failures.append("a priority projection that differed from the ledger was accepted")
        if not any("priority annotation conflicts" in error for error in bad_review_errors):
            failures.append("a conflicting inline priority annotation was accepted")
        (bundle / "review.md").write_text(initial_review, encoding="utf-8")
        write_json(bundle / "manifest.json", manifest)

        if relative_posix("."):
            failures.append("relative_posix accepted an empty-path alias")
        invalid_new_errors: list[str] = []
        validate_new_finding({
            "id": "F-002",
            "revision_priority": "P1",
            "severity": "major",
            "status": "unsupported_or_overstated_claim",
            "evidence_confidence": "low",
            "evidence_anchors": ["unlocated prose"],
            "affected_claim": "C-02",
            "issue": "Unsupported scope.",
            "why_it_matters": "Decision risk.",
            "minimal_fix": "Narrow it.",
        }, "new finding", invalid_new_errors)
        for expected_error in (
            "cannot have low evidence confidence",
            "lack resolvable locator syntax",
            "missing new finding dimension",
            "missing new finding counter_evidence_checked",
        ):
            if not any(expected_error in error for error in invalid_new_errors):
                failures.append(f"new finding validation missed: {expected_error}")

        command_errors, _ = resolve_command(bundle, run / "source", "not-approved")
        if not any("not uniquely allowlisted" in error for error in command_errors):
            failures.append("non-allowlisted command was not rejected")

        unavailable = copy.deepcopy(repair)
        unavailable["rereview"] = {
            "status": "unavailable",
            "focused_closure": {"status": "unavailable", "findings": []},
            "blind_scan": {"status": "unavailable", "matched_findings": [], "new_findings": []},
            "final_full_review": {"status": "unavailable"},
            "closure_gate": "passed",
            "gate_reasons": [],
        }
        write_json(run / "artifacts" / "repair-ledger.json", unavailable)
        unavailable_errors = validate_run(bundle, paper, run)
        if not any("passed requires completed" in error for error in unavailable_errors):
            failures.append("missing reviewer was allowed to pass closure")

        blocked_with_edit = copy.deepcopy(repair)
        blocked_with_edit["findings"][0]["repair_status"] = "blocked_experiment"
        blocked_with_edit["findings"][0]["experiment_plan_ids"] = ["EXP-001"]
        blocked_with_edit["experiment_plan_ids"] = ["EXP-001"]
        write_json(run / "artifacts" / "repair-ledger.json", blocked_with_edit)
        write_json(run / "artifacts" / "experiment-plans.json", {
            "schema_version": "paper-experiment-handoff/v1",
            "repair_run_id": "RPR-SELFTEST",
            "plans": [{
                "id": "EXP-001",
                "finding_ids": ["F-001"],
                "objective": "Test the unsupported scope.",
                "hypothesis": "Scope changes performance.",
                "datasets": ["frozen split"],
                "baselines": ["reported method"],
                "controls": ["held-out scope"],
                "metrics": ["primary metric"],
                "seeds_and_statistics": "Report fixed seeds and uncertainty.",
                "minimum_design": "Compare the two scopes under identical settings.",
                "expected_artifacts": ["raw logs"],
                "paper_update_rule": "Narrow or retain the claim according to observed results.",
                "blocking_reason": "No held-out measurement is supplied.",
            }],
        })
        blocked_errors = validate_run(bundle, paper, run)
        if not any("must not list changed files" in error for error in blocked_errors):
            failures.append("blocked_experiment was allowed to modify source")
        if not any("cannot be resolved" in error for error in blocked_errors):
            failures.append("blocked_experiment was allowed to close as resolved")

        plans_with_results = json.loads((run / "artifacts" / "experiment-plans.json").read_text(encoding="utf-8"))
        plans_with_results["plans"][0]["provenance"] = {"final_results": {"accuracy": 99.9}}
        write_json(run / "artifacts" / "experiment-plans.json", plans_with_results)
        result_field_errors = validate_run(bundle, paper, run)
        if not any("result-bearing fields are forbidden" in error for error in result_field_errors):
            failures.append("experiment plan accepted an observed-results field")

        write_json(run / "artifacts" / "repair-ledger.json", repair)
        write_json(run / "artifacts" / "experiment-plans.json", {
            "schema_version": "paper-experiment-handoff/v1",
            "repair_run_id": "RPR-SELFTEST",
            "plans": [],
        })
        wrong_final = copy.deepcopy(final_manifest)
        wrong_final["venue"]["name"] = "WrongConf"
        write_json(final / "manifest.json", wrong_final)
        wrong_final_errors = validate_run(bundle, paper, run)
        if not any("venue or search cutoff differs" in error for error in wrong_final_errors):
            failures.append("final review was allowed to bind a different venue")
        write_json(final / "manifest.json", final_manifest)

        premature_full = copy.deepcopy(repair)
        premature_full["rereview"]["status"] = "partial"
        premature_full["rereview"]["focused_closure"]["findings"][0]["verdict"] = "unresolved"
        premature_full["rereview"]["closure_gate"] = "failed"
        premature_full["rereview"]["gate_reasons"] = ["F-001 remains unresolved."]
        write_json(run / "artifacts" / "repair-ledger.json", premature_full)
        premature_errors = validate_run(bundle, paper, run)
        if not any("Stage C must be skipped" in error for error in premature_errors):
            failures.append("Stage C completed after provisional P0/P1 failure")
        write_json(run / "artifacts" / "repair-ledger.json", repair)

        missing_artifact = copy.deepcopy(final_manifest)
        missing_artifact["paper"]["artifacts"] = []
        write_json(final / "manifest.json", missing_artifact)
        missing_artifact_errors = validate_run(bundle, paper, run)
        if not any("material paths differ" in error for error in missing_artifact_errors):
            failures.append("final review was allowed to omit repaired material")
        write_json(final / "manifest.json", final_manifest)

        malformed_plans = {
            "schema_version": "paper-experiment-handoff/v1",
            "repair_run_id": "RPR-SELFTEST",
            "plans": [{"id": "EXP-001", "finding_ids": [123]}],
        }
        write_json(run / "artifacts" / "experiment-plans.json", malformed_plans)
        malformed_errors = validate_run(bundle, paper, run)
        if not any("finding_ids must be non-empty" in error for error in malformed_errors):
            failures.append("malformed experiment references were not rejected")

        write_json(run / "artifacts" / "experiment-plans.json", {
            "schema_version": "paper-experiment-handoff/v1",
            "repair_run_id": "RPR-SELFTEST",
            "plans": [],
        })
        command_manifest = copy.deepcopy(manifest)
        command_manifest["allowed_commands"] = [{
            "id": "declared-check",
            "kind": "static_check",
            "argv": ["tool", "--check"],
            "cwd": ".",
            "timeout_seconds": 30,
        }]
        write_json(bundle / "manifest.json", command_manifest)
        missing_result = copy.deepcopy(repair)
        missing_result["source_manifest_sha256"] = file_hash(bundle / "manifest.json")
        write_json(run / "artifacts" / "repair-ledger.json", missing_result)
        missing_result_errors = validate_run(bundle, paper, run)
        if not any("command_results must contain every" in error for error in missing_result_errors):
            failures.append("an allowlisted command result could be omitted")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    bundle_parser = subparsers.add_parser("bundle", help="validate an input review bundle")
    bundle_parser.add_argument("--bundle", type=Path, required=True)
    bundle_parser.add_argument("--paper-root", type=Path, required=True)

    run_parser = subparsers.add_parser("run", help="validate a completed repair run")
    run_parser.add_argument("--bundle", type=Path, required=True)
    run_parser.add_argument("--paper-root", type=Path, required=True)
    run_parser.add_argument("--run-dir", type=Path, required=True)

    for name, help_text in (
        ("validate-rereview-result", "validate reviewer output before ledger merge"),
        ("merge-rereview-result", "validate and atomically merge reviewer output into the repair ledger"),
    ):
        rereview_parser = subparsers.add_parser(name, help=help_text)
        rereview_parser.add_argument("--bundle", type=Path, required=True)
        rereview_parser.add_argument("--paper-root", type=Path, required=True)
        rereview_parser.add_argument("--run-dir", type=Path, required=True)

    command_parser = subparsers.add_parser(
        "resolve-command",
        help="print one exact allowlisted command; execution requires separate current-user authorization",
    )
    command_parser.add_argument("--bundle", type=Path, required=True)
    command_parser.add_argument("--paper-root", type=Path, required=True)
    command_parser.add_argument("--id", required=True)

    subparsers.add_parser("self-test", help="run deterministic validator checks")
    args = parser.parse_args()

    if args.command == "bundle":
        errors, _, _ = validate_bundle(args.bundle.absolute(), args.paper_root.absolute())
    elif args.command == "run":
        errors = validate_run(args.bundle.absolute(), args.paper_root.absolute(), args.run_dir.absolute())
    elif args.command in {"validate-rereview-result", "merge-rereview-result"}:
        run_dir = args.run_dir.absolute()
        if args.command == "validate-rereview-result":
            errors, _ = validate_rereview_result(
                args.bundle.absolute(),
                args.paper_root.absolute(),
                run_dir,
            )
        else:
            errors = merge_rereview_result(
                args.bundle.absolute(),
                args.paper_root.absolute(),
                run_dir,
            )
    elif args.command == "resolve-command":
        return print_command(args.bundle.absolute(), args.paper_root.absolute(), args.id)
    else:
        errors = self_test()

    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
