#!/usr/bin/env python3
"""Server-rendering regression tests for the Student Resources Hub.

Run: python3 tools/test_resources_render.py

The Resources template is the only page rendered with Jinja autoescaping. These
tests render it with synthetic hostile research data and assert that every
externally sourced field stays inert text and that only http(s) URLs become
links.
"""

import copy
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

CANONICAL = ROOT / "content" / "opportunities.json"

MALICIOUS_TITLE = '<script>window.__tprPwned = "title"</script>'
MALICIOUS_ORG = '"><img src=x onerror="window.__tprPwned=1">'
MALICIOUS_SUMMARY = '<svg onload="window.__tprPwned=1"></svg>'
MALICIOUS_TEXT = '<iframe src="javascript:window.__tprPwned=1"></iframe>'


def render(dataset, today="2026-12-08"):
    data = build.load_data()
    posts = build.collect_posts()
    project_items = build.collect_projects(data)
    dataset_json = (
        json.dumps(dataset, ensure_ascii=False, sort_keys=True, indent=2)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    ctx = {
        **data,
        "posts": posts,
        "project_items": project_items,
        "dataset": dataset,
        "dataset_json": dataset_json,
        "today": today,
    }
    return build.render_resources_html(build.make_resources_env(), ctx)


def overview_html(html):
    """The Overview view only: other views legitimately repeat a record."""
    return html[html.index('id="ress-overview"') : html.index('id="ress-explore"')]


def overview_columns(html):
    """The four Overview columns, in document order."""
    return overview_html(html).split('<div class="ress-column">')[1:]


def visible_cycle_ids(markup):
    return re.findall(r'<li class="ress-row" data-cycle-id="([^"]+)"', markup)


def watchlist_html(html):
    """The Watchlist view only: other views legitimately repeat a record."""
    start = html.index('<section class="ress-view" id="ress-watchlist"')
    return html[start : html.index('<footer class="ress-footer">', start)]


def watchlist_sections(html):
    """The three Watchlist subsections, in document order."""
    block = watchlist_html(html)
    return [
        re.search(r'id="%s">(.*?)</ul>' % list_id, block, re.S).group(1)
        for list_id in (
            "ress-watchlist-expected",
            "ress-watchlist-closed",
            "ress-watchlist-outreach",
        )
    ]


def base_dataset():
    with open(CANONICAL, "r", encoding="utf-8") as handle:
        dataset = json.load(handle)
    # One record keeps the rendered page small and the assertions unambiguous.
    return {
        "schema_version": dataset["schema_version"],
        "kind": "snapshot",
        "generated_at": "2026-12-08T00:00:00Z",
        "cycle_focus": dataset["cycle_focus"],
        "records": [copy.deepcopy(dataset["records"][0])],
    }


class HtmlInjectionTests(unittest.TestCase):
    def setUp(self):
        self.dataset = base_dataset()
        record = self.dataset["records"][0]
        record["title"] = MALICIOUS_TITLE
        record["organization"] = MALICIOUS_ORG
        record["summary"] = MALICIOUS_SUMMARY
        record["responsibilities"] = [MALICIOUS_TEXT]
        record["deliverables"] = [MALICIOUS_TEXT]
        record["official_url"] = "javascript:window.__tprPwned=1"
        record["application_url"] = "data:text/html,<script>window.__tprPwned=1</script>"
        record["sources"] = ["javascript:window.__tprPwned=1"]
        record["location"]["city"] = MALICIOUS_TEXT
        record["location"]["notes"] = MALICIOUS_TEXT
        record["dates"]["notes"] = MALICIOUS_TEXT
        record["eligibility"]["notes"] = MALICIOUS_TEXT
        record["cost"]["notes"] = MALICIOUS_TEXT
        record["verification"]["material_change"] = MALICIOUS_TEXT
        self.html = render(self.dataset)

    def test_hostile_markup_is_escaped_not_executed(self):
        self.assertNotIn(MALICIOUS_TITLE, self.html)
        self.assertNotIn(MALICIOUS_ORG, self.html)
        self.assertNotIn(MALICIOUS_SUMMARY, self.html)
        self.assertNotIn(MALICIOUS_TEXT, self.html)
        self.assertIn("&lt;script&gt;window.__tprPwned", self.html)
        self.assertIn("&lt;img src=x onerror=", self.html)
        self.assertIn("&lt;svg onload=", self.html)
        self.assertIn("&lt;iframe src=", self.html)

    def test_executable_urls_never_become_links(self):
        self.assertNotIn('href="javascript:', self.html)
        self.assertNotIn("href='javascript:", self.html)
        self.assertNotIn('href="data:', self.html)
        self.assertNotIn("<script>window.__tprPwned", self.html)

    def test_embedded_json_is_script_context_safe(self):
        match = re.search(
            r'<script type="application/json" id="ress-dataset">(.*?)</script>',
            self.html,
            re.S,
        )
        self.assertIsNotNone(match)
        payload = match.group(1)
        self.assertNotIn("<", payload)
        self.assertNotIn(">", payload)
        self.assertNotIn("&", payload)
        self.assertIn("\\u003c", payload)

    def test_plain_text_fields_are_still_readable(self):
        self.assertIn("Official website", self.html)
        self.assertIn("Supporting sources", self.html)


class VerificationLabelTests(unittest.TestCase):
    def render_status(self, status, **verification):
        dataset = base_dataset()
        record = dataset["records"][0]
        record["verification"]["status"] = status
        record["verification"].update(verification)
        if status == "verified":
            record["verification"]["last_verified"] = "2026-12-07"
            record["sources"] = ["https://example.org/source"]
        return render(dataset)

    def test_verified_shows_its_date(self):
        html = self.render_status("verified")
        self.assertIn("Verified on 2026-12-07", html)

    def test_reported_says_verification_is_pending(self):
        html = self.render_status("reported")
        self.assertIn("independent verification pending", html)

    def test_unverified_is_distinct(self):
        html = self.render_status("unverified")
        self.assertIn("Unverified — no source reviewed", html)

    def test_stale_is_distinct(self):
        html = self.render_status("stale", last_verified="2025-01-01")
        self.assertIn("Stale (last verified 2025-01-01)", html)


class UpcomingDeadlineTests(unittest.TestCase):
    def test_past_deadline_is_not_in_the_upcoming_list(self):
        dataset = base_dataset()
        record = dataset["records"][0]
        record["availability"] = "open_reported"
        record["dates"]["deadline"] = "2020-01-01"
        record["dates"]["deadline_confidence"] = "confirmed"
        html = render(dataset)

        start = html.index('id="ress-overview-deadlines"')
        end = html.index('<div class="ress-column">', start)
        block = html[start:end]
        self.assertNotIn("2020-01-01", block)
        self.assertIn("No upcoming deadlines", block)

    def test_future_deadline_is_in_the_upcoming_list(self):
        dataset = base_dataset()
        record = dataset["records"][0]
        record["availability"] = "open_reported"
        record["dates"]["deadline"] = "2027-01-15"
        record["dates"]["deadline_confidence"] = "confirmed"
        html = render(dataset)

        start = html.index('id="ress-overview-deadlines"')
        end = html.index('<div class="ress-column">', start)
        block = html[start:end]
        self.assertIn("2027-01-15", block)


class OverviewUniquenessTests(unittest.TestCase):
    """The Overview must show each opportunity once, whatever else it matches."""

    def test_canonical_dataset_lists_each_opportunity_once(self):
        with open(CANONICAL, "r", encoding="utf-8") as handle:
            dataset = json.load(handle)
        html = render(dataset, today="2026-12-10")
        ids = visible_cycle_ids(overview_html(html))

        self.assertTrue(ids)
        self.assertEqual(len(ids), len(set(ids)), "an opportunity is listed twice")
        self.assertTrue(set(ids).issubset({record["cycle_id"] for record in dataset["records"]}))

    def test_overlapping_classifications_render_one_labelled_card(self):
        dataset = base_dataset()
        record = dataset["records"][0]
        record["cycle_id"] = "overlap-test-2027"
        record["title"] = "Overlap test programme"
        record["availability"] = "open_reported"
        record["relevance"]["level"] = "high"
        record["dates"]["deadline"] = "2027-01-20"
        record["dates"]["deadline_confidence"] = "confirmed"
        record["verification"]["material_change"] = "Deadline moved"
        record["verification"]["last_updated"] = "2026-12-08"
        record["verification"]["imported_at"] = "2026-12-08T00:00:00Z"

        html = render(dataset)
        ids = visible_cycle_ids(overview_html(html))
        deadlines, picks, added, changed = overview_columns(html)

        self.assertEqual(ids.count("overlap-test-2027"), 1)
        self.assertIn("overlap-test-2027", deadlines)
        # The classifications the deadline column does not state become labels.
        self.assertIn("Recently added", deadlines)
        self.assertIn("Materially updated", deadlines)
        # And the record is not repeated in the sections it was claimed from.
        self.assertEqual(visible_cycle_ids(picks), [])
        self.assertEqual(visible_cycle_ids(added), [])
        self.assertEqual(visible_cycle_ids(changed), [])

    def test_deadline_priority_beats_a_material_update(self):
        dataset = base_dataset()
        first = dataset["records"][0]
        second = copy.deepcopy(first)
        first.update(cycle_id="sooner-2027", title="Sooner deadline", availability="open_reported")
        first["dates"].update(deadline="2027-01-05", deadline_confidence="confirmed")
        second.update(cycle_id="later-2027", title="Later deadline", availability="open_reported")
        second["dates"].update(deadline="2027-03-05", deadline_confidence="confirmed")
        for record in (first, second):
            record["relevance"]["level"] = "moderate"
            record["verification"].update(
                material_change="Terms clarified",
                last_updated="2026-12-08",
                imported_at="2026-12-08T00:00:00Z",
            )
        dataset["records"] = [first, second]

        html = render(dataset)
        deadlines, picks, added, changed = overview_columns(html)

        self.assertEqual(visible_cycle_ids(deadlines), ["sooner-2027", "later-2027"])
        self.assertIn("Materially updated", deadlines)
        self.assertEqual(visible_cycle_ids(changed), [])
        self.assertEqual(visible_cycle_ids(added), [])

    def test_recent_columns_age_out_with_the_snapshot(self):
        dataset = base_dataset()
        record = dataset["records"][0]
        record["verification"].update(
            material_change="Terms clarified",
            last_updated="2026-12-08",
            imported_at="2026-12-08T00:00:00Z",
        )
        record["availability"] = "not_applicable"
        record["relevance"]["level"] = "low"
        record["dates"]["deadline"] = None

        fresh = render(dataset)
        aged = render(dict(dataset, generated_at="2027-06-01T00:00:00Z"))

        self.assertIn("Recently added", fresh)
        self.assertIn("Materially updated", fresh)
        self.assertEqual(visible_cycle_ids(overview_columns(aged)[2]), [])
        self.assertEqual(visible_cycle_ids(overview_columns(aged)[3]), [])
        # No card carries a classification label once the window has passed.
        self.assertNotIn('class="ress-flag"', overview_html(aged))
        # The empty-state copy is visible rather than hidden by an attribute.
        self.assertRegex(overview_columns(aged)[2], r'id="ress-overview-added-empty"(?! hidden)')
        self.assertRegex(overview_columns(aged)[3], r'id="ress-overview-changed-empty"(?! hidden)')

    def test_canonical_columns_are_in_the_documented_order(self):
        """Order, not just membership: the script must reproduce these sequences."""
        with open(CANONICAL, "r", encoding="utf-8") as handle:
            dataset = json.load(handle)
        html = render(dataset, today="2026-12-10")
        deadlines, picks, added, changed = overview_columns(html)

        titles = {record["cycle_id"]: record["title"].lower() for record in dataset["records"]}
        deadline_of = {record["cycle_id"]: record["dates"]["deadline"] for record in dataset["records"]}
        imported_at = {
            record["cycle_id"]: record["verification"]["imported_at"] or ""
            for record in dataset["records"]
        }
        updated_at = {
            record["cycle_id"]: record["verification"]["last_updated"] or ""
            for record in dataset["records"]
        }

        # Deadlines ascend, title breaking ties.
        ordered = visible_cycle_ids(deadlines)
        self.assertEqual(
            ordered,
            sorted(ordered, key=lambda cycle_id: (deadline_of[cycle_id], titles[cycle_id])),
        )

        # Provenance columns are newest first, title breaking ties.
        for column, stamp in ((added, imported_at), (changed, updated_at)):
            ordered = visible_cycle_ids(column)
            stamps = [stamp[cycle_id] for cycle_id in ordered]
            self.assertEqual(stamps, sorted(stamps, reverse=True))
            for earlier, later in zip(ordered, ordered[1:]):
                if stamp[earlier] == stamp[later]:
                    self.assertLessEqual(titles[earlier], titles[later])

    def test_provenance_window_is_thirty_days_from_the_revision(self):
        dataset = base_dataset()
        record = dataset["records"][0]
        record["verification"].update(
            material_change=None,
            last_updated="2026-12-08",
            imported_at="2026-12-08T00:00:00Z",
        )
        record["availability"] = "not_applicable"
        record["relevance"]["level"] = "low"
        record["dates"]["deadline"] = None

        inside = render(dict(dataset, generated_at="2027-01-06T00:00:00Z"))
        outside = render(dict(dataset, generated_at="2027-02-01T00:00:00Z"))

        self.assertEqual(visible_cycle_ids(overview_columns(inside)[2]), [record["cycle_id"]])
        # The same record would still be inside a 90-day window, so this asserts
        # the shorter window rather than a very old snapshot.
        self.assertEqual(visible_cycle_ids(overview_columns(outside)[2]), [])
        self.assertEqual(visible_cycle_ids(overview_columns(outside)[3]), [])

    def test_empty_dataset_shows_every_empty_state(self):
        dataset = dict(base_dataset(), records=[])
        html = render(dataset)
        columns = overview_columns(html)

        self.assertEqual(len(columns), 4)
        for column, empty_id in zip(
            columns,
            [
                "ress-overview-deadlines-empty",
                "ress-overview-picks-empty",
                "ress-overview-added-empty",
                "ress-overview-changed-empty",
            ],
        ):
            self.assertEqual(visible_cycle_ids(column), [])
            self.assertIn('id="%s"' % empty_id, column)
            self.assertNotIn('id="%s" hidden' % empty_id, column)



class WatchlistUniquenessTests(unittest.TestCase):
    """The Watchlist claims records per cycle_id too, keeping their labels."""

    def test_canonical_watchlist_never_repeats_a_cycle_id(self):
        with open(CANONICAL, "r", encoding="utf-8") as handle:
            dataset = json.load(handle)
        html = render(dataset, today="2026-12-10")
        sections = watchlist_sections(html)

        ids = [cycle_id for section in sections for cycle_id in visible_cycle_ids(section)]
        self.assertTrue(ids)
        self.assertEqual(len(ids), len(set(ids)), "a Watchlist record is listed twice")

        # Each subsection is title-ordered, which is the sequence the script renders.
        by_title = {
            record["cycle_id"]: record["title"].lower() for record in dataset["records"]
        }
        for section in sections:
            ordered = visible_cycle_ids(section)
            self.assertEqual(ordered, sorted(ordered, key=lambda cycle_id: by_title[cycle_id]))

    def test_outreach_target_in_another_subsection_is_listed_once(self):
        for availability in ("watch", "closed"):
            with self.subTest(availability=availability):
                dataset = base_dataset()
                record = dataset["records"][0]
                record["cycle_id"] = "outreach-overlap-2027"
                record["title"] = "Outreach overlap organisation"
                record["category"] = "outreach_target"
                record["availability"] = availability
                record["dates"]["deadline"] = None
                record["relevance"]["level"] = "low"
                record["verification"]["material_change"] = None
                dataset["records"] = [record]

                html = render(dataset)
                expected, closed, outreach = watchlist_sections(html)
                claimed = expected if availability == "watch" else closed

                self.assertEqual(visible_cycle_ids(claimed), ["outreach-overlap-2027"])
                self.assertEqual(visible_cycle_ids(outreach), [])
                self.assertEqual(visible_cycle_ids(watchlist_html(html)).count("outreach-overlap-2027"), 1)
                # The classification stays visible as a label on the single card.
                self.assertIn('<span class="ress-flag">Direct outreach</span>', claimed)
                self.assertRegex(
                    watchlist_html(html),
                    r'id="ress-watchlist-outreach-empty"(?! hidden)',
                )


if __name__ == "__main__":
    unittest.main()
