#!/usr/bin/env python3
"""End-to-end rehearsal of the unified publisher in throwaway repositories.

Run with: python3 tools/test_publish_datasets.py

Every test builds a temporary bare origin with a production branch, **two** inbox
branches and a human clone. Nothing here touches the real repository, the real
inboxes or the public datasets: all fixtures are synthetic and live only in that
temporary directory.

These are *local orchestration simulations*. They prove the code paths, staging
and commit scope, revision behaviour and outcome mapping. They do **not** prove
GitHub Actions concurrency, Pages deployment ordering or remote branch
protection; only a remote rehearsal can do that.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import publish_datasets as uni  # noqa: E402
from scholarship_fixtures import fixture_records  # noqa: E402

OPP = "opportunities"
SCH = "scholarships"
OPP_PATH = "content/opportunities.json"
SCH_PATH = "content/scholarships.json"
OPP_INBOX_PATH = "research-updates/incoming.json"
SCH_INBOX_PATH = "research-updates/scholarships-incoming.json"
OPP_BRANCH = "automation/opportunities-inbox"
SCH_BRANCH = "automation/scholarships-inbox"

def empty_scholarship_snapshot() -> dict:
    return {
        "schema_version": "1.0",
        "kind": "snapshot",
        "generated_at": SCHOLARSHIPS_BASELINE,
        "cycle_focus": "2026-2027",
        "records": [],
    }


def _canonical_stamp(relative: str) -> str:
    return str(json.loads((ROOT / relative).read_text(encoding="utf-8"))["generated_at"])


def _offset_stamp(stamp: str, days: int) -> str:
    return (uni.parse_stamp(stamp) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


# Both datasets' stamps are derived from the snapshot that will actually be
# published, so a genuine publication never turns these fixtures into "stale"
# submissions. Offsets stay explicit so freshness is still tested.
OPPORTUNITIES_BASELINE = _canonical_stamp("content/opportunities.json")
SCHOLARSHIPS_BASELINE = _canonical_stamp("content/scholarships.json")
BASE_STAMP = _offset_stamp(OPPORTUNITIES_BASELINE, 1)
NEXT_STAMP = _offset_stamp(OPPORTUNITIES_BASELINE, 2)
STALE_STAMP = _offset_stamp(OPPORTUNITIES_BASELINE, -1)
SCH_STAMP = _offset_stamp(SCHOLARSHIPS_BASELINE, 1)
SCH_NEXT = _offset_stamp(SCHOLARSHIPS_BASELINE, 2)
SCH_STALE_STAMP = _offset_stamp(SCHOLARSHIPS_BASELINE, -1)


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
    """A throwaway repository with a bare origin and both inbox branches."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.origin = base / "origin.git"
        self.work = base / "work"
        self.human = base / "human"
        self.inboxes = {OPP: base / "inbox-opportunities", SCH: base / "inbox-scholarships"}
        self.live = {
            OPP: base / "live-opportunities.json",
            SCH: base / "live-scholarships.json",
        }

    def setup(self, *, scholarship_inbox: bool = True) -> "Sandbox":
        git("init", "--bare", "-b", "main", str(self.origin), cwd=self.base)
        git("clone", str(self.origin), str(self.work), cwd=self.base)
        self._configure(self.work)

        for relative in ("content", "schemas"):
            shutil.copytree(ROOT / relative, self.work / relative)
        shutil.copytree(
            ROOT / "tools",
            self.work / "tools",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        (self.work / ".gitignore").write_text("dist/\n__pycache__/\n", encoding="utf-8")
        git("add", "-A", cwd=self.work)
        git("commit", "-m", "initial", cwd=self.work)
        git("push", "origin", "main", cwd=self.work)
        branches = [OPP_BRANCH] + ([SCH_BRANCH] if scholarship_inbox else [])
        for branch in branches:
            git("push", "origin", f"main:refs/heads/{branch}", cwd=self.work)

        for key, path in self.inboxes.items():
            if key == SCH and not scholarship_inbox:
                continue
            git("clone", str(self.origin), str(path), cwd=self.base)
            self._configure(path)
            git("checkout", OPP_BRANCH if key == OPP else SCH_BRANCH, cwd=path)

        git("clone", str(self.origin), str(self.human), cwd=self.base)
        self._configure(self.human)
        self.write_live()
        return self

    @staticmethod
    def _configure(repo: Path) -> None:
        git("config", "user.name", "Test", cwd=repo)
        git("config", "user.email", "test@example.com", cwd=repo)

    # -- state ----------------------------------------------------------
    def canonical_path(self, dataset: str) -> Path:
        return self.work / (OPP_PATH if dataset == OPP else SCH_PATH)

    def canonical(self, dataset: str) -> dict:
        return json.loads(self.canonical_path(dataset).read_text(encoding="utf-8"))

    def canonical_bytes(self, dataset: str) -> bytes:
        return self.canonical_path(dataset).read_bytes()

    def seed_canonical(
        self, dataset: str, payload: dict, message: str = "seed canonical snapshot"
    ) -> str:
        """Commit a starting canonical snapshot, as a test's known production state.

        Used to prove the empty-snapshot path without assuming the committed
        dataset is empty: production may hold zero, one or many real records.
        """
        relative = OPP_PATH if dataset == OPP else SCH_PATH
        (self.work / relative).write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
        git("add", "--", relative, cwd=self.work)
        # A snapshot identical to the committed one needs no commit; the seeded
        # state is already in place, so there is nothing to change.
        if git("diff", "--cached", "--quiet", cwd=self.work, check=False).returncode != 0:
            git("commit", "-m", message, cwd=self.work)
            git("push", "origin", "main", cwd=self.work)
        self.write_live()
        return git("rev-parse", "HEAD", cwd=self.work).stdout.decode().strip()

    def dataset_at(self, rev: str, dataset: str) -> dict:
        path = OPP_PATH if dataset == OPP else SCH_PATH
        return json.loads(git("show", f"{rev}:{path}", cwd=self.work).stdout.decode("utf-8"))

    def main_sha(self) -> str:
        return git("rev-parse", "refs/remotes/origin/main", cwd=self.work).stdout.decode().strip()

    def inbox_count(self, dataset: str) -> int:
        branch = OPP_BRANCH if dataset == OPP else SCH_BRANCH
        git(
            "fetch",
            "origin",
            f"+refs/heads/{branch}:refs/remotes/origin/{branch}",
            cwd=self.work,
        )
        return int(
            git("rev-list", "--count", f"refs/remotes/origin/{branch}", cwd=self.work)
            .stdout.decode()
            .strip()
        )

    def commit_count(self) -> int:
        return int(
            git("rev-list", "--count", "refs/remotes/origin/main", cwd=self.work)
            .stdout.decode()
            .strip()
        )

    def commit_paths(self, rev: str = "refs/remotes/origin/main") -> list[str]:
        raw = git("show", "--pretty=format:", "--name-only", rev, cwd=self.work).stdout
        return [line.strip() for line in raw.decode("utf-8").splitlines() if line.strip()]

    def is_ancestor(self, sha: str, ref: str = "refs/remotes/origin/main") -> bool:
        return git("merge-base", "--is-ancestor", sha, ref, cwd=self.work, check=False).returncode == 0

    # -- submissions ----------------------------------------------------
    def _repo_and_path(self, dataset: str) -> tuple[Path, str]:
        return (
            self.inboxes[dataset],
            OPP_INBOX_PATH if dataset == OPP else SCH_INBOX_PATH,
        )

    def _push(self, dataset: str) -> str:
        repo = self.inboxes[dataset]
        branch = OPP_BRANCH if dataset == OPP else SCH_BRANCH
        git("push", "origin", f"HEAD:{branch}", cwd=repo)
        return git("rev-parse", "HEAD", cwd=repo).stdout.decode().strip()

    def submit(self, dataset: str, payload: dict | str | bytes, message: str = "submission") -> str:
        repo, path = self._repo_and_path(dataset)
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, dict):
            target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        elif isinstance(payload, bytes):
            target.write_bytes(payload)
        else:
            target.write_text(payload, encoding="utf-8")
        git("add", "--", path, cwd=repo)
        git("commit", "--allow-empty", "-m", message, cwd=repo)
        return self._push(dataset)

    def submit_with_extra_file(self, dataset: str, payload: dict) -> str:
        repo, path = self._repo_and_path(dataset)
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(json.dumps(payload), encoding="utf-8")
        (repo / "README.md").write_text("unrelated\n", encoding="utf-8")
        git("add", "-A", cwd=repo)
        git("commit", "-m", "submission plus unrelated file", cwd=repo)
        return self._push(dataset)

    def submit_workflow_file(self, dataset: str) -> str:
        repo, path = self._repo_and_path(dataset)
        workflow = repo / ".github" / "workflows" / "evil.yml"
        workflow.parent.mkdir(parents=True, exist_ok=True)
        workflow.write_text("on: push\njobs: {}\n", encoding="utf-8")
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("{}", encoding="utf-8")
        git("add", "-A", cwd=repo)
        git("commit", "-m", "submission plus workflow", cwd=repo)
        return self._push(dataset)

    def human_push(self, relative: str, content: str, message: str = "human change") -> str:
        target = self.human / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        git("add", "-A", cwd=self.human)
        git("commit", "-m", message, cwd=self.human)
        git("push", "origin", "main", cwd=self.human)
        return git("rev-parse", "HEAD", cwd=self.human).stdout.decode().strip()

    # -- live endpoints -------------------------------------------------
    def write_live(self, dataset: str | None = None) -> None:
        for key in (dataset,) if dataset else (OPP, SCH):
            self.live[key].write_text(
                json.dumps(self.dataset_at("refs/remotes/origin/main", key), indent=2) + "\n",
                encoding="utf-8",
            )

    def live_args(self, *datasets: str) -> list[str]:
        return [f"--live-file={key}={self.live[key]}" for key in datasets]


class Payloads:
    """Schema-valid synthetic submissions for both datasets."""

    def __init__(self, sandbox: Sandbox) -> None:
        self.sandbox = sandbox

    def opportunity(self, *, stamp: str = BASE_STAMP, toggle_format: bool = True) -> dict:
        canonical = self.sandbox.canonical(OPP)
        record = next(
            item for item in canonical["records"] if item["verification"]["status"] == "verified"
        )
        record = json.loads(json.dumps(record))
        if toggle_format:
            record["format"] = "in_person" if record.get("format") != "in_person" else "hybrid"
        return {
            "schema_version": "2.0",
            "kind": "incremental",
            "generated_at": stamp,
            "cycle_focus": canonical["cycle_focus"],
            "records": [record],
        }

    def opportunity_replay(self) -> dict:
        payload = self.opportunity(toggle_format=False)
        payload["generated_at"] = BASE_STAMP
        return payload

    def scholarship(self, *, stamp: str = SCH_STAMP, index: int = 0) -> dict:
        return {
            "schema_version": "1.0",
            "kind": "incremental",
            "generated_at": stamp,
            "cycle_focus": "2026-2027",
            "records": [json.loads(json.dumps(fixture_records()[index]))],
        }


# ── registry ────────────────────────────────────────────────────────────────
class RegistryTests(unittest.TestCase):
    def test_exactly_two_fixed_datasets_with_the_approved_identities(self) -> None:
        self.assertEqual(tuple(uni.DATASETS), (OPP, SCH))
        opportunities = uni.DATASETS[OPP]
        self.assertEqual(opportunities.schema_version, "2.0")
        self.assertEqual(opportunities.inbox_branch, OPP_BRANCH)
        self.assertEqual(opportunities.inbox_path, OPP_INBOX_PATH)
        self.assertEqual(opportunities.canonical, OPP_PATH)
        self.assertEqual(
            opportunities.live_url, "https://tilakpatel.me/resources/opportunities.json"
        )
        scholarships = uni.DATASETS[SCH]
        self.assertEqual(scholarships.schema_version, "1.0")
        self.assertEqual(scholarships.inbox_branch, SCH_BRANCH)
        self.assertEqual(scholarships.inbox_path, SCH_INBOX_PATH)
        self.assertEqual(scholarships.canonical, SCH_PATH)
        self.assertEqual(
            scholarships.live_url, "https://tilakpatel.me/resources/scholarships.json"
        )

    def test_a_dataset_selection_can_only_name_registry_entries(self) -> None:
        self.assertEqual(uni.parse_dataset_selection(None), (OPP, SCH))
        self.assertEqual(uni.parse_dataset_selection("scholarships"), (SCH,))
        self.assertEqual(uni.parse_dataset_selection("scholarships,opportunities"), (OPP, SCH))
        with self.assertRaises(ValueError):
            uni.parse_dataset_selection("../../etc/passwd")
        with self.assertRaises(ValueError):
            uni.parse_dataset_selection("opportunities=../../etc")

    def test_keyed_values_require_an_unambiguous_dataset(self) -> None:
        self.assertEqual(
            uni.parse_keyed_values([f"{OPP}=/tmp/a.json"], [OPP, SCH]), {OPP: "/tmp/a.json"}
        )
        self.assertEqual(
            uni.parse_keyed_values(["/tmp/a.json"], [OPP]), {OPP: "/tmp/a.json"}
        )
        with self.assertRaises(ValueError):
            uni.parse_keyed_values(["/tmp/a.json"], [OPP, SCH])
        with self.assertRaises(ValueError):
            uni.parse_keyed_values(["other=/tmp/a.json"], [OPP, SCH])


# ── publication ────────────────────────────────────────────────────────────
class PublishCase(unittest.TestCase):
    scholarship_inbox = True

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="uni-publish-")
        self.base = Path(self._tmp.name)
        self.sandbox = Sandbox(self.base).setup(scholarship_inbox=self.scholarship_inbox)
        self.payloads = Payloads(self.sandbox)
        self._plan_path = self.base / "plan.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # -- helpers --------------------------------------------------------
    def cli(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.sandbox.work / "tools" / "publish_datasets.py"), *args],
            capture_output=True,
            text=True,
            cwd=self.sandbox.work,
            env={**os.environ, **(env or {})},
        )

    def prepare(
        self,
        *extra: str,
        datasets: str = "all",
        dry_run: bool = False,
        plan_path: Path | None = None,
    ) -> tuple[int, dict, str]:
        path = plan_path or self._plan_path
        self._plan_path = path
        args = [
            "prepare",
            "--root",
            str(self.sandbox.work),
            "--datasets",
            datasets,
            "--plan",
            str(path),
            *self.sandbox.live_args(OPP, SCH),
            *extra,
        ]
        if dry_run:
            args.append("--dry-run")
        result = self.cli(*args)
        plan = json.loads(path.read_text("utf-8")) if path.exists() else {}
        return result.returncode, plan, result.stdout + result.stderr

    def publish(self, plan_path: Path | None = None) -> tuple[int, dict, str]:
        path = plan_path or self._plan_path
        report = self.base / f"publish-report-{os.urandom(4).hex()}.json"
        result = self.cli(
            "publish",
            "--root",
            str(self.sandbox.work),
            "--plan",
            str(path),
            "--report",
            str(report),
        )
        payload = json.loads(report.read_text("utf-8")) if report.exists() else {}
        return result.returncode, payload, result.stdout + result.stderr

    def prepare_and_publish(self, *extra: str, datasets: str = "all") -> tuple[dict, dict]:
        code, plan, output = self.prepare(*extra, datasets=datasets)
        self.assertEqual(code, 0, output)
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        return plan, report

    def verify(self, *, datasets: str = "all") -> subprocess.CompletedProcess:
        return self.cli(
            "verify",
            "--root",
            str(self.sandbox.work),
            "--datasets",
            datasets,
            *self.sandbox.live_args(OPP, SCH),
            "--attempts",
            "1",
            "--interval",
            "0",
        )


class PublicationTests(PublishCase):
    def published_scholarship(self, cycle_id: str) -> dict:
        """The single published record with this identity, independent of order."""
        dataset = self.sandbox.dataset_at("refs/remotes/origin/main", SCH)
        matches = [item for item in dataset["records"] if item["cycle_id"] == cycle_id]
        self.assertEqual(len(matches), 1, f"{cycle_id} must be published exactly once")
        return matches[0]

    def test_engineering_publication_still_publishes(self) -> None:
        before_records = len(self.sandbox.canonical(OPP)["records"])
        scholarship_before = self.sandbox.canonical_bytes(SCH)
        self.sandbox.submit(OPP, self.payloads.opportunity())

        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "ready")
        self.assertEqual(plan["changed_paths"], [f" M {OPP_PATH}"])
        self.assertEqual(plan["datasets"][OPP]["records_before"], before_records)

        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        self.assertEqual(report["outcome"], "committed")
        self.assertTrue(report["should_deploy"])
        self.assertEqual(report["deploy_ref"], self.sandbox.main_sha())
        self.assertEqual(self.sandbox.commit_paths(), [OPP_PATH])
        self.assertEqual(self.sandbox.canonical_bytes(SCH), scholarship_before)
        self.assertEqual(
            len(self.sandbox.dataset_at("refs/remotes/origin/main", OPP)["records"]),
            before_records,
        )

    def test_first_scholarship_publication_from_an_empty_snapshot(self) -> None:
        # The empty starting state is seeded explicitly, so this path is proved
        # whether production currently holds zero, one or many records.
        self.sandbox.seed_canonical(SCH, empty_scholarship_snapshot())
        opportunities_before = self.sandbox.canonical_bytes(OPP)
        self.sandbox.submit(SCH, self.payloads.scholarship())

        code, plan, output = self.prepare(datasets=SCH)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "ready")
        self.assertEqual(plan["changed_paths"], [f" M {SCH_PATH}"])
        self.assertEqual(plan["datasets"][SCH]["records_after"], 1)

        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        self.assertEqual(report["outcome"], "committed")
        self.assertEqual(self.sandbox.commit_paths(), [SCH_PATH])
        self.assertEqual(self.sandbox.canonical_bytes(OPP), opportunities_before)
        published = self.sandbox.dataset_at("refs/remotes/origin/main", SCH)
        self.assertEqual(len(published["records"]), 1)
        self.assertEqual(published["records"][0]["verification"]["imported_at"], SCH_STAMP[:10])

    def test_both_datasets_publish_in_one_reconciliation(self) -> None:
        scholarship_before = len(self.sandbox.canonical(SCH)["records"])
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.sandbox.submit(SCH, self.payloads.scholarship())

        code, plan, output = self.prepare()
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "ready")
        self.assertEqual(
            sorted(plan["changed_paths"]), sorted([f" M {OPP_PATH}", f" M {SCH_PATH}"])
        )
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        self.assertEqual(sorted(self.sandbox.commit_paths()), sorted([OPP_PATH, SCH_PATH]))
        self.assertEqual(
            len(self.sandbox.dataset_at("refs/remotes/origin/main", SCH)["records"]),
            scholarship_before + 1,
        )

    def test_a_scholarship_publication_keeps_engineering_bytes_identical(self) -> None:
        before = self.sandbox.canonical_bytes(OPP)
        self.sandbox.submit(SCH, self.payloads.scholarship())
        self.prepare_and_publish()
        self.assertEqual(self.sandbox.canonical_bytes(OPP), before)
        self.assertEqual(
            self.sandbox.dataset_at("refs/remotes/origin/main", OPP),
            self.sandbox.canonical(OPP),
        )

    def test_an_engineering_publication_keeps_scholarship_bytes_identical(self) -> None:
        before = self.sandbox.canonical_bytes(SCH)
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.prepare_and_publish()
        self.assertEqual(self.sandbox.canonical_bytes(SCH), before)

    def test_a_later_scholarship_commit_preserves_engineering_records(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.prepare_and_publish(datasets=OPP)
        engineering_records = len(
            self.sandbox.dataset_at("refs/remotes/origin/main", OPP)["records"]
        )
        self.sandbox.submit(SCH, self.payloads.scholarship())
        self.prepare_and_publish(datasets=SCH)
        self.assertEqual(
            len(self.sandbox.dataset_at("refs/remotes/origin/main", OPP)["records"]),
            engineering_records,
        )

    def test_a_later_engineering_commit_preserves_scholarship_records(self) -> None:
        self.sandbox.submit(SCH, self.payloads.scholarship())
        self.prepare_and_publish(datasets=SCH)
        scholarship_records = len(
            self.sandbox.dataset_at("refs/remotes/origin/main", SCH)["records"]
        )
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.prepare_and_publish(datasets=OPP)
        self.assertEqual(
            len(self.sandbox.dataset_at("refs/remotes/origin/main", SCH)["records"]),
            scholarship_records,
        )

    def test_routine_reverification_moves_no_material_provenance(self) -> None:
        # The submitted record is located by identity: the canonical snapshot may
        # legitimately hold records before and after this fixture, so a positional
        # index would be asserting the dataset's size, not its provenance rules.
        cycle_id = self.payloads.scholarship()["records"][0]["cycle_id"]
        self.sandbox.submit(SCH, self.payloads.scholarship())
        self.prepare_and_publish(datasets=SCH)
        record = self.published_scholarship(cycle_id)
        last_updated = record["verification"]["last_updated"]

        reverified = self.payloads.scholarship(stamp=SCH_NEXT)
        reverified["records"][0]["verification"]["last_verified"] = "2026-12-19"
        self.sandbox.submit(SCH, reverified)
        code, plan, output = self.prepare(datasets=SCH)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["datasets"][SCH]["counts"].get("reverified"), 1)
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)

        published = self.published_scholarship(cycle_id)
        self.assertEqual(published["verification"]["last_updated"], last_updated)
        self.assertEqual(published["verification"]["last_verified"], "2026-12-19")


class NoChangeTests(PublishCase):
    def test_an_identical_replay_creates_no_commit_and_no_deployment(self) -> None:
        before = self.sandbox.commit_count()
        head = self.sandbox.main_sha()
        self.sandbox.submit(OPP, self.payloads.opportunity_replay())
        code, plan, output = self.prepare()
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "no_change")
        self.assertEqual(plan["changed_paths"], [])
        self.assertFalse(plan["should_deploy"])
        self.assertEqual(self.sandbox.commit_count(), before)
        self.assertEqual(self.sandbox.main_sha(), head)

    def test_a_live_drift_repairs_the_deployment_without_a_commit(self) -> None:
        stale = self.sandbox.dataset_at("refs/remotes/origin/main", OPP)
        stale["records"] = stale["records"][:1]
        self.sandbox.live[OPP].write_text(json.dumps(stale), encoding="utf-8")
        before = self.sandbox.commit_count()

        code, plan, output = self.prepare()
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "repaired_deployment")
        self.assertTrue(plan["should_deploy"])
        self.assertFalse(plan["has_changes"])
        self.assertEqual(plan["deploy_ref"], self.sandbox.main_sha())
        self.assertEqual(self.sandbox.commit_count(), before)

    def test_an_absent_scholarship_inbox_is_not_an_error(self) -> None:
        base = Path(tempfile.mkdtemp(prefix="uni-absent-"))
        sandbox = Sandbox(base).setup(scholarship_inbox=False)
        try:
            plan_path = base / "plan.json"
            result = subprocess.run(
                [
                    sys.executable,
                    str(sandbox.work / "tools" / "publish_datasets.py"),
                    "prepare",
                    "--root",
                    str(sandbox.work),
                    "--plan",
                    str(plan_path),
                    *sandbox.live_args(OPP, SCH),
                ],
                capture_output=True,
                text=True,
                cwd=sandbox.work,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            plan = json.loads(plan_path.read_text("utf-8"))
            self.assertEqual(plan["datasets"][SCH]["inbox_state"], "absent")
            self.assertEqual(plan["datasets"][SCH]["outcome"], "no_change")
            self.assertEqual(plan["outcome"], "no_change")
        finally:
            shutil.rmtree(base, ignore_errors=True)


class RejectionTests(PublishCase):
    def test_a_rejected_submission_does_not_block_a_valid_one(self) -> None:
        self.sandbox.submit(OPP, "{not json")
        self.sandbox.submit(OPP, self.payloads.opportunity())
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "ready")
        self.assertEqual(len(plan["datasets"][OPP]["rejected"]), 1)
        self.assertEqual(len(plan["datasets"][OPP]["applied"]), 1)

    def test_an_oversized_submission_is_rejected(self) -> None:
        self.sandbox.submit(OPP, "{" + "x" * 5000)
        code, plan, output = self.prepare("--max-bytes", "500", datasets=OPP)
        self.assertEqual(code, 2, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "invalid_update")
        self.assertIn("accepted maximum", plan["datasets"][OPP]["rejected"][0]["reason"])

    def test_a_multi_file_submission_is_rejected(self) -> None:
        self.sandbox.submit_with_extra_file(SCH, self.payloads.scholarship())
        code, plan, output = self.prepare(datasets=SCH)
        self.assertEqual(code, 2, output)
        self.assertEqual(plan["datasets"][SCH]["outcome"], "invalid_update")
        self.assertIn("may only change", plan["datasets"][SCH]["rejected"][0]["reason"])

    def test_a_submission_that_adds_a_workflow_is_rejected(self) -> None:
        before = self.sandbox.commit_count()
        head = self.sandbox.main_sha()
        self.sandbox.submit_workflow_file(OPP)
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 2, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "invalid_update")
        self.assertEqual(self.sandbox.commit_count(), before)
        self.assertEqual(self.sandbox.main_sha(), head)

    def test_a_stale_envelope_is_reported_and_not_applied(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity(stamp=STALE_STAMP))
        before = self.sandbox.canonical_bytes(OPP)
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 3, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "stale_or_conflict")
        self.assertTrue(plan["datasets"][OPP]["skipped_stale"])
        self.assertEqual(self.sandbox.canonical_bytes(OPP), before)

    def test_a_stale_submission_does_not_block_the_other_dataset(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity(stamp=STALE_STAMP))
        self.sandbox.submit(SCH, self.payloads.scholarship())
        code, plan, output = self.prepare()
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "stale_or_conflict")
        self.assertEqual(plan["datasets"][SCH]["outcome"], "ready")
        self.assertEqual(plan["changed_paths"], [f" M {SCH_PATH}"])

    def test_a_trigger_branch_from_an_unselected_dataset_is_refused(self) -> None:
        self.sandbox.submit(SCH, self.payloads.scholarship())
        code, plan, output = self.prepare(
            "--trigger-branch", SCH_BRANCH, datasets=OPP
        )
        self.assertEqual(code, 9, output)
        self.assertEqual(plan["outcome"], "internal_error")
        self.assertIn("not selected", plan["detail"])

    def test_an_unknown_trigger_branch_is_refused(self) -> None:
        code, plan, output = self.prepare("--trigger-branch", "refs/heads/evil", datasets=OPP)
        self.assertEqual(code, 9, output)
        self.assertIn("not a configured inbox", plan["detail"])

    def test_a_cross_repository_trigger_is_refused(self) -> None:
        os.environ["GITHUB_REPOSITORY"] = "owner/repo"
        try:
            code, plan, output = self.prepare(
                "--trigger-repository", "attacker/repo", datasets=OPP
            )
        finally:
            del os.environ["GITHUB_REPOSITORY"]
        self.assertEqual(code, 9, output)
        self.assertIn("different repository", plan["detail"])

    def test_a_personal_backup_or_foreign_dataset_is_rejected(self) -> None:
        backup = {
            "kind": "personal_backup",
            "schema_version": "2.0",
            "exported_at": BASE_STAMP,
            "personal": {},
            "scholarships": {},
        }
        self.sandbox.submit(OPP, backup)
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 2, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "invalid_update")

        self.sandbox.submit(OPP, self.payloads.scholarship(index=1))
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 2, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "invalid_update")
        self.assertIn("schema_version", plan["datasets"][OPP]["rejected"][-1]["reason"])

    def test_a_dataset_payload_with_the_wrong_schema_version_is_rejected(self) -> None:
        payload = self.payloads.scholarship()
        payload["schema_version"] = "2.0"
        self.sandbox.submit(SCH, payload)
        code, plan, output = self.prepare(datasets=SCH)
        self.assertEqual(code, 2, output)
        self.assertEqual(plan["datasets"][SCH]["outcome"], "invalid_update")
        self.assertIn("schema_version", plan["datasets"][SCH]["detail"] + json.dumps(plan))


class RaceTests(PublishCase):
    def test_production_advancing_before_publish_is_refused(self) -> None:
        """A non-dataset production change after validation stops the publish.

        The artifact was built, tested and scanned on `plan.base_sha`; a commit that
        lands on top of an unvalidated revision could deploy application code that
        has not passed its own human deployment gate.
        """
        self.sandbox.submit(OPP, self.payloads.opportunity())
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 0, output)
        dataset_before = self.sandbox.canonical_bytes(OPP)
        inbox_before = self.sandbox.inbox_count(OPP)

        human_sha = self.sandbox.human_push("templates/base.html", "<!-- human -->\n")
        code, report, publish_output = self.publish()
        self.assertEqual(code, 3, publish_output)
        self.assertEqual(report["outcome"], "stale_or_conflict")
        self.assertIn("production advanced", report["detail"])
        # Nothing was pushed over the human revision, and the submission is still
        # durable on the inbox branch for the next authorized run.
        self.assertEqual(self.sandbox.main_sha(), human_sha)
        self.assertEqual(self.sandbox.canonical_bytes(OPP), dataset_before)
        self.assertEqual(self.sandbox.inbox_count(OPP), inbox_before)

    def test_a_concurrent_canonical_change_aborts_before_push(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 0, output)

        competing = self.sandbox.canonical(OPP)
        competing["cycle_focus"] = "2099"
        human = self.sandbox.human_push(OPP_PATH, json.dumps(competing, indent=2) + "\n")

        code, report, publish_output = self.publish()
        self.assertEqual(code, 3, publish_output)
        self.assertEqual(report["outcome"], "stale_or_conflict")
        # The human revision is the one left in production: nothing was pushed
        # over an edit the run could not have validated.
        self.assertEqual(self.sandbox.main_sha(), human)

    def test_a_competing_dataset_commit_is_preserved_on_retry(self) -> None:
        self.sandbox.submit(SCH, self.payloads.scholarship())
        code, plan, output = self.prepare(datasets=SCH)
        self.assertEqual(code, 0, output)

        self.sandbox.submit(OPP, self.payloads.opportunity())
        engineering_plan = self.base / "engineering-plan.json"
        code, plan, output = self.prepare(datasets=OPP, plan_path=engineering_plan)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.publish(plan_path=engineering_plan)[0], 0)
        head_before = self.sandbox.main_sha()

        self._plan_path = self.base / "scholarship-plan.json"
        # Re-prepare the scholarship plan on the new production revision, exactly as
        # a superseded run would on its next attempt.
        self.sandbox.submit(SCH, self.payloads.scholarship(stamp=SCH_NEXT))
        code, plan, output = self.prepare(datasets=SCH)
        self.assertEqual(code, 0, output)
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        self.assertNotEqual(self.sandbox.main_sha(), head_before)
        self.assertEqual(self.sandbox.commit_paths(), [SCH_PATH])
        self.assertEqual(
            len(self.sandbox.dataset_at("refs/remotes/origin/main", OPP)["records"]),
            len(self.sandbox.canonical(OPP)["records"]),
        )

    def test_a_superseded_commit_defers_instead_of_deploying_an_older_revision(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 0, output)
        plan_obj = uni.Plan.from_dict(plan)
        plan_obj.staged_bytes = {OPP_PATH: (self.sandbox.work / OPP_PATH).read_bytes()}

        newer = self.sandbox.human_push("README.md", "newer production\n")
        orchestrator = uni.Orchestrator(self.sandbox.work, datasets=(OPP,))
        orchestrator.production_head = lambda: newer  # type: ignore[assignment]
        settled = orchestrator._settle_deployment(plan_obj, "0" * 40)
        self.assertFalse(settled.should_deploy)
        self.assertEqual(settled.deferred_to, newer)
        self.assertIn("deferring", settled.detail)


class DryRunTests(PublishCase):
    def test_a_dry_run_never_commits_or_publishes(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        before = self.sandbox.main_sha()
        code, plan, output = self.prepare(datasets=OPP, dry_run=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "validated_only")
        self.assertTrue(plan["has_changes"])
        self.assertTrue(plan["dry_run"])

        code, report, publish_output = self.publish()
        self.assertEqual(code, 9, publish_output)
        self.assertEqual(report["outcome"], "internal_error")
        self.assertIn("dry run", report["detail"])
        self.assertEqual(self.sandbox.main_sha(), before)


class VerificationTests(PublishCase):
    def test_both_endpoints_are_verified_after_a_publication(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.sandbox.submit(SCH, self.payloads.scholarship())
        self.prepare_and_publish()
        self.sandbox.write_live()
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("live datasets verified", result.stdout)

    def test_a_stale_live_dataset_fails_verification(self) -> None:
        stale = self.sandbox.dataset_at("refs/remotes/origin/main", SCH)
        stale["generated_at"] = SCH_STALE_STAMP
        self.sandbox.live[SCH].write_text(json.dumps(stale), encoding="utf-8")
        result = self.verify()
        self.assertEqual(result.returncode, 8, result.stdout + result.stderr)
        self.assertIn("scholarships", result.stderr)

    def test_one_matching_endpoint_is_not_success(self) -> None:
        self.sandbox.write_live(OPP)
        self.sandbox.live[SCH].write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "kind": "snapshot",
                    "generated_at": SCH_STALE_STAMP,
                    "cycle_focus": "2026-2027",
                    "records": [],
                }
            ),
            encoding="utf-8",
        )
        result = self.verify()
        self.assertEqual(result.returncode, 8)


class OutcomeTests(unittest.TestCase):
    def base(self, **overrides) -> dict:
        values = dict(
            dry_run=False,
            prepare_result="success",
            prepare_outcome="ready",
            publish_result="success",
            publish_outcome="committed",
            should_deploy=True,
            deploy_result="success",
            verify_result="success",
            dataset_states={OPP: "ready", SCH: "no_change"},
            deferred=False,
        )
        values.update(overrides)
        return values

    def test_published_requires_live_verification(self) -> None:
        self.assertEqual(uni.combined_outcome(**self.base()), "published")
        self.assertEqual(
            uni.combined_outcome(**self.base(verify_result="failure")), "verification_failure"
        )
        self.assertEqual(
            uni.combined_outcome(**self.base(deploy_result="failure")), "deploy_failure"
        )

    def test_a_rejected_submission_blocks_a_run_that_published_nothing(self) -> None:
        self.assertEqual(
            uni.combined_outcome(
                **self.base(
                    dataset_states={OPP: "ready", SCH: "invalid_update"},
                    publish_outcome="",
                    publish_result="skipped",
                    should_deploy=False,
                    deploy_result="skipped",
                    verify_result="skipped",
                )
            ),
            "invalid_update",
        )

    def test_a_published_run_names_the_other_dataset_state(self) -> None:
        outcome = uni.combined_outcome(
            **self.base(dataset_states={OPP: "ready", SCH: "stale_or_conflict"})
        )
        self.assertEqual(outcome, "published")

    def test_dry_run_and_no_change_are_not_publications(self) -> None:
        self.assertEqual(
            uni.combined_outcome(**self.base(dry_run=True, should_deploy=False)), "validated_only"
        )
        self.assertEqual(
            uni.combined_outcome(
                **self.base(
                    prepare_outcome="no_change",
                    publish_result="skipped",
                    publish_outcome="",
                    should_deploy=False,
                    deploy_result="skipped",
                    verify_result="skipped",
                    dataset_states={OPP: "no_change", SCH: "no_change"},
                )
            ),
            "no_change",
        )
        self.assertEqual(
            uni.combined_outcome(
                **self.base(
                    prepare_outcome="repaired_deployment",
                    dataset_states={OPP: "repaired_deployment", SCH: "no_change"},
                )
            ),
            "repaired_deployment",
        )
        self.assertEqual(
            uni.combined_outcome(
                **self.base(
                    prepare_outcome="repaired_deployment",
                    publish_result="skipped",
                    publish_outcome="",
                    dataset_states={OPP: "repaired_deployment", SCH: "no_change"},
                )
            ),
            "repaired_deployment",
        )

    def test_a_committed_but_deferred_publication_is_deployment_deferred(self) -> None:
        """The exact production combination: committed, nothing deployed."""
        self.assertEqual(
            uni.combined_outcome(
                **self.base(
                    publish_result="success",
                    publish_outcome="committed",
                    should_deploy=False,
                    deploy_result="skipped",
                    verify_result="skipped",
                    dataset_states={OPP: "ready", SCH: "no_change"},
                    deferred=True,
                )
            ),
            "deployment_deferred",
        )

    def test_a_deployment_refused_by_the_revision_guard_is_deferred(self) -> None:
        """pages.yml reported `deferred`: the job succeeded, nothing was deployed."""
        self.assertEqual(
            uni.combined_outcome(
                **self.base(
                    should_deploy=True,
                    deploy_result="success",
                    verify_result="skipped",
                    deploy_outcome="deferred",
                )
            ),
            "deployment_deferred",
        )

    def test_a_skipped_deployment_without_a_deferral_is_still_an_error(self) -> None:
        self.assertEqual(
            uni.combined_outcome(
                **self.base(
                    should_deploy=False,
                    deploy_result="skipped",
                    verify_result="skipped",
                )
            ),
            "internal_error",
        )

    def test_a_deferred_publication_is_never_published_and_exits_zero(self) -> None:
        self.assertNotEqual(
            uni.combined_outcome(
                **self.base(
                    should_deploy=False,
                    deploy_result="skipped",
                    verify_result="skipped",
                    deferred=True,
                )
            ),
            "published",
        )
        self.assertEqual(uni.EXIT_CODES["deployment_deferred"], 0)

    def test_an_infrastructure_failure_dominates(self) -> None:
        self.assertEqual(
            uni.combined_outcome(
                **self.base(prepare_result="failure", prepare_outcome="build_failure")
            ),
            "build_failure",
        )
        self.assertEqual(
            uni.combined_outcome(**self.base(publish_result="failure", publish_outcome="")),
            "build_failure",
        )
        self.assertEqual(
            uni.combined_outcome(
                **self.base(publish_result="failure", publish_outcome="permission_failure")
            ),
            "permission_failure",
        )


# ── durability and saturation ───────────────────────────────────────────────
class DurabilityTests(PublishCase):
    def _submissions(self, count: int, dataset: str = OPP) -> None:
        for index in range(count):
            self.sandbox.submit(
                dataset,
                self.payloads.opportunity(stamp=_offset_stamp(
                    OPPORTUNITIES_BASELINE if dataset == OPP else SCHOLARSHIPS_BASELINE,
                    1 + index,
                ))
                if dataset == OPP
                else self.payloads.scholarship(stamp=_offset_stamp(
                    SCHOLARSHIPS_BASELINE, 1 + index
                )),
            )

    def test_a_saturated_history_scan_fails_loudly_and_applies_nothing(self) -> None:
        self._submissions(4)
        before = self.sandbox.canonical_bytes(OPP)
        code, plan, output = self.prepare("--history", "3", datasets=OPP)
        self.assertEqual(code, 3, output)
        self.assertEqual(plan["outcome"], "stale_or_conflict")
        self.assertIn("more than 3", plan["detail"])
        self.assertFalse(plan["has_changes"])
        self.assertEqual(self.sandbox.canonical_bytes(OPP), before)

    def test_a_saturated_history_is_recovered_without_rewriting_the_inbox(self) -> None:
        self._submissions(4)
        inbox_before = self.sandbox.inbox_count(OPP)
        self.assertEqual(self.prepare("--history", "3", datasets=OPP)[0], 3)

        code, plan, output = self.prepare("--history", "10", datasets=OPP)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "ready")
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        self.assertEqual(report["outcome"], "committed")
        self.assertEqual(
            self.sandbox.inbox_count(OPP),
            inbox_before,
            "recovery must never delete or rewrite inbox history",
        )

    def test_a_history_window_above_the_bound_is_refused(self) -> None:
        code, plan, output = self.prepare("--history", "5000", datasets=OPP)
        self.assertEqual(code, 2, output)
        self.assertIn("--history must be between 1 and", output)

    def test_older_unapplied_submissions_inside_the_window_are_applied(self) -> None:
        self._submissions(2)
        code, plan, output = self.prepare("--history", "2", datasets=OPP)
        self.assertEqual(code, 0, output)
        self.assertEqual(len(plan["datasets"][OPP]["applied"]), 2)

    def test_already_applied_history_is_not_reapplied(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.prepare_and_publish(datasets=OPP)
        commits = self.sandbox.commit_count()
        code, plan, output = self.prepare("--history", "5", datasets=OPP)
        self.assertEqual(code, 0, output)
        self.assertFalse(plan["datasets"][OPP]["has_changes"])
        self.assertEqual(plan["datasets"][OPP]["outcome"], "no_change")
        self.assertEqual(self.sandbox.commit_count(), commits)

    def test_backlog_capacity_exhaustion_fails_then_succeeds_with_a_wider_limit(self) -> None:
        self._submissions(3)
        code, plan, output = self.prepare("--max-submissions", "2", datasets=OPP)
        self.assertEqual(code, 3, output)
        self.assertIn("capacity", plan["detail"])
        self.assertFalse(plan["has_changes"])

        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "ready")

    def test_a_replaced_pending_run_loses_no_submission(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.assertEqual(self.prepare(datasets=OPP)[0], 0)
        # A queued run replaced by a newer pending run never publishes; the next
        # run re-reads the same inbox history and still finds the submission.
        code, plan, output = self.prepare(datasets=OPP)
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["outcome"], "ready")
        self.assertEqual(len(plan["datasets"][OPP]["submissions"]), 1)


# ── rejected submission isolation ───────────────────────────────────────────
class SubmissionIsolationTests(PublishCase):
    def test_an_engineering_trigger_rejection_does_not_withdraw_a_valid_scholarship(self) -> None:
        scholarship_before = len(self.sandbox.canonical(SCH)["records"])
        self.sandbox.submit(SCH, self.payloads.scholarship())
        rejected = self.sandbox.submit(OPP, "{not json")
        code, plan, output = self.prepare(
            "--trigger-branch",
            OPP_BRANCH,
            "--trigger-workflow",
            "Research inbox notify",
            "--trigger-sha",
            rejected,
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "invalid_update")
        self.assertEqual(plan["datasets"][SCH]["outcome"], "ready")
        self.assertEqual(plan["changed_paths"], [f" M {SCH_PATH}"])
        self.assertIn("rejected", plan["detail"])

        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        self.assertEqual(report["outcome"], "committed")
        self.assertEqual(self.sandbox.commit_paths(), [SCH_PATH])
        self.assertEqual(
            len(self.sandbox.dataset_at("refs/remotes/origin/main", SCH)["records"]),
            scholarship_before + 1,
        )

    def test_a_scholarship_trigger_rejection_does_not_withdraw_valid_engineering_work(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        rejected = self.sandbox.submit(SCH, "{\"schema_version\": \"1.0\"}")
        code, plan, output = self.prepare(
            "--trigger-branch",
            SCH_BRANCH,
            "--trigger-workflow",
            "Scholarship inbox notify",
            "--trigger-sha",
            rejected,
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["datasets"][SCH]["outcome"], "invalid_update")
        self.assertEqual(plan["datasets"][OPP]["outcome"], "ready")
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        self.assertEqual(self.sandbox.commit_paths(), [OPP_PATH])

    def test_a_rejected_trigger_does_not_strand_an_older_valid_submission(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity(stamp=BASE_STAMP))
        rejected = self.sandbox.submit(OPP, "{not json")
        code, plan, output = self.prepare(
            "--trigger-branch",
            OPP_BRANCH,
            "--trigger-workflow",
            "Research inbox notify",
            "--trigger-sha",
            rejected,
            datasets=OPP,
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(plan["datasets"][OPP]["outcome"], "ready")
        self.assertEqual(len(plan["datasets"][OPP]["applied"]), 1)
        self.assertEqual(len(plan["datasets"][OPP]["rejected"]), 1)

    def test_a_rejected_trigger_that_stages_nothing_still_reports_the_rejection(self) -> None:
        rejected = self.sandbox.submit(OPP, "{not json")
        code, plan, output = self.prepare(
            "--trigger-branch",
            OPP_BRANCH,
            "--trigger-workflow",
            "Research inbox notify",
            "--trigger-sha",
            rejected,
            datasets=OPP,
        )
        self.assertEqual(code, 2, output)
        self.assertEqual(plan["outcome"], "invalid_update")
        self.assertFalse(plan["has_changes"])


# ── trigger identity ────────────────────────────────────────────────────────
class TriggerIdentityTests(PublishCase):
    def test_a_notifier_bound_to_the_other_inbox_is_refused(self) -> None:
        sha = self.sandbox.submit(OPP, self.payloads.opportunity())
        code, plan, output = self.prepare(
            "--trigger-branch",
            OPP_BRANCH,
            "--trigger-workflow",
            "Scholarship inbox notify",
            "--trigger-sha",
            sha,
        )
        self.assertEqual(code, 9, output)
        self.assertIn("only approved for", plan["detail"])

    def test_an_unapproved_notifier_is_refused(self) -> None:
        sha = self.sandbox.submit(OPP, self.payloads.opportunity())
        code, plan, output = self.prepare(
            "--trigger-branch",
            OPP_BRANCH,
            "--trigger-workflow",
            "Some other workflow",
            "--trigger-sha",
            sha,
        )
        self.assertEqual(code, 9, output)
        self.assertIn("not an approved notifier", plan["detail"])

    def test_a_trigger_commit_outside_the_inbox_history_is_refused(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        outsider = self.sandbox.human_push("README.md", "not an inbox commit\n")
        code, plan, output = self.prepare(
            "--trigger-branch",
            OPP_BRANCH,
            "--trigger-workflow",
            "Research inbox notify",
            "--trigger-sha",
            outsider,
        )
        self.assertEqual(code, 9, output)
        self.assertIn("not part of", plan["detail"])

    def test_a_trigger_without_its_notifier_identity_is_refused(self) -> None:
        sha = self.sandbox.submit(OPP, self.payloads.opportunity())
        code, plan, output = self.prepare(
            "--trigger-branch", OPP_BRANCH, "--trigger-sha", sha
        )
        self.assertEqual(code, 9, output)
        self.assertIn("notifier workflow", plan["detail"])


# ── deployment revision guard ───────────────────────────────────────────────
class DeploymentRevisionTests(PublishCase):
    """The pages.yml guard, exercised against real repositories.

    These reproduce the sequence the audit asked for: publisher commits C, a human
    advances main to H, H deploys, then the older C deployment is about to start.
    """

    def _guard(self, repo: Path, artifact: str) -> tuple[int, dict, str]:
        output = self.base / f"deploy-{os.urandom(4).hex()}.txt"
        result = subprocess.run(
            [
                sys.executable,
                str(self.sandbox.work / "tools" / "check_deploy_revision.py"),
                "--artifact-ref",
                artifact,
                "--repo-root",
                str(repo),
                "--gh-output",
                str(output),
            ],
            capture_output=True,
            text=True,
            cwd=str(repo),
        )
        values: dict = {}
        if output.exists():
            values = dict(
                line.split("=", 1)
                for line in output.read_text("utf-8").splitlines()
                if "=" in line
            )
        return result.returncode, values, result.stdout + result.stderr

    def _human_commit(self, relative: str, content: str) -> str:
        target = self.sandbox.work / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        git("add", "-A", cwd=self.sandbox.work)
        git("commit", "-m", "human change", cwd=self.sandbox.work)
        git("push", "origin", "main", cwd=self.sandbox.work)
        return git("rev-parse", "HEAD", cwd=self.sandbox.work).stdout.decode().strip()

    def test_the_artifact_revision_deploys_when_it_is_still_production(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.assertEqual(self.prepare(datasets=OPP)[0], 0)
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        committed = report["applied_sha"]
        self.assertEqual(self.sandbox.main_sha(), committed)

        rc, values, log = self._guard(self.sandbox.work, committed)
        self.assertEqual(rc, 0, log)
        self.assertEqual(values["deploy_outcome"], "deployed")
        self.assertEqual(values["production_ref"], committed)

    def test_a_superseded_artifact_is_refused_without_rolling_back_production(self) -> None:
        self.sandbox.submit(OPP, self.payloads.opportunity())
        self.assertEqual(self.prepare(datasets=OPP)[0], 0)
        code, report, publish_output = self.publish()
        self.assertEqual(code, 0, publish_output)
        older = report["applied_sha"]

        newer = self._human_commit("templates/base.html", "<!-- newer production -->\n")
        self.assertNotEqual(older, newer)

        rc, values, log = self._guard(self.sandbox.work, older)
        self.assertEqual(rc, 0, log)
        self.assertEqual(values["deploy_outcome"], "deferred")
        self.assertEqual(values["production_ref"], newer)
        self.assertEqual(self.sandbox.main_sha(), newer, "the newer revision must not be rolled back")
        self.assertEqual(
            git("show", "origin/main:templates/base.html", cwd=self.sandbox.work)
            .stdout.decode()
            .strip(),
            "<!-- newer production -->",
        )

    def test_an_unknown_artifact_revision_fails_closed_without_a_decision(self) -> None:
        rc, values, log = self._guard(self.sandbox.work, "")
        self.assertEqual(rc, 3, log)
        self.assertEqual(values, {})
        rc, values, log = self._guard(self.sandbox.work, "not-a-sha")
        self.assertEqual(rc, 3, log)
        self.assertEqual(values, {})


# ── report CLI ──────────────────────────────────────────────────────────────
class ReportCliTests(PublishCase):
    def test_the_report_cli_reports_a_deferred_deployment(self) -> None:
        report = self.base / "final.json"
        summary = self.base / "summary.md"
        output = self.base / "gh-out.txt"
        result = self.cli(
            "report",
            "--prepare-outcome",
            "ready",
            "--prepare-result",
            "success",
            "--publish-outcome",
            "committed",
            "--publish-result",
            "success",
            "--deploy-result",
            "skipped",
            "--verify-result",
            "skipped",
            "--deferred-to",
            "a" * 40,
            "--dataset-outcome",
            "opportunities=ready",
            "--report",
            str(report),
            "--summary",
            str(summary),
            "--gh-output",
            str(output),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(report.read_text("utf-8"))
        self.assertEqual(payload["outcome"], "deployment_deferred")
        self.assertTrue(payload["stages"]["deployment"]["committed"])
        self.assertFalse(payload["stages"]["deployment"]["deployed"])
        self.assertFalse(payload["stages"]["deployment"]["live_verified"])
        self.assertIn("deployment_deferred", summary.read_text("utf-8"))
        self.assertNotIn("published", summary.read_text("utf-8"))

    def test_the_report_cli_reports_a_guard_deferral_as_deferred(self) -> None:
        report = self.base / "final.json"
        result = self.cli(
            "report",
            "--prepare-outcome",
            "ready",
            "--publish-outcome",
            "committed",
            "--publish-result",
            "success",
            "--should-deploy",
            "--deploy-result",
            "success",
            "--deploy-outcome",
            "deferred",
            "--verify-result",
            "skipped",
            "--report",
            str(report),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(report.read_text("utf-8"))
        self.assertEqual(payload["outcome"], "deployment_deferred")
        self.assertFalse(payload["stages"]["deployment"]["deployed"])

    def test_the_report_cli_survives_a_partial_github_environment(self) -> None:
        # Some harnesses export only part of the GitHub triple. The report step
        # runs after the publication has already happened, so it must never turn
        # a successful run into `internal_error` by indexing a missing variable.
        report = self.base / "partial.json"
        result = self.cli(
            "report",
            "--prepare-outcome",
            "ready",
            "--publish-outcome",
            "committed",
            "--publish-result",
            "success",
            "--deploy-result",
            "skipped",
            "--verify-result",
            "skipped",
            "--deferred-to",
            "a" * 40,
            "--dataset-outcome",
            "opportunities=ready",
            "--report",
            str(report),
            env={"GITHUB_RUN_ID": "123456"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(report.read_text("utf-8"))
        self.assertEqual(payload["outcome"], "deployment_deferred")
        self.assertEqual(payload["run_url"], "")
        self.assertEqual(payload["repository"], os.environ.get("GITHUB_REPOSITORY", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
