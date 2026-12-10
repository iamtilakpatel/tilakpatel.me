#!/usr/bin/env python3
"""Trusted reconciliation engine for automated research publishing.

This module is the *trusted* half of the engineering publishing path and the
shared rule set that ``tools/publish_datasets.py`` reuses for both datasets.
It is checked out from ``main`` and never from the research inbox branch. The
inbox branch is treated as an untrusted transport: exactly one blob
(``research-updates/incoming.json``) is read from each submission commit, as
data, and nothing from that branch is executed, imported, checked out or built.

Subcommands
-----------
``prepare``
    Resolve unprocessed submissions from the inbox branch history, validate
    them, merge them onto the current ``origin/main`` dataset and — when the
    result actually changes records — stage the merged snapshot in the worktree
    for the workflow's build, tests and privacy guard. Writes ``--plan``.

``publish``
    Re-check the production revision, re-derive the merge if ``main`` moved,
    require the result to be byte-identical to what was built and tested,
    then commit only ``content/opportunities.json`` and fast-forward push.

``verify``
    Poll the published JSON endpoint until it matches the deployed snapshot.

``report``
    Combine stage results into one machine-readable outcome. Never treats a
    deployment as success until the live endpoint is verified.

Outcome vocabulary (contract §15)::

    published            canonical dataset committed, deployed and live-verified
    no_change            nothing to publish; live dataset already current
    repaired_deployment  dataset already current in git, deployment was stale
    validated_only       manual dry run: validated and built, nothing pushed
    invalid_update       malformed, oversized, unsafe or schema-invalid submission
    stale_or_conflict    stale, conflicting or equally-fresh submission
    permission_failure   the token is not allowed to push
    build_failure        tests, build or privacy guard failed
    push_failure         push rejected for a non-permission, non-race reason
    deploy_failure       deployment step failed
    verification_failure live endpoint did not serve the deployed dataset
    deployment_deferred  committed, but production advanced past this revision so it
                         was not deployed; the newer gated revision owns the site
    internal_error       unexpected failure (see logs)

Exit codes: ``0`` success (including ``deployment_deferred``: the commit stands and
no older revision was deployed), ``2`` invalid, ``3`` stale/conflict, ``4``
permission, ``5`` build, ``6`` push, ``7`` deploy, ``8`` verification,
``9`` internal.

Reviewer note: this file deliberately has **no third-party dependencies**. It
reuses the existing validator, merge utility and privacy guard by path import so
there is exactly one implementation of each rule.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Sequence

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

from check_privacy import check_payload, private_repository_paths  # noqa: E402
from merge_opportunities import MergeError, merge_datasets  # noqa: E402
from validate_opportunities import validate_dataset  # noqa: E402

CANONICAL_PATH = "content/opportunities.json"
INBOX_PATH = "research-updates/incoming.json"
INBOX_BRANCH = "automation/opportunities-inbox"
PRODUCTION_BRANCH = "main"

DEFAULT_MAX_BYTES = 1_048_576  # 1 MiB — ~9x the current full snapshot
DEFAULT_HISTORY = 100  # inbox commits inspected per run (~3 months of daily updates)
DEFAULT_MAX_SUBMISSIONS = 40  # hard ceiling: a larger backlog fails loudly, never silently
DEFAULT_PUSH_ATTEMPTS = 3
LIVE_URL = "https://tilakpatel.me/resources/opportunities.json"

BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"

EXIT_CODES = {
    "published": 0,
    "no_change": 0,
    "repaired_deployment": 0,
    "validated_only": 0,
    "committed": 0,
    "ready": 0,
    # Not a failure of this run: the commit stands, nothing older was deployed, and
    # the newer revision's own gated deployment is awaited. Never reported as
    # `published`, because this attempt did not deploy or verify anything.
    "deployment_deferred": 0,
    "invalid_update": 2,
    "stale_or_conflict": 3,
    "permission_failure": 4,
    "build_failure": 5,
    "push_failure": 6,
    "deploy_failure": 7,
    "verification_failure": 8,
    "internal_error": 9,
}

STAGE_FAILURES = frozenset(
    {
        "invalid_update",
        "stale_or_conflict",
        "permission_failure",
        "build_failure",
        "push_failure",
        "deploy_failure",
        "verification_failure",
        "internal_error",
    }
)


# ── small helpers ────────────────────────────────────────────────────────────
def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_stamp(value: object) -> datetime:
    """Parse a dataset ``generated_at`` value into an aware datetime."""
    if not isinstance(value, str) or not value:
        raise ValueError("missing generated_at")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def serialize_dataset(dataset: dict) -> bytes:
    """The one canonical serialization used by build.py and the merge tool."""
    return (json.dumps(dataset, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def semantic_payload(dataset: object) -> dict:
    """The parts of a dataset that change what the site says.

    Deliberately excludes ``kind`` (a transport detail) so a replayed snapshot
    and a replayed incremental update are compared alike.
    """
    if not isinstance(dataset, dict):
        return {}
    return {
        "schema_version": dataset.get("schema_version"),
        "generated_at": dataset.get("generated_at"),
        "cycle_focus": dataset.get("cycle_focus"),
        "records": dataset.get("records"),
    }


def short(text: object, limit: int = 300) -> str:
    cleaned = re.sub(r"\s+", " ", str(text)).strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def read_json(path: Path) -> object:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


# ── git ──────────────────────────────────────────────────────────────────────
class GitError(RuntimeError):
    def __init__(self, message: str, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr


class Git:
    """Thin, injectable wrapper. Tests point it at a temporary repository."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(self.root),
            capture_output=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        if check and proc.returncode != 0:
            raise GitError(
                f"git {args[0]} failed (exit {proc.returncode})",
                proc.stderr.decode("utf-8", "replace").strip(),
            )
        return proc

    def out(self, *args: str) -> str:
        return self.run(*args).stdout.decode("utf-8", "replace").strip()

    def fetch_branch(self, branch: str) -> None:
        self.run(
            "fetch",
            "--no-tags",
            "origin",
            f"+refs/heads/{branch}:refs/remotes/origin/{branch}",
        )

    def rev(self, ref: str) -> str:
        return self.out("rev-parse", f"{ref}^{{commit}}")

    def reset_hard(self, ref: str) -> None:
        self.run("reset", "--hard", ref)

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        proc = self.run("merge-base", "--is-ancestor", ancestor, descendant, check=False)
        return proc.returncode == 0

    def changed_paths(self, sha: str) -> list[tuple[str, str]]:
        """Return ``(status, path)`` for every path a commit touches.

        A merge commit reports nothing here, which is intentional: submissions
        must be single-file commits, and anything else is rejected.
        """
        raw = self.out("diff-tree", "--no-commit-id", "--name-status", "-r", "--root", sha)
        entries: list[tuple[str, str]] = []
        for line in raw.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                entries.append((parts[0].strip(), parts[-1].strip()))
        return entries


# ── submission inspection ────────────────────────────────────────────────────
@dataclass
class Rejection:
    sha: str
    outcome: str
    reason: str

    def as_dict(self) -> dict:
        return {"sha": self.sha, "outcome": self.outcome, "reason": self.reason}


@dataclass
class Submission:
    sha: str
    payload: dict
    generated_at: datetime

    def as_dict(self) -> dict:
        return {"sha": self.sha, "generated_at": self.payload.get("generated_at")}


@dataclass
class Plan:
    outcome: str = "internal_error"
    has_changes: bool = False
    #: True when this plan came from a dry run. ``publish`` refuses such a plan
    #: outright, so a misconfigured step condition still cannot push anything.
    dry_run: bool = False
    base_sha: str = ""
    submissions: list[str] = field(default_factory=list)
    applied: list[dict] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)
    deferred: list[str] = field(default_factory=list)
    skipped_stale: list[str] = field(default_factory=list)
    dataset_sha256: str = ""
    records_before: int = 0
    records_after: int = 0
    counts: dict = field(default_factory=dict)
    live_state: str = "unchecked"
    detail: str = ""
    trigger_sha: str = ""
    applied_sha: str = ""
    dataset_generated_at: str = ""

    def as_dict(self) -> dict:
        return {
            "outcome": self.outcome,
            "has_changes": self.has_changes,
            "dry_run": self.dry_run,
            "base_sha": self.base_sha,
            "trigger_sha": self.trigger_sha,
            "applied_sha": self.applied_sha,
            "submissions": self.submissions,
            "applied": self.applied,
            "rejected": [item.as_dict() for item in self.rejected],
            "deferred": self.deferred,
            "skipped_stale": self.skipped_stale,
            "dataset_sha256": self.dataset_sha256,
            "dataset_generated_at": self.dataset_generated_at,
            "records_before": self.records_before,
            "records_after": self.records_after,
            "counts": self.counts,
            "live_state": self.live_state,
            "detail": self.detail,
            "generated_at": utc_now(),
        }


def inspect_submission(
    git: Git,
    sha: str,
    private_paths: Iterable[str],
    max_bytes: int,
    *,
    inbox_path: str = INBOX_PATH,
    validate: Callable[[dict], tuple] | None = None,
) -> tuple[Submission | None, Rejection | None]:
    """Read one submission commit as data, enforcing every input rule.

    ``inbox_path`` and ``validate`` let the unified publisher reuse these rules
    for a second dataset without duplicating them, so both datasets get the same
    file, mode, size, UTF-8, JSON-object and privacy checks. The defaults keep
    the engineering caller byte-for-byte identical.
    """
    try:
        changes = git.changed_paths(sha)
    except GitError as exc:
        return None, Rejection(sha, "internal_error", f"cannot inspect commit: {short(exc)}")

    if not changes:
        return None, Rejection(
            sha, "invalid_update", f"commit must change exactly {inbox_path}"
        )
    if len(changes) != 1 or changes[0][1] != inbox_path:
        touched = ", ".join(f"{status}:{path}" for status, path in changes[:5])
        return None, Rejection(
            sha,
            "invalid_update",
            f"submission commits may only change {inbox_path}; this commit touched {touched}",
        )

    try:
        entry = git.out("ls-tree", sha, "--", inbox_path)
    except GitError as exc:
        return None, Rejection(sha, "internal_error", f"cannot list submission tree: {short(exc)}")

    if not entry:
        return None, Rejection(sha, "invalid_update", f"{inbox_path} is not present in this commit")

    fields = entry.split()
    mode = fields[0] if fields else ""
    kind = fields[1] if len(fields) > 1 else ""
    if len(fields) < 4:
        return None, Rejection(sha, "invalid_update", "unexpected tree entry for the submission")
    if kind != "blob" or not mode.startswith("100"):
        return None, Rejection(
            sha, "invalid_update", f"{inbox_path} must be a regular file (mode {mode or '?'})"
        )

    oid = fields[2]
    try:
        size = int(git.out("cat-file", "-s", oid))
    except (GitError, ValueError) as exc:
        return None, Rejection(sha, "internal_error", f"cannot size submission: {short(exc)}")

    if size > max_bytes:
        return None, Rejection(
            sha,
            "invalid_update",
            f"submission is {size} bytes; the accepted maximum is {max_bytes}",
        )
    if size == 0:
        return None, Rejection(sha, "invalid_update", "submission is empty")

    raw = git.run("cat-file", "-p", oid).stdout
    if b"\x00" in raw:
        return None, Rejection(sha, "invalid_update", "submission contains NUL bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, Rejection(sha, "invalid_update", "submission is not valid UTF-8")
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, Rejection(sha, "invalid_update", f"submission is not valid JSON: {short(exc)}")

    if not isinstance(payload, dict):
        return None, Rejection(sha, "invalid_update", "submission must be a JSON object")

    try:
        generated_at = parse_stamp(payload.get("generated_at"))
    except (ValueError, TypeError) as exc:
        return None, Rejection(sha, "invalid_update", f"invalid generated_at: {short(exc)}")

    errors, _warnings = (validate or validate_dataset)(payload)
    if errors:
        return None, Rejection(
            sha,
            "invalid_update",
            f"schema validation failed: {short('; '.join(errors[:3]))}",
        )

    privacy_findings = check_payload(payload, private_paths, label=inbox_path)
    if privacy_findings:
        return None, Rejection(
            sha, "invalid_update", f"privacy rules violated: {short('; '.join(privacy_findings[:3]))}"
        )

    return Submission(sha=sha, payload=payload, generated_at=generated_at), None


class HistorySaturated(RuntimeError):
    """The inbox has more submission commits than the scan window allows.

    A fixed ``--max-count`` window silently omits older candidates, which would
    leave a submission permanently unapplied with no signal that anything was
    skipped. The window is therefore scanned with one extra candidate and a
    saturated result fails loudly instead.
    """

    def __init__(self, branch: str, history: int, inbox_path: str) -> None:
        super().__init__(
            f"{branch} has more than {history} commits touching {inbox_path}; a wider "
            "scan is required, so this run applied nothing. Recover with a bounded "
            "--history (at most 500) or reconcile one known submission with "
            "--update-commit; nothing in the inbox is deleted or rewritten."
        )
        self.branch = branch
        self.history = history
        self.inbox_path = inbox_path


def resolve_candidates(
    git: Git,
    branch: str,
    explicit_sha: str | None,
    history: int,
    *,
    inbox_path: str = INBOX_PATH,
) -> list[str]:
    """Return submission commits, oldest first.

    The inbox branch is the durable queue. Its history is re-read on every run,
    so a submission is never lost when a run is queued, cancelled or fails: the
    next run reconciles whatever is still unapplied.

    The scan is deliberately **not** silently truncated: ``--max-count`` returns the
    newest ``history + 1`` matching commits (before being reversed), so receiving
    more than ``history`` of them proves the window is saturated and
    :class:`HistorySaturated` is raised instead of applying a partial view.
    """
    if history < 1:
        raise ValueError("history must be at least 1")
    git.fetch_branch(branch)

    if explicit_sha:
        sha = explicit_sha.strip()
        if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
            raise ValueError("update_commit must be a hexadecimal commit SHA")
        try:
            resolved = git.rev(sha)
        except GitError as exc:
            raise ValueError(f"update_commit is not available locally: {sha}") from exc
        if not git.is_ancestor(resolved, f"refs/remotes/origin/{branch}"):
            raise ValueError("update_commit is not an ancestor of the inbox branch")
        return [resolved]

    raw = git.out(
        "rev-list",
        "--reverse",
        f"--max-count={history + 1}",
        f"refs/remotes/origin/{branch}",
        "--",
        inbox_path,
    )
    seen: list[str] = []
    for line in raw.splitlines():
        sha = line.strip()
        if sha and sha not in seen:
            seen.append(sha)
    if len(seen) > history:
        raise HistorySaturated(branch, history, inbox_path)
    return seen


# ── merge ────────────────────────────────────────────────────────────────────
def merge_chain(
    canonical: dict,
    submissions: Sequence[Submission],
) -> tuple[dict, list[dict], list[Rejection], dict]:
    """Apply submissions in order. A rejected submission never blocks a later one."""
    merged = canonical
    applied: list[dict] = []
    rejected: list[Rejection] = []
    totals = {"added": 0, "material": 0, "reverified": 0, "unchanged": 0, "preserved": 0}

    for submission in submissions:
        try:
            candidate, summary = merge_datasets(merged, submission.payload)
        except MergeError as exc:
            rejected.append(
                Rejection(submission.sha, "stale_or_conflict", short(str(exc), 400))
            )
            continue
        applied.append({"sha": submission.sha, "summary": summary})
        for key in ("added", "material", "reverified", "unchanged"):
            totals[key] += len(summary.get(key, []))
        merged = candidate

    totals["preserved"] = len(merged.get("records") or []) - (
        totals["added"] + totals["material"] + totals["reverified"]
    )
    return merged, applied, rejected, totals


def dataset_changed(before: dict, after: dict) -> bool:
    """Material decision: records (or the cycle focus) really changed.

    Envelope-only timestamp changes and identical replays are *not* changes, so
    they never produce a commit or a deployment.
    """
    return (
        before.get("records") != after.get("records")
        or before.get("cycle_focus") != after.get("cycle_focus")
    )


# ── live endpoint ────────────────────────────────────────────────────────────
def fetch_bytes(url: str, timeout: float = 30.0) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "tilakpatel.me-opportunities-publisher/1.0",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def live_matches(
    *,
    url: str | None,
    file_path: Path | None,
    expected: dict,
) -> tuple[bool | None, str]:
    """Compare the live dataset with the expected one.

    Returns ``(True|False|None, detail)``. ``None`` means "could not tell" — a
    network problem must not fail a publishing run.
    """
    try:
        if file_path is not None:
            raw = Path(file_path).read_bytes()
        elif url:
            separator = "&" if "?" in url else "?"
            raw = fetch_bytes(f"{url}{separator}cb={int(time.time())}")
        else:
            return None, "no live source configured"
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return None, f"live dataset unreachable: {short(exc, 160)}"

    try:
        served = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False, "live dataset is not valid JSON"

    if semantic_payload(served) == semantic_payload(expected):
        return True, "live dataset matches the canonical snapshot"
    return False, "live dataset differs from the canonical snapshot"


# ── publisher ────────────────────────────────────────────────────────────────
class Publisher:
    def __init__(
        self,
        root: Path,
        *,
        remote: str = "origin",
        inbox_branch: str = INBOX_BRANCH,
        production_branch: str = PRODUCTION_BRANCH,
        max_bytes: int = DEFAULT_MAX_BYTES,
        history: int = DEFAULT_HISTORY,
        max_submissions: int = DEFAULT_MAX_SUBMISSIONS,
        git: Git | None = None,
    ) -> None:
        self.root = Path(root)
        self.remote = remote
        self.inbox_branch = inbox_branch
        self.production_branch = production_branch
        self.max_bytes = max_bytes
        self.history = history
        self.max_submissions = max_submissions
        self.git = git or Git(self.root)

    # -- shared ---------------------------------------------------------
    @property
    def canonical_file(self) -> Path:
        return self.root / CANONICAL_PATH

    def canonical(self) -> dict:
        dataset = read_json(self.canonical_file)
        if not isinstance(dataset, dict):
            raise ValueError(f"{CANONICAL_PATH} is not a JSON object")
        return dataset

    def private_paths(self) -> set[str]:
        data_file = self.root / "content" / "data.json"
        if not data_file.exists():
            return set()
        return private_repository_paths(read_json(data_file))

    def _refresh_production(self) -> str:
        self.git.run(
            "fetch",
            "--no-tags",
            self.remote,
            f"+refs/heads/{self.production_branch}:refs/remotes/{self.remote}/{self.production_branch}",
        )
        return self.git.rev(f"refs/remotes/{self.remote}/{self.production_branch}")

    def canonical_at(self, rev: str) -> dict:
        """Read the canonical dataset as committed at ``rev`` (never the worktree)."""
        raw = self.git.run("show", f"{rev}:{CANONICAL_PATH}").stdout
        dataset = json.loads(raw.decode("utf-8"))
        if not isinstance(dataset, dict):
            raise ValueError(f"{rev}:{CANONICAL_PATH} is not a JSON object")
        return dataset

    def production_head(self) -> str:
        return self._refresh_production()

    def _collect(
        self, explicit_sha: str | None
    ) -> tuple[list[str], list[Submission], list[Rejection]]:
        candidates = resolve_candidates(
            self.git, self.inbox_branch, explicit_sha, self.history
        )
        private = self.private_paths()
        submissions: list[Submission] = []
        rejected: list[Rejection] = []

        for sha in candidates:
            submission, rejection = inspect_submission(self.git, sha, private, self.max_bytes)
            if rejection:
                rejected.append(rejection)
            elif submission:
                submissions.append(submission)

        return candidates, submissions, rejected

    # -- prepare --------------------------------------------------------
    def prepare(
        self,
        *,
        explicit_sha: str | None = None,
        trigger_sha: str | None = None,
        dry_run: bool = False,
        live_url: str | None = None,
        live_file: Path | None = None,
    ) -> Plan:
        plan = Plan(dry_run=dry_run)
        base = self._refresh_production()
        plan.base_sha = base

        # Always reconcile from the production revision, never from whatever is
        # left in the worktree (a previous dry run may have staged a snapshot).
        self.git.reset_hard(base)
        canonical = self.canonical_at(base)
        plan.records_before = len(canonical.get("records") or [])
        canonical_stamp = parse_stamp(canonical.get("generated_at"))

        candidates, submissions, rejected = self._collect(explicit_sha)
        plan.rejected.extend(rejected)
        # The submission that triggered this run decides the reported outcome.
        # Older, still-unapplied submissions are reconciled too, but a broken
        # historical commit must never make every later run look invalid.
        plan.trigger_sha = (
            explicit_sha
            or (trigger_sha.strip() if trigger_sha else "")
            or (candidates[-1] if candidates else "")
        )

        trigger_rejection = next(
            (item for item in rejected if item.sha == plan.trigger_sha), None
        )
        if trigger_rejection:
            plan.outcome = trigger_rejection.outcome
            plan.detail = (
                f"submitted update {trigger_rejection.sha[:12]} rejected: "
                f"{trigger_rejection.reason}"
            )
            return plan

        pending: list[Submission] = []
        for submission in submissions:
            if submission.generated_at < canonical_stamp:
                plan.skipped_stale.append(submission.sha)
            else:
                pending.append(submission)

        plan.submissions = [item.sha for item in pending]
        plan.counts = {"pending": len(pending), "rejected": len(rejected)}

        if plan.trigger_sha and plan.trigger_sha in plan.skipped_stale:
            plan.outcome = "stale_or_conflict"
            plan.detail = (
                f"submitted update {plan.trigger_sha[:12]} is older than the canonical dataset "
                f"({canonical.get('generated_at')}); it was not applied"
            )
            return plan

        if len(pending) > self.max_submissions:
            # Never silently drop a submission. A backlog larger than one run can
            # process fails loudly so an operator can raise the limit.
            plan.outcome = "stale_or_conflict"
            plan.detail = (
                f"{len(pending)} unapplied submissions exceed the per-run capacity of "
                f"{self.max_submissions}; nothing was dropped — re-run with "
                "--max-submissions raised"
            )
            return plan

        if not pending:
            plan.outcome = self._no_changes(
                canonical, dry_run=dry_run, live_url=live_url, live_file=live_file, plan=plan
            )
            return plan

        merged, applied, merge_rejected, totals = merge_chain(canonical, pending)
        applied_shas = {item["sha"] for item in applied}

        if plan.trigger_sha and plan.trigger_sha not in applied_shas:
            plan.rejected.extend(item for item in merge_rejected if item.sha != plan.trigger_sha)
            reason = next(
                (item.reason for item in merge_rejected if item.sha == plan.trigger_sha),
                "the submitted update could not be applied",
            )
            plan.outcome = "stale_or_conflict"
            plan.detail = f"submitted update {plan.trigger_sha[:12]} rejected: {reason}"
            return plan

        plan.applied = [{"sha": item["sha"], "summary": item["summary"]} for item in applied]
        plan.rejected.extend(merge_rejected)
        plan.counts.update({key: value for key, value in totals.items()})
        plan.records_after = len(merged.get("records") or [])
        plan.dataset_generated_at = str(merged.get("generated_at") or "")

        if merge_rejected:
            plan.detail = f"{len(merge_rejected)} pending submission(s) rejected as stale or conflicting"

        if not dataset_changed(canonical, merged):
            plan.outcome = self._no_changes(
                canonical, dry_run=dry_run, live_url=live_url, live_file=live_file, plan=plan
            )
            return plan

        payload = serialize_dataset(merged)
        self.canonical_file.write_bytes(payload)
        plan.dataset_sha256 = sha256_bytes(payload)
        plan.has_changes = True

        scope_error = self._scope_error(expected=[f" M {CANONICAL_PATH}"])
        if scope_error:
            plan.outcome = "internal_error"
            plan.detail = scope_error
            plan.has_changes = False
            return plan

        canonical_after = self.canonical()
        plan.records_after = len(canonical_after.get("records") or [])
        plan.outcome = "validated_only" if dry_run else "ready"
        if not plan.detail:
            plan.detail = self._change_detail(plan)
        return plan

    def _change_detail(self, plan: Plan) -> str:
        counts = plan.counts
        return (
            f"{counts.get('added', 0)} added, {counts.get('material', 0)} material, "
            f"{counts.get('reverified', 0)} reverified, {counts.get('preserved', 0)} preserved"
        )

    def _no_changes(
        self,
        canonical: dict,
        *,
        dry_run: bool,
        live_url: str | None,
        live_file: Path | None,
        plan: Plan,
    ) -> str:
        if dry_run:
            plan.live_state = "skipped"
            plan.detail = "dry run: no dataset change"
            return "validated_only"

        matches, detail = live_matches(url=live_url, file_path=live_file, expected=canonical)
        plan.detail = detail
        if matches is True:
            plan.live_state = "current"
            return "no_change"
        if matches is False:
            plan.live_state = "stale"
            plan.has_changes = False
            plan.detail = "dataset is current in git; live endpoint is stale — deployment repair"
            return "repaired_deployment"
        plan.live_state = "unreachable"
        return "no_change"

    def _scope_error(self, expected: Sequence[str]) -> str | None:
        # Read raw porcelain output: the first column is a space for an
        # unstaged modification, and a global strip would eat it.
        status = self.git.run(
            "status", "--porcelain", "--untracked-files=normal"
        ).stdout.decode("utf-8", "replace")
        entries = [line for line in status.splitlines() if line.strip()]
        wanted = [line.rstrip() for line in expected]
        if entries != wanted:
            return (
                "worktree changes are broader than the single canonical dataset: "
                + (", ".join(entries[:8]) or "none")
            )
        return None

    # -- publish --------------------------------------------------------
    def publish(self, plan: Plan, attempts: int = DEFAULT_PUSH_ATTEMPTS) -> Plan:
        if not plan.has_changes or not plan.dataset_sha256:
            plan.outcome = "internal_error"
            plan.detail = "publish called without a staged dataset"
            return plan

        expected_sha256 = plan.dataset_sha256
        prepared = self.canonical_file.read_bytes()
        if sha256_bytes(prepared) != expected_sha256:
            plan.outcome = "internal_error"
            plan.detail = "staged dataset changed between validation and publish"
            return plan

        last_error = ""

        for attempt in range(1, attempts + 1):
            base = self._refresh_production()
            # Start from the exact production revision, then re-apply the
            # already-built dataset (or re-derive it if production moved).
            self.git.reset_hard(base)

            if base == plan.base_sha:
                self.canonical_file.write_bytes(prepared)
            else:
                rebuilt = self._rebuild(plan, base)
                if rebuilt is None or sha256_bytes(rebuilt) != expected_sha256:
                    plan.outcome = "stale_or_conflict"
                    plan.detail = (
                        "production advanced and the merged dataset would change; "
                        "re-run required so the result can be built, tested and scanned again"
                    )
                    return plan
                self.canonical_file.write_bytes(rebuilt)
                plan.base_sha = base

            if sha256_bytes(self.canonical_file.read_bytes()) != expected_sha256:
                plan.outcome = "internal_error"
                plan.detail = "staged dataset changed between validation and publish"
                return plan

            scope_error = self._scope_error(expected=[f" M {CANONICAL_PATH}"])
            if scope_error:
                plan.outcome = "internal_error"
                plan.detail = scope_error
                return plan

            self.git.run("add", "--", CANONICAL_PATH)
            message = self.commit_message(plan)
            commit = self.git.run(
                "-c",
                f"user.name={BOT_NAME}",
                "-c",
                f"user.email={BOT_EMAIL}",
                "commit",
                "--no-gpg-sign",
                "-m",
                message,
                check=False,
            )
            if commit.returncode != 0:
                stderr = commit.stderr.decode("utf-8", "replace").strip()
                last_error = short(stderr)
                plan.outcome = "internal_error"
                plan.detail = f"commit failed: {last_error}"
                return plan

            new_sha = self.git.rev("HEAD")
            push = self.git.run(
                "push",
                "--porcelain",
                self.remote,
                f"HEAD:refs/heads/{self.production_branch}",
                check=False,
            )
            if push.returncode == 0:
                plan.outcome = "committed"
                plan.detail = f"pushed {new_sha[:12]} on attempt {attempt}"
                plan.applied_sha = new_sha
                return plan

            stderr = push.stderr.decode("utf-8", "replace").strip()
            last_error = short(stderr or push.stdout.decode("utf-8", "replace"))
            lowered = (stderr + push.stdout.decode("utf-8", "replace")).lower()
            if "denied" in lowered or "permission" in lowered or "403" in lowered:
                plan.outcome = "permission_failure"
                plan.detail = "the workflow token is not allowed to push to the production branch"
                return plan
            if "non-fast-forward" in lowered or "fetch first" in lowered or "stale info" in lowered:
                continue  # production moved; retry with a fresh merge
            plan.outcome = "push_failure"
            plan.detail = f"push rejected: {last_error}"
            return plan

        plan.outcome = "push_failure"
        plan.detail = f"push still rejected after {attempts} attempts: {last_error}"
        return plan

    def _rebuild(self, plan: Plan, base: str) -> bytes | None:
        """Re-merge the same submissions onto ``base``, not onto the worktree."""
        if not plan.submissions:
            return None
        canonical = self.canonical_at(base)
        private = self.private_paths()
        submissions: list[Submission] = []
        for sha in plan.submissions:
            submission, _rejection = inspect_submission(self.git, sha, private, self.max_bytes)
            if submission is None:
                return None
            submissions.append(submission)
        merged, applied, _rejected, _totals = merge_chain(canonical, submissions)
        if not applied or not dataset_changed(canonical, merged):
            return None
        return serialize_dataset(merged)

    def commit_message(self, plan: Plan) -> str:
        stamp = plan.dataset_generated_at or utc_now()
        counts = plan.counts
        subject = f"chore(data): publish opportunities update {stamp}"
        body = [
            "",
            (
                f"{plan.records_after} records · {counts.get('added', 0)} added · "
                f"{counts.get('material', 0)} material · {counts.get('reverified', 0)} reverified"
            ),
            f"Submissions: {', '.join(sha[:12] for sha in plan.submissions[:10])}",
            "",
            "Published by the trusted research publisher from trusted code on main.",
        ]
        return subject + "\n" + "\n".join(body)


# ── final outcome ────────────────────────────────────────────────────────────
def final_outcome(
    *,
    dry_run: bool,
    prepare_outcome: str,
    prepare_result: str,
    publish_result: str,
    publish_outcome: str,
    should_deploy: bool,
    deploy_result: str,
    verify_result: str,
) -> str:
    """Map stage results to one operator-facing outcome.

    Publication is only claimed when the live endpoint was verified.
    """
    if prepare_result != "success":
        return prepare_outcome if prepare_outcome in STAGE_FAILURES else "internal_error"

    if dry_run:
        return "validated_only" if prepare_outcome in {"ready", "validated_only", "no_change"} else prepare_outcome

    if publish_result == "failure":
        if publish_outcome in STAGE_FAILURES:
            return publish_outcome
        return "build_failure"

    if prepare_outcome in {"invalid_update", "stale_or_conflict"}:
        return prepare_outcome

    if not should_deploy:
        return "no_change" if prepare_outcome != "repaired_deployment" else "repaired_deployment"

    if deploy_result == "failure":
        return "deploy_failure"
    if deploy_result != "success":
        return "internal_error"
    if verify_result == "failure":
        return "verification_failure"
    if verify_result != "success":
        return "internal_error"

    return "repaired_deployment" if prepare_outcome == "repaired_deployment" else "published"


# ── CLI plumbing ─────────────────────────────────────────────────────────────
def write_report(path: Path | None, payload: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def write_outputs(path: Path | None, values: dict) -> None:
    if path is None:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            text = str(value)
            if "\n" in text:
                raise ValueError(f"workflow output {key} must be single-line")
            handle.write(f"{key}={text}\n")


def cmd_prepare(args: argparse.Namespace) -> int:
    publisher = Publisher(
        args.root,
        inbox_branch=args.inbox_branch,
        production_branch=args.production_branch,
        max_bytes=args.max_bytes,
        history=args.history,
        max_submissions=args.max_submissions,
    )
    try:
        plan = publisher.prepare(
            explicit_sha=args.update_commit or None,
            trigger_sha=args.trigger_sha or None,
            dry_run=args.dry_run,
            live_url=None if args.dry_run else args.live_url,
            live_file=args.live_file,
        )
    except (GitError, ValueError, OSError) as exc:
        plan = Plan(outcome="internal_error", detail=short(exc))
        write_report(args.plan, plan.as_dict())
        write_outputs(
            args.gh_output,
            {"outcome": plan.outcome, "has_changes": "false", "should_deploy": "false"},
        )
        print(f"✗ {plan.outcome}: {plan.detail}", file=sys.stderr)
        return EXIT_CODES["internal_error"]

    write_report(args.plan, plan.as_dict())
    write_outputs(
        args.gh_output,
        {
            "outcome": plan.outcome,
            "has_changes": "true" if plan.has_changes else "false",
            "dry_run": "true" if args.dry_run else "false",
            "should_deploy": "true" if plan.outcome == "repaired_deployment" else "false",
            "deploy_ref": plan.base_sha,
            "dataset_sha256": plan.dataset_sha256,
            "records": plan.records_after or plan.records_before,
            "applied": len(plan.applied),
            "rejected": len(plan.rejected),
            "trigger_sha": plan.trigger_sha,
        },
    )

    print(f"outcome            {plan.outcome}")
    print(f"base               {plan.base_sha[:12]}")
    print(f"records            {plan.records_before} → {plan.records_after or plan.records_before}")
    if plan.counts:
        print("counts             " + ", ".join(f"{k}={v}" for k, v in sorted(plan.counts.items())))
    print(f"applied            {len(plan.applied)}")
    print(f"rejected           {len(plan.rejected)}")
    print(f"skipped (stale)    {len(plan.skipped_stale)}")
    print(f"deferred           {len(plan.deferred)}")
    print(f"live               {plan.live_state}")
    if plan.detail:
        print(f"detail             {plan.detail}")
    for rejection in plan.rejected:
        print(f"  ✗ {rejection.sha[:12]} {rejection.outcome}: {rejection.reason}")

    return EXIT_CODES.get(plan.outcome, 9)


def cmd_publish(args: argparse.Namespace) -> int:
    publisher = Publisher(
        args.root,
        inbox_branch=args.inbox_branch,
        production_branch=args.production_branch,
        max_bytes=args.max_bytes,
        history=args.history,
        max_submissions=args.max_submissions,
    )
    plan_data = read_json(args.plan)
    plan = Plan(
        **{
            key: value
            for key, value in plan_data.items()
            if key in Plan.__dataclass_fields__
        }
    )
    plan.rejected = []
    plan.applied = list(plan_data.get("applied") or [])

    if plan.dry_run:
        # Second, independent guard: the workflow step conditions already skip
        # this command on a dry run, and this refusal means a dry run cannot
        # push even if those conditions are ever mis-edited.
        detail = "refusing to publish a plan produced by a dry run"
        print(f"✗ internal_error: {detail}", file=sys.stderr)
        write_report(
            args.report,
            {"outcome": "internal_error", "detail": detail, "generated_at": utc_now()},
        )
        write_outputs(
            args.gh_output,
            {"outcome": "internal_error", "should_deploy": "false", "sha": "", "deploy_ref": ""},
        )
        return EXIT_CODES["internal_error"]

    if not plan.has_changes:
        print("nothing staged; publish skipped")
        write_outputs(args.gh_output, {"outcome": "no_change", "should_deploy": "false"})
        return 0

    plan = publisher.publish(plan, attempts=args.attempts)
    written = plan.as_dict()
    written["applied"] = plan_data.get("applied") or []
    write_report(args.report, written)

    if plan.outcome == "committed":
        deploy_ref = publisher.production_head()
        write_outputs(
            args.gh_output,
            {
                "outcome": "committed",
                "sha": plan.applied_sha,
                "deploy_ref": deploy_ref,
                "should_deploy": "true",
                "dataset_sha256": plan.dataset_sha256,
                "applied": len(plan.submissions),
            },
        )
        print(f"✓ committed {plan.applied_sha[:12]}; deploy ref {deploy_ref[:12]}")
        return 0

    write_outputs(
        args.gh_output,
        {
            "outcome": plan.outcome,
            "sha": "",
            "deploy_ref": plan.base_sha,
            "should_deploy": "false",
            "dataset_sha256": plan.dataset_sha256,
            "applied": len(plan.submissions),
        },
    )
    print(f"✗ {plan.outcome}: {plan.detail}", file=sys.stderr)
    return EXIT_CODES.get(plan.outcome, 9)


def cmd_verify(args: argparse.Namespace) -> int:
    expected_file = Path(args.expected)
    if not expected_file.exists():
        print(f"✗ verification failed: missing {expected_file}", file=sys.stderr)
        return EXIT_CODES["verification_failure"]
    expected = read_json(expected_file)

    detail = ""
    for attempt in range(1, args.attempts + 1):
        matches, detail = live_matches(url=args.url, file_path=args.live_file, expected=expected)
        if matches is True:
            payload = {
                "outcome": "verified",
                "url": args.url,
                "attempts": attempt,
                "detail": detail,
                "expected_sha256": sha256_bytes(expected_file.read_bytes()),
                "generated_at": utc_now(),
            }
            write_report(args.report, payload)
            write_outputs(args.gh_output, {"outcome": "verified", "attempts": attempt})
            print(f"✓ live dataset verified on attempt {attempt}: {detail}")
            return 0
        print(f"  attempt {attempt}/{args.attempts}: {detail}")
        if attempt < args.attempts:
            time.sleep(args.interval)

    payload = {
        "outcome": "verification_failure",
        "url": args.url,
        "attempts": args.attempts,
        "detail": detail,
        "expected_sha256": sha256_bytes(expected_file.read_bytes()),
        "generated_at": utc_now(),
    }
    write_report(args.report, payload)
    write_outputs(args.gh_output, {"outcome": "verification_failure", "attempts": args.attempts})
    print(f"✗ live dataset was not verified: {detail}", file=sys.stderr)
    return EXIT_CODES["verification_failure"]


def cmd_report(args: argparse.Namespace) -> int:
    outcome = final_outcome(
        dry_run=args.dry_run,
        prepare_outcome=args.prepare_outcome,
        prepare_result=args.prepare_result,
        publish_result=args.publish_result,
        publish_outcome=args.publish_outcome,
        should_deploy=args.should_deploy,
        deploy_result=args.deploy_result,
        verify_result=args.verify_result,
    )
    payload = {
        "outcome": outcome,
        "generated_at": utc_now(),
        "repository": os.environ.get("GITHUB_REPOSITORY", ""),
        # Same guard as the unified publisher: never index a missing GitHub
        # variable just because one of the triple happens to be exported.
        "run_url": (
            f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/"
            f"{os.environ['GITHUB_RUN_ID']}"
            if all(
                os.environ.get(name)
                for name in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID")
            )
            else ""
        ),
        "stages": {
            "validation": {
                "outcome": args.prepare_outcome,
                "result": args.prepare_result,
                "committed": args.publish_outcome == "committed",
                "sha": args.publish_sha,
                "records": args.records,
                "applied": args.applied,
                "rejected": args.rejected,
            },
            "deployment": {"result": args.deploy_result, "ref": args.deploy_ref},
            "endpoint": {"result": args.verify_result},
        },
        "dry_run": args.dry_run,
    }
    write_report(args.report, payload)
    write_outputs(args.gh_output, {"outcome": outcome})

    summary = [
        "## Automated research publishing",
        "",
        f"- **Outcome:** `{outcome}`",
        f"- **Dry run:** `{str(args.dry_run).lower()}`",
        f"- **Submissions applied:** {args.applied}",
        f"- **Submissions rejected:** {args.rejected}",
        f"- **Commit:** {args.publish_sha or '—'}",
        f"- **Deployed ref:** {args.deploy_ref or '—'}",
        f"- **Deployment:** {args.deploy_result}",
        f"- **Live endpoint:** {args.verify_result}",
        "",
        "Machine-readable report: `publish-report.json` artifact.",
    ]
    if args.summary:
        Path(args.summary).write_text("\n".join(summary) + "\n", encoding="utf-8")
    print(f"final outcome: {outcome}")
    return EXIT_CODES.get(outcome, 9)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--root", default=str(ROOT), help="repository root")
        p.add_argument("--inbox-branch", default=INBOX_BRANCH)
        p.add_argument("--production-branch", default=PRODUCTION_BRANCH)
        p.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
        p.add_argument("--history", type=int, default=DEFAULT_HISTORY)
        p.add_argument("--max-submissions", type=int, default=DEFAULT_MAX_SUBMISSIONS)
        p.add_argument("--gh-output", default=os.environ.get("GITHUB_OUTPUT") or None)

    prepare = sub.add_parser("prepare", help="validate and stage pending submissions")
    common(prepare)
    prepare.add_argument("--update-commit", default="")
    prepare.add_argument("--trigger-sha", default="")
    prepare.add_argument("--dry-run", action="store_true")
    prepare.add_argument("--live-url", default=LIVE_URL)
    prepare.add_argument("--live-file", type=Path, default=None)
    prepare.add_argument("--plan", type=Path, default=None)
    prepare.set_defaults(func=cmd_prepare)

    publish = sub.add_parser("publish", help="commit and push the staged dataset")
    common(publish)
    publish.add_argument("--plan", type=Path, required=True)
    publish.add_argument("--attempts", type=int, default=DEFAULT_PUSH_ATTEMPTS)
    publish.add_argument("--report", type=Path, default=None)
    publish.set_defaults(func=cmd_publish)

    verify = sub.add_parser("verify", help="verify the published JSON endpoint")
    verify.add_argument("--url", default=LIVE_URL)
    verify.add_argument("--live-file", type=Path, default=None)
    verify.add_argument("--expected", default=str(ROOT / CANONICAL_PATH))
    verify.add_argument("--attempts", type=int, default=30)
    verify.add_argument("--interval", type=float, default=20.0)
    verify.add_argument("--report", type=Path, default=None)
    verify.add_argument("--gh-output", default=os.environ.get("GITHUB_OUTPUT") or None)
    verify.set_defaults(func=cmd_verify)

    report = sub.add_parser("report", help="combine stage results into one outcome")
    report.add_argument("--dry-run", action="store_true")
    report.add_argument("--prepare-outcome", default="")
    report.add_argument("--prepare-result", default="success")
    report.add_argument("--publish-result", default="skipped")
    report.add_argument("--publish-outcome", default="")
    report.add_argument("--publish-sha", default="")
    report.add_argument("--should-deploy", action="store_true")
    report.add_argument("--deploy-ref", default="")
    report.add_argument("--deploy-result", default="skipped")
    report.add_argument("--verify-result", default="skipped")
    report.add_argument("--records", default="0")
    report.add_argument("--applied", default="0")
    report.add_argument("--rejected", default="0")
    report.add_argument("--report", type=Path, default=None)
    report.add_argument("--summary", type=Path, default=None)
    report.add_argument("--gh-output", default=os.environ.get("GITHUB_OUTPUT") or None)
    report.set_defaults(func=cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # pragma: no cover - last-resort guard
        print(f"✗ internal_error: {short(exc)}", file=sys.stderr)
        return EXIT_CODES["internal_error"]


if __name__ == "__main__":
    sys.exit(main())
