#!/usr/bin/env python3
"""Server-rendering tests for the production scholarship page.

Run with: python3 tools/test_scholarships_render.py

These tests render the real templates with fictional fixture datasets into a
temporary directory: an explicitly empty snapshot, one record, several records and
the canonical snapshot at whatever size it currently has. Nothing here writes
content/scholarships.json, no test requires the production snapshot to be empty,
and the fixtures in tools/ are never part of a published build.
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
from scholarship_fixtures import empty_dataset, fixture_dataset, fixture_records  # noqa: E402
from validate_scholarships import validate_dataset  # noqa: E402


def site_data():
    return json.loads((ROOT / "content" / "data.json").read_text(encoding="utf-8"))


def opportunity_data():
    return json.loads((ROOT / "content" / "opportunities.json").read_text(encoding="utf-8"))


def canonical_scholarships():
    return json.loads((ROOT / "content" / "scholarships.json").read_text(encoding="utf-8"))


SYNTHETIC_SCHOLARSHIP_ID = "synthetic-engineering-award"


def publishable_record(index=0, cycle="2027"):
    """A synthetic record shaped like research, without test-only markers.

    `build.load_scholarships` deliberately rejects fixture-marked records, so the
    dataset-gate tests need a record that is synthetic but publishable. It stays
    in this module: nothing here reaches a committed dataset.
    """
    item = copy.deepcopy(fixture_records()[index])
    item["scholarship_id"] = SYNTHETIC_SCHOLARSHIP_ID
    item["cycle_id"] = f"{SYNTHETIC_SCHOLARSHIP_ID}-{cycle}"
    item["cycle"] = cycle
    item["title"] = "Synthetic Engineering Award"
    item["organization"] = "Synthetic Test Organization"
    item["summary"] = "A synthetic award used only to prove rendered and loaded output."
    item["tags"] = ["engineering"]
    item["relevance"]["rationale"] = "Synthetic record used only by automated tests."
    return item


class RenderTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="schp-render-"))
        build.use_output(cls.tmp)
        build.clean_dist()
        build.render_site(site_data(), build.collect_posts(), opportunity_data(), fixture_dataset())
        build.copy_assets()
        cls.page = (cls.tmp / "resources" / "scholarships" / "index.html").read_text(encoding="utf-8")
        cls.payload = json.loads(
            (cls.tmp / "resources" / "scholarships.json").read_text(encoding="utf-8")
        )

    @classmethod
    def tearDownClass(cls):
        build.use_output(build.DIST_PATH)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_fixture_dataset_is_schema_valid(self):
        errors, _warnings = validate_dataset(fixture_dataset())
        self.assertEqual(errors, [])

    def test_every_record_is_server_rendered_with_its_details(self):
        self.assertEqual(self.page.count('class="schp-card"'), 9)
        for title in ("Fixture Northstar Engineering Award", "Fixture Orbit Robotics Prize"):
            self.assertIn(title, self.page)
        self.assertIn("Requirements, eligibility and sources", self.page)
        self.assertIn("Verified 2026-12-01", self.page)

    def test_page_is_unlisted_and_reuses_the_hub_navigation(self):
        self.assertIn('<meta name="robots" content="noindex, nofollow" />', self.page)
        self.assertIn('class="ress-hubnav"', self.page)
        self.assertIn('href="/resources/scholarships/" aria-current="page"', self.page)
        self.assertIn('href="/resources/"', self.page)
        # The global portfolio navigation is unchanged and the page is not in a sitemap.
        self.assertIn("Build Log", self.page)
        self.assertIn('href="/#beyond"', self.page)
        sitemap = (self.tmp / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn("https://tilakpatel.me/projects/", sitemap)
        self.assertNotIn("/resources/", sitemap)

    def test_scholarship_page_uses_the_shared_design_system(self):
        self.assertIn('/assets/css/scholarships.css', self.page)
        self.assertIn('/assets/css/resources.css', self.page)
        self.assertIn('/assets/js/scholarships-data.js', self.page)
        self.assertIn('/assets/js/scholarships.js', self.page)
        self.assertIn('data-page="scholarships"', self.page)

    def test_public_json_matches_the_embedded_payload(self):
        embedded = self.page.split('<script type="application/json" id="schp-dataset">', 1)[1]
        embedded = embedded.split("</script>", 1)[0]
        self.assertEqual(json.loads(embedded), self.payload)
        self.assertEqual(len(self.payload["records"]), 9)

    def test_embedded_json_cannot_break_out_of_its_script_tag(self):
        dataset = fixture_dataset()
        dataset["records"][0]["summary"] = "</script><script>alert(1)</script>"
        with tempfile.TemporaryDirectory() as tmp:
            build.use_output(Path(tmp))
            build.clean_dist()
            build.render_site(site_data(), [], opportunity_data(), dataset)
            page = (Path(tmp) / "resources" / "scholarships" / "index.html").read_text(encoding="utf-8")
        build.use_output(build.DIST_PATH)
        payload = page.split('<script type="application/json" id="schp-dataset">', 1)[1]
        payload = payload.split("</script>", 1)[0]
        self.assertNotIn("</script>", payload)
        self.assertIn("\\u003c/script\\u003e", payload)
        self.assertEqual(json.loads(payload)["records"][0]["summary"], "</script><script>alert(1)</script>")

    def test_record_text_is_autoescaped(self):
        dataset = fixture_dataset()
        dataset["records"][0]["title"] = "<img src=x onerror=alert(1)>Fixture"
        dataset["records"][0]["summary"] = "<b>not bold</b> & text"
        with tempfile.TemporaryDirectory() as tmp:
            build.use_output(Path(tmp))
            build.clean_dist()
            build.render_site(site_data(), [], opportunity_data(), dataset)
            page = (Path(tmp) / "resources" / "scholarships" / "index.html").read_text(encoding="utf-8")
        build.use_output(build.DIST_PATH)
        self.assertNotIn("<img src=x onerror=alert(1)>", page)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)
        self.assertIn("&lt;b&gt;not bold&lt;/b&gt; &amp; text", page)

    def test_unsafe_record_urls_never_become_links(self):
        dataset = fixture_dataset()
        dataset["records"][0]["official_url"] = "javascript:alert(1)"
        dataset["records"][0]["sources"] = ["javascript:alert(2)", "https://example.org/ok"]
        with tempfile.TemporaryDirectory() as tmp:
            build.use_output(Path(tmp))
            build.clean_dist()
            build.render_site(site_data(), [], opportunity_data(), dataset)
            page = (Path(tmp) / "resources" / "scholarships" / "index.html").read_text(encoding="utf-8")
        build.use_output(build.DIST_PATH)
        self.assertNotIn('href="javascript:', page)
        self.assertIn('href="https://example.org/ok"', page)
        self.assertIn("Invalid source URL", page)

    def test_fixture_identifiers_and_prototype_assets_stay_out_of_output(self):
        for _path in self.tmp.rglob("*"):
            if _path.is_file() and _path.suffix in {".html", ".json", ".js", ".css"}:
                text = _path.read_text(encoding="utf-8", errors="replace")
                if (
                    "/resources/scholarships/" in str(_path)
                    or "/resources/tracker/" in str(_path)
                    or _path.name == "scholarships.json"
                ):
                    # These pages embed the fixture dataset only in this temporary
                    # fixture build; the canonical build is asserted elsewhere to
                    # contain no fixture identifiers.
                    continue
                self.assertNotIn("fixture-", text, _path)
        self.assertFalse((self.tmp / "prototype").exists())
        self.assertEqual(list(self.tmp.rglob("*scholarship-prototype-review*")), [])


class EmptySnapshotStateTestCase(unittest.TestCase):
    """The honest empty state, proved with an explicitly empty snapshot.

    It deliberately does not depend on the production dataset being empty: the
    canonical snapshot may hold zero, one or many real records.
    """

    def test_empty_snapshot_renders_an_honest_empty_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            build.use_output(Path(tmp))
            build.clean_dist()
            build.render_site(site_data(), [], opportunity_data(), empty_dataset())
            page = (Path(tmp) / "resources" / "scholarships" / "index.html").read_text(encoding="utf-8")
        build.use_output(build.DIST_PATH)
        self.assertEqual(page.count('class="schp-card"'), 0)
        self.assertIn("No scholarship records have been published yet.", page)
        self.assertIn("I would rather show an honest empty page than an unverified or invented award.", page)
        self.assertIn("engineering opportunities hub", page)
        self.assertIn('href="/resources/"', page)
        self.assertNotIn("fixture-", page)
        self.assertNotIn("fictional", page.lower())
        # The controls are omitted rather than rendered with nothing to filter.
        self.assertNotIn('id="schp-controls"', page)


class PopulatedSnapshotStateTestCase(unittest.TestCase):
    """One, several and the real production snapshot all render completely."""

    def render(self, dataset):
        tmp = Path(tempfile.mkdtemp(prefix="schp-populated-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        build.use_output(tmp)
        self.addCleanup(build.use_output, build.DIST_PATH)
        build.clean_dist()
        build.render_site(site_data(), [], opportunity_data(), dataset)
        page = (tmp / "resources" / "scholarships" / "index.html").read_text(encoding="utf-8")
        payload = json.loads((tmp / "resources" / "scholarships.json").read_text(encoding="utf-8"))
        return page, payload

    def test_one_record_renders_without_the_empty_state(self):
        dataset = empty_dataset()
        dataset["records"] = [publishable_record()]
        page, payload = self.render(dataset)
        self.assertEqual(page.count('class="schp-card"'), 1)
        self.assertEqual(payload["records"], dataset["records"])
        self.assertIn(dataset["records"][0]["title"], page)
        self.assertNotIn("No scholarship records have been published yet.", page)

    def test_multiple_records_all_render(self):
        dataset = fixture_dataset()
        page, payload = self.render(dataset)
        self.assertEqual(page.count('class="schp-card"'), len(dataset["records"]))
        self.assertEqual(
            [item["cycle_id"] for item in payload["records"]],
            [item["cycle_id"] for item in dataset["records"]],
        )
        for item in dataset["records"]:
            self.assertIn(item["title"], page)

    def test_production_snapshot_renders_exactly_the_records_it_contains(self):
        dataset = canonical_scholarships()
        page, payload = self.render(dataset)
        self.assertEqual(payload["records"], dataset["records"])
        self.assertEqual(page.count('class="schp-card"'), len(dataset["records"]))
        for item in dataset["records"]:
            self.assertIn(item["title"], page)
        if not dataset["records"]:
            self.assertIn("No scholarship records have been published yet.", page)


class DatasetGateTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="schp-content-"))
        for name in ("data.json", "opportunities.json"):
            shutil.copy(ROOT / "content" / name, self.tmp / name)
        self.original_content = build.CONTENT
        build.CONTENT = self.tmp

    def tearDown(self):
        build.CONTENT = self.original_content
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, dataset):
        (self.tmp / "scholarships.json").write_text(json.dumps(dataset), encoding="utf-8")

    def test_empty_snapshot_loads_with_zero_records(self):
        self.write(empty_dataset())
        self.assertEqual(build.load_scholarships()["records"], [])

    def test_one_record_snapshot_loads(self):
        dataset = empty_dataset()
        dataset["records"] = [publishable_record()]
        self.write(dataset)
        self.assertEqual(len(build.load_scholarships()["records"]), 1)

    def test_production_snapshot_loads_whatever_size_it_has(self):
        dataset = canonical_scholarships()
        self.write(dataset)
        self.assertEqual(
            len(build.load_scholarships()["records"]), len(dataset["records"])
        )

    def test_invalid_dataset_stops_the_build(self):
        dataset = fixture_dataset()
        dataset["records"][0]["category"] = "not_a_category"
        self.write(dataset)
        with self.assertRaises(SystemExit) as caught:
            build.load_scholarships()
        self.assertEqual(caught.exception.code, 1)

    def test_fictional_and_fixture_records_are_rejected_even_when_schema_valid(self):
        for marker in ("fixture-", "fictional"):
            dataset = fixture_dataset()
            dataset["records"][0]["scholarship_id"] = marker.rstrip("-") + "-test-award"
            dataset["records"][0]["cycle_id"] = marker.rstrip("-") + "-test-award-2027"
            self.write(dataset)
            with self.assertRaises(SystemExit) as caught:
                build.load_scholarships()
            self.assertEqual(caught.exception.code, 1, marker)

    def test_a_missing_dataset_stops_the_build(self):
        with self.assertRaises(SystemExit):
            build.load_scholarships()


if __name__ == "__main__":
    unittest.main(verbosity=2)
