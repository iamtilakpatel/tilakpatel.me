#!/usr/bin/env python3
"""Server-rendering and build tests for the unified tracker page.

Run: python3 tools/test_tracker_render.py

Renders the real site (the canonical scholarship dataset at whatever size it
currently has) and temporary empty and populated fixture builds, then checks the
tracker shell, shared navigation, indexing rules, dataset separation and that
personal data never reaches generated output.
"""

from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
import validate_opportunities  # noqa: E402
import validate_scholarships  # noqa: E402
from scholarship_fixtures import fixture_dataset  # noqa: E402

MARKER = "PRIVATE-TRACKER-MARKER-DO-NOT-PUBLISH"


def render(destination: Path, scholarships=None):
    data = json.loads((ROOT / "content" / "data.json").read_text(encoding="utf-8"))
    opportunities = json.loads((ROOT / "content" / "opportunities.json").read_text(encoding="utf-8"))
    if scholarships is None:
        scholarships = json.loads((ROOT / "content" / "scholarships.json").read_text(encoding="utf-8"))
    with redirect_stdout(io.StringIO()):
        build.use_output(destination)
        try:
            build.clean_dist()
            build.render_site(data, build.collect_posts(), opportunities, scholarships)
            build.copy_assets()
        finally:
            build.use_output(build.DIST_PATH)
    return destination / "resources" / "tracker" / "index.html"


class TrackerShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dist = Path(cls.tmp.name) / "dist"
        cls.page = render(cls.dist)
        cls.html = cls.page.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_page_is_built_with_shared_hub_navigation(self):
        self.assertTrue(self.page.is_file())
        self.assertIn('aria-label="Student Resources Hub sections"', self.html)
        for href, label in (
            ("/resources/", "Engineering opportunities"),
            ("/resources/scholarships/", "Scholarships"),
            ("/resources/tracker/", "My Tracker"),
        ):
            self.assertIn(f'href="{href}"', self.html)
            self.assertIn(label, self.html)
        self.assertRegex(self.html, r'href="/resources/tracker/"[^>]*aria-current="page"')

    def test_tracker_is_unlisted_and_noindex(self):
        self.assertIn('<meta name="robots" content="noindex, nofollow"', self.html)
        nav = re.search(r'<nav class="site-nav".*?</nav>', self.html, re.S)
        self.assertIsNotNone(nav)
        self.assertNotIn("My Tracker", nav.group(0))
        sitemap = (self.dist / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn("https://tilakpatel.me/projects/", sitemap)
        self.assertNotIn("/resources/", sitemap)

    def test_page_links_its_assets_and_embedded_public_datasets(self):
        self.assertIn('/assets/css/tracker.css', self.html)
        self.assertIn('/assets/js/tracker.js', self.html)
        self.assertIn('/assets/js/tracker-data.js', self.html)
        engineering = re.search(
            r'<script type="application/json" id="trk-engineering-dataset">(.*?)</script>',
            self.html,
            re.S,
        )
        scholarships = re.search(
            r'<script type="application/json" id="trk-scholarship-dataset">(.*?)</script>',
            self.html,
            re.S,
        )
        self.assertIsNotNone(engineering)
        self.assertIsNotNone(scholarships)
        self.assertTrue(json.loads(engineering.group(1))["records"])
        canonical = json.loads((ROOT / "content" / "scholarships.json").read_text(encoding="utf-8"))
        self.assertEqual(json.loads(scholarships.group(1))["records"], canonical["records"])
        self.assertNotIn("<", engineering.group(1))
        self.assertNotIn("<", scholarships.group(1))

    def test_no_personal_data_or_storage_keys_are_rendered(self):
        for forbidden in (
            "tpr.resources.v1.personal",
            "tpr.resources.v1.scholarships.tracker",
            "tpr.resources.v1.scholarships.profile",
            MARKER,
            "next_action",
            "reminder_on",
        ):
            self.assertNotIn(forbidden, self.html)

    def test_build_contains_no_fixture_records(self):
        for path in self.dist.rglob("*"):
            if path.is_file() and path.suffix in {".html", ".json", ".js", ".xml", ".css", ".txt"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn("fixture-", text.lower(), str(path))
                self.assertNotIn("Fixture ", text, str(path))

    def test_tracker_honest_empty_state_is_served_before_javascript(self):
        self.assertIn("Nothing saved yet.", self.html)
        self.assertIn("This page is unlisted and excluded from search indexing", self.html)
        self.assertRegex(self.html, r"never leaves\s+this browser")


class FixtureRenderTests(unittest.TestCase):
    def test_fixture_build_embeds_scholarship_records_for_the_tracker(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = render(Path(tmp) / "dist", fixture_dataset())
            html = page.read_text(encoding="utf-8")
            match = re.search(
                r'<script type="application/json" id="trk-scholarship-dataset">(.*?)</script>',
                html,
                re.S,
            )
            self.assertIsNotNone(match)
            ids = [record["cycle_id"] for record in json.loads(match.group(1))["records"]]
            self.assertIn("fixture-riverbend-2027", ids)
            self.assertNotIn(MARKER, html)


class PopulatedTrackerRenderTests(unittest.TestCase):
    def test_populated_scholarship_dataset_embeds_every_record(self):
        dataset = fixture_dataset()
        with tempfile.TemporaryDirectory() as tmp:
            page = render(Path(tmp) / "dist", dataset)
            html = page.read_text(encoding="utf-8")
            match = re.search(
                r'<script type="application/json" id="trk-scholarship-dataset">(.*?)</script>',
                html,
                re.S,
            )
            self.assertIsNotNone(match)
            embedded = json.loads(match.group(1))
            self.assertEqual(
                [record["cycle_id"] for record in embedded["records"]],
                [record["cycle_id"] for record in dataset["records"]],
            )
            self.assertNotIn(MARKER, html)


class DatasetBoundaryTests(unittest.TestCase):
    def backup(self):
        return {
            "kind": "personal_backup",
            "schema_version": "2.0",
            "exported_at": "2026-12-09T12:00:00Z",
            "personal": {},
            "scholarships": {},
        }

    def test_both_public_validators_reject_a_personal_backup(self):
        for validator in (validate_opportunities, validate_scholarships):
            errors, _warnings = validator.validate_dataset(self.backup())
            self.assertTrue(errors, validator.__name__)

    def test_both_public_validators_reject_personal_fields_in_records(self):
        opportunities = json.loads((ROOT / "content" / "opportunities.json").read_text(encoding="utf-8"))
        record = json.loads(json.dumps(opportunities["records"][0]))
        record["personal"] = {"status": "applied", "note": MARKER}
        opportunities["records"] = [record]
        errors, _warnings = validate_opportunities.validate_dataset(opportunities)
        self.assertTrue(any("personal" in error for error in errors))

    def test_canonical_scholarship_dataset_is_valid_with_unique_identities(self):
        dataset = json.loads((ROOT / "content" / "scholarships.json").read_text(encoding="utf-8"))
        errors, _warnings = validate_scholarships.validate_dataset(dataset)
        self.assertEqual(errors, [])
        ids = [item["cycle_id"] for item in dataset["records"]]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
