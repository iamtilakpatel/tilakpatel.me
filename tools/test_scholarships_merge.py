#!/usr/bin/env python3
"""Scholarship merge engine tests.

Run with: python3 tools/test_scholarships_merge.py

Every fixture is synthetic and lives in this process: nothing here reads or
writes ``content/scholarships.json``, and no record from this file is ever
published. Canonical datasets are created in temporary directories only.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import merge_scholarships  # noqa: E402
from merge_opportunities import MergeError, _MergeLock  # noqa: E402
from scholarship_fixtures import fixture_records  # noqa: E402
from validate_scholarships import validate_dataset  # noqa: E402

CANONICAL_STAMP = "2026-12-09T00:00:00Z"
UPDATE_STAMP = "2026-12-09T12:00:00Z"


# ── fixtures ─────────────────────────────────────────────────────────────────
def record(index=0, **overrides):
    """A schema-valid record derived from the fictional test fixtures."""
    value = copy.deepcopy(fixture_records()[index])
    for key, replacement in overrides.items():
        value[key] = replacement
    return value


def verified(value, **overrides):
    value = copy.deepcopy(value)
    value["verification"].update(overrides)
    return value


def dataset(records, generated_at=CANONICAL_STAMP, kind="snapshot", cycle_focus="2026-2027"):
    return {
        "schema_version": "1.0",
        "kind": kind,
        "generated_at": generated_at,
        "cycle_focus": cycle_focus,
        "records": copy.deepcopy(records),
    }


def update(records, generated_at=UPDATE_STAMP, kind="incremental", cycle_focus="2026-2027"):
    return dataset(records, generated_at=generated_at, kind=kind, cycle_focus=cycle_focus)


def by_id(records):
    return {value["cycle_id"]: value for value in records}


class MergeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sch-merge-"))
        self.canonical_path = self.tmp / "scholarships.json"

    def tearDown(self):
        for path in sorted(self.tmp.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        self.tmp.rmdir()

    def write(self, name, payload):
        path = self.tmp / name
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return path

    def write_canonical(self, payload):
        self.canonical_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return self.canonical_path

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = merge_scholarships.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def canonical_bytes(self):
        return self.canonical_path.read_bytes()


# ── adding and preserving records ────────────────────────────────────────────
class AddingRecords(MergeCase):
    def test_empty_canonical_accepts_a_first_genuine_shaped_update(self):
        merged, summary = merge_scholarships.merge_datasets(dataset([]), update([record(0)]))
        self.assertEqual([r["cycle_id"] for r in merged["records"]], ["fixture-northstar-2027"])
        self.assertEqual(summary["added"], ["fixture-northstar-2027"])
        stored = merged["records"][0]
        self.assertEqual(stored["verification"]["imported_at"], "2026-12-09")
        self.assertIsNone(stored["verification"]["material_change"])
        self.assertEqual(stored["verification"]["first_discovered"], "2026-11-01")
        self.assertEqual(merged["kind"], "snapshot")
        self.assertEqual(merged["generated_at"], UPDATE_STAMP)

    def test_several_new_records_are_added(self):
        merged, summary = merge_scholarships.merge_datasets(
            dataset([]), update([record(0), record(1), record(4)])
        )
        self.assertEqual(len(merged["records"]), 3)
        self.assertEqual(len(summary["added"]), 3)
        self.assertEqual(summary["preserved"], [])

    def test_records_absent_from_an_update_are_preserved_verbatim(self):
        kept = record(4)
        canonical = dataset([record(0), kept])
        merged, summary = merge_scholarships.merge_datasets(
            canonical, update([record(1)])
        )
        self.assertEqual(
            summary["preserved"], sorted([record(0)["cycle_id"], kept["cycle_id"]])
        )
        self.assertEqual(by_id(merged["records"])[kept["cycle_id"]], kept)
        self.assertEqual(len(merged["records"]), 3)

    def test_a_second_cycle_of_one_scholarship_is_a_new_record(self):
        first = record(0)
        second = copy.deepcopy(first)
        second["cycle"] = "2028"
        second["cycle_id"] = first["scholarship_id"] + "-2028"
        merged, summary = merge_scholarships.merge_datasets(dataset([first]), update([second]))
        self.assertEqual(
            sorted(r["cycle_id"] for r in merged["records"]),
            ["fixture-northstar-2027", "fixture-northstar-2028"],
        )
        self.assertEqual(summary["added"], ["fixture-northstar-2028"])

    def test_a_new_record_may_not_claim_another_records_provenance(self):
        first = record(0)
        merged, _ = merge_scholarships.merge_datasets(dataset([first]), update([record(1)]))
        added = by_id(merged["records"])["fixture-riverbend-2027"]
        self.assertEqual(added["verification"]["imported_at"], "2026-12-09")
        self.assertIsNone(added["verification"]["material_change"])

    def test_record_ordering_is_deterministic(self):
        canonical = dataset([])
        forward, _ = merge_scholarships.merge_datasets(
            canonical, update([record(0), record(1), record(4)])
        )
        backward, _ = merge_scholarships.merge_datasets(
            canonical, update([record(4), record(1), record(0)])
        )
        self.assertEqual(forward, backward)
        self.assertEqual(
            [r["cycle_id"] for r in forward["records"]],
            sorted(r["cycle_id"] for r in forward["records"]),
        )


# ── updating existing records ────────────────────────────────────────────────
class UpdatingRecords(MergeCase):
    def test_a_material_change_moves_last_updated_and_records_the_change(self):
        canonical = dataset([record(0)])
        incoming = record(0)
        incoming["award"]["max_per_recipient"] = 12000
        incoming["verification"]["last_updated"] = "2026-12-05"
        merged, summary = merge_scholarships.merge_datasets(canonical, update([incoming]))
        stored = merged["records"][0]
        self.assertEqual(summary["material"], ["fixture-northstar-2027"])
        self.assertEqual(stored["award"]["max_per_recipient"], 12000)
        self.assertEqual(stored["verification"]["last_updated"], "2026-12-09")
        self.assertIn("award.max_per_recipient", stored["verification"]["material_change"])

    def test_an_update_supplied_material_change_summary_is_kept(self):
        canonical = dataset([record(0)])
        incoming = record(0)
        incoming["application"]["deadline"] = "2027-06-20"
        incoming["verification"]["last_updated"] = "2026-12-06"
        incoming["verification"]["material_change"] = "Deadline extended to 20 June."
        merged, _ = merge_scholarships.merge_datasets(canonical, update([incoming]))
        self.assertEqual(
            merged["records"][0]["verification"]["material_change"],
            "Deadline extended to 20 June.",
        )

    def test_a_url_change_is_material_without_changing_identity(self):
        canonical = dataset([record(0)])
        incoming = record(0)
        incoming["official_url"] = "https://example.org/new-site"
        incoming["sources"] = ["https://example.org/new-site"]
        incoming["verification"]["last_updated"] = "2026-12-07"
        merged, summary = merge_scholarships.merge_datasets(canonical, update([incoming]))
        self.assertEqual(len(merged["records"]), 1)
        self.assertEqual(merged["records"][0]["cycle_id"], "fixture-northstar-2027")
        self.assertEqual(merged["records"][0]["official_url"], "https://example.org/new-site")
        self.assertEqual(summary["material"], ["fixture-northstar-2027"])

    def test_routine_reverification_moves_no_material_provenance(self):
        canonical = dataset([record(0)])
        before = canonical["records"][0]["verification"]
        incoming = record(0)
        incoming["verification"]["last_verified"] = "2026-12-08"
        incoming["verification"]["status"] = "verified"
        merged, summary = merge_scholarships.merge_datasets(canonical, update([incoming]))
        after = merged["records"][0]["verification"]
        self.assertEqual(summary["reverified"], ["fixture-northstar-2027"])
        self.assertEqual(after["last_updated"], before["last_updated"])
        self.assertEqual(after["material_change"], before["material_change"])
        self.assertEqual(after["last_verified"], "2026-12-08")

    def test_first_discovered_and_imported_at_are_never_rewritten(self):
        canonical = dataset([record(0)])
        original = canonical["records"][0]["verification"]
        incoming = record(0)
        incoming["verification"]["first_discovered"] = "2020-01-01"
        incoming["verification"]["imported_at"] = "2026-12-09"
        incoming["verification"]["last_verified"] = "2026-12-08"
        merged, _ = merge_scholarships.merge_datasets(canonical, update([incoming]))
        stored = merged["records"][0]["verification"]
        self.assertEqual(stored["first_discovered"], original["first_discovered"])
        self.assertEqual(stored["imported_at"], original["imported_at"])

    def test_unknown_financial_values_merge_without_becoming_numbers(self):
        unknown = record(6)
        unknown["award"]["basis"] = "unknown"
        unknown["award"]["disbursement_timing"] = "unknown"
        canonical = dataset([unknown])
        incoming = record(6)
        incoming["award"]["basis"] = "unknown"
        incoming["award"]["disbursement_timing"] = "unknown"
        incoming["summary"] = "Still no published amount."
        incoming["verification"]["last_updated"] = "2026-12-06"
        merged, _ = merge_scholarships.merge_datasets(canonical, update([incoming]))
        award = merged["records"][0]["award"]
        self.assertIsNone(award["currency"])
        self.assertIsNone(award["min_per_recipient"])
        self.assertIsNone(award["max_per_recipient"])
        self.assertEqual(award["basis"], "unknown")

    def test_a_renewable_deferred_award_keeps_both_terms_independent(self):
        canonical = dataset([record(0)])
        incoming = record(0)
        incoming["award"]["annual_renewal_amount"] = 6000
        incoming["verification"]["last_updated"] = "2026-12-06"
        merged, _ = merge_scholarships.merge_datasets(canonical, update([incoming]))
        award = merged["records"][0]["award"]
        self.assertEqual(award["basis"], "renewable")
        self.assertEqual(award["disbursement_timing"], "deferred")
        self.assertEqual(award["annual_renewal_amount"], 6000)

    def test_cycle_focus_moves_only_when_the_update_states_one(self):
        canonical = dataset([record(0)], cycle_focus="2026-2027")
        merged, _ = merge_scholarships.merge_datasets(canonical, update([record(1)]))
        self.assertEqual(merged["cycle_focus"], "2026-2027")
        merged, _ = merge_scholarships.merge_datasets(
            canonical, update([record(1)], cycle_focus="2027-2028")
        )
        self.assertEqual(merged["cycle_focus"], "2027-2028")


# ── freshness, staleness and conflicts ───────────────────────────────────────
class Freshness(MergeCase):
    def test_a_stale_envelope_is_rejected(self):
        canonical = dataset([record(0)], generated_at="2026-12-09T00:00:00Z")
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(
                canonical, update([record(1)], generated_at="2026-12-01T00:00:00Z")
            )
        self.assertIn("stale", str(caught.exception))

    def test_a_stale_record_is_kept_and_reported_not_applied(self):
        canonical = dataset([record(0)])
        incoming = record(0)
        incoming["title"] = "An older, different title"
        incoming["verification"]["last_updated"] = "2026-11-01"
        merged, summary = merge_scholarships.merge_datasets(canonical, update([incoming]))
        self.assertEqual(summary["stale"], ["fixture-northstar-2027"])
        self.assertEqual(merged["records"][0]["title"], canonical["records"][0]["title"])
        self.assertFalse(merge_scholarships.dataset_changed(canonical, merged))
        self.assertEqual(merge_scholarships.classify(summary), "stale")

    def test_an_older_verification_does_not_replace_a_newer_one(self):
        canonical = dataset([record(0)])
        incoming = record(0)
        incoming["verification"]["last_verified"] = "2026-01-01"
        incoming["verification"]["status"] = "reported"
        merged, summary = merge_scholarships.merge_datasets(canonical, update([incoming]))
        self.assertEqual(summary["stale"], ["fixture-northstar-2027"])
        self.assertEqual(
            merged["records"][0]["verification"]["last_verified"],
            canonical["records"][0]["verification"]["last_verified"],
        )

    def test_equal_record_freshness_with_different_content_is_a_conflict(self):
        canonical = dataset([record(0)], generated_at=CANONICAL_STAMP)
        incoming = record(0)
        incoming["title"] = "A conflicting title"
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(
                canonical, update([incoming], generated_at=CANONICAL_STAMP)
            )
        self.assertIn("equal record freshness", str(caught.exception))

    def test_equal_verification_freshness_with_different_data_is_a_conflict(self):
        canonical = dataset([record(0)], generated_at=CANONICAL_STAMP)
        incoming = record(0)
        incoming["verification"]["status"] = "reported"
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(
                canonical, update([incoming], generated_at=CANONICAL_STAMP)
            )
        self.assertIn("equal record freshness", str(caught.exception))

    def test_an_identical_replay_is_a_no_op(self):
        canonical = dataset([record(0)])
        merged, summary = merge_scholarships.merge_datasets(
            canonical, update([record(0)], generated_at=CANONICAL_STAMP)
        )
        self.assertEqual(summary["unchanged"], ["fixture-northstar-2027"])
        self.assertFalse(merge_scholarships.dataset_changed(canonical, merged))
        self.assertEqual(merge_scholarships.classify(summary), "no_change")

    def test_replaying_an_applied_update_is_a_no_op_without_its_provenance(self):
        canonical = dataset([])
        applied, _ = merge_scholarships.merge_datasets(canonical, update([record(1)]))
        # The submission carries its own imported_at, which the merge rewrote on
        # first import. The replay is still the same revision, not a stale one.
        final, summary = merge_scholarships.merge_datasets(applied, update([record(1)]))
        self.assertEqual(summary["unchanged"], ["fixture-riverbend-2027"])
        self.assertEqual(summary["stale"], [])
        self.assertFalse(merge_scholarships.dataset_changed(applied, final))

    def test_a_mixed_update_applies_newer_records_and_skips_stale_ones(self):
        canonical = dataset([record(0), record(1)])
        stale = record(0)
        stale["title"] = "Older title"
        stale["verification"]["last_updated"] = "2026-11-01"
        fresh = record(1)
        fresh["award"]["max_per_recipient"] = 1600
        fresh["verification"]["last_updated"] = "2026-12-08"
        merged, summary = merge_scholarships.merge_datasets(canonical, update([stale, fresh]))
        self.assertEqual(summary["material"], ["fixture-riverbend-2027"])
        self.assertEqual(summary["stale"], ["fixture-northstar-2027"])
        self.assertEqual(merge_scholarships.classify(summary), "updated")


# ── identity and input rejection ─────────────────────────────────────────────
class Identity(MergeCase):
    def test_duplicate_cycle_ids_in_an_update_are_rejected(self):
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([]), update([record(0), record(0)]))
        self.assertIn("duplicate cycle_id", str(caught.exception))

    def test_a_cycle_id_that_disagrees_with_its_cycle_is_rejected(self):
        incoming = record(0)
        incoming["cycle"] = "2028"
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([]), update([incoming]))
        self.assertIn("should end with", str(caught.exception))

    def test_a_cycle_id_that_disagrees_with_its_scholarship_id_is_rejected(self):
        incoming = record(0)
        incoming["scholarship_id"] = "fixture-elsewhere"
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([]), update([incoming]))
        self.assertIn("should start with the scholarship_id", str(caught.exception))

    def test_a_personal_key_is_rejected(self):
        incoming = record(0)
        incoming["award_received"] = {"amount": 500, "currency": "USD"}
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([]), update([incoming]))
        self.assertIn("personal profile or tracker data", str(caught.exception))

    def test_an_engineering_dataset_is_rejected(self):
        engineering = {
            "schema_version": "1.0",
            "kind": "incremental",
            "generated_at": UPDATE_STAMP,
            "cycle_focus": "2026-2027",
            "records": [
                {
                    "program_id": "nasa-challenge-2027",
                    "cycle_id": "nasa-challenge-2027",
                    "title": "NASA Challenge",
                }
            ],
        }
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([]), engineering)
        self.assertIn("update is not valid", str(caught.exception))

    def test_a_personal_backup_is_rejected(self):
        backup = {
            "kind": "personal_backup",
            "schema_version": "2.0",
            "exported_at": UPDATE_STAMP,
            "personal": {},
            "scholarships": {},
        }
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([]), backup)
        self.assertIn("update is not valid", str(caught.exception))

    def test_an_invalid_canonical_dataset_is_never_merged(self):
        broken = dataset([record(0)])
        broken["records"][0]["category"] = "not_a_category"
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(broken, update([record(1)]))
        self.assertIn("canonical dataset is not valid", str(caught.exception))

    def test_an_empty_update_is_rejected(self):
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([record(0)]), update([], kind="snapshot"))
        self.assertIn("contains no records", str(caught.exception))

    def test_an_empty_incremental_update_is_rejected_by_the_validator(self):
        with self.assertRaises(MergeError) as caught:
            merge_scholarships.merge_datasets(dataset([record(0)]), update([]))
        self.assertIn("at least one record", str(caught.exception))

    def test_the_merged_output_is_always_valid(self):
        merged, _ = merge_scholarships.merge_datasets(dataset([]), update(fixture_records()))
        errors, _warnings = validate_dataset(merged)
        self.assertEqual(errors, [])


# ── CLI, atomicity, concurrency ──────────────────────────────────────────────
class CommandLine(MergeCase):
    def test_a_dry_run_writes_nothing(self):
        self.write_canonical(dataset([]))
        before = self.canonical_bytes()
        update_path = self.write("update.json", update([record(0)]))
        code, out, _err = self.run_cli("--update", str(update_path), "--canonical", str(self.canonical_path), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("dry run", out)
        self.assertEqual(self.canonical_bytes(), before)

    def test_a_merge_replaces_the_canonical_file_atomically(self):
        self.write_canonical(dataset([]))
        update_path = self.write("update.json", update([record(0), record(1)]))
        code, out, _err = self.run_cli("--update", str(update_path), "--canonical", str(self.canonical_path))
        self.assertEqual(code, 0)
        self.assertIn("merged into", out)
        written = json.loads(self.canonical_path.read_text(encoding="utf-8"))
        self.assertEqual(len(written["records"]), 2)
        self.assertEqual(written["records"], sorted(written["records"], key=lambda r: r["cycle_id"]))
        self.assertEqual(list(self.tmp.glob(".scholarships-*")), [])

    def test_out_writes_elsewhere_and_leaves_the_canonical_untouched(self):
        self.write_canonical(dataset([]))
        before = self.canonical_bytes()
        update_path = self.write("update.json", update([record(0)]))
        out_path = self.tmp / "merged.json"
        code, _out, _err = self.run_cli(
            "--update", str(update_path), "--canonical", str(self.canonical_path), "--out", str(out_path)
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.canonical_bytes(), before)
        self.assertEqual(len(json.loads(out_path.read_text(encoding="utf-8"))["records"]), 1)

    def test_an_identical_replay_writes_nothing(self):
        self.write_canonical(dataset([record(0)]))
        before = self.canonical_bytes()
        update_path = self.write("update.json", update([record(0)], generated_at=CANONICAL_STAMP))
        code, out, _err = self.run_cli("--update", str(update_path), "--canonical", str(self.canonical_path))
        self.assertEqual(code, 0)
        self.assertIn("no change", out)
        self.assertEqual(self.canonical_bytes(), before)

    def test_a_rejected_update_leaves_the_canonical_byte_identical(self):
        self.write_canonical(dataset([record(0)]))
        before = self.canonical_bytes()
        broken = self.write("update.json", update([record(0)]))
        broken.write_text("{ not json", encoding="utf-8")
        code, _out, err = self.run_cli("--update", str(broken), "--canonical", str(self.canonical_path))
        self.assertEqual(code, 2)
        self.assertIn("invalid JSON", err)
        self.assertEqual(self.canonical_bytes(), before)

    def test_a_stale_envelope_leaves_the_canonical_byte_identical(self):
        self.write_canonical(dataset([record(0)]))
        before = self.canonical_bytes()
        update_path = self.write("update.json", update([record(1)], generated_at="2026-12-01T00:00:00Z"))
        code, _out, err = self.run_cli("--update", str(update_path), "--canonical", str(self.canonical_path))
        self.assertEqual(code, 2)
        self.assertIn("stale", err)
        self.assertEqual(self.canonical_bytes(), before)

    def test_an_oversized_update_is_rejected_before_parsing(self):
        self.write_canonical(dataset([]))
        before = self.canonical_bytes()
        padded = update([record(0)])
        padded["records"][0]["summary"] = "x" * 1_100_000
        update_path = self.write("update.json", padded)
        code, _out, err = self.run_cli("--update", str(update_path), "--canonical", str(self.canonical_path))
        self.assertEqual(code, 2)
        self.assertIn("accepted maximum", err)
        self.assertEqual(self.canonical_bytes(), before)

    def test_a_json_summary_is_machine_readable(self):
        self.write_canonical(dataset([]))
        update_path = self.write("update.json", update([record(0)]))
        code, out, _err = self.run_cli(
            "--update", str(update_path), "--canonical", str(self.canonical_path), "--json"
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["outcome"], "updated")
        self.assertTrue(payload["changed"])
        self.assertEqual(payload["canonical"], str(self.canonical_path))
        self.assertEqual(payload["counts"]["added"], 1)
        self.assertEqual(payload["counts"]["records_before"], 0)
        self.assertEqual(payload["counts"]["records_after"], 1)
        self.assertEqual(payload["ids"]["added"], ["fixture-northstar-2027"])

    def test_a_rejected_json_run_still_reports_an_outcome(self):
        self.write_canonical(dataset([]))
        update_path = self.write("update.json", {
            "schema_version": "1.0",
            "kind": "snapshot",
            "generated_at": UPDATE_STAMP,
            "cycle_focus": "2026-2027",
            "records": [],
        })
        code, out, _err = self.run_cli(
            "--update", str(update_path), "--canonical", str(self.canonical_path), "--json"
        )
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["outcome"], "rejected")

    def test_replaying_an_applied_update_does_not_touch_the_file(self):
        self.write_canonical(dataset([]))
        update_path = self.write("update.json", update([record(0)]))
        first, _out, _err = self.run_cli(
            "--update", str(update_path), "--canonical", str(self.canonical_path)
        )
        self.assertEqual(first, 0)
        merged_bytes = self.canonical_bytes()
        replay, out, _err = self.run_cli(
            "--update", str(update_path), "--canonical", str(self.canonical_path)
        )
        self.assertEqual(replay, 0)
        self.assertIn("no change", out)
        self.assertEqual(self.canonical_bytes(), merged_bytes)

    def test_a_failed_atomic_replace_leaves_the_canonical_untouched(self):
        self.write_canonical(dataset([]))
        before = self.canonical_bytes()
        update_path = self.write("update.json", update([record(0)]))
        with mock.patch(
            "merge_scholarships.os.replace", side_effect=OSError("disk full")
        ):
            code, _out, err = self.run_cli(
                "--update", str(update_path), "--canonical", str(self.canonical_path)
            )
        self.assertEqual(code, 2)
        self.assertIn("cannot write", err)
        self.assertEqual(self.canonical_bytes(), before)
        self.assertEqual(list(self.tmp.glob(".scholarships-*")), [])

    def test_a_second_merge_is_serialized_by_the_lock(self):
        self.write_canonical(dataset([]))
        before = self.canonical_bytes()
        update_path = self.write("update.json", update([record(0)]))
        with _MergeLock(self.canonical_path, 5.0):
            code, _out, err = self.run_cli(
                "--update",
                str(update_path),
                "--canonical",
                str(self.canonical_path),
                "--lock-timeout",
                "0.05",
            )
        self.assertEqual(code, 2)
        self.assertIn("another merge is holding", err)
        self.assertEqual(self.canonical_bytes(), before)

    def test_locking_does_not_depend_on_the_output_path(self):
        self.write_canonical(dataset([]))
        update_path = self.write("update.json", update([record(0)]))
        out_path = self.tmp / "merged.json"
        with _MergeLock(out_path, 5.0):
            code, _out, err = self.run_cli(
                "--update",
                str(update_path),
                "--canonical",
                str(self.canonical_path),
                "--out",
                str(out_path),
                "--lock-timeout",
                "0.05",
            )
        self.assertEqual(code, 2)
        self.assertIn("another merge is holding", err)
        self.assertFalse(out_path.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
