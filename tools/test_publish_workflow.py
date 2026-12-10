#!/usr/bin/env python3
"""Isolated tests for the automated research publishing pipeline.

Nothing here touches the network, GitHub or production. Every test builds a
throwaway repository with a bare `origin`, an `automation/opportunities-inbox`
branch and (where needed) a second clone that plays the part of a human
pushing to `main`.

Run::

    python3 tools/test_publish_workflow.py
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import publish_opportunities as pub  # noqa: E402
from publish_opportunities import (  # noqa: E402
    Publisher,
    Rejection,
    final_outcome,
    live_matches,
    merge_chain,
    semantic_payload,
)

COPIED = [
    "content/opportunities.json",
    "content/data.json",
    "schemas/opportunities.schema.json",
    "tools/validate_opportunities.py",
    "tools/merge_opportunities.py",
    "tools/publish_opportunities.py",
    "tools/check_privacy.py",
]

# Publishing fixtures are anchored to the *committed* canonical dataset, not to a
# calendar date. Freshness is relative, so a hard-coded stamp silently becomes
# "stale" the moment a genuine publication moves the snapshot forward; deriving the
# offsets keeps the suite meaningful without editing source on every publication.
CANONICAL_STAMP = str(
    json.loads((ROOT / "content" / "opportunities.json").read_text(encoding="utf-8"))[
        "generated_at"
    ]
)
_BASELINE = pub.parse_stamp(CANONICAL_STAMP)


def _offset_stamp(days: int) -> str:
    return (_BASELINE + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


BASE_STAMP = _offset_stamp(1)
NEXT_STAMP = _offset_stamp(2)
LATER_STAMP = _offset_stamp(3)
STALE_STAMP = _offset_stamp(-1)


def git(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "GIT_TERMINAL_PROMPT": "0",
        },
    )
    if check and proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed in {cwd}: {proc.stderr.decode('utf-8', 'replace')}"
        )
    return proc


class Sandbox:
    """A throwaway repository with a bare origin and an inbox branch."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.origin = base / "origin.git"
        self.work = base / "work"
        self.inbox = base / "inbox"
        self.human = base / "human"
        self.live = base / "live.json"

    def setup(self) -> "Sandbox":
        git("init", "--bare", "-b", "main", str(self.origin), cwd=self.base)
        git("clone", str(self.origin), str(self.work), cwd=self.base)
        self._configure(self.work)

        for relative in COPIED:
            source = ROOT / relative
            target = self.work / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

        (self.work / ".gitignore").write_text("dist/\n__pycache__/\n", encoding="utf-8")
        git("add", "-A", cwd=self.work)
        git("commit", "-m", "initial", cwd=self.work)
        git("push", "origin", "main", cwd=self.work)
        git("push", "origin", "main:refs/heads/automation/opportunities-inbox", cwd=self.work)

        git("clone", str(self.origin), str(self.inbox), cwd=self.base)
        self._configure(self.inbox)
        git("checkout", "automation/opportunities-inbox", cwd=self.inbox)

        git("clone", str(self.origin), str(self.human), cwd=self.base)
        self._configure(self.human)
        return self

    @staticmethod
    def _configure(repo: Path) -> None:
        git("config", "user.name", "Test", cwd=repo)
        git("config", "user.email", "test@example.com", cwd=repo)

    # -- fixtures -------------------------------------------------------
    def canonical(self) -> dict:
        return json.loads((self.work / "content" / "opportunities.json").read_text("utf-8"))

    def main_dataset(self, ref: str = "origin/main") -> dict:
        raw = git("show", f"{ref}:content/opportunities.json", cwd=self.work).stdout
        return json.loads(raw.decode("utf-8"))

    def main_sha(self, ref: str = "refs/remotes/origin/main") -> str:
        return git("rev-parse", ref, cwd=self.work).stdout.decode().strip()

    def commit_count(self, ref: str = "refs/remotes/origin/main") -> int:
        return int(git("rev-list", "--count", ref, cwd=self.work).stdout.decode().strip())

    def submit(self, payload: dict | str | bytes, message: str = "research update") -> str:
        path = self.inbox / "research-updates" / "incoming.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, (str, bytes)):
            data = payload if isinstance(payload, bytes) else payload.encode("utf-8")
            path.write_bytes(data)
        else:
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        git("add", "--", "research-updates/incoming.json", cwd=self.inbox)
        git("commit", "--allow-empty", "-m", message, cwd=self.inbox)
        git("push", "origin", "HEAD:automation/opportunities-inbox", cwd=self.inbox)
        return git("rev-parse", "HEAD", cwd=self.inbox).stdout.decode().strip()

    def submit_extra_file(self, payload: dict) -> str:
        path = self.inbox / "research-updates" / "incoming.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        (self.inbox / "README.md").write_text("unrelated\n", encoding="utf-8")
        git("add", "-A", cwd=self.inbox)
        git("commit", "-m", "update plus unrelated file", cwd=self.inbox)
        git("push", "origin", "HEAD:automation/opportunities-inbox", cwd=self.inbox)
        return git("rev-parse", "HEAD", cwd=self.inbox).stdout.decode().strip()

    def human_push(self, relative: str, content: str, message: str = "human change") -> str:
        target = self.human / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        git("add", "-A", cwd=self.human)
        git("commit", "-m", message, cwd=self.human)
        git("push", "origin", "main", cwd=self.human)
        return git("rev-parse", "HEAD", cwd=self.human).stdout.decode().strip()


class Payloads:
    """Schema-valid incremental updates built from the real dataset."""

    def __init__(self, canonical: dict) -> None:
        self._canonical = canonical

    def _record(self, index: int = 0) -> dict:
        records = copy.deepcopy(self._canonical["records"])
        for record in records:
            if record["verification"]["status"] != "verified":
                return record
        return records[index]

    def _envelope(self, records: list, stamp: str) -> dict:
        return {
            "schema_version": "2.0",
            "kind": "incremental",
            "generated_at": stamp,
            "cycle_focus": self._canonical["cycle_focus"],
            "records": records,
        }

    def material(self, stamp: str = BASE_STAMP) -> dict:
        record = self._record()
        record["format"] = "in_person" if record["format"] != "in_person" else "hybrid"
        return self._envelope([record], stamp)

    def reverified(self, stamp: str = BASE_STAMP) -> dict:
        record = self._record()
        record["verification"]["status"] = "stale"
        return self._envelope([record], stamp)

    def identical(self, stamp: str = BASE_STAMP) -> dict:
        return self._envelope([self._record()], stamp)

    def added(self, stamp: str = BASE_STAMP) -> dict:
        record = self._record()
        record["program_id"] = "synthetic-test-program"
        record["cycle_id"] = "synthetic-test-program-2027"
        record["organization"] = "Synthetic Test Organization"
        return self._envelope([record], stamp)

    def invalid_field(self, stamp: str = BASE_STAMP) -> dict:
        record = self._record()
        record["unexpected_field"] = "nope"
        return self._envelope([record], stamp)

    def personal_data(self, stamp: str = BASE_STAMP) -> dict:
        record = self._record()
        record["private_notes"] = "Synthetic note"
        return self._envelope([record], stamp)

    def private_url(self, stamp: str = BASE_STAMP) -> dict:
        from check_privacy import private_repository_paths

        data = json.loads((ROOT / "content" / "data.json").read_text("utf-8"))
        private = sorted(private_repository_paths(data))
        self.assert_private_available = bool(private)
        if not private:
            raise unittest.SkipTest("no private repository fixture in content/data.json")
        record = self._record()
        record["summary"] = f"See https://github.com/{private[0]} for details."
        return self._envelope([record], stamp)


class PublisherTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="publish-test-")
        self.base = Path(self._tmp.name)
        self.sandbox = Sandbox(self.base).setup()
        self.payloads = Payloads(self.sandbox.canonical())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # -- helpers --------------------------------------------------------
    def publisher(self, **kwargs) -> Publisher:
        return Publisher(self.sandbox.work, **kwargs)

    def live_file(self, dataset: dict) -> Path:
        self.sandbox.live.write_text(json.dumps(dataset, indent=2) + "\n", encoding="utf-8")
        return self.sandbox.live

    def prepare(self, **kwargs) -> pub.Plan:
        return self.publisher().prepare(**kwargs)

    def publish(self, plan: pub.Plan, **kwargs) -> pub.Plan:
        return self.publisher().publish(plan, **kwargs)

    # -- happy paths ----------------------------------------------------
    def test_material_update_is_committed(self) -> None:
        before_records = len(self.sandbox.canonical()["records"])
        sha = self.sandbox.submit(self.payloads.material())

        plan = self.prepare(dry_run=True)
        self.assertEqual(plan.outcome, "validated_only")
        self.assertTrue(plan.has_changes)
        self.assertEqual(plan.trigger_sha, sha)
        self.assertIn("material", plan.counts)

        plan = self.prepare()
        self.assertEqual(plan.outcome, "ready")
        self.assertEqual(plan.records_after, before_records)

        published = self.publish(plan)
        self.assertEqual(published.outcome, "committed", published.detail)
        self.assertTrue(published.applied_sha)

        main = self.sandbox.main_dataset()
        changed = [
            record
            for record in main["records"]
            if record["cycle_id"] == self.payloads._record()["cycle_id"]
        ][0]
        self.assertIn(changed["format"], {"in_person", "hybrid"})
        self.assertTrue(changed["verification"]["material_change"])

        files = git(
            "show", "--pretty=format:", "--name-only", "origin/main", cwd=self.sandbox.work
        ).stdout.decode().split()
        self.assertEqual(files, ["content/opportunities.json"])

        parent = git("rev-parse", "origin/main^", cwd=self.sandbox.work).stdout.decode().strip()
        self.assertEqual(parent, plan.base_sha)
        self.assertEqual(git("rev-parse", "origin/main", cwd=self.sandbox.work).stdout.decode().strip(), published.applied_sha)

    def test_new_opportunity_is_added(self) -> None:
        before = len(self.sandbox.canonical()["records"])
        self.sandbox.submit(self.payloads.added())
        plan = self.prepare()
        self.assertEqual(plan.outcome, "ready")
        self.assertEqual(plan.records_after, before + 1)
        self.publish(plan)
        dataset = self.sandbox.main_dataset()
        self.assertEqual(len(dataset["records"]), before + 1)
        added = [r for r in dataset["records"] if r["cycle_id"] == "synthetic-test-program-2027"]
        self.assertEqual(len(added), 1)
        self.assertIsNone(added[0]["verification"]["material_change"])

    def test_reverification_is_published_but_not_material(self) -> None:
        original = self.payloads._record()
        self.sandbox.submit(self.payloads.reverified())
        plan = self.prepare()
        self.assertEqual(plan.outcome, "ready")
        self.assertEqual(plan.counts.get("reverified"), 1)
        self.assertEqual(plan.counts.get("material"), 0)
        self.publish(plan)

        dataset = self.sandbox.main_dataset()
        record = [r for r in dataset["records"] if r["cycle_id"] == original["cycle_id"]][0]
        self.assertEqual(record["verification"]["status"], "stale")
        self.assertEqual(
            record["verification"]["last_updated"], original["verification"]["last_updated"]
        )
        self.assertEqual(
            record["verification"]["material_change"], original["verification"]["material_change"]
        )

    # -- no-change semantics -------------------------------------------
    def test_identical_replay_is_no_change(self) -> None:
        payload = self.payloads.material()
        self.sandbox.submit(payload)
        plan = self.prepare()
        self.publish(plan)
        commits_after_publish = self.sandbox.commit_count()

        self.sandbox.submit(payload, message="replay")
        replay = self.prepare(live_file=self.live_file(self.sandbox.main_dataset()))
        self.assertEqual(replay.outcome, "no_change")
        self.assertFalse(replay.has_changes)
        self.assertEqual(self.sandbox.commit_count(), commits_after_publish)

    def test_envelope_only_timestamp_is_no_change(self) -> None:
        payload = self.payloads.identical(LATER_STAMP)
        self.sandbox.submit(payload)
        before = self.sandbox.commit_count()
        plan = self.prepare(live_file=self.live_file(self.sandbox.canonical()))
        self.assertEqual(plan.outcome, "no_change")
        self.assertFalse(plan.has_changes)
        self.assertEqual(self.sandbox.commit_count(), before)

    def test_live_drift_triggers_deployment_repair_without_a_commit(self) -> None:
        before = self.sandbox.commit_count()
        stale_live = copy.deepcopy(self.sandbox.canonical())
        stale_live["generated_at"] = STALE_STAMP
        plan = self.prepare(live_file=self.live_file(stale_live))
        self.assertEqual(plan.outcome, "repaired_deployment")
        self.assertFalse(plan.has_changes)
        self.assertEqual(self.sandbox.commit_count(), before)

    # -- invalid submissions -------------------------------------------
    def test_invalid_json_is_rejected(self) -> None:
        self.sandbox.submit("{not json")
        before = self.sandbox.main_sha()
        plan = self.prepare()
        self.assertEqual(plan.outcome, "invalid_update")
        self.assertEqual(self.sandbox.main_sha(), before)
        self.assertEqual(
            json.loads(
                (self.sandbox.work / "content" / "opportunities.json").read_text("utf-8")
            ),
            self.sandbox.main_dataset(),
        )

    def test_invalid_schema_is_rejected(self) -> None:
        self.sandbox.submit(self.payloads.invalid_field())
        plan = self.prepare()
        self.assertEqual(plan.outcome, "invalid_update")
        self.assertIn("schema", plan.detail.lower())

    def test_stale_submission_is_rejected(self) -> None:
        self.sandbox.submit(self.payloads.identical(STALE_STAMP))
        plan = self.prepare()
        self.assertEqual(plan.outcome, "stale_or_conflict")
        self.assertFalse(plan.has_changes)

    def test_personal_data_is_rejected(self) -> None:
        self.sandbox.submit(self.payloads.personal_data())
        plan = self.prepare()
        self.assertEqual(plan.outcome, "invalid_update")
        self.assertIn("private_notes", plan.detail)

    def test_private_repository_url_is_rejected(self) -> None:
        self.sandbox.submit(self.payloads.private_url())
        plan = self.prepare()
        self.assertEqual(plan.outcome, "invalid_update")
        self.assertIn("private repository", plan.detail.lower())

    def test_oversized_submission_is_rejected(self) -> None:
        self.sandbox.submit(self.payloads.material())
        plan = self.publisher(max_bytes=64).prepare()
        self.assertEqual(plan.outcome, "invalid_update")
        self.assertIn("maximum", plan.detail)

    def test_non_blob_submission_is_rejected(self) -> None:
        path = self.sandbox.inbox / "research-updates" / "incoming.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() or path.is_symlink():
            path.unlink()
        path.symlink_to("/etc/hostname")
        git("add", "--", "research-updates/incoming.json", cwd=self.sandbox.inbox)
        git("commit", "-m", "symlink submission", cwd=self.sandbox.inbox)
        git("push", "origin", "HEAD:automation/opportunities-inbox", cwd=self.sandbox.inbox)

        plan = self.prepare()
        self.assertEqual(plan.outcome, "invalid_update")
        self.assertIn("regular file", plan.detail)

    def test_unrelated_file_in_submission_is_rejected(self) -> None:
        self.sandbox.submit_extra_file(self.payloads.material())
        plan = self.prepare()
        self.assertEqual(plan.outcome, "invalid_update")
        self.assertIn("only change", plan.detail)

    def test_broken_historical_submission_does_not_poison_later_runs(self) -> None:
        self.sandbox.submit("{broken", message="broken")
        self.sandbox.submit(self.payloads.material(), message="valid")
        plan = self.prepare()
        self.assertEqual(plan.outcome, "ready")
        self.assertEqual(len(plan.rejected), 1)
        self.publish(plan)
        self.assertTrue(self.sandbox.main_dataset()["records"])

    # -- concurrency and durability ------------------------------------
    def test_multiple_pending_submissions_are_reconciled(self) -> None:
        records_before = len(self.sandbox.canonical()["records"])
        self.sandbox.submit(self.payloads.material(BASE_STAMP), message="first")
        self.sandbox.submit(self.payloads.added(NEXT_STAMP), message="second")
        commits_before = self.sandbox.commit_count()
        plan = self.prepare()
        self.assertEqual(plan.outcome, "ready")
        self.assertEqual(len(plan.applied), 2)
        self.publish(plan)
        self.assertEqual(self.sandbox.commit_count(), commits_before + 1)
        self.assertEqual(len(self.sandbox.main_dataset()["records"]), records_before + 1)

    def test_backlog_beyond_capacity_fails_loudly(self) -> None:
        self.sandbox.submit(self.payloads.material(BASE_STAMP))
        self.sandbox.submit(self.payloads.added(NEXT_STAMP))
        plan = self.publisher(max_submissions=1).prepare()
        self.assertEqual(plan.outcome, "stale_or_conflict")
        self.assertIn("capacity", plan.detail)
        self.assertFalse(plan.has_changes)

    def test_concurrent_unrelated_human_change_is_survived(self) -> None:
        self.sandbox.submit(self.payloads.material())
        plan = self.prepare()
        self.sandbox.human_push("README.md", "human change\n")
        published = self.publish(plan)
        self.assertEqual(published.outcome, "committed", published.detail)
        self.assertEqual(
            git("show", "origin/main:README.md", cwd=self.sandbox.work).stdout.decode().strip(),
            "human change",
        )
        self.assertIn("content/opportunities.json", git(
            "show", "--pretty=format:", "--name-only", "origin/main", cwd=self.sandbox.work
        ).stdout.decode())

    def test_concurrent_dataset_change_aborts_before_push(self) -> None:
        self.sandbox.submit(self.payloads.material())
        plan = self.prepare()
        human_dataset = copy.deepcopy(self.sandbox.canonical())
        human_dataset["records"][0]["summary"] = "Human-edited in parallel."
        human_dataset["generated_at"] = NEXT_STAMP
        human_sha = self.sandbox.human_push(
            "content/opportunities.json",
            json.dumps(human_dataset, indent=2) + "\n",
            message="parallel dataset edit",
        )
        result = self.publish(plan)
        self.assertEqual(result.outcome, "stale_or_conflict")
        self.assertEqual(self.sandbox.main_sha(), human_sha)

    def test_dry_run_never_commits(self) -> None:
        self.sandbox.submit(self.payloads.material())
        before = self.sandbox.main_sha()
        plan = self.prepare(dry_run=True)
        self.assertEqual(plan.outcome, "validated_only")
        self.assertTrue(plan.has_changes)
        self.assertEqual(self.sandbox.main_sha(), before)

    def test_unrelated_worktree_change_blocks_prepare(self) -> None:
        self.sandbox.submit(self.payloads.material())
        (self.sandbox.work / "stray.tmp").write_text("stray", encoding="utf-8")
        plan = self.prepare()
        self.assertEqual(plan.outcome, "internal_error")
        self.assertIn("broader", plan.detail)


class MergeChainTests(unittest.TestCase):
    def test_rejected_submission_does_not_block_the_next(self) -> None:
        canonical = json.loads((ROOT / "content" / "opportunities.json").read_text("utf-8"))
        payloads = Payloads(canonical)
        good = payloads.material()
        bad = payloads.material()
        bad["generated_at"] = STALE_STAMP

        good_sub = pub.Submission(
            sha="a" * 40, payload=good, generated_at=pub.parse_stamp(good["generated_at"])
        )
        bad_sub = pub.Submission(
            sha="b" * 40, payload=bad, generated_at=pub.parse_stamp(bad["generated_at"])
        )
        merged, applied, rejected, totals = merge_chain(canonical, [bad_sub, good_sub])
        self.assertEqual(len(applied), 1)
        self.assertEqual(len(rejected), 1)
        self.assertIsInstance(rejected[0], Rejection)
        self.assertEqual(rejected[0].outcome, "stale_or_conflict")
        self.assertGreaterEqual(totals["preserved"], 0)
        self.assertEqual(len(merged["records"]), len(canonical["records"]))


class OutcomeMappingTests(unittest.TestCase):
    def test_published_requires_verification(self) -> None:
        base = dict(
            dry_run=False,
            prepare_outcome="ready",
            prepare_result="success",
            publish_result="success",
            publish_outcome="committed",
            should_deploy=True,
            deploy_result="success",
            verify_result="success",
        )
        self.assertEqual(final_outcome(**base), "published")
        self.assertEqual(
            final_outcome(**{**base, "verify_result": "failure"}), "verification_failure"
        )
        self.assertEqual(
            final_outcome(**{**base, "deploy_result": "failure"}), "deploy_failure"
        )

    def test_build_failure_is_distinct_from_validation_failure(self) -> None:
        common = dict(
            dry_run=False,
            prepare_outcome="ready",
            prepare_result="success",
            publish_outcome="",
            should_deploy=False,
            deploy_result="skipped",
            verify_result="skipped",
        )
        self.assertEqual(
            final_outcome(**common, publish_result="failure"),
            "build_failure",
        )
        self.assertEqual(
            final_outcome(
                **{
                    **common,
                    "prepare_outcome": "invalid_update",
                    "prepare_result": "failure",
                    "publish_result": "skipped",
                }
            ),
            "invalid_update",
        )
        self.assertEqual(
            final_outcome(
                **{**common, "publish_result": "failure", "publish_outcome": "permission_failure"}
            ),
            "permission_failure",
        )

    def test_no_change_and_repair_outcomes(self) -> None:
        common = dict(
            dry_run=False,
            prepare_result="success",
            publish_result="skipped",
            publish_outcome="",
            should_deploy=False,
            deploy_result="skipped",
            verify_result="skipped",
        )
        self.assertEqual(
            final_outcome(**common, prepare_outcome="no_change"), "no_change"
        )
        self.assertEqual(
            final_outcome(
                **{**common, "should_deploy": True, "prepare_outcome": "repaired_deployment",
                   "deploy_result": "success", "verify_result": "success"}
            ),
            "repaired_deployment",
        )
        self.assertEqual(
            final_outcome(**{**common, "dry_run": True, "prepare_outcome": "validated_only"}),
            "validated_only",
        )


class EndpointTests(unittest.TestCase):
    def test_matching_live_dataset(self) -> None:
        dataset = json.loads((ROOT / "content" / "opportunities.json").read_text("utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.json"
            path.write_text(json.dumps(dataset), encoding="utf-8")
            matches, detail = live_matches(url=None, file_path=path, expected=dataset)
        self.assertIs(matches, True, detail)

    def test_stale_live_dataset(self) -> None:
        dataset = json.loads((ROOT / "content" / "opportunities.json").read_text("utf-8"))
        stale = copy.deepcopy(dataset)
        stale["records"] = stale["records"][:2]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.json"
            path.write_text(json.dumps(stale), encoding="utf-8")
            matches, detail = live_matches(url=None, file_path=path, expected=dataset)
        self.assertIs(matches, False, detail)

    def test_semantic_payload_ignores_kind(self) -> None:
        dataset = json.loads((ROOT / "content" / "opportunities.json").read_text("utf-8"))
        snapshot = dict(dataset, kind="snapshot")
        incremental = dict(dataset, kind="incremental")
        self.assertEqual(semantic_payload(snapshot), semantic_payload(incremental))


class PrivacyGuardTests(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ROOT / "tools" / "check_privacy.py"), *args],
            capture_output=True,
            text=True,
        )

    def test_clean_build_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("<p>hello</p>", encoding="utf-8")
            result = self._run("--dist", str(dist))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_leak_fails_without_echoing_the_url(self) -> None:
        data = json.loads((ROOT / "content" / "data.json").read_text("utf-8"))
        private = pub.private_repository_paths(data)
        if not private:
            self.skipTest("no private repository fixture")
        leaked = "https://github.com/" + sorted(private)[0]
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            dist.mkdir()
            (dist / "page.html").write_text(f'<a href="{leaked}">x</a>', encoding="utf-8")
            result = self._run("--dist", str(dist))
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(leaked, result.stderr)
        self.assertIn("redacted", result.stderr)


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="publish-cli-test-")
        self.base = Path(self._tmp.name)
        self.sandbox = Sandbox(self.base).setup()
        self.payloads = Payloads(self.sandbox.canonical())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.sandbox.work / "tools" / "publish_opportunities.py"), *args],
            capture_output=True,
            text=True,
            cwd=self.sandbox.work,
        )

    def test_prepare_writes_outputs_and_exit_codes(self) -> None:
        self.sandbox.submit(self.payloads.material())
        plan = self.base / "plan.json"
        output = self.base / "gh-output.txt"
        result = self._cli(
            "prepare", "--root", str(self.sandbox.work), "--plan", str(plan),
            "--gh-output", str(output),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        values = dict(
            line.split("=", 1)
            for line in output.read_text("utf-8").splitlines()
            if "=" in line
        )
        self.assertEqual(values["outcome"], "ready")
        self.assertEqual(values["has_changes"], "true")
        self.assertTrue(plan.exists())

        self.sandbox.submit("{broken", message="broken again")
        invalid = self._cli(
            "prepare", "--root", str(self.sandbox.work), "--plan", str(plan),
            "--gh-output", str(output),
        )
        self.assertEqual(invalid.returncode, 2, invalid.stderr)

    def test_a_dry_run_plan_can_never_be_published(self) -> None:
        """Belt and braces: even if a step condition were mis-edited, no push."""
        self.sandbox.submit(self.payloads.material())
        plan = self.base / "plan.json"
        prepared = self._cli(
            "prepare", "--root", str(self.sandbox.work), "--dry-run",
            "--plan", str(plan), "--gh-output", str(self.base / "dry-out.txt"),
        )
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        self.assertTrue(json.loads(plan.read_text("utf-8"))["dry_run"])

        before = self.sandbox.main_sha()
        outputs = self.base / "refused-out.txt"
        refused = self._cli(
            "publish", "--root", str(self.sandbox.work), "--plan", str(plan),
            "--gh-output", str(outputs),
        )
        self.assertEqual(refused.returncode, 9, refused.stdout + refused.stderr)
        values = dict(
            line.split("=", 1)
            for line in outputs.read_text("utf-8").splitlines()
            if "=" in line
        )
        self.assertEqual(values["outcome"], "internal_error")
        self.assertEqual(values["should_deploy"], "false")
        self.assertEqual(self.sandbox.main_sha(), before, "a dry run must never push")

    def test_verify_cli_reports_failure(self) -> None:
        live = self.base / "stale-live.json"
        live.write_text(json.dumps({"schema_version": "2.0", "generated_at": STALE_STAMP, "records": []}), encoding="utf-8")
        report = self.base / "verify.json"
        result = self._cli(
            "verify", "--live-file", str(live), "--attempts", "1", "--interval", "0",
            "--report", str(report),
        )
        self.assertEqual(result.returncode, 8, result.stderr)
        self.assertEqual(json.loads(report.read_text("utf-8"))["outcome"], "verification_failure")


class OrchestrationTests(unittest.TestCase):
    """End-to-end rehearsal of the stages the workflow runs, without GitHub."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="publish-e2e-")
        self.base = Path(self._tmp.name)
        self.sandbox = Sandbox(self.base).setup()
        self.payloads = Payloads(self.sandbox.canonical())
        self.tool = str(self.sandbox.work / "tools" / "publish_opportunities.py")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, self.tool, *args],
            capture_output=True,
            text=True,
            cwd=self.sandbox.work,
        )

    def _outputs(self, path: Path) -> dict:
        return dict(
            line.split("=", 1)
            for line in path.read_text("utf-8").splitlines()
            if "=" in line
        )

    def test_full_publish_and_live_verification(self) -> None:
        self.sandbox.submit(self.payloads.material())
        plan = self.base / "plan.json"
        outputs_a = self.base / "out-a.txt"
        prepared = self._cli(
            "prepare", "--root", str(self.sandbox.work),
            "--plan", str(plan), "--gh-output", str(outputs_a),
        )
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        self.assertEqual(self._outputs(outputs_a)["outcome"], "ready")
        # Staging must never touch production on its own.
        self.assertEqual(self.sandbox.main_sha(), self._outputs(outputs_a).get("base_sha", self.sandbox.main_sha()))

        outputs_b = self.base / "out-b.txt"
        published = self._cli(
            "publish", "--root", str(self.sandbox.work), "--plan", str(plan),
            "--report", str(self.base / "publish.json"), "--gh-output", str(outputs_b),
        )
        self.assertEqual(published.returncode, 0, published.stderr)
        values = self._outputs(outputs_b)
        self.assertEqual(values["outcome"], "committed")
        self.assertEqual(values["should_deploy"], "true")
        self.assertEqual(values["deploy_ref"], self.sandbox.main_sha())

        live = self.base / "live.json"
        live.write_bytes(
            git("show", f"{values['deploy_ref']}:content/opportunities.json", cwd=self.sandbox.work).stdout
        )
        verified = self._cli(
            "verify", "--live-file", str(live),
            "--expected", str(self.sandbox.work / "content" / "opportunities.json"),
            "--attempts", "1", "--report", str(self.base / "verify.json"),
        )
        self.assertEqual(verified.returncode, 0, verified.stderr)

        final = self.base / "final.json"
        summary = self.base / "summary.md"
        reported = self._cli(
            "report",
            "--prepare-outcome", "ready", "--prepare-result", "success",
            "--publish-outcome", "committed", "--publish-result", "success",
            "--publish-sha", values["sha"],
            "--deploy-ref", values["deploy_ref"],
            "--deploy-result", "success", "--verify-result", "success",
            "--should-deploy",
            "--report", str(final), "--summary", str(summary),
        )
        self.assertEqual(reported.returncode, 0, reported.stderr)
        self.assertEqual(json.loads(final.read_text("utf-8"))["outcome"], "published")
        self.assertIn("published", summary.read_text("utf-8"))

    def test_deploy_failure_is_reported_as_such(self) -> None:
        final = self.base / "final.json"
        reported = self._cli(
            "report",
            "--prepare-outcome", "ready", "--prepare-result", "success",
            "--publish-outcome", "committed", "--publish-result", "success",
            "--deploy-result", "failure", "--verify-result", "skipped",
            "--should-deploy",
            "--report", str(final),
        )
        self.assertEqual(reported.returncode, 7, reported.stdout + reported.stderr)
        payload = json.loads(final.read_text("utf-8"))
        self.assertEqual(payload["outcome"], "deploy_failure")
        self.assertTrue(payload["stages"]["validation"]["committed"])

    def test_rejected_submission_never_publishes(self) -> None:
        self.sandbox.submit(self.payloads.invalid_field())
        outputs = self.base / "out.txt"
        result = self._cli(
            "prepare", "--root", str(self.sandbox.work),
            "--plan", str(self.base / "plan.json"), "--gh-output", str(outputs),
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self._outputs(outputs)["outcome"], "invalid_update")
        self.assertEqual(self._outputs(outputs)["has_changes"], "false")


class WorkflowContractTests(unittest.TestCase):
    """Static guards on the workflow files.

    These catch the security-critical properties that a YAML review is supposed
    to catch: no untrusted interpolation into shell, no floating action tags in
    privileged jobs, and the expected permission split between jobs.
    """

    WORKFLOW_DIR = ROOT / ".github" / "workflows"

    def _text(self, name: str) -> str:
        return (self.WORKFLOW_DIR / name).read_text("utf-8")

    def _parsed(self, name: str) -> dict:
        # A missing test dependency must FAIL a security check, never skip it.
        # The trusted CI installs pyyaml (see the install step guard below).
        try:
            import yaml  # type: ignore
        except ImportError:
            self.fail(
                "PyYAML is required for the workflow contract tests; install it with "
                "`pip install jinja2 markdown pyyaml` — a skipped security check is not "
                "an acceptable result"
            )
        parsed = yaml.safe_load(self._text(name))
        self.assertIsInstance(parsed, dict, f"{name} did not parse as a YAML mapping")
        return parsed

    def test_run_blocks_never_interpolate_expressions(self) -> None:
        for name in ("update-opportunities.yml", "pages.yml", "inbox-notify.yml"):
            lines = self._text(name).splitlines()
            block_indent: int | None = None
            for number, line in enumerate(lines, start=1):
                stripped = line.strip()
                indent = len(line) - len(line.lstrip())
                if block_indent is not None:
                    if stripped and indent <= block_indent:
                        block_indent = None
                    else:
                        self.assertNotIn(
                            "${{",
                            line,
                            f"{name}:{number} interpolates an expression into a shell block; "
                            "pass it through env: instead",
                        )
                        continue
                if stripped.startswith("run: |") or stripped.startswith("run: >"):
                    block_indent = indent

    def test_every_action_is_pinned_to_a_commit_sha(self) -> None:
        pattern = re.compile(r"^\s*-?\s*uses:\s*(\S+)")
        for name in ("update-opportunities.yml", "pages.yml", "inbox-notify.yml"):
            for line in self._text(name).splitlines():
                match = pattern.match(line)
                if not match:
                    continue
                target = match.group(1)
                if target.startswith("./"):
                    continue
                ref = target.rsplit("@", 1)[-1]
                self.assertRegex(
                    ref,
                    r"^[0-9a-f]{40}$",
                    f"{name}: action {target} must be pinned to a full commit SHA",
                )

    def test_permission_split(self) -> None:
        notifier = self._text("inbox-notify.yml")
        self.assertIn("permissions: {}", notifier)
        self.assertNotIn("uses: actions/checkout", notifier)

        publisher = self._text("update-opportunities.yml")
        self.assertIn("workflows: [\"Research inbox notify\"]", publisher)
        self.assertIn("types: [completed]", publisher)
        self.assertNotIn("pull_request_target", publisher)
        self.assertIn("head_branch == 'automation/opportunities-inbox'", publisher)
        self.assertIn("conclusion == 'success'", publisher)

        parsed = self._parsed("update-opportunities.yml")
        self.assertEqual(parsed["permissions"], {"contents": "read"})
        publish_permissions = parsed["jobs"]["publish"]["permissions"]
        self.assertEqual(publish_permissions, {"contents": "write"})
        deploy = parsed["jobs"]["deploy"]
        self.assertEqual(
            deploy["permissions"],
            {"contents": "read", "pages": "write", "id-token": "write"},
        )
        self.assertEqual(deploy["uses"], "./.github/workflows/pages.yml")
        self.assertIn("checkout_ref", deploy["with"])
        # The caller must not claim the `pages` group that pages.yml declares at
        # workflow level: that nesting is what can make a reusable call wait on
        # (or cancel) its own run. Deployment serialization lives in pages.yml.
        self.assertNotIn("concurrency", deploy)

    def test_publish_runs_after_tests_build_and_privacy_guard(self) -> None:
        parsed = self._parsed("update-opportunities.yml")
        steps = parsed["jobs"]["publish"]["steps"]
        names = [step.get("name", "").lower() for step in steps]
        publish_index = next(i for i, name in enumerate(names) if name.startswith("commit and push"))
        for required in ("existing opportunity and release tests", "build the site", "privacy publication guard"):
            self.assertLess(
                next(i for i, name in enumerate(names) if name.startswith(required)),
                publish_index,
                f"{required} must run before the commit step",
            )

    def test_pages_workflow_is_reusable_and_pins_the_deployed_ref(self) -> None:
        parsed = self._parsed("pages.yml")
        self.assertIn("workflow_call", parsed[True] if True in parsed else parsed["on"])
        checkout = parsed["jobs"]["build"]["steps"][0]
        self.assertIn("ref", checkout["with"])
        self.assertIn("workflow_call", self._text("pages.yml"))

    def test_deploy_job_serializes_every_invocation_mode(self) -> None:
        """Both deployment paths share one job-level queue, and neither nests it."""
        pages = self._parsed("pages.yml")
        deploy = pages["jobs"]["deploy"]
        # Job-level concurrency is honoured for a top-level run and for a
        # reusable-workflow call, so this is the authoritative serialization.
        self.assertEqual(
            deploy["concurrency"], {"group": "pages-deploy", "cancel-in-progress": False}
        )
        publisher_deploy = self._parsed("update-opportunities.yml")["jobs"]["deploy"]
        self.assertNotIn(
            "concurrency",
            publisher_deploy,
            "a workflow_call job must not declare its own concurrency group",
        )

    def test_pages_workflow_enforces_the_release_gate_before_artifact_upload(self) -> None:
        parsed = self._parsed("pages.yml")
        steps = parsed["jobs"]["build"]["steps"]
        names = [str(step.get("name", "")).lower() for step in steps]
        runs = [str(step.get("run", "")) for step in steps]

        build_index = next(i for i, name in enumerate(names) if name.startswith("build site"))
        upload_index = next(i for i, name in enumerate(names) if "upload artifact" in name)
        validate_index = next(
            i for i, run in enumerate(runs) if "validate_opportunities.py" in run
        )
        scholarship_index = next(
            i for i, run in enumerate(runs) if "validate_scholarships.py" in run
        )
        privacy_index = next(i for i, run in enumerate(runs) if "check_privacy.py" in run)
        privacy_run = next(run for run in runs if "check_privacy.py" in run)

        # Both datasets are validated before anything is generated, the privacy
        # gate inspects the output that was actually produced (and both canonical
        # datasets), and everything must precede the Pages artifact upload.
        self.assertEqual(validate_index, scholarship_index)
        self.assertLess(validate_index, build_index)
        self.assertLess(build_index, privacy_index)
        self.assertIn("content/opportunities.json", privacy_run)
        self.assertIn("content/scholarships.json", privacy_run)
        self.assertLess(privacy_index, upload_index, "the privacy gate must precede the upload")

    def test_trusted_ci_installs_the_test_dependency(self) -> None:
        parsed = self._parsed("update-opportunities.yml")
        runs = [str(step.get("run", "")) for step in parsed["jobs"]["publish"]["steps"]]
        installs = [line for run in runs for line in run.splitlines() if "pip install" in line]
        self.assertTrue(installs, "the trusted publisher must install its dependencies")
        self.assertTrue(
            any("pyyaml" in line.lower() for line in installs),
            "pyyaml must be installed in CI: the workflow contract tests fail without it",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
