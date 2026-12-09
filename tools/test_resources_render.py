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


def render(dataset):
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
        "today": "2026-12-08",
    }
    env = build.make_env(autoescape=True)
    env.filters["safe_url"] = build.http_url
    return build.render_resources_html(env, ctx)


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


if __name__ == "__main__":
    unittest.main()
