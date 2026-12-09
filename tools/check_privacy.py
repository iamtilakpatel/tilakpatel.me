#!/usr/bin/env python3
"""Publication privacy guard.

One implementation, used in three places:

  * the release checklist (``python3 tools/check_privacy.py``),
  * the reusable ``.github/workflows/pages.yml`` build, which runs this file
    against the generated ``dist/`` before the deployment artifact is uploaded,
    so a human push, a manual dispatch and the automated publisher all pass the
    same gate, and
  * ``.github/workflows/update-opportunities.yml``, before the canonical dataset
    may be committed.

``tools/publish_opportunities.py`` imports :func:`check_payload` and
:func:`private_repository_paths`, and ``tools/test_publish_workflow.py``
exercises the CLI. ``tools/test_opportunities.py`` does *not* import this module
and keeps its own key-based privacy tests.

It enforces two independent rules:

1. No project marked ``repository_public: false`` in ``content/data.json`` may
   have its repository URL published anywhere in the generated site.
2. No research update may carry personal application data, credentials or a
   private repository URL.

Findings never echo the private URL itself — only the file that leaked it and a
redacted marker — because workflow logs are public on a public repository.

Exit codes: ``0`` clean, ``1`` leak found, ``2`` inconclusive (the guard could
not run: no private entry, no datasets, no files to scan).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterable, Iterator

ROOT = Path(__file__).resolve().parent.parent

PUBLIC_TEXT_EXTENSIONS = {
    ".html",
    ".htm",
    ".js",
    ".mjs",
    ".json",
    ".xml",
    ".css",
    ".txt",
    ".md",
    ".svg",
    ".webmanifest",
    ".map",
}

# Keys that belong to a visitor's private tracker (see the data contract §11).
# The dataset validator rejects these too; this is defence in depth for files
# the validator never sees (for example an incoming submission).
PERSONAL_KEYS = frozenset(
    {
        "progress",
        "personal",
        "personal_progress",
        "application_status",
        "application_progress",
        "favorite",
        "favourite",
        "favorites",
        "saved",
        "shortlist",
        "reminder",
        "reminder_on",
        "reminders",
        "next_action",
        "private_notes",
        "decision",
    }
)

# Credential-shaped strings that must never reach a log, an artifact or a commit.
CREDENTIAL_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


# ── traversal helpers ────────────────────────────────────────────────────────
def iter_objects(value: object) -> Iterator[dict]:
    """Yield every dict in a JSON tree, including the root."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_objects(child)


def iter_strings(value: object) -> Iterator[str]:
    """Yield every string in a JSON tree."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from iter_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_strings(child)


# ── rules ────────────────────────────────────────────────────────────────────
def private_repository_paths(data: object) -> set[str]:
    """Return the ``owner/repo`` paths of every non-public project repository.

    Driven purely by the ``repository_public`` flag, so un-flagging a project
    restores its links on the next build without touching this file.
    """
    paths: set[str] = set()
    for entry in iter_objects(data):
        if entry.get("repository_public") is not False:
            continue
        for value in iter_strings(entry):
            if "github.com/" not in value.lower():
                continue
            tail = value.lower().split("github.com/", 1)[1]
            paths.add(tail.split("?", 1)[0].split("#", 1)[0].rstrip("/"))
    return paths


def contains_private_url(text: str, private_paths: Iterable[str]) -> bool:
    lowered = text.lower()
    return any(("github.com/" + path) in lowered for path in private_paths)


def scan_files(root: Path, private_paths: Iterable[str]) -> list[str]:
    """Return the paths of generated/public files that leak a private URL."""
    leaks: list[str] = []
    root = Path(root)
    if not root.exists():
        return leaks
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in PUBLIC_TEXT_EXTENSIONS:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if contains_private_url(text, private_paths):
            leaks.append(str(path))
    return leaks


def forbidden_keys(value: object, where: str = "$") -> list[str]:
    """Find personal-tracker keys at any depth."""
    findings: list[str] = []

    def walk(node: object, path: str) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                if isinstance(key, str) and key.lower() in PERSONAL_KEYS:
                    findings.append(f"{path}.{key}")
                walk(child, f"{path}.{key}")
        elif isinstance(node, list):
            for index, child in enumerate(node):
                walk(child, f"{path}[{index}]")

    walk(value, where)
    return findings


def credential_findings(value: object) -> int:
    """Count credential-shaped strings (never returned, only counted)."""

    def walk(node: object) -> int:
        if isinstance(node, str):
            return sum(1 for pattern in CREDENTIAL_PATTERNS if pattern.search(node))
        if isinstance(node, dict):
            return sum(walk(child) for child in node.values())
        if isinstance(node, list):
            return sum(walk(child) for child in node)
        return 0

    return walk(value)


def check_payload(
    payload: object,
    private_paths: Iterable[str],
    label: str = "payload",
) -> list[str]:
    """Privacy findings for a research submission or dataset."""
    findings: list[str] = []
    for path in forbidden_keys(payload):
        findings.append(f"{label}: personal application key {path} is not publishable")
    for value in iter_strings(payload):
        if contains_private_url(value, private_paths):
            findings.append(f"{label}: contains a private repository URL (redacted)")
            break
    if credential_findings(payload):
        findings.append(f"{label}: contains a credential-shaped string (redacted)")
    return findings


def load_json(path: Path) -> object:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


# ── CLI ──────────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dist", default=str(ROOT / "dist"), help="generated site directory")
    parser.add_argument("--data", default=str(ROOT / "content" / "data.json"))
    parser.add_argument("--dataset", default=str(ROOT / "content" / "opportunities.json"))
    parser.add_argument(
        "--update",
        action="append",
        default=[],
        help="additional JSON payload to check (repeatable), e.g. an incoming research update",
    )
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    data_path = Path(args.data)
    dataset_path = Path(args.dataset)
    try:
        data = load_json(data_path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"✗ privacy check inconclusive: cannot read {data_path}: {exc}", file=sys.stderr)
        return 2

    private_paths = private_repository_paths(data)
    if not private_paths:
        print(
            "✗ privacy check inconclusive: content/data.json has no private repository entry",
            file=sys.stderr,
        )
        return 2

    findings: list[str] = []

    dist = Path(args.dist)
    files = [p for p in dist.rglob("*") if p.is_file()] if dist.exists() else []
    if not files:
        print(f"✗ privacy check inconclusive: no files under {dist}", file=sys.stderr)
        return 2

    leaks = scan_files(dist, private_paths)
    findings.extend(f"{path}: private repository URL (redacted)" for path in leaks)

    scanned_datasets = 0
    for candidate in [dataset_path] + [Path(p) for p in args.update]:
        if not candidate.exists():
            continue
        try:
            payload = load_json(candidate)
        except json.JSONDecodeError as exc:
            findings.append(f"{candidate}: not valid JSON ({exc})")
            continue
        scanned_datasets += 1
        findings.extend(check_payload(payload, private_paths, label=str(candidate)))

    if not scanned_datasets:
        print("✗ privacy check inconclusive: no dataset could be read", file=sys.stderr)
        return 2

    if findings:
        print(f"✗ privacy check failed ({len(findings)} finding(s)):", file=sys.stderr)
        for finding in findings:
            print(f"    - {finding}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(
            f"✓ privacy check passed: {len(files)} generated file(s), "
            f"{scanned_datasets} dataset(s), 0 leaks"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
