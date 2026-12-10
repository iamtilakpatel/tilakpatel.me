#!/usr/bin/env python3
"""Acceptance tests for staged build replacement.

A build renders into .build-tmp/ and is swapped into dist/ only at the end.
These tests run entirely in temporary directories — they never read or write the
repository's real dist/ — and prove three things:

  * a failure while generating pages leaves the previous build untouched;
  * a failure during the final directory swap restores the previous build,
    because os.replace() cannot atomically replace an existing non-empty
    directory;
  * a successful swap leaves no scratch directories behind.

Run:  python3 tools/test_build_recovery.py
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

PREVIOUS = "<!doctype html><title>previous build</title>"
NEW = "<!doctype html><title>new build</title>"


class BuildRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="build-recovery-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "CNAME").write_text("example.org\n", encoding="utf-8")

        self.dist = self.root / "dist"
        self.stage = self.root / ".build-tmp"
        self.backup = self.root / ".build-prev"

        patches = [
            mock.patch.object(build, "ROOT", self.root),
            mock.patch.object(build, "DIST_PATH", self.dist),
            mock.patch.object(build, "STAGE", self.stage),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        # A test may leave build.DIST pointing at staging; reset it each time.
        self.addCleanup(build.use_output, build.DIST_PATH)

        self.write_previous_build()

    def write_previous_build(self):
        (self.dist / "assets" / "css").mkdir(parents=True)
        (self.dist / "index.html").write_text(PREVIOUS, encoding="utf-8")
        (self.dist / "assets" / "css" / "style.css").write_text("body{}", encoding="utf-8")
        (self.dist / "CNAME").write_text("example.org\n", encoding="utf-8")

    @staticmethod
    def fake_render(data, posts, dataset, scholarships=None, text=NEW):
        """Stand in for render_site, writing into whatever DIST currently is."""
        (build.DIST / "index.html").write_text(text, encoding="utf-8")

    def snapshot(self, root):
        return {
            str(path.relative_to(root)): path.read_bytes()
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }

    def test_failed_generation_leaves_the_previous_build_intact(self):
        before = self.snapshot(self.dist)

        def explode(*args, **kwargs):
            raise RuntimeError("a template blew up halfway through")

        with mock.patch.object(build, "render_site", explode):
            with self.assertRaises(RuntimeError):
                build.build_into_stage({}, [], {"records": []}, {"records": []})

        self.assertTrue(self.dist.is_dir(), "dist/ must still exist")
        self.assertEqual(self.snapshot(self.dist), before, "dist/ must be byte-identical")
        self.assertFalse(self.stage.exists(), "the partial staging tree must be removed")
        self.assertIs(build.DIST, self.dist, "writers must be pointed back at dist/")

    def test_failed_asset_copy_leaves_the_previous_build_intact(self):
        before = self.snapshot(self.dist)

        with mock.patch.object(build, "render_site", self.fake_render):
            with mock.patch.object(build, "copy_assets", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    build.build_into_stage({}, [], {"records": []}, {"records": []})

        self.assertEqual(self.snapshot(self.dist), before)
        self.assertFalse(self.stage.exists())

    def test_failed_swap_restores_the_previous_build(self):
        before = self.snapshot(self.dist)
        with mock.patch.object(build, "render_site", self.fake_render):
            build.build_into_stage({}, [], {"records": []}, {"records": []})

        real_replace = os.replace

        def flaky(src, dst):
            # The move aside succeeds; the move in fails.
            if Path(src) == self.stage and Path(dst) == self.dist:
                raise OSError("simulated rename failure")
            return real_replace(src, dst)

        with mock.patch.object(build.os, "replace", flaky):
            with self.assertRaises(OSError):
                build.commit_output()

        self.assertTrue(self.dist.is_dir(), "dist/ must be restored, not left missing")
        self.assertEqual(self.snapshot(self.dist), before, "the restored build must be intact")
        self.assertFalse(self.backup.exists(), "the backup must not be left behind")
        self.assertTrue(self.stage.exists(), "the rejected build stays in staging for inspection")

    def test_failed_first_swap_does_not_leave_a_half_written_dist(self):
        shutil.rmtree(self.dist)
        with mock.patch.object(build, "render_site", self.fake_render):
            build.build_into_stage({}, [], {"records": []}, {"records": []})

        real_replace = os.replace

        def flaky(src, dst):
            if Path(src) == self.stage and Path(dst) == self.dist:
                raise OSError("simulated rename failure")
            return real_replace(src, dst)

        with mock.patch.object(build.os, "replace", flaky):
            with self.assertRaises(OSError):
                build.commit_output()

        self.assertFalse(self.dist.exists(), "no empty or partial dist/ should be created")

    def test_successful_swap_replaces_the_build_and_cleans_up(self):
        with mock.patch.object(build, "render_site", self.fake_render):
            build.build_into_stage({}, [], {"records": []}, {"records": []})
            build.commit_output()

        self.assertEqual(
            (self.dist / "index.html").read_text(encoding="utf-8"),
            NEW,
            "the new build must be in place",
        )
        self.assertFalse(self.stage.exists())
        self.assertFalse(self.backup.exists())

    def test_a_stale_backup_from_a_crashed_run_is_cleared(self):
        self.backup.mkdir()
        (self.backup / "index.html").write_text("stale", encoding="utf-8")

        with mock.patch.object(build, "render_site", self.fake_render):
            build.build_into_stage({}, [], {"records": []}, {"records": []})
            build.commit_output()

        self.assertEqual((self.dist / "index.html").read_text(encoding="utf-8"), NEW)
        self.assertFalse(self.backup.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
