#!/usr/bin/env python3
"""Data-layer tests for the Student Resources Hub scholarship dataset.

Run:  python3 tools/test_scholarships.py
  or: python3 -m unittest discover -s tools -p 'test_scholarships.py'

Every test builds its own synthetic fixture in memory or in a temp directory.
No test invents a real scholarship and no fixture carries personal data. The
canonical dataset may hold zero, one or many legitimate records, so it is asserted
against invariants — schema, identity, cycles, provenance, privacy and the absence
of synthetic rows — never against permanent emptiness or a fixed record count. The
empty state is proved with an explicitly empty fixture instead.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

from scholarship_fixtures import empty_dataset, fixture_dataset, fixture_records  # noqa: E402
from validate_scholarships import (  # noqa: E402
    FORBIDDEN_KEYS,
    load_schema,
    schema_enums,
    validate_dataset,
    validate_file,
)

CANONICAL = ROOT / "content" / "scholarships.json"
ENGINEERING_CANONICAL = ROOT / "content" / "opportunities.json"
SCHEMA = ROOT / "schemas" / "scholarships.schema.json"

SOURCE_URL = "https://example.org/scholarship"

# Synthetic personal text. No real student note belongs in a committed fixture.
SYNTHETIC_PRIVATE_TEXT = [
    "synthetic note 4f8c1: check the recommender deadline",
    "synthetic reminder 9b2d7: ask about the renewal form",
]


def record(scholarship_id="demo-scholarship", cycle="2027", **overrides):
    """A minimal but complete, schema-valid synthetic record."""
    base = {
        "scholarship_id": scholarship_id,
        "cycle_id": f"{scholarship_id}-{cycle}",
        "cycle": cycle,
        "title": "Demo Scholarship",
        "organization": "Demo Foundation",
        "category": "academic_merit",
        "disciplines": ["any_field"],
        "summary": "A synthetic record used only by the test suite.",
        "tags": ["synthetic"],
        "official_url": SOURCE_URL,
        "application_url": None,
        "sources": [SOURCE_URL],
        "award": {
            "currency": "USD",
            "min_per_recipient": 1000,
            "max_per_recipient": 5000,
            "recipients": 20,
            "total_program_funding": None,
            "basis": "one_time",
            "annual_renewal_amount": None,
            "renewal_years": None,
            "max_lifetime_amount": None,
            "renewal_requirements": None,
            "permitted_uses": ["tuition"],
            "disbursement_timing": "immediate",
            "disbursement_restrictions": None,
        },
        "costs": {"currency": None, "application_fee": None, "other_costs": None, "notes": None},
        "eligibility": {
            "status": "stated",
            "min_age": None,
            "max_age": None,
            "age_reference": "unknown",
            "age_rule": None,
            "min_grade": 9,
            "max_grade": 12,
            "graduation_years": [],
            "gpa_requirement": {"min": None, "scale": None, "notes": None},
            "coursework": [],
            "residency": {"requirement": "any", "states": [], "countries": [], "notes": None},
            "citizenship": {"requirement": "any", "notes": None},
            "financial_need": {"required": None, "notes": None},
            "membership": {"required": None, "notes": None},
            "nomination": {"required": None, "notes": None},
            "academic_interests": [],
            "other": [],
            "exceptions": [],
            "notes": None,
        },
        "application": {
            "availability": "open_reported",
            "opens": None,
            "deadline": None,
            "deadline_time": None,
            "deadline_timezone": None,
            "deadline_confidence": "unknown",
            "rolling": False,
            "rounds": [],
            "process": None,
            "requirements": {"mandatory": [], "optional": []},
            "essays": [],
            "recommendations": {"count": None, "notes": None},
            "transcript": {"required": None, "notes": None},
            "portfolio": {"required": None, "notes": None},
            "interviews": {"required": None, "notes": None},
            "selection_criteria": [],
            "notes": None,
        },
        "verification": {
            "status": "unverified",
            "first_discovered": None,
            "imported_at": "2026-12-09",
            "last_verified": None,
            "last_updated": "2026-12-09",
            "material_change": None,
        },
        "relevance": {"level": "high", "rationale": "Synthetic rationale for the test suite."},
    }
    base.update(overrides)
    return base


def envelope(records, generated_at="2026-12-09T00:00:00Z", kind="snapshot", cycle_focus="2026-2027"):
    return {
        "schema_version": "1.0",
        "kind": kind,
        "generated_at": generated_at,
        "cycle_focus": cycle_focus,
        "records": records,
    }


def errors_for(dataset, schema=None):
    errors, _ = validate_dataset(dataset, schema=schema)
    return errors


class EmptyDatasetTests(unittest.TestCase):
    """A valid empty canonical snapshot; an empty incremental update is invalid."""

    def test_empty_snapshot_is_valid(self):
        self.assertEqual(errors_for(envelope([])), [])

    def test_empty_snapshot_warns_but_does_not_fail(self):
        errors, warnings = validate_dataset(envelope([]))
        self.assertEqual(errors, [])
        self.assertTrue(any("empty state" in warning for warning in warnings))

    def test_empty_incremental_update_is_rejected(self):
        errors = errors_for(envelope([], kind="incremental"))
        self.assertTrue(any("incremental" in error for error in errors))

    def test_wrong_schema_version_is_rejected(self):
        dataset = envelope([])
        dataset["schema_version"] = "2.0"
        self.assertTrue(any("schema_version" in error for error in errors_for(dataset)))

    def test_unknown_envelope_field_is_rejected(self):
        dataset = envelope([])
        dataset["notes"] = "not an envelope field"
        self.assertTrue(any("unknown field" in error for error in errors_for(dataset)))


class ValidRecordTests(unittest.TestCase):
    def test_complete_record_is_valid(self):
        self.assertEqual(errors_for(envelope([record()])), [])

    def test_fully_unknown_record_is_valid(self):
        """Unknown is a first-class value, not a reason to invent something."""
        unknown = record(
            official_url=None,
            sources=[],
            award={
                "currency": None,
                "min_per_recipient": None,
                "max_per_recipient": None,
                "recipients": None,
                "total_program_funding": None,
                "basis": "unknown",
                "annual_renewal_amount": None,
                "renewal_years": None,
                "max_lifetime_amount": None,
                "renewal_requirements": None,
                "permitted_uses": [],
                "disbursement_timing": "unknown",
                "disbursement_restrictions": None,
            },
        )
        unknown["eligibility"]["status"] = "unknown"
        unknown["eligibility"]["min_grade"] = None
        unknown["eligibility"]["max_grade"] = None
        unknown["application"]["availability"] = "unknown"
        self.assertEqual(errors_for(envelope([unknown])), [])

    def test_multiple_cycles_of_one_scholarship_are_valid(self):
        dataset = envelope(
            [
                record(cycle="2027"),
                record(cycle="2028"),
                record(cycle="2029"),
            ]
        )
        self.assertEqual(errors_for(dataset), [])

    def test_historical_closed_cycle_is_preserved(self):
        historical = record(cycle="2026")
        historical["application"]["availability"] = "closed"
        self.assertEqual(errors_for(envelope([historical])), [])

    def test_a_renewable_award_is_valid(self):
        renewable = record()
        renewable["award"].update(
            {
                "basis": "renewable",
                "annual_renewal_amount": 5000,
                "renewal_years": 4,
                "max_lifetime_amount": 20000,
                "renewal_requirements": "Maintain a published minimum GPA.",
            }
        )
        self.assertEqual(errors_for(envelope([renewable])), [])


class IdentityTests(unittest.TestCase):
    def test_duplicate_cycle_id_is_rejected(self):
        dataset = envelope([record(), record()])
        self.assertTrue(any("duplicate cycle_id" in error for error in errors_for(dataset)))

    def test_malformed_identifier_is_rejected(self):
        for bad in ["Demo Scholarship-2027", "demo_scholarship-2027", "demo--2027"]:
            with self.subTest(value=bad):
                broken = record()
                broken["cycle_id"] = bad
                self.assertTrue(errors_for(envelope([broken])))

    def test_cycle_id_must_start_with_the_scholarship_id(self):
        broken = record()
        broken["cycle_id"] = "other-scholarship-2027"
        self.assertTrue(any("scholarship_id" in error for error in errors_for(envelope([broken]))))

    def test_cycle_id_must_match_its_cycle(self):
        broken = record(cycle="2028")
        broken["cycle_id"] = "demo-scholarship-2027"
        self.assertTrue(any("cycle_id" in error for error in errors_for(envelope([broken]))))

    def test_cycle_must_be_a_year_or_ongoing(self):
        broken = record()
        broken["cycle"] = "next year"
        self.assertTrue(any("cycle" in error for error in errors_for(envelope([broken]))))

    def test_two_scholarships_may_share_an_official_url(self):
        dataset = envelope(
            [
                record(scholarship_id="alpha"),
                record(scholarship_id="beta"),
            ]
        )
        self.assertEqual(errors_for(dataset), [])

    def test_a_url_change_is_not_an_identity_change(self):
        moved = record()
        moved["official_url"] = "https://example.org/moved"
        self.assertEqual(errors_for(envelope([moved])), [])


class FieldAndEnumTests(unittest.TestCase):
    def test_unknown_record_field_is_rejected(self):
        broken = record()
        broken["award_summary_text"] = "free money"
        self.assertTrue(any("unknown field" in error for error in errors_for(envelope([broken]))))

    def test_unsupported_enum_value_is_rejected(self):
        for key, value in [
            ("category", "miscellaneous"),
            ("availability", "apply_now"),
        ]:
            with self.subTest(key=key):
                broken = record()
                if key == "availability":
                    broken["application"]["availability"] = value
                else:
                    broken[key] = value
                self.assertTrue(errors_for(envelope([broken])))

    def test_unsupported_discipline_is_rejected(self):
        broken = record(disciplines=["underwater_basket_weaving"])
        self.assertTrue(any("discipline" in error for error in errors_for(envelope([broken]))))

    def test_missing_required_field_is_rejected(self):
        broken = record()
        del broken["award"]
        self.assertTrue(any("missing required field" in error for error in errors_for(envelope([broken]))))

    def test_enums_come_from_the_schema(self):
        schema = load_schema()
        enums = schema_enums(schema)
        self.assertEqual(enums["category"], set(schema["$defs"]["category"]["enum"]))

        # Drift check: a category added to the schema (and nowhere else) is
        # accepted because the validator reads the schema, not a private list.
        drifted = json.loads(json.dumps(schema))
        drifted["$defs"]["category"]["enum"].append("synthetic_test_category")
        changed = record(category="synthetic_test_category")
        self.assertTrue(errors_for(envelope([changed]), schema=drifted) == [])
        self.assertTrue(errors_for(envelope([changed]), schema=schema))

    def test_disbursement_timing_enum_comes_from_the_schema(self):
        schema = load_schema()
        drifted = json.loads(json.dumps(schema))
        drifted["$defs"]["disbursement_timing"]["enum"].append("synthetic_timing")
        changed = record()
        changed["award"]["disbursement_timing"] = "synthetic_timing"
        self.assertEqual(errors_for(envelope([changed]), schema=drifted), [])
        self.assertTrue(errors_for(envelope([changed]), schema=schema))


class AwardTests(unittest.TestCase):
    def test_minimum_above_maximum_is_rejected(self):
        broken = record()
        broken["award"]["min_per_recipient"] = 6000
        self.assertTrue(any("min_per_recipient" in error for error in errors_for(envelope([broken]))))

    def test_negative_amount_is_rejected(self):
        broken = record()
        broken["award"]["max_per_recipient"] = -1
        self.assertTrue(any("non-negative" in error for error in errors_for(envelope([broken]))))

    def test_negative_recipient_count_is_rejected(self):
        broken = record()
        broken["award"]["recipients"] = -3
        self.assertTrue(any("recipients" in error for error in errors_for(envelope([broken]))))

    def test_an_amount_without_a_currency_is_rejected(self):
        broken = record()
        broken["award"]["currency"] = None
        self.assertTrue(any("currency" in error for error in errors_for(envelope([broken]))))

    def test_invalid_currency_is_rejected(self):
        for bad in ["usd", "US", "USDD"]:
            with self.subTest(value=bad):
                broken = record()
                broken["award"]["currency"] = bad
                self.assertTrue(errors_for(envelope([broken])))

    def test_one_time_award_cannot_carry_renewal_terms(self):
        broken = record()
        broken["award"]["renewal_years"] = 4
        self.assertTrue(any("renewal" in error for error in errors_for(envelope([broken]))))

    def test_deferred_funding_is_not_an_award_basis(self):
        """Deferred payment is a disbursement timing, not an award recurrence."""
        broken = record()
        broken["award"]["basis"] = "deferred_funding"
        self.assertTrue(any("basis" in error for error in errors_for(envelope([broken]))))

    def test_renewable_award_with_deferred_disbursement_is_valid(self):
        """Renewal and deferral are independent: an award may repeat and pay later."""
        combined = record()
        combined["award"].update(
            {
                "basis": "renewable",
                "annual_renewal_amount": 4000,
                "renewal_years": 4,
                "max_lifetime_amount": 16000,
                "renewal_requirements": "Maintain full-time enrollment.",
                "disbursement_timing": "deferred",
                "disbursement_restrictions": "Held for college enrollment.",
                "permitted_uses": ["tuition", "books"],
            }
        )
        self.assertEqual(errors_for(envelope([combined])), [])

    def test_one_time_award_with_deferred_disbursement_is_valid(self):
        one_off = record()
        one_off["award"].update({"basis": "one_time", "disbursement_timing": "deferred"})
        self.assertEqual(errors_for(envelope([one_off])), [])

    def test_unknown_basis_cannot_carry_renewal_terms(self):
        broken = record()
        broken["award"]["basis"] = "unknown"
        broken["award"]["renewal_years"] = 2
        self.assertTrue(any("renewal" in error for error in errors_for(envelope([broken]))))

    def test_unknown_disbursement_timing_is_rejected(self):
        broken = record()
        broken["award"]["disbursement_timing"] = "sometime"
        self.assertTrue(
            any("disbursement_timing" in error for error in errors_for(envelope([broken])))
        )

    def test_disbursement_timing_is_required(self):
        broken = record()
        del broken["award"]["disbursement_timing"]
        self.assertTrue(
            any("missing required field" in error for error in errors_for(envelope([broken])))
        )

    def test_disbursement_timing_is_independent_of_renewal_years(self):
        """Every timing value can coexist with a renewable basis."""
        for timing in ["immediate", "deferred", "reimbursement", "mixed", "unknown"]:
            with self.subTest(timing=timing):
                renewable = record()
                renewable["award"].update(
                    {
                        "basis": "renewable",
                        "annual_renewal_amount": 1000,
                        "renewal_years": 2,
                        "disbursement_timing": timing,
                    }
                )
                self.assertEqual(errors_for(envelope([renewable])), [])

    def test_renewal_duration_out_of_range_is_rejected(self):
        broken = record()
        broken["award"]["basis"] = "renewable"
        broken["award"]["renewal_years"] = 25
        self.assertTrue(any("renewal_years" in error for error in errors_for(envelope([broken]))))

    def test_lifetime_award_below_a_single_year_is_contradictory(self):
        broken = record()
        broken["award"]["basis"] = "renewable"
        broken["award"]["annual_renewal_amount"] = 5000
        broken["award"]["max_lifetime_amount"] = 2000
        self.assertTrue(any("max_lifetime_amount" in error for error in errors_for(envelope([broken]))))

    def test_application_fee_requires_a_cost_currency(self):
        broken = record()
        broken["costs"]["application_fee"] = 25
        self.assertTrue(any("currency" in error for error in errors_for(envelope([broken]))))

    def test_negative_application_fee_is_rejected(self):
        broken = record()
        broken["costs"]["currency"] = "USD"
        broken["costs"]["application_fee"] = -5
        self.assertTrue(any("non-negative" in error for error in errors_for(envelope([broken]))))

    def test_free_application_is_valid(self):
        free = record()
        free["costs"]["currency"] = "USD"
        free["costs"]["application_fee"] = 0
        self.assertEqual(errors_for(envelope([free])), [])


class AvailabilityTests(unittest.TestCase):
    """Availability describes the application cycle, never a student's eligibility."""

    def test_future_eligibility_is_not_an_availability_value(self):
        self.assertNotIn("future_eligibility", schema_enums(load_schema())["availability"])

    def test_a_stored_future_eligibility_value_is_rejected(self):
        broken = record()
        broken["application"]["availability"] = "future_eligibility"
        self.assertTrue(any("availability" in error for error in errors_for(envelope([broken]))))

    def test_apply_now_is_not_a_canonical_availability_value(self):
        """'Apply now' is computed by the page, never stored in the dataset."""
        self.assertNotIn("apply_now", schema_enums(load_schema())["availability"])
        broken = record()
        broken["application"]["availability"] = "apply_now"
        self.assertTrue(any("availability" in error for error in errors_for(envelope([broken]))))

    def test_open_verified_and_expected_are_accepted(self):
        for value in ["open_verified", "expected"]:
            with self.subTest(value=value):
                valid = record()
                valid["application"]["availability"] = value
                self.assertEqual(errors_for(envelope([valid])), [])

    def test_a_senior_only_open_scholarship_stays_open(self):
        senior_only = record()
        senior_only["eligibility"].update({"min_grade": 12, "max_grade": 12})
        senior_only["application"]["availability"] = "open_verified"
        self.assertEqual(errors_for(envelope([senior_only])), [])
        self.assertEqual(senior_only["application"]["availability"], "open_verified")

    def test_an_age_restricted_open_programme_is_still_valid(self):
        restricted = record()
        restricted["eligibility"].update({"min_age": 16, "max_age": 18})
        self.assertEqual(errors_for(envelope([restricted])), [])

    def test_every_remaining_availability_value_is_accepted(self):
        for value in [
            "open_verified",
            "open_reported",
            "expected",
            "conditional",
            "rolling",
            "closed",
            "unknown",
            "watch",
        ]:
            with self.subTest(value=value):
                open_record = record()
                open_record["application"]["availability"] = value
                self.assertEqual(errors_for(envelope([open_record])), [])


class EligibilityTests(unittest.TestCase):
    def test_gpa_requirement_is_a_legitimate_published_fact(self):
        stated = record()
        stated["eligibility"]["gpa_requirement"] = {
            "min": 3.5,
            "scale": 4.0,
            "notes": "Weighted GPA accepted.",
        }
        self.assertEqual(errors_for(envelope([stated])), [])

    def test_citizenship_and_need_requirements_are_legitimate(self):
        stated = record()
        stated["eligibility"]["citizenship"] = {
            "requirement": "us_citizen",
            "notes": "Proof of citizenship required at application.",
        }
        stated["eligibility"]["financial_need"] = {
            "required": True,
            "notes": "FAFSA or equivalent documentation required.",
        }
        self.assertEqual(errors_for(envelope([stated])), [])

    def test_gpa_minimum_without_a_scale_is_rejected(self):
        broken = record()
        broken["eligibility"]["gpa_requirement"] = {"min": 3.5, "scale": None, "notes": None}
        self.assertTrue(any("scale" in error for error in errors_for(envelope([broken]))))

    def test_gpa_minimum_above_its_scale_is_rejected(self):
        broken = record()
        broken["eligibility"]["gpa_requirement"] = {"min": 4.5, "scale": 4.0, "notes": None}
        self.assertTrue(any("scale" in error for error in errors_for(envelope([broken]))))

    def test_inverted_grade_range_is_rejected(self):
        broken = record()
        broken["eligibility"]["min_grade"] = 12
        broken["eligibility"]["max_grade"] = 9
        self.assertTrue(any("min_grade" in error for error in errors_for(envelope([broken]))))

    def test_out_of_range_grade_is_rejected(self):
        broken = record()
        broken["eligibility"]["min_grade"] = 4
        self.assertTrue(any("grade" in error for error in errors_for(envelope([broken]))))

    def test_inverted_age_range_is_rejected(self):
        broken = record()
        broken["eligibility"]["min_age"] = 18
        broken["eligibility"]["max_age"] = 16
        self.assertTrue(any("min_age" in error for error in errors_for(envelope([broken]))))

    def test_out_of_range_age_is_rejected(self):
        broken = record()
        broken["eligibility"]["max_age"] = 120
        self.assertTrue(any("max_age" in error for error in errors_for(envelope([broken]))))

    def test_graduation_years_must_be_valid_and_unique(self):
        for years in [[1999], [2027, 2027], ["2027"]]:
            with self.subTest(years=years):
                broken = record()
                broken["eligibility"]["graduation_years"] = years
                self.assertTrue(errors_for(envelope([broken])))

    def test_graduation_years_are_valid(self):
        stated = record()
        stated["eligibility"]["graduation_years"] = [2027, 2028]
        self.assertEqual(errors_for(envelope([stated])), [])

    def test_invalid_country_code_is_rejected(self):
        broken = record()
        broken["eligibility"]["residency"]["countries"] = ["USA"]
        self.assertTrue(any("countries" in error for error in errors_for(envelope([broken]))))


class ApplicationTests(unittest.TestCase):
    def test_deadline_before_opening_is_rejected(self):
        broken = record()
        broken["application"]["opens"] = "2027-02-01"
        broken["application"]["deadline"] = "2027-01-15"
        self.assertTrue(any("deadline must not precede" in error for error in errors_for(envelope([broken]))))

    def test_impossible_calendar_date_is_rejected(self):
        broken = record()
        broken["application"]["deadline"] = "2027-02-30"
        self.assertTrue(any("deadline" in error for error in errors_for(envelope([broken]))))

    def test_deadline_time_without_a_zone_is_rejected(self):
        broken = record()
        broken["application"]["deadline"] = "2027-01-15"
        broken["application"]["deadline_time"] = "17:00"
        self.assertTrue(any("time zone" in error for error in errors_for(envelope([broken]))))

    def test_deadline_time_without_a_date_is_rejected(self):
        broken = record()
        broken["application"]["deadline_time"] = "17:00"
        broken["application"]["deadline_timezone"] = "America/Chicago"
        self.assertTrue(any("requires a deadline date" in error for error in errors_for(envelope([broken]))))

    def test_malformed_clock_time_is_rejected(self):
        for bad in ["9:00", "25:00", "17:60"]:
            with self.subTest(value=bad):
                broken = record()
                broken["application"]["deadline"] = "2027-01-15"
                broken["application"]["deadline_time"] = bad
                broken["application"]["deadline_timezone"] = "America/Chicago"
                self.assertTrue(errors_for(envelope([broken])))

    def test_invalid_time_zone_is_rejected(self):
        broken = record()
        broken["application"]["deadline"] = "2027-01-15"
        broken["application"]["deadline_time"] = "17:00"
        broken["application"]["deadline_timezone"] = "Mars/Olympus_Mons"
        self.assertTrue(any("time-zone" in error for error in errors_for(envelope([broken]))))

    def test_utc_is_a_valid_time_zone(self):
        stated = record()
        stated["application"].update(
            {
                "deadline": "2027-01-15",
                "deadline_time": "23:59",
                "deadline_timezone": "UTC",
            }
        )
        self.assertEqual(errors_for(envelope([stated])), [])

    def test_a_shape_valid_but_nonexistent_zone_is_rejected(self):
        """A pattern match is not proof that a zone exists."""
        for bad in ["Mars/Olympus_Mons", "America/Nowhere", "Not/AZone"]:
            with self.subTest(value=bad):
                broken = record()
                broken["application"].update(
                    {
                        "deadline": "2027-01-15",
                        "deadline_time": "17:00",
                        "deadline_timezone": bad,
                    }
                )
                self.assertTrue(any("time-zone" in error or "time zone" in error
                                    for error in errors_for(envelope([broken]))))

    def test_missing_time_zone_database_fails_closed(self):
        """With no IANA database the zone cannot be verified, so validation fails."""
        import validate_scholarships as validator

        original = validator.timezone_database_available
        validator.timezone_database_available = lambda: False
        try:
            stated = record()
            stated["application"].update(
                {
                    "deadline": "2027-01-15",
                    "deadline_time": "17:00",
                    "deadline_timezone": "America/Chicago",
                }
            )
            errors = errors_for(envelope([stated]))
            self.assertTrue(errors and any("cannot be verified" in error for error in errors))
            self.assertNotEqual(
                subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        "import sys; sys.path.insert(0, 'tools'); "
                        "import validate_scholarships as v; "
                        "v.timezone_database_available = lambda: False; "
                        "print(v._valid_timezone('America/Chicago'))",
                    ],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                ).stdout.strip(),
                "True",
            )
        finally:
            validator.timezone_database_available = original

    def test_a_confirmed_deadline_with_time_and_zone_is_valid(self):
        stated = record()
        stated["application"].update(
            {
                "opens": "2026-11-01",
                "deadline": "2027-01-15",
                "deadline_time": "17:00",
                "deadline_timezone": "America/Chicago",
                "deadline_confidence": "confirmed",
            }
        )
        self.assertEqual(errors_for(envelope([stated])), [])

    def test_multiple_rounds_are_valid(self):
        rounds = record()
        rounds["application"]["rounds"] = [
            {
                "name": "Early round",
                "opens": "2026-09-01",
                "deadline": "2026-11-01",
                "deadline_time": "23:59",
                "deadline_timezone": "America/New_York",
                "notes": None,
            },
            {
                "name": "Regular round",
                "opens": "2026-11-02",
                "deadline": "2027-01-15",
                "deadline_time": None,
                "deadline_timezone": None,
                "notes": None,
            },
        ]
        self.assertEqual(errors_for(envelope([rounds])), [])

    def test_round_deadline_before_its_opening_is_rejected(self):
        broken = record()
        broken["application"]["rounds"] = [
            {
                "name": "Round one",
                "opens": "2027-01-10",
                "deadline": "2027-01-01",
                "deadline_time": None,
                "deadline_timezone": None,
                "notes": None,
            }
        ]
        self.assertTrue(any("deadline must not precede" in error for error in errors_for(envelope([broken]))))

    def test_essay_without_a_prompt_is_rejected(self):
        broken = record()
        broken["application"]["essays"] = [{"prompt": "", "word_limit": 500, "required": True}]
        self.assertTrue(any("prompt" in error for error in errors_for(envelope([broken]))))

    def test_essay_with_word_limit_is_valid(self):
        stated = record()
        stated["application"]["essays"] = [
            {"prompt": "Describe a project you built.", "word_limit": 500, "required": True}
        ]
        self.assertEqual(errors_for(envelope([stated])), [])


class UrlTests(unittest.TestCase):
    def test_non_http_urls_are_rejected(self):
        for bad in ["javascript:alert(1)", "data:text/html,x", "ftp://example.org/file"]:
            with self.subTest(url=bad):
                broken = record(official_url=bad)
                self.assertTrue(errors_for(envelope([broken])))

    def test_sources_must_be_http(self):
        broken = record(sources=["javascript:alert(1)"])
        self.assertTrue(errors_for(envelope([broken])))

    def test_application_url_can_differ_from_official_url(self):
        split = record(application_url="https://example.org/apply")
        self.assertEqual(errors_for(envelope([split])), [])


class VerificationTests(unittest.TestCase):
    def test_verified_without_a_verification_date_is_rejected(self):
        broken = record()
        broken["verification"]["status"] = "verified"
        self.assertTrue(any("last_verified" in error for error in errors_for(envelope([broken]))))

    def test_verified_without_a_source_is_rejected(self):
        broken = record(sources=[])
        broken["verification"].update({"status": "verified", "last_verified": "2026-12-09"})
        self.assertTrue(any("sources" in error for error in errors_for(envelope([broken]))))

    def test_verified_with_date_and_source_is_valid(self):
        good = record()
        good["verification"].update({"status": "verified", "last_verified": "2026-12-09"})
        self.assertEqual(errors_for(envelope([good])), [])

    def test_imported_at_is_required(self):
        broken = record()
        broken["verification"]["imported_at"] = None
        self.assertTrue(any("imported_at" in error for error in errors_for(envelope([broken]))))

    def test_invalid_verification_date_is_rejected(self):
        broken = record()
        broken["verification"]["last_updated"] = "9 December 2026"
        self.assertTrue(any("last_updated" in error for error in errors_for(envelope([broken]))))

    def test_relevance_without_a_rationale_is_rejected(self):
        broken = record()
        broken["relevance"]["rationale"] = ""
        self.assertTrue(any("rationale" in error for error in errors_for(envelope([broken]))))


class PersonalDataTests(unittest.TestCase):
    """Personal profile and tracker data must never enter the public dataset."""

    def test_personal_keys_are_rejected_at_any_depth(self):
        cases = [
            ("award_received", "record"),
            ("favorites", "record"),
            ("profile", "record"),
            ("birth_date", "eligibility"),
            ("state_of_residence", "eligibility"),
            ("expected_graduation_year", "eligibility"),
            ("next_action", "application"),
        ]
        for key, section in cases:
            with self.subTest(key=key):
                broken = record()
                target = broken if section == "record" else broken[section]
                target[key] = "synthetic personal value"
                self.assertTrue(errors_for(envelope([broken])))

    def test_nested_personal_key_is_rejected(self):
        broken = record()
        broken["relevance"]["saved"] = True
        self.assertTrue(errors_for(envelope([broken])))

    def test_legitimate_scholarship_fields_are_not_treated_as_personal(self):
        """A programme's own GPA, citizenship and need rules are public facts."""
        stated = record()
        stated["eligibility"]["gpa_requirement"] = {"min": 3.0, "scale": 4.0, "notes": None}
        stated["eligibility"]["citizenship"] = {"requirement": "us_citizen", "notes": None}
        stated["eligibility"]["financial_need"] = {"required": True, "notes": None}
        stated["eligibility"]["graduation_years"] = [2027]
        stated["application"]["requirements"]["mandatory"] = ["Transcript", "One essay"]
        self.assertEqual(errors_for(envelope([stated])), [])

    def test_synthetic_tracker_text_in_a_free_text_field_is_not_rejected(self):
        """The guard is key-based: a value is never rejected for its wording."""
        described = record(summary=SYNTHETIC_PRIVATE_TEXT[0])
        self.assertEqual(errors_for(envelope([described])), [])

    def test_forbidden_keys_do_not_include_programme_fields(self):
        for allowed in ("gpa_requirement", "graduation_years", "citizenship", "financial_need"):
            with self.subTest(field=allowed):
                self.assertNotIn(allowed, FORBIDDEN_KEYS)


SYNTHETIC_MARKERS = ("fixture", "fictional", "prototype")
VERIFICATION_STATES = {"verified", "reported", "unverified", "stale"}


def is_iso_date(value):
    """True for a real ``YYYY-MM-DD`` calendar date, false for anything else.

    The schema's ``date`` type is a date **or null**; this helper answers the
    narrower question "is this value, if present, actually a date?"
    """
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        return False
    try:
        date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return False
    return True


def assert_snapshot_integrity(case, dataset, label):
    """Invariants every publishable snapshot keeps, at zero, one or many records.

    Production may legitimately hold no records, one, or hundreds. Emptiness is a
    state the dataset can be in, never an invariant it must keep.
    """
    case.assertEqual(dataset.get("schema_version"), "1.0", label)
    case.assertEqual(dataset.get("kind"), "snapshot", label)
    case.assertIsInstance(dataset.get("records"), list, label)
    # The schema asks for a non-empty label, not for a year range: "2026-2027" is
    # the usual shape, not a rule.
    focus = dataset.get("cycle_focus")
    case.assertIsInstance(focus, str, f"{label}: cycle_focus")
    case.assertTrue(focus.strip(), f"{label}: cycle_focus must not be blank")

    errors, _warnings = validate_dataset(dataset)
    case.assertEqual(errors, [], f"{label}: {errors[:3]}")

    ids = [item.get("cycle_id") for item in dataset["records"]]
    case.assertEqual(len(ids), len(set(ids)), f"{label}: cycle_id must be unique")

    for item in dataset["records"]:
        scholarship_id = str(item.get("scholarship_id", ""))
        cycle_id = str(item.get("cycle_id", ""))
        case.assertTrue(scholarship_id, f"{label}: missing scholarship_id")
        case.assertTrue(
            cycle_id.startswith(f"{scholarship_id}-"),
            f"{label}: {cycle_id} must start with {scholarship_id}-",
        )
        suffix = cycle_id.rsplit("-", 1)[-1]
        case.assertRegex(suffix, r"^([0-9]{4}|ongoing)$", f"{label}: {cycle_id}")
        case.assertEqual(suffix, str(item.get("cycle", "")), f"{label}: {cycle_id} cycle")

        provenance = item.get("verification") or {}
        case.assertIn(provenance.get("status"), VERIFICATION_STATES, f"{label}: {cycle_id}")

        # imported_at is required by the schema and the contract: a record must
        # state when it entered the dataset.
        case.assertTrue(
            is_iso_date(provenance.get("imported_at")),
            f"{label}: {cycle_id} imported_at must be a date",
        )

        # first_discovered may be null: the schema types it date-or-null and the
        # contract forbids inventing a date when the history is unknown, so null
        # is a truthful value rather than missing evidence. A populated date must
        # still be a real one.
        discovered = provenance.get("first_discovered")
        case.assertTrue(
            discovered is None or is_iso_date(discovered),
            f"{label}: {cycle_id} first_discovered must be a date or null",
        )

        if provenance.get("status") == "verified":
            case.assertTrue(
                is_iso_date(provenance.get("last_verified")),
                f"{label}: {cycle_id} last_verified must be a date when status is verified",
            )
            case.assertTrue(
                item.get("sources"),
                f"{label}: {cycle_id} verified without an official source",
            )


def assert_no_synthetic_record(case, dataset, label):
    """A test or prototype row must never be publishable, at any record count."""
    for item in dataset["records"]:
        identifier = str(item.get("scholarship_id", "")).lower()
        title = str(item.get("title", "")).lower()
        tags = [str(tag).lower() for tag in item.get("tags", [])]
        case.assertFalse(identifier.startswith("fixture-"), f"{label}: fixture id {identifier}")
        case.assertNotIn("fixture", title, f"{label}: {identifier} title")
        case.assertNotIn("fictional", title, f"{label}: {identifier} title")
        case.assertFalse(
            [marker for tag in tags for marker in SYNTHETIC_MARKERS if marker in tag],
            f"{label}: {identifier} tag",
        )


class CanonicalDatasetTests(unittest.TestCase):
    """The committed dataset itself, whatever size it currently has."""

    def setUp(self):
        self.text = CANONICAL.read_text(encoding="utf-8")
        self.dataset = json.loads(self.text)

    def test_canonical_dataset_is_valid(self):
        errors, _ = validate_file(CANONICAL)
        self.assertEqual(errors, [])

    def test_canonical_snapshot_keeps_its_integrity_invariants(self):
        assert_snapshot_integrity(self, self.dataset, "canonical")
        assert_no_synthetic_record(self, self.dataset, "canonical")

    def test_canonical_dataset_uses_no_synthetic_source(self):
        self.assertNotIn("example.org", self.text)
        self.assertNotIn("Demo Scholarship", self.text)

    def test_integrity_invariants_hold_for_empty_one_and_many_records(self):
        """The same invariants are exercised at every size, not only production's."""
        assert_snapshot_integrity(self, empty_dataset(), "empty")
        assert_snapshot_integrity(self, envelope([record()]), "one")
        assert_snapshot_integrity(self, fixture_dataset(), "many")
        self.assertEqual(len(fixture_records()), 9)

    def test_integrity_invariants_accept_an_unknown_first_discovered(self):
        """A populated, valid snapshot may not know when a record was discovered.

        The schema types ``verification.first_discovered`` as date-or-null and the
        data contract forbids inventing a date when that history is unknown, so a
        reviewed-and-verified record may legitimately carry null there.
        """
        unknown = record()
        unknown["verification"].update(
            {"status": "verified", "first_discovered": None, "last_verified": "2026-12-10"}
        )
        assert_snapshot_integrity(self, envelope([unknown]), "unknown-first-discovered")

        malformed = record("demo-malformed")
        malformed["verification"].update(
            {
                "status": "verified",
                "first_discovered": "10 December 2026",
                "last_verified": "2026-12-10",
            }
        )
        with self.assertRaises(AssertionError):
            assert_snapshot_integrity(
                self, envelope([unknown, malformed]), "malformed-first-discovered"
            )

    def test_integrity_invariants_keep_required_verification_evidence(self):
        """Allowing a null first_discovered must relax nothing else."""
        no_source = record()
        no_source["sources"] = []
        no_source["verification"].update(
            {"status": "verified", "first_discovered": None, "last_verified": "2026-12-10"}
        )
        with self.assertRaises(AssertionError):
            assert_snapshot_integrity(self, envelope([no_source]), "verified-without-source")

        no_import_date = record()
        no_import_date["verification"]["imported_at"] = None
        with self.assertRaises(AssertionError):
            assert_snapshot_integrity(self, envelope([no_import_date]), "imported-at-null")

        no_verified_date = record()
        no_verified_date["verification"].update(
            {"status": "verified", "first_discovered": None, "last_verified": None}
        )
        with self.assertRaises(AssertionError):
            assert_snapshot_integrity(self, envelope([no_verified_date]), "verified-without-date")

    def test_canonical_dataset_carries_no_personal_fields(self):
        payload = json.loads(CANONICAL.read_text(encoding="utf-8"))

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

    def test_schema_file_is_the_only_enum_source(self):
        schema = load_schema()
        self.assertEqual(schema["properties"]["schema_version"]["const"], "1.0")
        self.assertEqual(schema["properties"]["records"]["minItems"], 0)
        self.assertEqual(schema["$defs"]["record"]["additionalProperties"], False)


class CliTests(unittest.TestCase):
    def test_validator_accepts_the_canonical_dataset(self):
        result = subprocess.run(
            [sys.executable, str(TOOLS / "validate_scholarships.py"), str(CANONICAL)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_validator_rejects_an_invalid_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.json"
            dataset = envelope([record()])
            dataset["records"][0]["award"]["min_per_recipient"] = 9000
            broken.write_text(json.dumps(dataset), encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(TOOLS / "validate_scholarships.py"), str(broken)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("min_per_recipient", result.stdout)

    def test_validator_reports_a_missing_file(self):
        result = subprocess.run(
            [sys.executable, str(TOOLS / "validate_scholarships.py"), "/tmp/definitely-missing.json"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)

    def test_validator_rejects_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.json"
            broken.write_text("{ not json", encoding="utf-8")
            errors, _ = validate_file(broken)
            self.assertTrue(errors)


class EngineeringIsolationTests(unittest.TestCase):
    """The scholarship module must not disturb the engineering dataset."""

    def test_engineering_dataset_still_validates(self):
        sys.path.insert(0, str(TOOLS))
        from validate_opportunities import validate_file as validate_opportunities_file

        errors, _ = validate_opportunities_file(ENGINEERING_CANONICAL)
        self.assertEqual(errors, [])

    def test_scholarship_validator_rejects_an_opportunity_dataset(self):
        errors, _ = validate_file(ENGINEERING_CANONICAL)
        self.assertTrue(errors, "the engineering dataset must not validate as a scholarship dataset")


if __name__ == "__main__":
    unittest.main(verbosity=2)
