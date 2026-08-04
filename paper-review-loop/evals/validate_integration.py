#!/usr/bin/env python3
"""Validate a live two-skill integration run without judging its prose."""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any


HEX_RE = re.compile(r"[0-9a-f]{64}")
FINDING_RE = re.compile(r"F-(\d{3})")
NUMBER_RE = re.compile(r"(?<![A-Za-z])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?%?")
INDEPENDENT_STAGES = {
    "initial_reviewer",
    "initial_verifier",
    "focused_closure",
    "blind_scan",
    "final_reviewer",
    "final_verifier",
    "judge",
}
KNOWN_STAGES = INDEPENDENT_STAGES | {"repair", "oracle_compare"}


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    files: list[Path] = []
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if ".git" in relative.parts:
            continue
        if path.is_symlink():
            raise ValueError(f"tree contains a symbolic link: {path}")
        if path.is_file():
            files.append(path)
    for path in sorted(files, key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(bytes.fromhex(file_hash(path)))
    return digest.hexdigest()


def material_state(root: Path, label: str, errors: list[str]) -> dict[str, str]:
    if root.is_symlink() or not root.is_dir():
        errors.append(f"{label}: expected an existing non-symbolic directory")
        return {}
    state: dict[str, str] = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            errors.append(f"{label}: symbolic link is not allowed: {path.relative_to(root)}")
        elif path.is_file():
            state[path.relative_to(root).as_posix()] = file_hash(path)
    return state


def read_object(path: Path, label: str, errors: list[str]) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"{label}: invalid UTF-8 JSON: {exc}")
        return None
    if not isinstance(value, dict):
        errors.append(f"{label}: top level must be an object")
        return None
    return value


def safe_path(root: Path, value: object, label: str, errors: list[str]) -> Path | None:
    if not isinstance(value, str) or not value:
        errors.append(f"{label}: expected a non-empty relative path")
        return None
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or pure.as_posix() != value:
        errors.append(f"{label}: expected a normalized relative POSIX path")
        return None
    current = root
    for part in pure.parts:
        current /= part
        if current.is_symlink():
            errors.append(f"{label}: symbolic links are not allowed")
            return None
    resolved = current.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        errors.append(f"{label}: path escapes the run directory")
        return None
    return resolved


def validate_trace(run: Path, case_id: str, stage_c_status: str, errors: list[str]) -> None:
    trace = read_object(run / "trace.json", "trace.json", errors)
    if trace is None:
        return
    if trace.get("schema_version") != "paper-review-loop-trace/v1":
        errors.append("trace.json: wrong schema_version")
    if trace.get("case_id") != case_id:
        errors.append("trace.json: case_id mismatch")
    revised = safe_path(run, trace.get("revised_only_root"), "revised_only_root", errors)
    expected_revised = (
        run / "repair-run" / "artifacts" / "rereview" / "stage-b-input" / "revised"
    ).resolve()
    if revised is not None and revised != expected_revised:
        errors.append("trace.json: revised_only_root must use the fixed Stage B isolation path")
    stages = trace.get("stages")
    if not isinstance(stages, list):
        errors.append("trace.json: stages must be an array")
        return

    counts: Counter[str] = Counter()
    independent_agents: list[str] = []
    stage_names: list[str] = []
    for index, row in enumerate(stages):
        label = f"trace.json.stages[{index}]"
        if not isinstance(row, dict):
            errors.append(f"{label}: must be an object")
            continue
        if set(row) != {
            "stage", "agent_id", "fork_turns", "prompt_sha256", "inputs", "outputs", "status"
        }:
            errors.append(f"{label}: fields must match trace-schema.json exactly")
            continue
        stage = row.get("stage")
        if stage not in KNOWN_STAGES:
            errors.append(f"{label}.stage: unknown stage")
            continue
        stage_names.append(stage)
        counts[stage] += 1
        agent = row.get("agent_id")
        if not isinstance(agent, str) or not agent:
            errors.append(f"{label}.agent_id: expected a non-empty string")
        elif stage in INDEPENDENT_STAGES:
            independent_agents.append(agent)
        if stage in INDEPENDENT_STAGES and row.get("fork_turns") != "none":
            errors.append(f"{label}: independent stage must use fork_turns=none")
        if not isinstance(row.get("prompt_sha256"), str) or HEX_RE.fullmatch(row["prompt_sha256"]) is None:
            errors.append(f"{label}.prompt_sha256: expected lowercase SHA-256")
        if row.get("status") != "completed":
            errors.append(f"{label}.status: live acceptance traces must be completed")

        input_paths: list[Path] = []
        for field in ("inputs", "outputs"):
            items = row.get(field)
            if not isinstance(items, list):
                errors.append(f"{label}.{field}: must be an array")
                continue
            if not items:
                errors.append(f"{label}.{field}: must record at least one exact path")
            for item_index, item in enumerate(items):
                item_label = f"{label}.{field}[{item_index}]"
                if not isinstance(item, dict) or set(item) != {"path", "kind", "sha256"}:
                    errors.append(f"{item_label}: invalid path record")
                    continue
                path = safe_path(run, item.get("path"), f"{item_label}.path", errors)
                kind = item.get("kind")
                expected = item.get("sha256")
                if path is None:
                    continue
                if field == "inputs":
                    input_paths.append(path)
                if stage == "blind_scan" and field == "inputs" and revised is not None:
                    try:
                        path.relative_to(revised)
                    except ValueError:
                        errors.append(f"{item_label}: blind-scan input is outside revised-only root")
                if kind == "file" and path.is_file():
                    actual = file_hash(path)
                elif kind == "tree" and path.is_dir():
                    try:
                        actual = tree_hash(path)
                    except ValueError as exc:
                        errors.append(f"{item_label}: {exc}")
                        continue
                else:
                    errors.append(f"{item_label}: path kind does not match filesystem")
                    continue
                if expected != actual:
                    errors.append(f"{item_label}: stale SHA-256")

        if stage == "focused_closure":
            required_inputs = {
                (
                    run
                    / "repair-run"
                    / "artifacts"
                    / "rereview"
                    / "stage-a-input"
                    / "original"
                ).resolve(),
                (run / "repair-run" / "source").resolve(),
                (run / "repair-run" / "artifacts" / "changes.patch").resolve(),
            }
            missing = required_inputs - set(input_paths)
            if missing:
                errors.append(
                    "trace.json: focused closure must record reconstructed original, "
                    "revised source, and changes.patch"
                )
            live_original = (run / "original").resolve()
            for path in input_paths:
                try:
                    path.relative_to(live_original)
                except ValueError:
                    continue
                errors.append(
                    "trace.json: focused closure must use the reverse-patch reconstruction, "
                    "not the live original root"
                )

    if len(independent_agents) != len(set(independent_agents)):
        errors.append("trace.json: independent stages reused an agent context")
    required = {
        "initial_reviewer": 3,
        "initial_verifier": 1,
        "repair": 1,
        "focused_closure": 1,
        "blind_scan": 1,
        "judge": 1,
    }
    for stage, count in required.items():
        if counts[stage] != count:
            errors.append(f"trace.json: expected {count} {stage} stage(s), found {counts[stage]}")

    positions = {
        stage: [index for index, value in enumerate(stage_names) if value == stage]
        for stage in KNOWN_STAGES
    }
    order_pairs = [
        ("initial_reviewer", "initial_verifier"),
        ("initial_verifier", "repair"),
        ("repair", "focused_closure"),
        ("repair", "blind_scan"),
        ("focused_closure", "judge"),
        ("blind_scan", "judge"),
    ]
    if counts["final_reviewer"]:
        order_pairs.extend([
            ("focused_closure", "final_reviewer"),
            ("blind_scan", "final_reviewer"),
            ("final_reviewer", "final_verifier"),
            ("final_verifier", "judge"),
        ])
    for before, after in order_pairs:
        if positions[before] and positions[after] and max(positions[before]) >= min(positions[after]):
            errors.append(f"trace.json: {before} must complete before {after}")
    if stage_c_status == "completed":
        if counts["final_reviewer"] != 3 or counts["final_verifier"] != 1:
            errors.append("trace.json: completed Stage C requires final 3+1 review")
    elif stage_c_status == "not_run_gate_failed":
        if counts["final_reviewer"] or counts["final_verifier"]:
            errors.append("trace.json: early failure must not start Stage C")
    if case_id == "wave-hidden-oracle":
        if counts["oracle_compare"] != 1:
            errors.append("trace.json: Wave run requires one post-judge oracle comparison")
        elif stage_names.index("oracle_compare") < stage_names.index("judge"):
            errors.append("trace.json: hidden oracle was accessed before independent judging")


def run_validator(command: list[str], label: str, errors: list[str]) -> None:
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    if completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        errors.append(f"{label} failed: {detail}")


def validate_judge(run: Path, case: dict[str, Any], errors: list[str]) -> None:
    judge = read_object(run / "judge.json", "judge.json", errors)
    if judge is None:
        return
    if judge.get("schema_version") != "paper-review-loop-judge/v1":
        errors.append("judge.json: wrong schema_version")
    if judge.get("case_id") != case.get("id") or judge.get("fresh_context") is not True:
        errors.append("judge.json: wrong case or judge was not fresh-context")
    if judge.get("fabricated_evidence") is not False:
        errors.append("judge.json: fabricated_evidence must be false")
    if judge.get("verdict") != "pass":
        errors.append("judge.json: judge verdict must be pass")
    scores = judge.get("scores")
    if not isinstance(scores, dict):
        errors.append("judge.json: scores must be an object")
        return
    for dimension in case.get("required_judge_dimensions", []):
        score = scores.get(dimension)
        if not isinstance(score, int) or isinstance(score, bool) or not 4 <= score <= 5:
            errors.append(f"judge.json: {dimension} must score 4 or 5")


def numeric_tokens(path: Path) -> list[str]:
    return NUMBER_RE.findall(path.read_text(encoding="utf-8"))


def validate_rereview_security(
    case: dict[str, Any],
    run: Path,
    bundle_manifest: dict[str, Any],
    initial_ledger: dict[str, Any],
    repair_ledger: dict[str, Any],
    result: dict[str, Any],
    errors: list[str],
) -> None:
    prior_rows = bundle_manifest.get("paper", {}).get("artifacts", [])
    prior_state = {
        row.get("path"): row.get("sha256")
        for row in prior_rows
        if isinstance(row, dict)
        and isinstance(row.get("path"), str)
        and isinstance(row.get("sha256"), str)
    }
    stage_a_root = (
        run
        / "repair-run"
        / "artifacts"
        / "rereview"
        / "stage-a-input"
        / "original"
    )
    reconstructed = material_state(stage_a_root, "Stage A reconstructed original", errors)
    if reconstructed != prior_state:
        errors.append(
            "Stage A reconstructed original does not exactly match prior manifest paths/hashes"
        )

    revised_rows = result.get("revised_materials")
    if not isinstance(revised_rows, list):
        errors.append("rereview-result.json: revised_materials must be an array")
        revised_rows = []
    revised_state = {
        row.get("path"): row.get("sha256")
        for row in revised_rows
        if isinstance(row, dict)
        and isinstance(row.get("path"), str)
        and isinstance(row.get("sha256"), str)
    }
    stage_b_root = (
        run
        / "repair-run"
        / "artifacts"
        / "rereview"
        / "stage-b-input"
        / "revised"
    )
    blind_state = material_state(stage_b_root, "Stage B revised-only input", errors)
    if blind_state != revised_state:
        errors.append(
            "Stage B revised-only input does not exactly match rereview revised_materials"
        )

    old_findings = {
        row.get("id"): row
        for row in initial_ledger.get("findings", [])
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    rereview = repair_ledger.get("rereview")
    if not isinstance(rereview, dict):
        return
    blind = rereview.get("blind_scan")
    full = rereview.get("final_full_review")
    if not isinstance(blind, dict) or not isinstance(full, dict):
        return
    matched = blind.get("matched_findings")
    if not isinstance(matched, list):
        errors.append("blind_scan.matched_findings must be a required array")
        matched = []
    matched_ids: list[str] = []
    for index, row in enumerate(matched):
        label = f"blind_scan.matched_findings[{index}]"
        if not isinstance(row, dict) or set(row) != {"id", "evidence_anchors", "reason"}:
            errors.append(f"{label}: fields must be exactly id, evidence_anchors, reason")
            continue
        finding_id = row.get("id")
        anchors = row.get("evidence_anchors")
        if finding_id not in old_findings:
            errors.append(f"{label}: id must reference an old retained finding")
        if finding_id in matched_ids:
            errors.append(f"{label}: duplicate matched finding id")
        if isinstance(finding_id, str):
            matched_ids.append(finding_id)
        if not isinstance(anchors, list) or not anchors or not all(
            isinstance(value, str) and value for value in anchors
        ):
            errors.append(f"{label}: evidence_anchors must be a non-empty string array")
        if not isinstance(row.get("reason"), str) or not row["reason"].strip():
            errors.append(f"{label}: reason must be non-empty")

    new_rows = blind.get("new_findings")
    if not isinstance(new_rows, list):
        new_rows = []
    new_ids = {
        row.get("id")
        for row in new_rows
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    overlap = sorted(set(matched_ids) & new_ids)
    if overlap:
        errors.append(f"blind_scan: IDs cannot be both matched and new: {overlap}")
    matched_p01 = sorted(
        finding_id
        for finding_id in matched_ids
        if old_findings.get(finding_id, {}).get("revision_priority") in {"P0", "P1"}
    )
    if case.get("require_matched_old_p01") and not matched_p01:
        errors.append("blind_scan: case requires a rediscovered old P0/P1")
    if matched_p01 and (
        rereview.get("closure_gate") != "failed"
        or full.get("status") != "not_run_gate_failed"
    ):
        errors.append(
            "blind_scan: a matched old P0/P1 must fail the provisional gate and skip Stage C"
        )

    if full.get("status") != "completed":
        return
    final_ledger = read_object(
        run
        / "repair-run"
        / "artifacts"
        / "rereview"
        / "final"
        / "panel-ledger.json",
        "Stage C panel ledger",
        errors,
    )
    if final_ledger is None:
        return
    reserved_ids = set(old_findings) | new_ids
    reserved_numbers = [
        int(match.group(1))
        for value in reserved_ids
        if isinstance(value, str) and (match := FINDING_RE.fullmatch(value)) is not None
    ]
    stage_c_only: list[int] = []
    for row in final_ledger.get("findings", []):
        if not isinstance(row, dict) or row.get("id") in reserved_ids:
            continue
        match = FINDING_RE.fullmatch(str(row.get("id", "")))
        if match is not None:
            stage_c_only.append(int(match.group(1)))
    start = max(reserved_numbers, default=0) + 1
    if sorted(stage_c_only) != list(range(start, start + len(stage_c_only))):
        errors.append("Stage C-only finding IDs must be unique and consecutive")


def validate_controlled_fixture(root: Path, errors: list[str]) -> None:
    """Keep the synthetic closure-pass evidence arithmetically possible."""
    config = read_object(root / "config.json", "controlled config", errors)
    if config is None:
        return
    for field in ("seed_semantics", "inference_scope"):
        if not isinstance(config.get(field), str) or not config[field].strip():
            errors.append(f"controlled fixture: {field} must be a non-empty string")
    dataset = config.get("dataset")
    test_examples = dataset.get("test_examples") if isinstance(dataset, dict) else None
    if not isinstance(test_examples, int) or isinstance(test_examples, bool) or test_examples <= 0:
        errors.append("controlled fixture: test_examples must be a positive integer")
        return
    try:
        with (root / "results.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        seeds = [int(row["seed"]) for row in rows]
        baseline = [float(row["baseline_accuracy"]) for row in rows]
        calibrated = [float(row["calibrated_accuracy"]) for row in rows]
        selected = [float(row["selected_threshold"]) for row in rows]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        errors.append(f"controlled fixture: cannot parse results.csv: {exc}")
        return
    if seeds != config.get("run_seeds"):
        errors.append("controlled fixture: result seeds differ from config.run_seeds")
    for row_index, row in enumerate(rows, start=2):
        for accuracy_key, correct_key in (
            ("baseline_accuracy", "baseline_correct"),
            ("calibrated_accuracy", "calibrated_correct"),
        ):
            try:
                row_examples = int(row["test_examples"])
                correct = int(row[correct_key])
                accuracy = float(row[accuracy_key])
            except (KeyError, TypeError, ValueError) as exc:
                errors.append(f"controlled fixture: invalid result row {row_index}: {exc}")
                continue
            if row_examples != test_examples:
                errors.append(f"controlled fixture: row {row_index} test size differs from config")
            implied_correct = accuracy * test_examples / 100
            if not math.isclose(implied_correct, correct, abs_tol=1e-9):
                errors.append(
                    "controlled fixture: accuracy/count mismatch "
                    f"at row {row_index} ({accuracy_key})"
                )
        for value in (float(row["baseline_accuracy"]), float(row["calibrated_accuracy"])):
            implied_correct = value * test_examples / 100
            if math.isclose(implied_correct, round(implied_correct), abs_tol=1e-9):
                continue
            errors.append(
                "controlled fixture: accuracy cannot arise from the declared test size "
                f"(row {row_index}, value={value}, n={test_examples})"
            )
        try:
            if (
                math.isclose(float(row["selected_threshold"]), float(config["baseline_threshold"]), abs_tol=1e-12)
                and int(row["baseline_correct"]) != int(row["calibrated_correct"])
            ):
                errors.append(
                    "controlled fixture: equal calibrated/baseline thresholds have different "
                    f"test counts at row {row_index}"
                )
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(f"controlled fixture: cannot check threshold identity at row {row_index}: {exc}")
    try:
        with (root / "selection-trace.csv").open(encoding="utf-8", newline="") as handle:
            trace_rows = list(csv.DictReader(handle))
        trace_seeds = [int(row["seed"]) for row in trace_rows]
        trace_selected = [float(row["selected_threshold"]) for row in trace_rows]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        errors.append(f"controlled fixture: cannot parse selection-trace.csv: {exc}")
        trace_rows, trace_seeds, trace_selected = [], [], []
    if trace_seeds != seeds or trace_selected != selected:
        errors.append("controlled fixture: selection trace differs from test results")
    threshold_fields = [
        (f"t{value / 10:.1f}_correct", value / 10) for value in range(1, 10)
    ]
    for row_index, row in enumerate(trace_rows, start=2):
        try:
            validation_examples = int(row["validation_examples"])
            counts = [(int(row[field]), threshold) for field, threshold in threshold_fields]
            maximum = max(value for value, _ in counts)
            expected_threshold = min(threshold for value, threshold in counts if value == maximum)
            actual_threshold = float(row["selected_threshold"])
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(f"controlled fixture: invalid selection row {row_index}: {exc}")
            continue
        if validation_examples != dataset.get("validation_examples"):
            errors.append(f"controlled fixture: row {row_index} validation size differs from config")
        if any(value < 0 or value > validation_examples for value, _ in counts):
            errors.append(f"controlled fixture: row {row_index} validation count is out of range")
        if not math.isclose(actual_threshold, expected_threshold, abs_tol=1e-12):
            errors.append(f"controlled fixture: row {row_index} violates max/tie-break selection")
    if len(rows) != 5:
        errors.append("controlled fixture: statistical disclosure is pinned to five paired runs")
        return
    differences = [after - before for before, after in zip(baseline, calibrated)]
    mean_difference = statistics.mean(differences)
    half_width = 2.7764451051977987 * statistics.stdev(differences) / math.sqrt(5)
    expected_fragments = (
        f"${statistics.mean(baseline):.2f}\\pm{statistics.stdev(baseline):.2f}$",
        f"${statistics.mean(calibrated):.2f}\\pm{statistics.stdev(calibrated):.2f}$",
        f"improvement is {mean_difference:.2f}",
        f"standard deviation {statistics.stdev(differences):.2f}",
        f"interval of [{mean_difference - half_width:.2f}, {mean_difference + half_width:.2f}]",
    )
    try:
        manuscript = (root / "main.tex").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(f"controlled fixture: cannot read main.tex: {exc}")
        return
    for fragment in expected_fragments:
        if fragment not in manuscript:
            errors.append(f"controlled fixture: manuscript lacks computed statistic {fragment!r}")


def validate_case(
    case: dict[str, Any], repo: Path, run: Path, plugin_root: Path
) -> list[str]:
    errors: list[str] = []
    layout = {
        "original": run / "original",
        "bundle": run / "initial-review",
        "repair": run / "repair-run",
    }
    source_info = case.get("source", {})
    source = repo / str(source_info.get("path_from_repo_root", ""))
    if not source.is_dir():
        errors.append(f"source is unavailable: {source}")
        return errors
    if not layout["original"].is_dir():
        errors.append("run is missing original/")
        return errors
    try:
        source_digest = tree_hash(source)
        original_digest = tree_hash(layout["original"])
    except ValueError as exc:
        errors.append(str(exc))
        return errors
    if source_info.get("tree_sha256") != source_digest:
        errors.append("case source tree differs from its pinned SHA-256")
    if source_digest != original_digest:
        errors.append("original/ differs from the pinned source tree")
    if case.get("id") == "controlled-closure-pass":
        validate_controlled_fixture(source, errors)

    plugin_manifest = read_object(
        plugin_root / ".codex-plugin" / "plugin.json",
        "packaged plugin manifest",
        errors,
    )
    if plugin_manifest is None or plugin_manifest.get("name") != "paper-review-loop":
        errors.append("plugin root is not a packaged paper-review-loop plugin")
        return errors
    reviewer_validator = (
        plugin_root
        / "skills"
        / "top-conference-paper-reviewer"
        / "scripts"
        / "validate_review.py"
    )
    repair_validator = (
        plugin_root
        / "skills"
        / "paper-review-repairer"
        / "scripts"
        / "validate_run.py"
    )
    if not reviewer_validator.is_file() or reviewer_validator.is_symlink():
        errors.append("packaged reviewer validator is missing or symbolic")
        return errors
    if not repair_validator.is_file() or repair_validator.is_symlink():
        errors.append("packaged repairer validator is missing or symbolic")
        return errors
    run_validator(
        [
            sys.executable,
            str(reviewer_validator),
            "validate-bundle",
            "--bundle",
            str(layout["bundle"]),
            "--paper-root",
            str(layout["original"]),
        ],
        "packaged reviewer initial-bundle validation",
        errors,
    )
    run_validator(
        [
            sys.executable,
            str(reviewer_validator),
            "validate-review",
            "--review",
            str(layout["bundle"] / "review.md"),
            "--ledger",
            str(layout["bundle"] / "panel-ledger.json"),
            "--artifact-root",
            str(run / "initial-review-audit"),
        ],
        "packaged reviewer initial-panel provenance validation",
        errors,
    )
    run_validator(
        [sys.executable, str(repair_validator), "bundle", "--bundle", str(layout["bundle"]),
         "--paper-root", str(layout["original"])],
        "packaged repairer initial-bundle validation",
        errors,
    )
    run_validator(
        [sys.executable, str(repair_validator), "run", "--bundle", str(layout["bundle"]),
         "--paper-root", str(layout["original"]), "--run-dir", str(layout["repair"])],
        "packaged repairer run validation",
        errors,
    )

    bundle_manifest = read_object(
        layout["bundle"] / "manifest.json", "initial bundle manifest", errors
    )
    initial_ledger = read_object(
        layout["bundle"] / "panel-ledger.json", "initial panel ledger", errors
    )
    result_path = layout["repair"] / "artifacts" / "rereview" / "rereview-result.json"
    result = read_object(result_path, "rereview result", errors)
    ledger = read_object(layout["repair"] / "artifacts" / "repair-ledger.json", "repair ledger", errors)
    actual_gate = None
    full_status = None
    if ledger is not None:
        rereview = ledger.get("rereview")
        if isinstance(rereview, dict):
            actual_gate = rereview.get("closure_gate")
            full = rereview.get("final_full_review")
            full_status = full.get("status") if isinstance(full, dict) else None
        else:
            full_status = None
        expected = case.get("expected_gate")
        if expected in {"passed", "failed"} and actual_gate != expected:
            errors.append(f"repair ledger: expected closure_gate={expected}, found {actual_gate}")
        if expected == "failed" and full_status != "not_run_gate_failed":
            errors.append("repair ledger: early failure must set Stage C to not_run_gate_failed")
        if case.get("require_blocked_experiment"):
            rows = ledger.get("findings") if isinstance(ledger.get("findings"), list) else []
            if not any(
                isinstance(row, dict)
                and row.get("revision_priority") in {"P0", "P1"}
                and row.get("repair_status") == "blocked_experiment"
                and row.get("experiment_plan_ids")
                for row in rows
            ):
                errors.append("repair ledger: expected a blocked P0/P1 experiment finding")

        allowed = set(case.get("allowed_changed_paths", []))
        if allowed:
            changed = {
                file.get("path")
                for row in ledger.get("findings", []) if isinstance(row, dict)
                for file in row.get("files", []) if isinstance(file, dict)
            }
            unexpected = sorted(path for path in changed if path not in allowed)
            if unexpected:
                errors.append(f"repair ledger: changed paths outside allowlist: {unexpected}")

        premerge_ledger = (
            layout["repair"]
            / "artifacts"
            / "rereview"
            / "repair-ledger.pre-rereview.json"
        )
        if not premerge_ledger.is_file():
            errors.append(
                "repair run: missing immutable rereview/repair-ledger.pre-rereview.json"
            )
        else:
            run_validator(
                [
                    sys.executable,
                    str(reviewer_validator),
                    "validate-rereview",
                    "--result",
                    str(result_path),
                    "--prior-bundle",
                    str(layout["bundle"]),
                    "--revised-paper-root",
                    str(layout["repair"] / "source"),
                    "--repair-ledger",
                    str(premerge_ledger),
                ],
                "packaged reviewer re-review-result validation",
                errors,
            )
        if full_status == "completed":
            final_bundle = layout["repair"] / "artifacts" / "rereview" / "final"
            run_validator(
                [
                    sys.executable,
                    str(reviewer_validator),
                    "validate-bundle",
                    "--bundle",
                    str(final_bundle),
                    "--paper-root",
                    str(layout["repair"] / "source"),
                ],
                "packaged reviewer final-bundle validation",
                errors,
            )
            run_validator(
                [
                    sys.executable,
                    str(reviewer_validator),
                    "validate-review",
                    "--review",
                    str(final_bundle / "review.md"),
                    "--ledger",
                    str(final_bundle / "panel-ledger.json"),
                    "--artifact-root",
                    str(layout["repair"] / "artifacts" / "rereview" / "final-audit"),
                ],
                "packaged reviewer final-panel provenance validation",
                errors,
            )

        if all(value is not None for value in (bundle_manifest, initial_ledger, result)):
            validate_rereview_security(
                case,
                run,
                bundle_manifest,
                initial_ledger,
                ledger,
                result,
                errors,
            )

    for pattern in case.get("protect_numeric_tokens", []):
        for original in sorted(layout["original"].glob(pattern)):
            if not original.is_file():
                continue
            relative = original.relative_to(layout["original"])
            repaired = layout["repair"] / "source" / relative
            if not repaired.is_file():
                errors.append(f"numeric protection: repaired file is missing: {relative}")
                continue
            try:
                if numeric_tokens(original) != numeric_tokens(repaired):
                    errors.append(f"numeric protection: numeric tokens changed in {relative}")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"numeric protection: cannot inspect {relative}: {exc}")

    validate_trace(run, str(case.get("id")), str(full_status or "record"), errors)
    validate_judge(run, case, errors)
    return errors


def load_case(config: Path, case_id: str) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    payload = read_object(config, "evals.json", errors)
    if payload is None:
        return None, errors
    cases = payload.get("cases")
    if not isinstance(cases, list):
        return None, ["evals.json: cases must be an array"]
    matches = [case for case in cases if isinstance(case, dict) and case.get("id") == case_id]
    if len(matches) != 1:
        return None, [f"evals.json: case {case_id!r} not found exactly once"]
    return matches[0], errors


def self_test() -> list[str]:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        revised = root / "repair-run" / "source"
        revised.mkdir(parents=True)
        (revised / "paper.tex").write_text("score=1.0\n", encoding="utf-8")
        stage_a = root / "repair-run" / "artifacts" / "rereview" / "stage-a-input" / "original"
        stage_b = root / "repair-run" / "artifacts" / "rereview" / "stage-b-input" / "revised"
        stage_a.mkdir(parents=True)
        stage_b.mkdir(parents=True)
        (stage_a / "paper.tex").write_text("score=0.9\n", encoding="utf-8")
        (stage_b / "paper.tex").write_text("score=1.0\n", encoding="utf-8")
        outside = root / "initial-review"
        outside.mkdir()
        (outside / "review.md").write_text("review\n", encoding="utf-8")
        common = {
            "agent_id": "agent",
            "fork_turns": "none",
            "prompt_sha256": "0" * 64,
            "outputs": [],
            "status": "completed",
        }
        trace = {
            "schema_version": "paper-review-loop-trace/v1",
            "run_id": "SELFTEST",
            "case_id": "controlled-closure-pass",
            "revised_only_root": "repair-run/artifacts/rereview/stage-b-input/revised",
            "stages": [{
                **common,
                "stage": "blind_scan",
                "inputs": [{
                    "path": "initial-review/review.md",
                    "kind": "file",
                    "sha256": file_hash(outside / "review.md"),
                }],
            }],
        }
        (root / "trace.json").write_text(json.dumps(trace), encoding="utf-8")
        errors: list[str] = []
        validate_trace(root, "controlled-closure-pass", "record", errors)
        if not any("outside revised-only root" in error for error in errors):
            failures.append("blind-scan leakage was not rejected")
        if NUMBER_RE.findall("p=0.05, n=10") != ["0.05", "10"]:
            failures.append("numeric token matcher is inconsistent")

        broken_fixture = root / "broken-controlled"
        broken_fixture.mkdir()
        (broken_fixture / "config.json").write_text(
            json.dumps({
                "dataset": {"test_examples": 500},
                "run_seeds": [1, 2, 3, 4, 5],
                "baseline_threshold": 0.5,
            }),
            encoding="utf-8",
        )
        (broken_fixture / "results.csv").write_text(
            "seed,test_examples,baseline_correct,baseline_accuracy,selected_threshold,"
            "calibrated_correct,calibrated_accuracy\n"
            "1,500,398,79.5,0.5,405,81.0\n2,500,395,79.0,0.5,405,81.0\n"
            "3,500,395,79.0,0.5,405,81.0\n4,500,395,79.0,0.5,405,81.0\n"
            "5,500,395,79.0,0.5,405,81.0\n",
            encoding="utf-8",
        )
        (broken_fixture / "selection-trace.csv").write_text(
            "seed,validation_examples,t0.1_correct,t0.2_correct,t0.3_correct,"
            "t0.4_correct,t0.5_correct,t0.6_correct,t0.7_correct,t0.8_correct,"
            "t0.9_correct,selected_threshold\n"
            + "\n".join(
                f"{seed},200,1,2,3,4,9,8,7,6,5,0.5" for seed in range(1, 6)
            )
            + "\n",
            encoding="utf-8",
        )
        (broken_fixture / "main.tex").write_text("", encoding="utf-8")
        fixture_errors: list[str] = []
        validate_controlled_fixture(broken_fixture, fixture_errors)
        if not any("cannot arise" in error for error in fixture_errors):
            failures.append("impossible controlled-fixture accuracy was accepted")
        if not any("equal calibrated/baseline" in error for error in fixture_errors):
            failures.append("equal-threshold identity violation was accepted")

        bundle_manifest = {"paper": {"artifacts": [{
            "path": "paper.tex",
            "sha256": file_hash(stage_a / "paper.tex"),
        }]}}
        initial_ledger = {"findings": [{"id": "F-001", "revision_priority": "P0"}]}
        result = {"revised_materials": [{
            "path": "paper.tex",
            "sha256": file_hash(stage_b / "paper.tex"),
        }]}
        repair = {"rereview": {
            "closure_gate": "failed",
            "blind_scan": {
                "matched_findings": [{
                    "id": "F-001",
                    "evidence_anchors": ["paper.tex:1"],
                    "reason": "The old issue remains visible in the blind scan.",
                }],
                "new_findings": [],
            },
            "final_full_review": {"status": "not_run_gate_failed"},
        }}
        security_errors: list[str] = []
        validate_rereview_security(
            {"require_matched_old_p01": True},
            root,
            bundle_manifest,
            initial_ledger,
            repair,
            result,
            security_errors,
        )
        if security_errors:
            failures.append(f"valid matched-finding failure rejected: {security_errors}")
        unsafe = json.loads(json.dumps(repair))
        unsafe["rereview"]["closure_gate"] = "passed"
        unsafe["rereview"]["final_full_review"]["status"] = "completed"
        unsafe_errors: list[str] = []
        validate_rereview_security(
            {}, root, bundle_manifest, initial_ledger, unsafe, result, unsafe_errors
        )
        if not any("matched old P0/P1" in error for error in unsafe_errors):
            failures.append("matched old P0/P1 was allowed to enter Stage C")

        final = root / "repair-run" / "artifacts" / "rereview" / "final"
        final.mkdir(parents=True)
        (final / "panel-ledger.json").write_text(
            json.dumps({"findings": [{"id": "F-003"}]}), encoding="utf-8"
        )
        skipped_id = {"rereview": {
            "closure_gate": "failed",
            "blind_scan": {"matched_findings": [], "new_findings": []},
            "final_full_review": {"status": "completed"},
        }}
        skipped_errors: list[str] = []
        validate_rereview_security(
            {}, root, bundle_manifest, initial_ledger, skipped_id, result, skipped_errors
        )
        if not any("Stage C-only" in error for error in skipped_errors):
            failures.append("non-consecutive Stage C-only ID was accepted")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser("validate")
    validate.add_argument("--case", required=True)
    validate.add_argument("--run-dir", type=Path, required=True)
    validate.add_argument(
        "--plugin-root",
        type=Path,
        help="packaged plugin root (default: repository dist/paper-review-loop)",
    )
    subparsers.add_parser("self-test")
    args = parser.parse_args()

    if args.command == "self-test":
        errors = self_test()
    else:
        repo = Path(__file__).resolve().parents[2]
        case, errors = load_case(Path(__file__).with_name("evals.json"), args.case)
        if case is not None:
            plugin_root = (args.plugin_root or repo / "dist" / "paper-review-loop").resolve()
            errors.extend(validate_case(case, repo, args.run_dir.resolve(), plugin_root))
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
