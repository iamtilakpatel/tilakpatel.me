#!/usr/bin/env python3
"""Data-layer tests for the Student Resources Hub opportunity dataset.

Run:  python3 tools/test_opportunities.py
  or: python3 -m unittest discover -s tools -p 'test_*.py'

Every test builds its own isolated fixture in memory or in a temp directory; no
test reads or writes the real content/opportunities.json except the few that
explicitly assert properties of the committed canonical dataset.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

from merge_opportunities import MergeError, merge_datasets  # noqa: E402
import merge_opportunities  # noqa: E402
from migrate_legacy_opportunities import RECORDS as LEGACY_RECORDS  # noqa: E402
from validate_opportunities import (  # noqa: E402
    FORBIDDEN_KEYS,
    validate_dataset,
    validate_file,
)

CANONICAL = ROOT / "content" / "opportunities.json"
DATA_JSON = ROOT / "content" / "data.json"
DIST = ROOT / "dist"

SOURCE_URL = "https://example.org/source"
PUBLIC_EXT = {".html", ".js", ".json", ".xml", ".css", ".txt"}

# Synthetic stand-ins for a student's private tracker text. No real note,
# decision or reminder belongs in a committed fixture — only the shape of one.
# These markers are what the isolation tests try to leak through the pipeline.
SYNTHETIC_PRIVATE_TEXT = [
    "synthetic note 4f8c1: ask about the lab schedule",
    "synthetic reminder 9b2d7: revisit in autumn",
]


def record(cycle_id="demo-program-2027", program_id="demo-program", **overrides):
    """A minimal but complete, schema-valid record."""
    base = {
        "cycle_id": cycle_id,
        "program_id": program_id,
        "title": "Demo Program",
        "organization": "Demo Organization",
        "category": "university_research",
        "record_type": "faculty_lab_research",
        "disciplines": ["lab_research"],
        "summary": "A demonstration record used by the test suite.",
        "responsibilities": [],
        "deliverables": [],
        "official_url": "https://example.org/demo",
        "application_url": None,
        "sources": [SOURCE_URL],
        "cycle": "2027",
        "availability": "open_reported",
        "format": "in_person",
        "location": {"country": "US", "region": None, "city": None, "remote": False, "notes": None},
        "duration": {"weeks_min": None, "weeks_max": None, "notes": None},
        "dates": {
            "opens": None,
            "deadline": None,
            "deadline_confidence": "unknown",
            "program_start": None,
            "program_end": None,
            "rolling": False,
            "notes": None,
        },
        "eligibility": {
            "status": "unknown",
            "min_age": None,
            "max_age": None,
            "age_reference": "unknown",
            "grade_min": None,
            "grade_max": None,
            "citizenship": {"requirement": "unknown", "notes": None},
            "work_authorization": {"required": None, "notes": None},
            "residency": {"requirement": "unknown", "states": [], "notes": None},
            "notes": None,
        },
        "academic_prerequisites": {"required": [], "recommended": [], "notes": None},
        "cost": {
            "cost_type": "unknown",
            "currency": None,
            "application_fee": None,
            "tuition_min": None,
            "tuition_max": None,
            "additional_costs": None,
            "stipend": None,
            "financial_aid": None,
            "notes": None,
        },
        "residential": {"available": None, "notes": None},
        "selectivity": {"level": "unknown", "evidence": None},
        "relevance": {"level": "high", "rationale": "Relevant to the demo student."},
        "verification": {
            "status": "unverified",
            "first_discovered": None,
            "imported_at": "2026-12-08",
            "last_verified": None,
            "last_updated": "2026-12-08",
            "material_change": None,
        },
        "tags": [],
    }
    base.update(overrides)
    return base


def envelope(records, generated_at="2026-12-08T00:00:00Z", kind="snapshot", cycle_focus="2026-2027"):
    return {
        "schema_version": "2.0",
        "kind": kind,
        "generated_at": generated_at,
        "cycle_focus": cycle_focus,
        "records": records,
    }


def errors_for(dataset):
    errors, _ = validate_dataset(dataset)
    return errors


class SharedUrlTests(unittest.TestCase):
    """Correction 3: repeated URLs are valid, not duplicate records."""

    def test_multiple_cycles_of_one_program_may_share_a_url(self):
        dataset = envelope([
            record(cycle_id="demo-program-2026", cycle="2026"),
            record(cycle_id="demo-program-2027", cycle="2027"),
        ])
        self.assertEqual(errors_for(dataset), [])

    def test_distinct_programs_may_share_a_url(self):
        dataset = envelope([
            record(cycle_id="alpha-2027", program_id="alpha", official_url="https://spacecenter.org/"),
            record(cycle_id="beta-2027", program_id="beta", official_url="https://spacecenter.org/"),
        ])
        self.assertEqual(errors_for(dataset), [])

    def test_duplicate_cycle_id_is_still_rejected(self):
        dataset = envelope([record(), record()])
        self.assertTrue(any("duplicate cycle_id" in error for error in errors_for(dataset)))

    def test_cycle_id_must_belong_to_its_program_id(self):
        dataset = envelope([record(cycle_id="other-program-2027", program_id="demo-program")])
        self.assertTrue(any("program_id" in error for error in errors_for(dataset)))


class MergeTests(unittest.TestCase):
    """Correction 1: incremental updates merge, never delete."""

    def test_incremental_update_never_deletes(self):
        canonical = envelope([
            record(cycle_id="alpha-2027", program_id="alpha"),
            record(cycle_id="beta-2027", program_id="beta"),
        ])
        update = envelope(
            [record(cycle_id="alpha-2027", program_id="alpha", summary="A materially new summary.")],
            generated_at="2026-12-09T00:00:00Z",
            kind="incremental",
        )
        merged, summary = merge_datasets(canonical, update)

        ids = {item["cycle_id"] for item in merged["records"]}
        self.assertEqual(ids, {"alpha-2027", "beta-2027"})
        self.assertEqual(summary["preserved"], ["beta-2027"])
        self.assertEqual(summary["material"], ["alpha-2027"])

        preserved = next(item for item in merged["records"] if item["cycle_id"] == "beta-2027")
        self.assertEqual(preserved, canonical["records"][1])

    def test_closed_records_are_retained(self):
        canonical = envelope([record(cycle_id="closed-2026", program_id="closed", availability="closed")])
        update = envelope([record(cycle_id="new-2027", program_id="new")], generated_at="2026-12-09T00:00:00Z")
        merged, _ = merge_datasets(canonical, update)

        closed = next(item for item in merged["records"] if item["cycle_id"] == "closed-2026")
        self.assertEqual(closed["availability"], "closed")

    def test_invalid_update_is_rejected(self):
        canonical = envelope([record()])
        bad = envelope([record(availability="definitely_open")])
        with self.assertRaises(MergeError) as caught:
            merge_datasets(canonical, bad)
        self.assertIn("update is not valid", str(caught.exception))

    def test_structurally_invalid_update_is_rejected(self):
        canonical = envelope([record()])
        broken = envelope([{"cycle_id": "demo-program-2027"}])
        with self.assertRaises(MergeError):
            merge_datasets(canonical, broken)

    def test_stale_update_is_rejected(self):
        canonical = envelope([record()], generated_at="2026-12-10T00:00:00Z")
        stale = envelope([record()], generated_at="2026-12-01T00:00:00Z")
        with self.assertRaises(MergeError) as caught:
            merge_datasets(canonical, stale)
        self.assertIn("stale", str(caught.exception))

    def test_identity_cannot_be_reused_for_another_program(self):
        canonical = envelope([record()])
        conflicting = envelope(
            [record(cycle_id="demo-program-2027", program_id="different-program")]
        )
        with self.assertRaises(MergeError) as caught:
            merge_datasets(canonical, conflicting)
        # cycle/program mismatch is caught by validation before the identity check
        self.assertIn("program_id", str(caught.exception))

    def test_provenance_is_preserved_across_updates(self):
        original = record()
        original["verification"]["first_discovered"] = "2026-06-01"
        original["verification"]["imported_at"] = "2026-07-01"
        canonical = envelope([original])

        update = record()
        update["verification"]["first_discovered"] = None
        update["verification"]["imported_at"] = "2026-12-09"
        merged, _ = merge_datasets(canonical, envelope([update], generated_at="2026-12-09T00:00:00Z"))

        verification = merged["records"][0]["verification"]
        self.assertEqual(verification["first_discovered"], "2026-06-01")
        self.assertEqual(verification["imported_at"], "2026-07-01")

    def test_new_record_starts_without_a_material_change(self):
        """Contract: material_change is null on first import, not an import note."""
        canonical = envelope([record()])
        fresh = record(cycle_id="fresh-program-2027", program_id="fresh-program")
        fresh["verification"]["material_change"] = "New lead, application not confirmed."
        merged, summary = merge_datasets(
            canonical, envelope([fresh], generated_at="2026-12-09T00:00:00Z")
        )
        added = [
            item for item in merged["records"] if item["cycle_id"] == "fresh-program-2027"
        ][0]
        self.assertIsNone(added["verification"]["material_change"])
        self.assertEqual(summary["added"], ["fresh-program-2027"])


class MaterialChangeTests(unittest.TestCase):
    """Correction 8: routine re-verification is not a material program update."""

    def test_routine_reverification_does_not_move_last_updated(self):
        canonical = envelope([record()])
        reverified = record()
        reverified["verification"].update(
            {"status": "verified", "last_verified": "2026-12-09", "last_updated": "2026-12-09"}
        )
        merged, summary = merge_datasets(
            canonical, envelope([reverified], generated_at="2026-12-09T00:00:00Z")
        )

        verification = merged["records"][0]["verification"]
        self.assertEqual(summary["reverified"], ["demo-program-2027"])
        self.assertEqual(summary["material"], [])
        self.assertEqual(verification["last_updated"], "2026-12-08")
        self.assertEqual(verification["last_verified"], "2026-12-09")
        self.assertIsNone(verification["material_change"])

    def test_material_change_moves_last_updated_and_records_a_summary(self):
        canonical = envelope([record()])
        changed = record()
        changed["dates"]["deadline"] = "2027-01-15"
        changed["dates"]["deadline_confidence"] = "reported"
        changed["availability"] = "open_verified"

        merged, summary = merge_datasets(
            canonical, envelope([changed], generated_at="2026-12-09T00:00:00Z")
        )

        verification = merged["records"][0]["verification"]
        self.assertEqual(summary["material"], ["demo-program-2027"])
        self.assertEqual(verification["last_updated"], "2026-12-09")
        self.assertIn("dates.deadline", verification["material_change"])

    def test_explicit_material_summary_is_kept(self):
        canonical = envelope([record()])
        changed = record()
        changed["summary"] = "A materially new summary."
        changed["verification"]["material_change"] = "Deadline moved to January 15, 2027."

        merged, _ = merge_datasets(canonical, envelope([changed], generated_at="2026-12-09T00:00:00Z"))
        self.assertEqual(
            merged["records"][0]["verification"]["material_change"],
            "Deadline moved to January 15, 2027.",
        )


class EligibilityVsAvailabilityTests(unittest.TestCase):
    """Correction 4: availability and eligibility are independent."""

    def test_open_program_with_restrictive_eligibility_is_valid(self):
        restrictive = record()
        restrictive["availability"] = "open_reported"
        restrictive["eligibility"].update(
            {
                "status": "stated",
                "min_age": 16,
                "age_reference": "program_start",
                "residency": {
                    "requirement": "local",
                    "states": ["Illinois"],
                    "notes": "Enrolment at a local school was reported.",
                },
            }
        )
        self.assertEqual(errors_for(envelope([restrictive])), [])

    def test_closed_program_with_unknown_eligibility_is_valid(self):
        closed = record(availability="closed")
        self.assertEqual(errors_for(envelope([closed])), [])

    def test_outreach_target_has_no_application_process(self):
        outreach = record()
        outreach.update(
            {
                "category": "outreach_target",
                "record_type": "outreach_contact",
                "availability": "not_applicable",
            }
        )
        self.assertEqual(errors_for(envelope([outreach])), [])

    def test_age_without_a_reference_date_stays_unknown(self):
        vague = record()
        vague["eligibility"].update({"status": "stated", "min_age": 14})
        errors = errors_for(envelope([vague]))
        self.assertEqual(errors, [])
        self.assertEqual(vague["eligibility"]["age_reference"], "unknown")


class PrivacyTests(unittest.TestCase):
    """Correction 9: schema-based privacy tests, not string bans."""

    def test_personal_keys_are_rejected_at_record_level(self):
        for key, value in [
            ("progress", {"status": "applied"}),
            ("favorite", True),
            ("saved", True),
            ("reminder_on", "2027-01-01"),
            ("next_action", "Email the mentor"),
            ("application_status", "applied"),
        ]:
            with self.subTest(key=key):
                leaked = record()
                leaked[key] = value
                errors = errors_for(envelope([leaked]))
                self.assertTrue(
                    any("personal application data" in error for error in errors),
                    f"expected '{key}' to be rejected, got {errors}",
                )

    def test_nested_personal_keys_are_rejected(self):
        leaked = record()
        leaked["eligibility"]["favorite"] = True
        self.assertTrue(any("favorite" in error for error in errors_for(envelope([leaked]))))

    def test_interface_labels_are_not_mistaken_for_personal_data(self):
        labelled = record()
        labelled["summary"] = 'Students mark this "Not pursuing" once the team is full.'
        labelled["eligibility"]["notes"] = "Advisers say Not pursuing is a normal choice."
        self.assertEqual(errors_for(envelope([labelled])), [])

    def test_legitimate_public_status_and_note_fields_are_accepted(self):
        public = record()
        public["availability"] = "open_verified"
        public["verification"]["status"] = "verified"
        public["verification"]["last_verified"] = "2026-12-08"
        public["eligibility"]["status"] = "stated"
        public["eligibility"]["notes"] = "Published requirement: grade 11 or 12."
        public["cost"]["notes"] = "Fee waivers were reported."
        self.assertEqual(errors_for(envelope([public])), [])


class PersonalDataSeparationTests(unittest.TestCase):
    """Correction 6: the two import workflows cannot cross over."""

    def test_personal_backup_is_rejected_as_research_data(self):
        backup = {
            "schema_version": "1.0",
            "kind": "personal_backup",
            "exported_at": "2026-12-08",
            "personal": {
                "demo-program-2027": {
                    "status": "interested",
                    "note": SYNTHETIC_PRIVATE_TEXT[0],
                }
            },
        }
        errors, _ = validate_dataset(backup)
        self.assertTrue(errors, "a personal backup must never validate as a research dataset")

    def test_merge_leaves_a_personal_store_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            personal = tmp / "personal.json"
            personal.write_text(
                json.dumps(
                    {
                        "demo-program-2027": {
                            "status": "interested",
                            "note": SYNTHETIC_PRIVATE_TEXT[0],
                            "reminder_on": "2027-01-01",
                            "favorite": True,
                        }
                    }
                ),
                encoding="utf-8",
            )
            before = personal.read_bytes()

            canonical = tmp / "canonical.json"
            canonical.write_text(json.dumps(envelope([record()]), indent=2) + "\n", encoding="utf-8")
            update = tmp / "update.json"
            update.write_text(
                json.dumps(envelope([record(cycle_id="new-2027", program_id="new")], generated_at="2026-12-09T00:00:00Z")),
                encoding="utf-8",
            )

            code = merge_opportunities.main(
                ["--update", str(update), "--canonical", str(canonical), "--out", str(tmp / "merged.json")]
            )
            self.assertEqual(code, 0)
            self.assertEqual(personal.read_bytes(), before, "merge must not touch personal data")

    def test_opportunity_import_writes_a_valid_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            canonical = tmp / "canonical.json"
            canonical.write_text(json.dumps(envelope([record()]), indent=2) + "\n", encoding="utf-8")
            original = canonical.read_bytes()

            update = tmp / "update.json"
            update.write_text(
                json.dumps(
                    envelope(
                        [record(cycle_id="extra-2027", program_id="extra")],
                        generated_at="2026-12-09T00:00:00Z",
                        kind="incremental",
                    )
                ),
                encoding="utf-8",
            )
            out = tmp / "merged.json"
            code = merge_opportunities.main(["--update", str(update), "--canonical", str(canonical), "--out", str(out)])

            self.assertEqual(code, 0)
            self.assertEqual(canonical.read_bytes(), original, "canonical is untouched when --out is used")
            self.assertEqual(validate_file(out)[0], [])

    def test_rejected_import_leaves_the_canonical_file_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            canonical = tmp / "canonical.json"
            canonical.write_text(json.dumps(envelope([record()]), indent=2) + "\n", encoding="utf-8")
            original = canonical.read_bytes()

            bad = tmp / "bad.json"
            bad.write_text(json.dumps(envelope([record(availability="nope")])), encoding="utf-8")

            code = merge_opportunities.main(["--update", str(bad), "--canonical", str(canonical)])
            self.assertEqual(code, 2)
            self.assertEqual(canonical.read_bytes(), original)


class IdempotencyAndConflictTests(unittest.TestCase):
    """Acceptance: replay safety, staleness, and conflicting updates."""

    def test_replaying_the_same_update_is_idempotent(self):
        canonical = envelope([record()], generated_at="2026-12-01T00:00:00Z")
        update = envelope(
            [record(summary="A materially new summary.")],
            generated_at="2026-12-09T00:00:00Z",
            kind="incremental",
        )

        first, _ = merge_datasets(canonical, update)
        second, summary = merge_datasets(first, update)

        self.assertEqual(
            json.dumps(first, sort_keys=True),
            json.dumps(second, sort_keys=True),
            "replaying an update must not change the snapshot",
        )
        self.assertEqual(summary["added"], [])
        self.assertEqual(summary["material"], [])

    def test_replaying_three_times_keeps_one_record(self):
        update = envelope(
            [record(cycle_id="new-2027", program_id="new")],
            generated_at="2026-12-09T00:00:00Z",
        )
        dataset = envelope([record()])
        for _ in range(3):
            dataset, _ = merge_datasets(dataset, update)

        ids = [item["cycle_id"] for item in dataset["records"]]
        self.assertEqual(ids, ["demo-program-2027", "new-2027"])

    def test_older_update_cannot_overwrite_newer_information(self):
        newer = envelope(
            [record(summary="A newer summary.")], generated_at="2026-12-10T00:00:00Z"
        )
        older = envelope(
            [record(summary="An older summary.")], generated_at="2026-12-09T00:00:00Z"
        )

        with self.assertRaises(MergeError) as caught:
            merge_datasets(newer, older)
        self.assertIn("stale", str(caught.exception))
        # The newer summary is still what a reader of the canonical file sees.
        self.assertEqual(newer["records"][0]["summary"], "A newer summary.")

    def test_a_snapshot_never_shrinks(self):
        canonical = envelope(
            [
                record(cycle_id="alpha-2027", program_id="alpha"),
                record(cycle_id="beta-2027", program_id="beta"),
                record(cycle_id="gamma-2027", program_id="gamma"),
            ]
        )
        update = envelope(
            [record(cycle_id="beta-2027", program_id="beta", summary="Changed.")],
            generated_at="2026-12-09T00:00:00Z",
            kind="incremental",
        )
        merged, summary = merge_datasets(canonical, update)

        self.assertEqual(len(merged["records"]), 3)
        self.assertEqual(sorted(summary["preserved"]), ["alpha-2027", "gamma-2027"])

    def test_an_unmentioned_record_is_not_a_deletion(self):
        canonical = envelope([record()])
        update = envelope([], generated_at="2026-12-09T00:00:00Z")
        update["records"] = [record(cycle_id="other-2027", program_id="other")]
        merged, summary = merge_datasets(canonical, update)
        self.assertEqual(summary["preserved"], ["demo-program-2027"])
        self.assertEqual(len(merged["records"]), 2)

    def test_newer_envelope_with_older_record_cannot_overwrite(self):
        newer = record(summary="The newer summary.")
        newer["verification"]["last_updated"] = "2026-12-10"
        canonical = envelope([newer], generated_at="2026-12-10T00:00:00Z")

        older = record(summary="An older summary.")
        older["verification"]["last_updated"] = "2026-12-09"
        update = envelope([older], generated_at="2026-12-11T00:00:00Z", kind="incremental")

        merged, summary = merge_datasets(canonical, update)
        self.assertEqual(summary["material"], [])
        self.assertEqual(merged["records"][0]["summary"], "The newer summary.")

    def test_equal_timestamp_conflicting_update_is_rejected(self):
        canonical = envelope([record()], generated_at="2026-12-09T00:00:00Z")
        conflicting = envelope(
            [record(summary="A different summary at the same timestamp.")],
            generated_at="2026-12-09T00:00:00Z",
            kind="incremental",
        )

        with self.assertRaises(MergeError) as caught:
            merge_datasets(canonical, conflicting)
        self.assertIn("equal record freshness", str(caught.exception))

    def test_equal_timestamp_identical_replay_is_accepted(self):
        canonical = envelope([record()], generated_at="2026-12-09T00:00:00Z")
        replay = envelope([record()], generated_at="2026-12-09T00:00:00Z", kind="incremental")

        merged, summary = merge_datasets(canonical, replay)
        self.assertEqual(merged, canonical)
        self.assertEqual(summary["unchanged"], ["demo-program-2027"])

    def test_local_merge_lock_serializes_access(self):
        from merge_opportunities import _MergeLock

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "opportunities.json"
            with _MergeLock(target, 0.5):
                with self.assertRaises(MergeError):
                    with _MergeLock(target, 0.1):
                        pass

    def test_main_times_out_without_touching_the_canonical_file(self):
        from merge_opportunities import _MergeLock

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            canonical = tmp / "canonical.json"
            update = tmp / "update.json"
            canonical.write_text(
                json.dumps(envelope([record()], generated_at="2026-12-08T00:00:00Z")),
                encoding="utf-8",
            )
            update.write_text(
                json.dumps(
                    envelope(
                        [record(summary="Changed.")],
                        generated_at="2026-12-09T00:00:00Z",
                        kind="incremental",
                    )
                ),
                encoding="utf-8",
            )
            before = canonical.read_bytes()

            with _MergeLock(canonical, 0.5):
                code = merge_opportunities.main(
                    [
                        "--update",
                        str(update),
                        "--canonical",
                        str(canonical),
                        "--lock-timeout",
                        "0.1",
                    ]
                )

            self.assertEqual(code, 2)
            self.assertEqual(canonical.read_bytes(), before)


class PersonalTextIsolationTests(unittest.TestCase):
    """A research merge must never absorb tracker text."""

    def test_synthetic_tracker_text_never_reaches_the_merged_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            personal = tmp / "personal.json"
            personal.write_text(
                json.dumps(
                    {
                        "demo-program-2027": {
                            "status": "interested",
                            "note": SYNTHETIC_PRIVATE_TEXT[0],
                            "reminder_on": "2027-01-01",
                        }
                    }
                ),
                encoding="utf-8",
            )
            before = personal.read_bytes()

            canonical = tmp / "canonical.json"
            canonical.write_text(json.dumps(envelope([record()]), indent=2), encoding="utf-8")
            update = tmp / "update.json"
            update.write_text(
                json.dumps(
                    envelope(
                        [record(cycle_id="new-2027", program_id="new")],
                        generated_at="2026-12-09T00:00:00Z",
                    )
                ),
                encoding="utf-8",
            )
            out = tmp / "merged.json"

            code = merge_opportunities.main(
                ["--update", str(update), "--canonical", str(canonical), "--out", str(out)]
            )

            self.assertEqual(code, 0)
            self.assertEqual(personal.read_bytes(), before, "personal data must be untouched")
            merged_text = out.read_text(encoding="utf-8").lower()
            for fragment in SYNTHETIC_PRIVATE_TEXT:
                with self.subTest(fragment=fragment):
                    self.assertNotIn(fragment, merged_text)
            self.assertNotIn("reminder_on", merged_text)

    def test_a_tracker_backup_cannot_be_merged_as_research_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            canonical = tmp / "canonical.json"
            canonical.write_text(json.dumps(envelope([record()]), indent=2), encoding="utf-8")
            original = canonical.read_bytes()

            backup = tmp / "tracker.json"
            backup.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "kind": "personal_backup",
                        "personal": {"demo-program-2027": {"note": SYNTHETIC_PRIVATE_TEXT[0]}},
                    }
                ),
                encoding="utf-8",
            )

            code = merge_opportunities.main(["--update", str(backup), "--canonical", str(canonical)])
            self.assertEqual(code, 2)
            self.assertEqual(canonical.read_bytes(), original)


class UrlSafetyTests(unittest.TestCase):
    def test_non_http_urls_are_rejected(self):
        for bad in ["javascript:alert(1)", "data:text/html,x", "ftp://example.org/file"]:
            with self.subTest(url=bad):
                unsafe = record(official_url=bad)
                self.assertTrue(errors_for(envelope([unsafe])))

    def test_sources_must_be_http(self):
        unsafe = record(sources=["javascript:alert(1)"])
        self.assertTrue(errors_for(envelope([unsafe])))

    def test_application_url_can_differ_from_official_url(self):
        split = record(application_url="https://example.org/apply")
        self.assertEqual(errors_for(envelope([split])), [])


class CanonicalDatasetTests(unittest.TestCase):
    """The committed dataset itself."""

    def test_canonical_dataset_is_valid(self):
        errors, _ = validate_file(CANONICAL)
        self.assertEqual(errors, [])

    def test_all_legacy_records_survived(self):
        dataset = json.loads(CANONICAL.read_text(encoding="utf-8"))
        ids = {item["cycle_id"] for item in dataset["records"]}
        # A research merge may only add records, so the snapshot grows. Assert the
        # legacy rows survive and identities stay unique — never a fixed total,
        # which would fail as soon as a genuine update is published.
        self.assertEqual(len(ids), len(dataset["records"]))
        # The 36 migrated reference rows are the audit baseline: a research merge
        # may add records, but it must never drop one of them.
        legacy_ids = {item["cycle_id"] for item in LEGACY_RECORDS}
        self.assertEqual(len(legacy_ids), 36)
        self.assertEqual(legacy_ids - ids, set())

    def test_space_center_programs_stay_separate(self):
        dataset = json.loads(CANONICAL.read_text(encoding="utf-8"))
        shared = [
            item
            for item in dataset["records"]
            if item["official_url"] == "https://spacecenter.org/"
        ]
        self.assertEqual(len(shared), 2)
        self.assertNotEqual(shared[0]["program_id"], shared[1]["program_id"])
        self.assertNotEqual(shared[0]["cycle_id"], shared[1]["cycle_id"])

    def test_canonical_dataset_carries_no_personal_fields(self):
        """Structural privacy check: no browser-storage field may appear anywhere.

        Scoped to the opportunity dataset. `content/data.json` describes projects
        and legitimately has its own `decision` fields in approved case studies.
        """
        text = CANONICAL.read_text(encoding="utf-8")
        payload = json.loads(text)

        def walk(node, where="dataset"):
            if isinstance(node, dict):
                for key, value in node.items():
                    with self.subTest(field=f"{where}.{key}"):
                        self.assertNotIn(key, FORBIDDEN_KEYS)
                    walk(value, f"{where}.{key}")
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    walk(value, f"{where}[{index}]")

        walk(payload)

        for fragment in SYNTHETIC_PRIVATE_TEXT:
            with self.subTest(fragment=fragment):
                self.assertNotIn(fragment, text.lower())

    def test_verification_claims_are_evidenced(self):
        """A verified claim needs a verification date and a supporting source.

        Records that were only read from a source stay `reported`/`unverified`
        and must not carry a `last_verified` date.
        """
        dataset = json.loads(CANONICAL.read_text(encoding="utf-8"))
        for item in dataset["records"]:
            with self.subTest(cycle_id=item["cycle_id"]):
                verification = item["verification"]
                if verification["status"] in {"verified", "stale"}:
                    self.assertTrue(
                        verification["last_verified"],
                        "a verified record must carry last_verified",
                    )
                    self.assertTrue(
                        item["sources"],
                        "a verified record must cite at least one source",
                    )
                else:
                    self.assertIn(verification["status"], {"reported", "unverified"})
                    self.assertIsNone(verification["last_verified"])

    def test_first_discovered_was_not_invented(self):
        dataset = json.loads(CANONICAL.read_text(encoding="utf-8"))
        legacy_ids = {item["cycle_id"] for item in LEGACY_RECORDS}
        for item in dataset["records"]:
            with self.subTest(cycle_id=item["cycle_id"]):
                verification = item["verification"]
                self.assertTrue(verification["imported_at"])
                if item["cycle_id"] in legacy_ids:
                    self.assertIsNone(verification["first_discovered"])
                elif verification["first_discovered"]:
                    # A newly merged record may not claim discovery after it
                    # entered the dataset (imported_at is the merge date).
                    self.assertLessEqual(
                        verification["first_discovered"], verification["imported_at"]
                    )

    def test_categories_separate_the_six_kinds(self):
        dataset = json.loads(CANONICAL.read_text(encoding="utf-8"))
        present = {item["category"] for item in dataset["records"]}
        for expected in {
            "employment_internship",
            "university_research",
            "mentored_research_program",
            "educational_program",
            "competition",
            "outreach_target",
        }:
            with self.subTest(category=expected):
                self.assertIn(expected, present)
        self.assertNotIn("outreach_target", {item["category"] for item in dataset["records"] if item["availability"] != "not_applicable"})


class BuildOutputTests(unittest.TestCase):
    """Only run when a build exists; the privacy gate is also run standalone."""

    def setUp(self):
        if not DIST.exists():
            self.skipTest("dist/ not built yet")

    def test_published_dataset_has_no_personal_fields(self):
        published = json.loads((DIST / "resources" / "opportunities.json").read_text(encoding="utf-8"))
        leaks = []

        def walk(node, where="dataset"):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key in FORBIDDEN_KEYS:
                        leaks.append(f"{where}.{key}")
                    walk(value, f"{where}.{key}")
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    walk(value, f"{where}[{index}]")

        walk(published)
        self.assertEqual(leaks, [], f"personal fields published into the dataset: {leaks}")

    def test_no_synthetic_tracker_text_in_generated_output(self):
        leaks = []
        for path in DIST.rglob("*"):
            if path.is_file() and path.suffix.lower() in PUBLIC_EXT:
                text = path.read_text(encoding="utf-8", errors="replace").lower()
                if any(fragment in text for fragment in SYNTHETIC_PRIVATE_TEXT):
                    leaks.append(str(path))
        self.assertEqual(leaks, [], f"tracker text leaked into: {leaks}")

    def test_private_repository_url_is_not_published(self):
        data = json.loads(DATA_JSON.read_text(encoding="utf-8"))
        private_urls = []

        def walk(value):
            if isinstance(value, dict):
                if value.get("repository_public") is False and value.get("repo_url"):
                    private_urls.append(value["repo_url"].lower())
                for child in value.values():
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)

        walk(data)
        if not private_urls:
            self.skipTest("no private repository entry in content/data.json")

        leaks = []
        for path in DIST.rglob("*"):
            if path.is_file() and path.suffix.lower() in PUBLIC_EXT:
                text = path.read_text(encoding="utf-8", errors="replace").lower()
                if any(url in text for url in private_urls):
                    leaks.append(str(path))
        self.assertEqual(leaks, [], f"private repository URL leaked into: {leaks}")

    def test_public_identity_information_is_preserved(self):
        home = (DIST / "index.html").read_text(encoding="utf-8")
        author = json.loads(DATA_JSON.read_text(encoding="utf-8"))["meta"]["author"]
        self.assertIn(author, home)


class BuildGateTests(unittest.TestCase):
    def test_build_refuses_an_invalid_dataset(self):
        """corrupt a copy of the canonical file and confirm the validator fails it."""
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.json"
            dataset = json.loads(CANONICAL.read_text(encoding="utf-8"))
            dataset["records"][0]["cost"] = "Free; Chicago"  # the legacy free-text shape
            broken.write_text(json.dumps(dataset), encoding="utf-8")

            errors, _ = validate_file(broken)
            self.assertTrue(errors)

            result = subprocess.run(
                [sys.executable, str(TOOLS / "validate_opportunities.py"), str(broken)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0, "invalid data must exit non-zero")


if __name__ == "__main__":
    unittest.main(verbosity=2)
