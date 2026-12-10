#!/usr/bin/env python3
"""Unified trusted publication orchestrator for both Student Resources datasets.

One lifecycle, two datasets. The lifecycle is the one the engineering publisher
already proves — read inbox submissions as data, validate, merge, stage, test,
gate, commit, push fast-forward, deploy the exact tested revision, verify the
live endpoint — and it is now driven by a **fixed registry** instead of being
duplicated per dataset:

    datasets:
      opportunities  Schema 2.0  automation/opportunities-inbox
                     research-updates/incoming.json
                     content/opportunities.json  /resources/opportunities.json
      scholarships   Schema 1.0  automation/scholarships-inbox
                     research-updates/scholarships-incoming.json
                     content/scholarships.json   /resources/scholarships.json

Every branch, path, URL, validator and merge function is a constant in trusted
code compiled from ``main``. A submission supplies one JSON document and nothing
else: it cannot name a dataset, path, branch, command, workflow, credential or
endpoint. ``--datasets`` is supplied by the workflow file on ``main``.

Subcommands (the engineering names are kept so the existing manual-dispatch
inputs and the diagnostic reports stay familiar):

``prepare``   Resolve and validate every unapplied submission from **both**
              configured inbox histories, merge each dataset onto the current
              production revision, stage only the canonical files that actually
              changed, and write ``--plan``.

``publish``   Re-check production, re-derive the merges if ``main`` moved,
              require byte-identical results, commit only the canonical paths in
              the plan, and fast-forward push. Refuses a plan produced by a dry
              run.

``verify``    Compare both public endpoints with the canonical datasets at the
              deployed revision.

``report``    Combine stage and dataset results into one outcome (plus a
              per-dataset record). ``published`` is only reported after the live
              endpoints are verified.

Outcome vocabulary (unchanged from the engineering publisher, plus
``deployment_deferred``)::

    published            committed, deployed and both endpoints live-verified
    no_change            nothing to publish; live datasets already current
    repaired_deployment  datasets current in git; a deployment was stale
    validated_only       dry run: validated and built, nothing pushed
    invalid_update       malformed, oversized, unsafe or schema-invalid submission
    stale_or_conflict    stale, conflicting or equally-fresh submission
    permission_failure   the token may not push
    build_failure        tests, build or privacy guard failed
    push_failure         push rejected for a non-permission, non-race reason
    deploy_failure       the deployment step failed
    verification_failure live endpoint did not serve the deployed datasets
    deployment_deferred  production advanced past this commit, so this run did
                         not deploy an older revision; the newer commit's own
                         gated deployment is awaited and verified instead
    internal_error       unexpected failure (see logs)

Exit codes are the engineering ones, with ``2`` for an invalid dataset selection.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

from check_privacy import check_payload, private_repository_paths  # noqa: E402
from merge_opportunities import merge_datasets as merge_opportunities  # noqa: E402
from merge_scholarships import merge_datasets as merge_scholarships  # noqa: E402
from publish_opportunities import (  # noqa: E402
    EXIT_CODES,
    STAGE_FAILURES,
    Git,
    GitError,
    HistorySaturated,
    inspect_submission,
    live_matches,
    parse_stamp,
    resolve_candidates,
    semantic_payload,
    serialize_dataset,
    sha256_bytes,
    short,
    utc_now,
    write_outputs,
    write_report,
)
from validate_opportunities import validate_dataset as validate_opportunities  # noqa: E402
from validate_scholarships import validate_dataset as validate_scholarships  # noqa: E402

PRODUCTION_BRANCH = "main"
DEFAULT_HISTORY = 100
#: Upper bound on the recovery window a trusted manual dispatch may request. A
#: saturated inbox is recovered with a wider scan, never by deleting history or
#: by an unbounded read.
MAX_HISTORY = 500
DEFAULT_MAX_SUBMISSIONS = 40
DEFAULT_MAX_BYTES = 1_048_576
DEFAULT_PUSH_ATTEMPTS = 3

BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"

#: Outcome words that are failures for the run as a whole.
FAILURE_OUTCOMES = STAGE_FAILURES | {"deployment_deferred"}


# ── fixed dataset registry ───────────────────────────────────────────────────
@dataclass(frozen=True)
class Dataset:
    """Everything that differs between the two published datasets.

    A dataclass in trusted code, never data from an inbox. Adding a third
    dataset means adding one entry here, one notifier and one line in the
    workflow — never a new publisher.
    """

    key: str
    schema_version: str
    canonical: str
    inbox_branch: str
    inbox_path: str
    live_url: str
    validate: Callable
    merge: Callable
    max_bytes: int = DEFAULT_MAX_BYTES


DATASET_ORDER = ("opportunities", "scholarships")

DATASETS: dict[str, Dataset] = {
    dataset.key: dataset
    for dataset in (
        Dataset(
            key="opportunities",
            schema_version="2.0",
            canonical="content/opportunities.json",
            inbox_branch="automation/opportunities-inbox",
            inbox_path="research-updates/incoming.json",
            live_url="https://tilakpatel.me/resources/opportunities.json",
            validate=validate_opportunities,
            merge=merge_opportunities,
        ),
        Dataset(
            key="scholarships",
            schema_version="1.0",
            canonical="content/scholarships.json",
            inbox_branch="automation/scholarships-inbox",
            inbox_path="research-updates/scholarships-incoming.json",
            live_url="https://tilakpatel.me/resources/scholarships.json",
            validate=validate_scholarships,
            merge=merge_scholarships,
        ),
    )
}

INBOX_TO_DATASET = {dataset.inbox_branch: dataset.key for dataset in DATASETS.values()}
CANONICAL_PATHS = tuple(DATASETS[key].canonical for key in DATASET_ORDER)

#: Exact notifier-workflow → inbox-branch binding. The workflow guard already
#: requires a successful `push` notifier for one of the two branches; this mapping
#: additionally requires the *right* notifier for *that* branch, so a renamed,
#: duplicated or repurposed notifier cannot publish into the other inbox.
NOTIFIER_INBOXES = {
    "Research inbox notify": "automation/opportunities-inbox",
    "Scholarship inbox notify": "automation/scholarships-inbox",
}


def parse_dataset_selection(value: str | None) -> tuple[str, ...]:
    """Resolve ``--datasets`` against the registry. Unknown names are fatal."""
    if not value or value.strip().lower() in {"all", "*"}:
        return DATASET_ORDER
    names = [item.strip() for item in value.split(",") if item.strip()]
    unknown = [name for name in names if name not in DATASETS]
    if unknown:
        raise ValueError(
            f"unknown dataset(s) {', '.join(sorted(unknown))}; "
            f"supported: {', '.join(DATASET_ORDER)}"
        )
    if not names:
        raise ValueError("no dataset selected")
    ordered = tuple(name for name in DATASET_ORDER if name in set(names))
    return ordered


def parse_keyed_values(values: Sequence[str] | None, dataset_keys: Sequence[str]) -> dict[str, str]:
    """Parse repeatable ``KEY=VALUE`` options, allowing a plain value for one dataset.

    A key that names a configured dataset the caller did not select is ignored: a
    workflow may always pass both endpoint inputs, and an unselected dataset is
    simply out of scope for that run. Unknown keys stay fatal.
    """
    result: dict[str, str] = {}
    for raw in values or []:
        text = raw.strip()
        if not text:
            continue
        if "=" in text:
            key, value = text.split("=", 1)
            key = key.strip()
            if key not in dataset_keys:
                if key in DATASETS:
                    continue
                raise ValueError(f"'{key}' is not a configured dataset in '{raw}'")
            result[key] = value.strip()
        else:
            if len(dataset_keys) != 1:
                raise ValueError(
                    f"'{raw}' must be written dataset=value when more than one dataset is selected"
                )
            result[dataset_keys[0]] = text
    return result


def dataset_changed(before: dict, after: dict) -> bool:
    """True when the merge changes what the published dataset says.

    Envelope-only timestamp moves and identical replays are not changes, so they
    never produce a commit or a deployment.
    """
    return (
        before.get("records") != after.get("records")
        or before.get("cycle_focus") != after.get("cycle_focus")
    )


def _utc_now() -> str:
    return utc_now()


def _rejection_outcome(results: Sequence["DatasetResult"]) -> str:
    """The single word that best describes why nothing could be applied."""
    outcomes = [
        result.outcome for result in results if result.outcome in FAILURE_OUTCOMES
    ]
    if "invalid_update" in outcomes:
        return "invalid_update"
    return "stale_or_conflict"


# ── plan model ───────────────────────────────────────────────────────────────
@dataclass
class DatasetResult:
    key: str
    schema_version: str = ""
    canonical: str = ""
    inbox_branch: str = ""
    inbox_path: str = ""
    inbox_state: str = "unknown"  # present | absent
    outcome: str = "no_change"
    has_changes: bool = False
    records_before: int = 0
    records_after: int = 0
    counts: dict = field(default_factory=dict)
    submissions: list = field(default_factory=list)
    applied: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    skipped_stale: list = field(default_factory=list)
    dataset_sha256: str = ""
    dataset_generated_at: str = ""
    live_state: str = "unchecked"
    detail: str = ""

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "schema_version": self.schema_version,
            "canonical": self.canonical,
            "inbox_branch": self.inbox_branch,
            "inbox_path": self.inbox_path,
            "inbox_state": self.inbox_state,
            "outcome": self.outcome,
            "has_changes": self.has_changes,
            "records_before": self.records_before,
            "records_after": self.records_after,
            "counts": self.counts,
            "submissions": self.submissions,
            "applied": self.applied,
            "rejected": self.rejected,
            "skipped_stale": self.skipped_stale,
            "dataset_sha256": self.dataset_sha256,
            "dataset_generated_at": self.dataset_generated_at,
            "live_state": self.live_state,
            "detail": self.detail,
        }


@dataclass
class Plan:
    outcome: str = "internal_error"
    dry_run: bool = False
    base_sha: str = ""
    applied_sha: str = ""
    deploy_ref: str = ""
    should_deploy: bool = False
    deferred_to: str = ""
    trigger_sha: str = ""
    trigger_branch: str = ""
    trigger_dataset: str = ""
    datasets: dict = field(default_factory=dict)
    changed_paths: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    has_changes: bool = False
    live_state: str = "unchecked"
    detail: str = ""

    def dataset(self, key: str) -> DatasetResult | None:
        value = self.datasets.get(key)
        if isinstance(value, DatasetResult):
            return value
        if isinstance(value, dict):
            result = DatasetResult(key=key)
            for field_name, field_value in value.items():
                if hasattr(result, field_name):
                    setattr(result, field_name, field_value)
            self.datasets[key] = result
            return result
        return None

    def as_dict(self) -> dict:
        return {
            "outcome": self.outcome,
            "dry_run": self.dry_run,
            "base_sha": self.base_sha,
            "applied_sha": self.applied_sha,
            "deploy_ref": self.deploy_ref,
            "should_deploy": self.should_deploy,
            "deferred_to": self.deferred_to,
            "trigger_sha": self.trigger_sha,
            "trigger_branch": self.trigger_branch,
            "trigger_dataset": self.trigger_dataset,
            "datasets": {
                key: (
                    value.as_dict() if isinstance(value, DatasetResult) else dict(value)
                )
                for key, value in self.datasets.items()
            },
            "changed_paths": self.changed_paths,
            "counts": self.counts,
            "has_changes": self.has_changes,
            "live_state": self.live_state,
            "detail": self.detail,
            "generated_at": _utc_now(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Plan":
        plan = cls()
        for name in cls.__dataclass_fields__:
            if name == "datasets":
                continue
            if name in data:
                setattr(plan, name, data[name])
        plan.datasets = {
            key: DatasetResult(key=key, **{
                field_name: field_value
                for field_name, field_value in value.items()
                if field_name in DatasetResult.__dataclass_fields__ and field_name != "key"
            })
            for key, value in (data.get("datasets") or {}).items()
        }
        return plan


# ── orchestration ────────────────────────────────────────────────────────────
class Orchestrator:
    """One publication lifecycle over the fixed registry."""

    def __init__(
        self,
        root: Path,
        *,
        remote: str = "origin",
        production_branch: str = PRODUCTION_BRANCH,
        datasets: Sequence[str] = DATASET_ORDER,
        history: int = DEFAULT_HISTORY,
        max_submissions: int = DEFAULT_MAX_SUBMISSIONS,
        max_bytes: int | None = None,
        git: Git | None = None,
    ) -> None:
        self.root = Path(root)
        self.remote = remote
        self.production_branch = production_branch
        self.dataset_keys = tuple(datasets)
        self.history = history
        self.max_submissions = max_submissions
        self.max_bytes = max_bytes
        self.git = git or Git(self.root)

    def byte_limit(self, dataset: Dataset) -> int:
        return self.max_bytes or dataset.max_bytes

    # -- shared helpers -------------------------------------------------
    @property
    def selected(self) -> list[Dataset]:
        return [DATASETS[key] for key in self.dataset_keys]

    def dataset_for_branch(self, branch: str) -> Dataset | None:
        key = INBOX_TO_DATASET.get(branch)
        return DATASETS[key] if key and key in self.dataset_keys else None

    def private_paths(self) -> set[str]:
        data_file = self.root / "content" / "data.json"
        if not data_file.exists():
            return set()
        return private_repository_paths(json.loads(data_file.read_text(encoding="utf-8")))

    def _refresh_production(self) -> str:
        self.git.run(
            "fetch",
            "--no-tags",
            self.remote,
            f"+refs/heads/{self.production_branch}:refs/remotes/{self.remote}/{self.production_branch}",
        )
        return self.git.rev(f"refs/remotes/{self.remote}/{self.production_branch}")

    def production_head(self) -> str:
        return self._refresh_production()

    def canonical_at(self, rev: str, dataset: Dataset) -> dict:
        raw = self.git.run("show", f"{rev}:{dataset.canonical}").stdout
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"{rev}:{dataset.canonical} is not a JSON object")
        return payload

    def inbox_exists(self, branch: str) -> bool:
        proc = self.git.run(
            "ls-remote", "--heads", self.remote, f"refs/heads/{branch}", check=False
        )
        if proc.returncode != 0:
            raise GitError(
                f"cannot list {self.remote} heads",
                proc.stderr.decode("utf-8", "replace").strip(),
            )
        return bool(proc.stdout.strip())

    def _scope(self) -> list[str]:
        status = self.git.run(
            "status", "--porcelain", "--untracked-files=normal"
        ).stdout.decode("utf-8", "replace")
        return [line.rstrip() for line in status.splitlines() if line.strip()]

    def _scope_error(self, expected: Sequence[str]) -> str | None:
        entries = self._scope()
        wanted = [line.rstrip() for line in expected]
        if sorted(entries) != sorted(wanted):
            return (
                "worktree changes are broader than the canonical datasets: "
                + (", ".join(entries[:8]) or "none")
            )
        return None

    # -- collection -----------------------------------------------------
    def _collect(self, dataset: Dataset, explicit_sha: str | None) -> tuple[list[dict], list[dict], list[str]]:
        """Return (accepted, rejected, skipped) for one dataset."""
        result = DatasetResult(key=dataset.key)
        result.schema_version = dataset.schema_version
        result.canonical = dataset.canonical
        result.inbox_branch = dataset.inbox_branch
        result.inbox_path = dataset.inbox_path

        if not self.inbox_exists(dataset.inbox_branch):
            result.inbox_state = "absent"
            return result, [], []

        result.inbox_state = "present"
        candidates = resolve_candidates(
            self.git,
            dataset.inbox_branch,
            explicit_sha,
            self.history,
            inbox_path=dataset.inbox_path,
        )
        if explicit_sha and explicit_sha.strip() not in candidates:
            candidates = list(candidates) + [self.git.rev(explicit_sha.strip())]

        private = self.private_paths()
        accepted: list[dict] = []
        rejected: list[dict] = []

        for sha in candidates:
            submission, rejection = inspect_submission(
                self.git,
                sha,
                private,
                self.byte_limit(dataset),
                inbox_path=dataset.inbox_path,
                validate=dataset.validate,
            )
            if rejection is not None:
                rejected.append(
                    {
                        "sha": rejection.sha,
                        "outcome": rejection.outcome,
                        "reason": rejection.reason,
                        "dataset": dataset.key,
                    }
                )
            elif submission is not None:
                accepted.append(
                    {
                        "sha": submission.sha,
                        "dataset": dataset.key,
                        "generated_at": str(submission.payload.get("generated_at") or ""),
                        "payload": submission.payload,
                    }
                )
        return result, accepted, rejected

    def _merge_dataset(
        self,
        dataset: Dataset,
        canonical: dict,
        pending: list[dict],
    ) -> tuple[dict, dict, list[dict], list[dict], list[str], str]:
        """Merge pending submissions in order. Returns merged, summary, applied, rejected, skipped, detail."""
        merged = canonical
        summary = {
            "added": [],
            "material": [],
            "reverified": [],
            "unchanged": [],
            "preserved": [],
            "stale": [],
        }
        applied: list[dict] = []
        rejected: list[dict] = []
        skipped: list[str] = []

        for submission in pending:
            payload = submission["payload"]
            if payload.get("schema_version") != dataset.schema_version:
                rejected.append(
                    {
                        "sha": submission["sha"],
                        "dataset": dataset.key,
                        "outcome": "invalid_update",
                        "reason": (
                            f"schema_version {payload.get('schema_version')!r} does not match "
                            f"the {dataset.key} dataset schema {dataset.schema_version}"
                        ),
                    }
                )
                continue
            try:
                candidate, dataset_summary = dataset.merge(merged, payload)
            except Exception as exc:  # MergeError subclasses differ per dataset
                rejected.append(
                    {
                        "sha": submission["sha"],
                        "dataset": dataset.key,
                        "outcome": "stale_or_conflict",
                        "reason": short(str(exc), 400),
                    }
                )
                continue
            applied.append(
                {"sha": submission["sha"], "dataset": dataset.key, "summary": dataset_summary}
            )
            for key in ("added", "material", "reverified", "unchanged", "stale"):
                summary[key].extend(dataset_summary.get(key, []))
            merged = candidate

        summary["preserved"] = sorted(
            set(record["cycle_id"] for record in merged.get("records") or [])
            - set(summary["added"])
            - set(summary["material"])
            - set(summary["reverified"])
        )
        return merged, summary, applied, rejected, skipped, ""

    def _process(
        self,
        dataset: Dataset,
        canonical: dict,
        accepted: list[dict],
        rejected: list[dict],
        *,
        trigger_dataset: str,
        trigger_sha: str,
        dry_run: bool,
        live_url: str | None,
        live_file: Path | None,
        result: DatasetResult,
    ) -> tuple[DatasetResult, dict]:
        """Merge, decide the dataset outcome and stage its canonical file."""
        result.records_before = len(canonical.get("records") or [])
        canonical_stamp = parse_stamp(canonical.get("generated_at"))
        trigger_rejection = next(
            (
                item
                for item in rejected
                if item.get("sha") == trigger_sha and dataset.key == trigger_dataset
            ),
            None,
        )
        # A rejected triggering submission is reported for its dataset, but it no
        # longer discards the rest of the work: older still-unapplied submissions in
        # the same inbox (and every valid submission in the other inbox) are merged
        # and published when the gates pass. Withholding them would leave a valid
        # submission unapplied for as long as no newer submission happens to arrive.
        trigger_rejection_reason = ""
        trigger_rejection_outcome = ""
        if trigger_rejection is not None:
            trigger_rejection_outcome = trigger_rejection["outcome"]
            trigger_rejection_reason = (
                f"submitted update {trigger_sha[:12]} rejected: {trigger_rejection['reason']}"
            )

        pending: list[dict] = []
        for submission in accepted:
            try:
                stamp = parse_stamp(submission["generated_at"])
            except ValueError:
                result.rejected = rejected + [
                    {
                        "sha": submission["sha"],
                        "dataset": dataset.key,
                        "outcome": "invalid_update",
                        "reason": "generated_at is not a valid timestamp",
                    }
                ]
                continue
            if stamp < canonical_stamp:
                result.skipped_stale.append(submission["sha"])
            else:
                pending.append(submission)

        result.submissions = [item["sha"] for item in pending]
        result.rejected = rejected
        result.skipped_stale = list(dict.fromkeys(result.skipped_stale))

        if dataset.key == trigger_dataset and trigger_sha and trigger_sha in result.skipped_stale:
            result.outcome = "stale_or_conflict"
            result.detail = (
                f"submitted update {trigger_sha[:12]} is older than the canonical dataset "
                f"({canonical.get('generated_at')}); it was not applied"
            )
            result.records_after = result.records_before
            return result, canonical

        if len(pending) > self.max_submissions:
            result.outcome = "stale_or_conflict"
            result.detail = (
                f"{len(pending)} unapplied submissions exceed the per-run capacity of "
                f"{self.max_submissions}; nothing was dropped — re-run with "
                "--max-submissions raised"
            )
            result.records_after = result.records_before
            return result, canonical

        if not pending:
            result.records_after = result.records_before
            result.live_state, result.outcome, result.detail = self._live_state(
                dataset, canonical, dry_run=dry_run, live_url=live_url, live_file=live_file
            )
            if result.rejected:
                # Nothing from this dataset could be applied: name the reason so
                # the report does not present a rejected submission as a no-op.
                result.outcome = result.rejected[0]["outcome"]
                result.detail = (
                    result.detail
                    + f"; {len(result.rejected)} submission(s) rejected"
                ).strip("; ")
            elif result.skipped_stale:
                result.outcome = "stale_or_conflict"
                result.detail = (
                    result.detail
                    + f"; {len(result.skipped_stale)} stale submission(s) skipped"
                ).strip("; ")
            if trigger_rejection_reason:
                result.outcome = trigger_rejection_outcome
                result.detail = trigger_rejection_reason
            return result, canonical

        merged, summary, applied, merge_rejected, _skipped, detail = self._merge_dataset(
            dataset, canonical, pending
        )
        result.applied = applied
        result.rejected = result.rejected + merge_rejected
        result.counts = {key: len(value) for key, value in summary.items()}
        result.records_after = len(merged.get("records") or [])
        result.dataset_generated_at = str(merged.get("generated_at") or "")

        trigger_merge_rejection = next(
            (
                item
                for item in merge_rejected
                if item.get("sha") == trigger_sha and dataset.key == trigger_dataset
            ),
            None,
        )
        if trigger_merge_rejection is not None:
            # The rejected submission was never merged, so the chain simply
            # continued without it; record why so the dataset is not presented as a
            # clean merge.
            trigger_rejection_outcome = trigger_merge_rejection["outcome"]
            trigger_rejection_reason = (
                f"submitted update {trigger_sha[:12]} rejected: "
                f"{trigger_merge_rejection['reason']}"
            )

        if not dataset_changed(canonical, merged):
            result.records_after = result.records_before
            if trigger_rejection_reason:
                result.outcome = trigger_rejection_outcome
                result.detail = trigger_rejection_reason
            else:
                result.outcome = "no_change"
                result.detail = result.detail or "merged result is identical to the canonical dataset"
            return result, canonical

        payload = serialize_dataset(merged)
        result.dataset_sha256 = sha256_bytes(payload)
        result.has_changes = True
        result.outcome = "validated_only" if dry_run else "ready"
        result.detail = (
            f"{result.counts.get('added', 0)} added, "
            f"{result.counts.get('material', 0)} material, "
            f"{result.counts.get('reverified', 0)} reverified, "
            f"{result.counts.get('preserved', 0)} preserved"
        ) if not detail else detail
        if trigger_rejection_reason:
            result.detail = f"{trigger_rejection_reason}; {result.detail}"
        return result, merged

    def _live_state(
        self,
        dataset: Dataset,
        canonical: dict,
        *,
        dry_run: bool,
        live_url: str | None,
        live_file: Path | None,
    ) -> tuple[str, str, str]:
        if dry_run:
            return "skipped", "no_change", "dry run: no dataset change"
        matches, detail = live_matches(
            url=live_url, file_path=live_file, expected=canonical
        )
        if matches is True:
            return "current", "no_change", detail
        if matches is False:
            return "stale", "repaired_deployment", (
                "dataset is current in git; live endpoint is stale — deployment repair"
            )
        return "unreachable", "no_change", detail

    # -- prepare --------------------------------------------------------
    def prepare(
        self,
        *,
        explicit_sha: str | None = None,
        trigger_sha: str | None = None,
        trigger_branch: str | None = None,
        trigger_repository: str | None = None,
        trigger_workflow: str | None = None,
        dry_run: bool = False,
        live_urls: dict[str, str] | None = None,
        live_files: dict[str, Path] | None = None,
    ) -> Plan:
        plan = Plan(dry_run=dry_run)
        plan.trigger_sha = (trigger_sha or explicit_sha or "").strip()
        plan.trigger_branch = (trigger_branch or "").strip()
        live_urls = live_urls or {}
        live_files = live_files or {}

        # Trigger identity is verified in code as well as in the workflow guard.
        if trigger_repository and os.environ.get("GITHUB_REPOSITORY"):
            if trigger_repository != os.environ["GITHUB_REPOSITORY"]:
                plan.outcome = "internal_error"
                plan.detail = "trigger came from a different repository"
                return plan
        if plan.trigger_sha and not (trigger_workflow or "").strip():
            plan.outcome = "internal_error"
            plan.detail = (
                "a triggered run must name the notifier workflow that fired it; the "
                "notifier-to-inbox binding cannot be verified otherwise"
            )
            return plan
        if trigger_workflow:
            approved = NOTIFIER_INBOXES.get(trigger_workflow.strip())
            if approved is None:
                plan.outcome = "internal_error"
                plan.detail = (
                    f"trigger workflow '{trigger_workflow}' is not an approved notifier"
                )
                return plan
            if not plan.trigger_branch:
                plan.outcome = "internal_error"
                plan.detail = f"notifier '{trigger_workflow}' fired without an inbox branch"
                return plan
            if plan.trigger_branch != approved:
                plan.outcome = "internal_error"
                plan.detail = (
                    f"notifier '{trigger_workflow}' is only approved for {approved}, "
                    f"not '{plan.trigger_branch}'"
                )
                return plan
        if plan.trigger_branch:
            dataset = self.dataset_for_branch(plan.trigger_branch)
            if dataset is None:
                if INBOX_TO_DATASET.get(plan.trigger_branch) not in DATASETS:
                    plan.outcome = "internal_error"
                    plan.detail = (
                        f"trigger branch '{plan.trigger_branch}' is not a configured inbox"
                    )
                    return plan
                plan.outcome = "internal_error"
                plan.detail = (
                    f"trigger dataset '{INBOX_TO_DATASET[plan.trigger_branch]}' is not selected"
                )
                return plan
            plan.trigger_dataset = dataset.key

        if explicit_sha and len(self.dataset_keys) > 1 and not plan.trigger_dataset:
            plan.outcome = "internal_error"
            plan.detail = (
                "an explicit update commit needs --datasets (or a trigger branch) to say "
                "which inbox it belongs to"
            )
            return plan

        base = self._refresh_production()
        plan.base_sha = base
        plan.deploy_ref = base
        self.git.reset_hard(base)

        results: list[DatasetResult] = []
        staged: list[tuple[Dataset, dict]] = []
        failures: list[str] = []

        for dataset in self.selected:
            try:
                canonical = self.canonical_at(base, dataset)
            except (GitError, json.JSONDecodeError, ValueError) as exc:
                plan.outcome = "internal_error"
                plan.detail = f"cannot read {dataset.canonical} at {base[:12]}: {short(exc)}"
                return plan
            errors, _warnings = dataset.validate(canonical)
            if errors:
                plan.outcome = "internal_error"
                plan.detail = (
                    f"canonical {dataset.canonical} is invalid at {base[:12]}: "
                    + short("; ".join(errors[:3]))
                )
                return plan

            # The triggering commit must belong to the inbox it claims, so a
            # crafted `head_sha` cannot point the run at another branch's history.
            if plan.trigger_sha and dataset.inbox_branch == plan.trigger_branch:
                if self.inbox_exists(dataset.inbox_branch):
                    try:
                        self.git.fetch_branch(dataset.inbox_branch)
                        tip = self.git.rev(f"refs/remotes/origin/{dataset.inbox_branch}")
                        trigger = self.git.rev(plan.trigger_sha)
                    except GitError as exc:
                        plan.outcome = "internal_error"
                        plan.detail = (
                            f"cannot verify trigger commit {plan.trigger_sha[:12]} "
                            f"against {dataset.inbox_branch}: {short(exc)}"
                        )
                        return plan
                    if not self.git.is_ancestor(trigger, tip):
                        plan.outcome = "internal_error"
                        plan.detail = (
                            f"trigger commit {plan.trigger_sha[:12]} is not part of "
                            f"{dataset.inbox_branch}"
                        )
                        return plan

            explicit = (
                explicit_sha
                if explicit_sha
                and (plan.trigger_dataset == dataset.key or len(self.dataset_keys) == 1)
                else None
            )
            try:
                result, accepted, rejected = self._collect(dataset, explicit)
            except HistorySaturated as exc:
                # Never apply a partial view of an inbox history: the run stops and
                # names the bounded recovery, leaving every submission in place.
                plan.outcome = "stale_or_conflict"
                plan.has_changes = False
                plan.changed_paths = []
                plan.detail = f"{dataset.key}: {exc}"
                return plan
            except GitError as exc:
                plan.outcome = "internal_error"
                plan.detail = f"cannot read {dataset.inbox_branch}: {short(exc)}"
                return plan

            result, merged = self._process(
                dataset,
                canonical,
                accepted,
                rejected,
                trigger_dataset=plan.trigger_dataset,
                trigger_sha=plan.trigger_sha,
                dry_run=dry_run,
                live_url=live_urls.get(dataset.key),
                live_file=live_files.get(dataset.key),
                result=result,
            )
            results.append(result)
            if result.has_changes:
                staged.append((dataset, merged))
            if result.outcome in FAILURE_OUTCOMES - {"deployment_deferred"}:
                failures.append(result.outcome)

        plan.datasets = {result.key: result for result in results}
        plan.changed_paths = [f" M {dataset.canonical}" for dataset, _ in staged]
        plan.has_changes = bool(staged)
        plan.counts = {
            "records": sum(result.records_after or result.records_before for result in results),
            "changed": len(staged),
            "rejected": sum(len(result.rejected) for result in results),
            "submissions": sum(len(result.submissions) for result in results),
        }

        # A rejected triggering submission is reported for its dataset, but it must
        # not silently withdraw work that already passed every gate. Valid staged
        # work for either dataset is still committed and published; the rejection is
        # named in the run detail and in the per-dataset record.
        trigger_failure = next(
            (
                result
                for result in results
                if result.key == plan.trigger_dataset and result.outcome in FAILURE_OUTCOMES
            ),
            None,
        )
        if trigger_failure is not None:
            plan.detail = f"{trigger_failure.key}: {trigger_failure.detail}"
            if not staged:
                plan.outcome = trigger_failure.outcome
                plan.has_changes = False
                plan.changed_paths = []
                return plan

        for dataset, merged in staged:
            self.canonical_file(dataset).write_bytes(serialize_dataset(merged))
        if staged:
            scope_error = self._scope_error(plan.changed_paths)
            if scope_error:
                plan.outcome = "internal_error"
                plan.detail = scope_error
                plan.has_changes = False
                return plan

        plan.live_state = ",".join(
            f"{result.key}:{result.live_state}" for result in results
        )
        outcome = self._prepare_outcome(results, dry_run=dry_run)
        plan.outcome = outcome
        if outcome == "repaired_deployment":
            plan.should_deploy = not dry_run
            plan.deploy_ref = base
        if not plan.detail:
            plan.detail = "; ".join(
                f"{result.key}: {result.detail}" for result in results if result.detail
            ) or ("staged " + ", ".join(path.strip() for path in plan.changed_paths) if staged else "no changes")
        return plan

    @staticmethod
    def _prepare_outcome(results: Sequence[DatasetResult], *, dry_run: bool) -> str:
        staged = any(result.has_changes for result in results)
        if dry_run:
            return "validated_only" if staged or not any(
                result.outcome in FAILURE_OUTCOMES for result in results
            ) else _rejection_outcome(results)
        if staged:
            return "ready"
        if any(result.outcome == "repaired_deployment" for result in results):
            return "repaired_deployment"
        if any(result.outcome in FAILURE_OUTCOMES for result in results):
            return _rejection_outcome(results)
        return "no_change"

    def canonical_file(self, dataset: Dataset) -> Path:
        return self.root / dataset.canonical

    # -- publish --------------------------------------------------------
    def publish(self, plan: Plan, attempts: int = DEFAULT_PUSH_ATTEMPTS) -> Plan:
        if not plan.has_changes or not plan.changed_paths:
            plan.outcome = "internal_error"
            plan.detail = "publish called without a staged canonical dataset"
            return plan
        if plan.dry_run:
            # Independent of the workflow condition: a dry-run plan can never push.
            plan.outcome = "internal_error"
            plan.detail = "refusing to publish a plan produced by a dry run"
            return plan

        expected: dict[str, str] = {}
        for dataset in self.selected:
            result = plan.dataset(dataset.key)
            if result is not None and result.has_changes:
                if not result.dataset_sha256:
                    plan.outcome = "internal_error"
                    plan.detail = f"{dataset.key}: staged dataset has no digest"
                    return plan
                expected[dataset.canonical] = result.dataset_sha256
                if sha256_bytes(self.canonical_file(dataset).read_bytes()) != result.dataset_sha256:
                    plan.outcome = "internal_error"
                    plan.detail = f"{dataset.key}: staged dataset changed between validation and publish"
                    return plan

        staged_bytes: dict[str, bytes] = dict(getattr(plan, "staged_bytes", {}) or {})
        paths = sorted(expected)
        expected_scope = [f" M {path}" for path in paths]
        last_error = ""

        for attempt in range(1, attempts + 1):
            base = self._refresh_production()

            if base != plan.base_sha:
                # Conservative, fail-closed release policy: the artifact was built,
                # tested and privacy-scanned on plan.base_sha. If production moved —
                # even by a non-dataset file — this run cannot prove its commit sits on
                # the revision that passed the human deployment gate, so it pushes
                # nothing. The inbox keeps the submission, and the next authorized run
                # reconciles and revalidates on the new base.
                plan.outcome = "stale_or_conflict"
                plan.detail = (
                    f"production advanced from {plan.base_sha[:12]} to {base[:12]} after "
                    "validation; nothing was pushed. Re-run so the merge is rebuilt, "
                    "tested and privacy-scanned on the new revision."
                )
                return plan

            self.git.reset_hard(base)
            for path, digest in expected.items():
                payload = staged_bytes.get(path)
                if payload is None or sha256_bytes(payload) != digest:
                    plan.outcome = "internal_error"
                    plan.detail = (
                        f"{path}: the planned dataset is not available in memory; "
                        "run prepare again"
                    )
                    return plan
                self.root.joinpath(path).write_bytes(payload)

            for path, digest in expected.items():
                if sha256_bytes(self.root.joinpath(path).read_bytes()) != digest:
                    plan.outcome = "internal_error"
                    plan.detail = f"{path}: staged dataset changed between validation and publish"
                    return plan

            scope_error = self._scope_error(expected_scope)
            if scope_error:
                plan.outcome = "internal_error"
                plan.detail = scope_error
                return plan

            self.git.run("add", "--", *paths)
            staged = self.git.run("diff", "--cached", "--name-status").stdout.decode(
                "utf-8", "replace"
            )
            staged_paths = sorted(
                line.split("\t", 1)[1].strip()
                for line in staged.splitlines()
                if line.strip() and "\t" in line
            )
            if staged_paths != paths:
                plan.outcome = "internal_error"
                plan.detail = (
                    "the commit would contain more than the canonical datasets: "
                    + ", ".join(staged_paths or ["nothing staged"])
                )
                return plan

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
                plan.outcome = "internal_error"
                plan.detail = "commit failed: " + short(
                    commit.stderr.decode("utf-8", "replace").strip()
                )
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
                plan.applied_sha = new_sha
                plan.outcome = "committed"
                plan.detail = f"pushed {new_sha[:12]} on attempt {attempt}"
                return self._settle_deployment(plan, new_sha)

            stderr = push.stderr.decode("utf-8", "replace").strip()
            last_error = short(stderr or push.stdout.decode("utf-8", "replace"))
            lowered = (stderr + push.stdout.decode("utf-8", "replace")).lower()
            if "denied" in lowered or "permission" in lowered or "403" in lowered:
                plan.outcome = "permission_failure"
                plan.detail = "the workflow token is not allowed to push to the production branch"
                return plan
            if "non-fast-forward" in lowered or "fetch first" in lowered or "stale info" in lowered:
                continue
            plan.outcome = "push_failure"
            plan.detail = f"push rejected: {last_error}"
            return plan

        plan.outcome = "push_failure"
        plan.detail = f"push still rejected after {attempts} attempts: {last_error}"
        return plan

    def _settle_deployment(self, plan: Plan, applied_sha: str) -> Plan:
        """Decide whether this run may deploy its own commit.

        If production moved past the commit we just pushed, a newer gated
        deployment already covers it. Deploying our older revision then could
        overwrite that newer site, so the run defers instead and verification
        reads the newest production revision.
        """
        try:
            head = self.production_head()
        except GitError as exc:
            plan.should_deploy = False
            plan.deploy_ref = ""
            plan.detail = (
                f"pushed {applied_sha[:12]} but could not re-read production ({short(exc)}); "
                "not deploying, verification decides the outcome"
            )
            return plan
        if head == applied_sha:
            plan.outcome = "committed"
            plan.should_deploy = True
            plan.deploy_ref = applied_sha
            return plan
        plan.outcome = "committed"
        plan.should_deploy = False
        plan.deploy_ref = ""
        plan.deferred_to = head
        plan.detail = (
            f"pushed {applied_sha[:12]}, but production advanced to {head[:12]} before "
            "deployment; deferring to that revision's own gated deployment"
        )
        return plan

    def commit_message(self, plan: Plan) -> str:
        changed = [
            result.key for result in plan.datasets.values() if getattr(result, "has_changes", False)
        ]
        stamp = ", ".join(
            result.dataset_generated_at
            for result in plan.datasets.values()
            if getattr(result, "has_changes", False) and result.dataset_generated_at
        ) or _utc_now()
        subject = f"chore(data): publish {', '.join(sorted(changed))} update {stamp}"
        body = [
            "",
            "Datasets: " + ", ".join(sorted(changed)),
            "Paths: " + ", ".join(path.strip() for path in plan.changed_paths),
        ]
        for key in sorted(changed):
            result = plan.dataset(key)
            counts = (result.counts if result else {}) or {}
            body.append(
                f"{key}: {result.records_after if result else 0} records · "
                f"{counts.get('added', 0)} added · {counts.get('material', 0)} material · "
                f"{counts.get('reverified', 0)} reverified"
            )
        body.extend(
            [
                f"Submissions: {', '.join(sha[:12] for sha in (plan.trigger_sha,) if sha)}"
                if plan.trigger_sha
                else "Submissions: reconciliation of both configured inboxes",
                "",
                "Published by the unified trusted publisher from trusted code on main.",
            ]
        )
        return subject + "\n" + "\n".join(body)


def merge_chain(canonical: dict, submissions: Sequence[dict], merge: Callable) -> tuple[dict, list[dict], list[dict], dict]:
    """Apply submissions in order; a rejected submission never blocks a later one."""
    merged = canonical
    applied: list[dict] = []
    rejected: list[dict] = []
    totals = {"added": 0, "material": 0, "reverified": 0, "unchanged": 0, "preserved": 0}
    for submission in submissions:
        try:
            candidate, summary = merge(merged, submission["payload"])
        except Exception as exc:
            rejected.append(
                {
                    "sha": submission.get("sha", ""),
                    "outcome": "stale_or_conflict",
                    "reason": short(str(exc), 400),
                }
            )
            continue
        applied.append({"sha": submission.get("sha", ""), "summary": summary})
        for key in ("added", "material", "reverified", "unchanged"):
            totals[key] += len(summary.get(key, []))
        merged = candidate
    totals["preserved"] = len(merged.get("records") or []) - (
        totals["added"] + totals["material"] + totals["reverified"]
    )
    return merged, applied, rejected, totals


# ── final outcome ────────────────────────────────────────────────────────────
def dataset_outcomes(plan: dict) -> dict[str, str]:
    return {
        key: str(value.get("outcome", ""))
        for key, value in (plan.get("datasets") or {}).items()
    }


def combined_outcome(
    *,
    dry_run: bool,
    prepare_result: str,
    prepare_outcome: str,
    publish_result: str,
    publish_outcome: str,
    should_deploy: bool,
    deploy_result: str,
    verify_result: str,
    dataset_states: dict[str, str] | None = None,
    deferred: bool = False,
    deploy_outcome: str = "",
) -> str:
    """One operator-facing outcome, plus the per-dataset record in the report.

    ``published`` requires the live verification; a run that only advanced git
    can never report it. A commit whose deployment was deliberately skipped —
    because production advanced past it — is ``deployment_deferred``: committed,
    not deployed, not verified, and never described as published.
    """
    if prepare_result != "success":
        return prepare_outcome if prepare_outcome in STAGE_FAILURES else "internal_error"

    states = dataset_states or {}
    blocking = [
        state for state in states.values() if state in {"invalid_update", "stale_or_conflict"}
    ]

    if dry_run:
        if blocking:
            return "invalid_update" if "invalid_update" in blocking else "stale_or_conflict"
        return "validated_only"

    if publish_result == "failure":
        if publish_outcome in STAGE_FAILURES:
            return publish_outcome
        return "build_failure"

    if publish_outcome in STAGE_FAILURES:
        return publish_outcome

    # A deployment deliberately not performed is neither a success nor an error:
    # the commit stands, nothing older was deployed, and the newer gated revision
    # owns the site.
    deployment_deferred = deferred or deploy_outcome == "deferred"
    committed = publish_outcome == "committed"
    if committed:
        # A rejected submission in the other dataset is reported in the per-dataset
        # record; it must not mask a publication that did happen.
        if deploy_result == "failure":
            return "deploy_failure"
        if deployment_deferred:
            return "deployment_deferred"
        if deploy_result != "success":
            return "internal_error"
        if verify_result == "failure":
            return "verification_failure"
        if verify_result != "success":
            return "internal_error"
        repaired = any(state == "repaired_deployment" for state in states.values())
        return "repaired_deployment" if repaired else "published"

    if blocking:
        return "invalid_update" if "invalid_update" in blocking else "stale_or_conflict"

    if deployment_deferred:
        # Production moved past the revision this run could deploy; a newer, gated
        # run owns the deployment. Nothing was published by this attempt.
        return "deployment_deferred"

    if not should_deploy:
        if verify_result == "failure":
            return "verification_failure"
        repaired = any(state == "repaired_deployment" for state in states.values())
        return "repaired_deployment" if repaired else "no_change"

    if deploy_result == "failure":
        return "deploy_failure"
    if deploy_result != "success":
        return "internal_error"
    if verify_result == "failure":
        return "verification_failure"
    if verify_result != "success":
        return "internal_error"
    repaired = any(state == "repaired_deployment" for state in states.values())
    return "repaired_deployment" if repaired else "published"


# ── CLI plumbing ─────────────────────────────────────────────────────────────
def _orchestrator(args: argparse.Namespace) -> Orchestrator:
    keys = parse_dataset_selection(getattr(args, "datasets", None))
    history = int(getattr(args, "history", DEFAULT_HISTORY))
    if history < 1 or history > MAX_HISTORY:
        # A recovery window is bounded on purpose: this is the only knob an
        # operator may widen, and it can never become an unbounded history read.
        raise ValueError(
            f"--history must be between 1 and {MAX_HISTORY} (got {history})"
        )
    return Orchestrator(
        Path(args.root),
        remote=args.remote,
        production_branch=args.production_branch,
        datasets=keys,
        history=history,
        max_submissions=args.max_submissions,
        max_bytes=args.max_bytes,
    )


def _write_dataset_outputs(prefix: str, plan: Plan) -> dict[str, str]:
    values: dict[str, str] = {}
    for key, result in plan.datasets.items():
        values[f"{prefix}_{key}_outcome"] = getattr(result, "outcome", "")
        values[f"{prefix}_{key}_records"] = str(
            getattr(result, "records_after", 0) or getattr(result, "records_before", 0)
        )
        values[f"{prefix}_{key}_changes"] = "true" if getattr(result, "has_changes", False) else "false"
    values[f"{prefix}_datasets"] = ",".join(plan.datasets)
    return values


def cmd_prepare(args: argparse.Namespace) -> int:
    try:
        orchestrator = _orchestrator(args)
        live_urls = parse_keyed_values(args.live_url, list(orchestrator.dataset_keys))
        live_files = {
            key: Path(value)
            for key, value in parse_keyed_values(
                args.live_file, list(orchestrator.dataset_keys)
            ).items()
        }
    except ValueError as exc:
        print(f"✗ invalid dataset configuration: {exc}", file=sys.stderr)
        return 2

    try:
        plan = orchestrator.prepare(
            explicit_sha=args.update_commit or None,
            trigger_sha=args.trigger_sha or None,
            trigger_branch=args.trigger_branch or None,
            trigger_repository=args.trigger_repository or None,
            trigger_workflow=args.trigger_workflow or None,
            dry_run=args.dry_run,
            live_urls=live_urls,
            live_files=live_files,
        )
    except (GitError, ValueError, OSError) as exc:
        plan = Plan(outcome="internal_error", dry_run=args.dry_run, detail=short(exc))

    write_report(args.plan, plan.as_dict())
    values = {
        "outcome": plan.outcome,
        "has_changes": "true" if plan.has_changes else "false",
        "dry_run": "true" if plan.dry_run else "false",
        "should_deploy": "true" if plan.should_deploy else "false",
        "deploy_ref": plan.deploy_ref,
        "base_sha": plan.base_sha,
        "trigger_sha": plan.trigger_sha,
        "trigger_dataset": plan.trigger_dataset,
        "records": str(plan.counts.get("records", 0)),
        "applied": str(sum(len(r.applied) for r in plan.datasets.values())),
        "rejected": str(plan.counts.get("rejected", 0)),
        "changed_paths": ",".join(path.strip() for path in plan.changed_paths),
    }
    values.update(_write_dataset_outputs("ds", plan))
    write_outputs(args.gh_output, values)

    print(f"outcome            {plan.outcome}")
    print(f"base               {plan.base_sha[:12]}")
    print(f"trigger            {plan.trigger_dataset or '—'} {plan.trigger_sha[:12]}")
    for key, result in plan.datasets.items():
        print(
            f"{key:<15}{result.outcome:<22} {result.records_before} → {result.records_after} "
            f"changes={result.has_changes}"
        )
    if plan.changed_paths:
        print("changed paths      " + ", ".join(path.strip() for path in plan.changed_paths))
    print(f"live               {plan.live_state}")
    if plan.detail:
        print(f"detail             {plan.detail}")
    for result in plan.datasets.values():
        for rejection in result.rejected:
            print(f"  ✗ {rejection['sha'][:12]} {rejection['outcome']}: {rejection['reason']}")

    return EXIT_CODES.get(plan.outcome, 9)


def _refuse_publish(args: argparse.Namespace, plan: Plan, detail: str, code: int) -> int:
    """Report a refused publish without pushing anything."""
    plan.outcome = "internal_error" if code else "no_change"
    plan.detail = detail
    payload = plan.as_dict()
    payload["outcome"] = plan.outcome
    payload["detail"] = detail
    write_report(args.report, payload)
    write_outputs(
        args.gh_output,
        {
            "outcome": plan.outcome,
            "should_deploy": "false",
            "sha": "",
            "deploy_ref": "",
            "deferred_to": "",
        },
    )
    stream = sys.stderr if code else sys.stdout
    print(f"{'✗' if code else '•'} {plan.outcome}: {detail}", file=stream)
    return code


def cmd_publish(args: argparse.Namespace) -> int:
    try:
        orchestrator = _orchestrator(args)
    except ValueError as exc:
        print(f"✗ invalid dataset configuration: {exc}", file=sys.stderr)
        return 2

    plan = Plan.from_dict(json.loads(Path(args.plan).read_text(encoding="utf-8")))
    if plan.dry_run:
        # Independent of the workflow step condition.
        return _refuse_publish(
            args, plan, "refusing to publish a plan produced by a dry run", EXIT_CODES["internal_error"]
        )
    if not plan.has_changes:
        return _refuse_publish(args, plan, "nothing staged; publish skipped", 0)

    # The plan carries digests, not payloads: re-read the prepared files now, before
    # publish resets the worktree to production, and require them to match exactly.
    staged: dict[str, bytes] = {}
    root = Path(args.root)
    for key, result in plan.datasets.items():
        dataset = DATASETS.get(key)
        if dataset is None or not result.has_changes:
            continue
        target = root / dataset.canonical
        payload = target.read_bytes() if target.exists() else b""
        if sha256_bytes(payload) != result.dataset_sha256:
            return _refuse_publish(
                args,
                plan,
                f"{dataset.canonical}: the prepared file is no longer the planned dataset; "
                "run prepare again",
                EXIT_CODES["internal_error"],
            )
        staged[dataset.canonical] = payload
    plan.staged_bytes = staged

    plan = orchestrator.publish(plan, attempts=args.attempts)
    written = plan.as_dict()
    write_report(args.report, written)
    values = {
        "outcome": plan.outcome,
        "sha": plan.applied_sha,
        "deploy_ref": plan.deploy_ref,
        "should_deploy": "true" if plan.should_deploy else "false",
        "deferred_to": plan.deferred_to,
        "applied": str(sum(len(r.applied) for r in plan.datasets.values())),
    }
    values.update(_write_dataset_outputs("ds", plan))
    write_outputs(args.gh_output, values)

    if plan.outcome == "committed":
        print(f"✓ committed {plan.applied_sha[:12]}; deploy ref {plan.deploy_ref or '—'}")
        if plan.deferred_to:
            print(f"  deferred to {plan.deferred_to[:12]} (production advanced)")
        return 0
    print(f"✗ {plan.outcome}: {plan.detail}", file=sys.stderr)
    return EXIT_CODES.get(plan.outcome, 9)


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        keys = parse_dataset_selection(args.datasets)
        urls = parse_keyed_values(args.url, list(keys))
        files = parse_keyed_values(args.live_file, list(keys))
        expected_paths = parse_keyed_values(args.expected, list(keys))
    except ValueError as exc:
        print(f"✗ invalid verification configuration: {exc}", file=sys.stderr)
        return 2

    root = Path(args.root)
    expected: dict[str, dict] = {}
    for key in keys:
        dataset = DATASETS[key]
        path = Path(expected_paths.get(key) or dataset.canonical)
        if not path.is_absolute():
            path = root / path
        if not path.exists():
            print(f"✗ verification failed: missing {path}", file=sys.stderr)
            return EXIT_CODES["verification_failure"]
        expected[key] = json.loads(path.read_text(encoding="utf-8"))

    states: dict[str, str] = {}
    detail = ""
    for attempt in range(1, args.attempts + 1):
        all_match = True
        details = []
        for key in keys:
            dataset = DATASETS[key]
            matches, one_detail = live_matches(
                url=urls.get(key) or dataset.live_url,
                file_path=Path(files[key]) if key in files else None,
                expected=expected[key],
            )
            states[key] = {True: "verified", False: "stale", None: "unreachable"}[matches]
            details.append(f"{key}: {one_detail}")
            if matches is not True:
                all_match = False
        detail = "; ".join(details)
        if all_match:
            payload = {
                "outcome": "verified",
                "datasets": states,
                "attempts": attempt,
                "detail": detail,
                "generated_at": _utc_now(),
            }
            write_report(args.report, payload)
            write_outputs(
                args.gh_output,
                {
                    "outcome": "verified",
                    "attempts": str(attempt),
                    **{f"ds_{key}_live": state for key, state in states.items()},
                },
            )
            print(f"✓ live datasets verified on attempt {attempt}: {detail}")
            return 0
        print(f"  attempt {attempt}/{args.attempts}: {detail}")
        if attempt < args.attempts:
            import time as _time

            _time.sleep(args.interval)

    payload = {
        "outcome": "verification_failure",
        "datasets": states,
        "attempts": args.attempts,
        "detail": detail,
        "generated_at": _utc_now(),
    }
    write_report(args.report, payload)
    write_outputs(
        args.gh_output,
        {
            "outcome": "verification_failure",
            "attempts": str(args.attempts),
            **{f"ds_{key}_live": state for key, state in states.items()},
        },
    )
    print(f"✗ live datasets were not verified: {detail}", file=sys.stderr)
    return EXIT_CODES["verification_failure"]


def cmd_report(args: argparse.Namespace) -> int:
    dataset_states: dict[str, str] = {}
    for item in args.dataset_outcome or []:
        if "=" not in item:
            print(f"✗ --dataset-outcome expects dataset=outcome, got {item!r}", file=sys.stderr)
            return EXIT_CODES["internal_error"]
        key, value = item.split("=", 1)
        dataset_states[key.strip()] = value.strip()

    outcome = combined_outcome(
        dry_run=args.dry_run,
        prepare_result=args.prepare_result,
        prepare_outcome=args.prepare_outcome,
        publish_result=args.publish_result,
        publish_outcome=args.publish_outcome,
        should_deploy=args.should_deploy,
        deploy_result=args.deploy_result,
        verify_result=args.verify_result,
        dataset_states=dataset_states,
        deferred=bool(args.deferred_to),
        deploy_outcome=args.deploy_outcome,
    )
    payload = {
        "outcome": outcome,
        "generated_at": _utc_now(),
        "repository": os.environ.get("GITHUB_REPOSITORY", ""),
        # Only emit a run URL when the runner supplied the whole triple. A
        # partial environment (a bare GITHUB_RUN_ID, as some harnesses export)
        # must not turn a successful publication into an `internal_error`.
        "run_url": (
            f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/"
            f"{os.environ['GITHUB_RUN_ID']}"
            if all(
                os.environ.get(name)
                for name in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID")
            )
            else ""
        ),
        "datasets": dataset_states,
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
            "deployment": {
                "result": args.deploy_result,
                "outcome": args.deploy_outcome,
                "ref": args.deploy_ref,
                "deferred_to": args.deferred_to,
                "committed": args.publish_outcome == "committed",
                "deployed": args.deploy_outcome == "deployed",
                "live_verified": args.verify_result == "success",
            },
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
        "- **Datasets:** "
        + (", ".join(f"`{key}` = `{value}`" for key, value in sorted(dataset_states.items())) or "—"),
        f"- **Submissions applied:** {args.applied}",
        f"- **Submissions rejected:** {args.rejected}",
        f"- **Commit:** {args.publish_sha or '—'}",
        f"- **Deployed ref:** {args.deploy_ref or '—'}",
        f"- **Deferred to:** {args.deferred_to or '—'}",
        f"- **Deployment:** {args.deploy_result}"
        + (f" (`{args.deploy_outcome}`)" if args.deploy_outcome else ""),
        f"- **Live endpoints:** {args.verify_result}",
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
        p.add_argument("--remote", default="origin")
        p.add_argument("--production-branch", default=PRODUCTION_BRANCH)
        p.add_argument(
            "--max-bytes",
            type=int,
            default=None,
            help=f"override the per-submission byte cap (registry default {DEFAULT_MAX_BYTES})",
        )
        p.add_argument(
            "--datasets",
            default="all",
            help="comma-separated dataset keys, or 'all' (default). Fixed registry only.",
        )
        p.add_argument("--history", type=int, default=DEFAULT_HISTORY)
        p.add_argument("--max-submissions", type=int, default=DEFAULT_MAX_SUBMISSIONS)
        p.add_argument("--gh-output", default=os.environ.get("GITHUB_OUTPUT") or None)

    prepare = sub.add_parser("prepare", help="validate and stage pending submissions")
    common(prepare)
    prepare.add_argument("--update-commit", default="")
    prepare.add_argument("--trigger-sha", default="")
    prepare.add_argument("--trigger-branch", default="")
    prepare.add_argument("--trigger-repository", default="")
    prepare.add_argument(
        "--trigger-workflow",
        default="",
        help="name of the notifier workflow that fired (must match its inbox exactly)",
    )
    prepare.add_argument("--dry-run", action="store_true")
    prepare.add_argument(
        "--live-url",
        action="append",
        default=[],
        help="dataset=URL override, repeatable (plain URL only when one dataset is selected)",
    )
    prepare.add_argument(
        "--live-file",
        action="append",
        default=[],
        help="dataset=PATH serving the published JSON, repeatable (for local rehearsal)",
    )
    prepare.add_argument("--plan", type=Path, default=None)
    prepare.set_defaults(func=cmd_prepare)

    publish = sub.add_parser("publish", help="commit and push the staged canonical datasets")
    common(publish)
    publish.add_argument("--plan", type=Path, required=True)
    publish.add_argument("--attempts", type=int, default=DEFAULT_PUSH_ATTEMPTS)
    publish.add_argument("--report", type=Path, default=None)
    publish.set_defaults(func=cmd_publish)

    verify = sub.add_parser("verify", help="verify both published JSON endpoints")
    verify.add_argument("--root", default=str(ROOT))
    verify.add_argument("--datasets", default="all")
    verify.add_argument("--url", action="append", default=[])
    verify.add_argument("--live-file", action="append", default=[])
    verify.add_argument("--expected", action="append", default=[])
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
    report.add_argument("--deferred-to", default="")
    report.add_argument("--deploy-result", default="skipped")
    report.add_argument(
        "--deploy-outcome",
        default="",
        help="pages.yml deploy decision: deployed | deferred (empty when skipped)",
    )
    report.add_argument("--verify-result", default="skipped")
    report.add_argument("--records", default="0")
    report.add_argument("--applied", default="0")
    report.add_argument("--rejected", default="0")
    report.add_argument(
        "--dataset-outcome",
        action="append",
        default=[],
        metavar="DATASET=OUTCOME",
        help="per-dataset outcome from prepare/publish, repeatable",
    )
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
