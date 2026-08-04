#!/usr/bin/env python3
"""Build the two standalone skills and their combined Codex plugin."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath


PLUGIN_NAME = "paper-review-loop"
SKILL_FILES = {
    "top-conference-paper-reviewer": (
        "SKILL.md",
        "NOTICE.md",
        "references/panel-protocol.md",
        "references/report-template.md",
        "references/review-checklist.md",
        "scripts/validate_review.py",
    ),
    "paper-review-repairer": (
        "README.md",
        "README.zh-CN.md",
        "SKILL.md",
        "references/handoff-contract.md",
        "references/repair-protocol.md",
        "scripts/validate_run.py",
    ),
}
FORBIDDEN_PARTS = {"evals", "__pycache__"}
FORBIDDEN_SUFFIXES = {".pdf", ".pyc", ".pyo"}
ZIP_TIME = (1980, 1, 1, 0, 0, 0)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_source(root: Path, relative: str) -> Path:
    posix = PurePosixPath(relative)
    if posix.is_absolute() or ".." in posix.parts or posix.as_posix() != relative:
        raise ValueError(f"invalid runtime path: {relative!r}")
    current = root
    for part in posix.parts:
        current /= part
        if current.is_symlink():
            raise ValueError(f"runtime path may not contain symlinks: {relative}")
    resolved = current.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"runtime path escapes skill root: {relative}") from exc
    if not resolved.is_file():
        raise FileNotFoundError(f"required runtime file is missing: {root.name}/{relative}")
    return resolved


def copy_runtime(skill_root: Path, destination: Path, files: tuple[str, ...]) -> None:
    for relative in files:
        source = safe_source(skill_root, relative)
        target = destination / PurePosixPath(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())


def archive(source_root: Path, archive_path: Path, archive_root: str) -> None:
    entries = sorted(path for path in source_root.rglob("*") if path.is_file())
    with zipfile.ZipFile(
        archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as output:
        for path in entries:
            relative = path.relative_to(source_root)
            if path.is_symlink():
                raise ValueError(f"archive source may not contain symlinks: {path}")
            if FORBIDDEN_PARTS.intersection(relative.parts):
                raise ValueError(f"forbidden archive path: {relative}")
            if path.suffix.lower() in FORBIDDEN_SUFFIXES:
                raise ValueError(f"forbidden archive type: {relative}")
            name = (PurePosixPath(archive_root) / PurePosixPath(relative.as_posix())).as_posix()
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            output.writestr(info, path.read_bytes(), compresslevel=9)


def validate_output(repo_root: Path, output: Path) -> Path:
    resolved = output.expanduser().resolve()
    repo = repo_root.resolve()
    if resolved == repo or resolved in repo.parents:
        raise ValueError("output may not be the repository or one of its parents")
    if repo in resolved.parents and resolved != repo / "dist":
        raise ValueError("repository-local output is restricted to the dist directory")
    return resolved


def replace_known(source: Path, target: Path) -> None:
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    os.replace(source, target)


def build(repo_root: Path, output: Path) -> dict[str, object]:
    project = repo_root / PLUGIN_NAME
    manifest = safe_source(project, ".codex-plugin/plugin.json")
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    if payload.get("name") != PLUGIN_NAME or payload.get("version") != "0.1.0":
        raise ValueError("plugin manifest name/version must be paper-review-loop 0.1.0")

    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="paper-review-loop-build-", dir=output.parent) as raw:
        staging = Path(raw)
        plugin = staging / PLUGIN_NAME
        (plugin / ".codex-plugin").mkdir(parents=True)
        (plugin / ".codex-plugin" / "plugin.json").write_bytes(manifest.read_bytes())
        copy_runtime(project, plugin, ("README.md", "README.zh-CN.md"))

        skill_archives: list[Path] = []
        for skill_name, files in SKILL_FILES.items():
            canonical = repo_root / skill_name
            plugin_skill = plugin / "skills" / skill_name
            copy_runtime(canonical, plugin_skill, files)

            standalone_root = staging / "standalone" / skill_name
            copy_runtime(canonical, standalone_root, files)
            skill_archive = staging / f"{skill_name}.skill"
            archive(standalone_root, skill_archive, skill_name)
            skill_archives.append(skill_archive)

        plugin_archive = staging / f"{PLUGIN_NAME}.zip"
        archive(plugin, plugin_archive, PLUGIN_NAME)

        targets = [plugin, plugin_archive, *skill_archives]
        for source in targets:
            replace_known(source, output / source.name)

    artifacts = []
    for name in (
        PLUGIN_NAME,
        f"{PLUGIN_NAME}.zip",
        "top-conference-paper-reviewer.skill",
        "paper-review-repairer.skill",
    ):
        path = output / name
        if path.is_file():
            artifacts.append({"path": str(path), "sha256": sha256(path)})
        else:
            artifacts.append({"path": str(path), "kind": "directory"})
    return {"plugin": PLUGIN_NAME, "version": "0.1.0", "artifacts": artifacts}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        help="output directory (default: repository dist/)",
    )
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[2]
    output = validate_output(repo_root, args.output or repo_root / "dist")
    print(json.dumps(build(repo_root, output), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
