"""Fictional scholarship fixtures for tests only.

These records exist to exercise the production page with realistic data. They are
never read by build.py, never written into content/scholarships.json and never
copied into dist/. Every identifier starts with ``fixture-`` and every title is
prefixed "Fixture" so a leak into generated output would be obvious.

Import from tests only:

    from scholarship_fixtures import fixture_dataset, fixture_records
"""

from __future__ import annotations

from copy import deepcopy


def _verification(status="verified", imported="2026-11-20", verified="2026-12-01",
                  updated="2026-12-01", change=None, discovered="2026-11-01"):
    return {
        "status": status,
        "first_discovered": discovered,
        "imported_at": imported,
        "last_verified": verified,
        "last_updated": updated,
        "material_change": change,
    }


def _award(currency="USD", low=None, high=None, basis="one_time", timing="immediate",
           annual=None, years=None, lifetime=None, recipients=None):
    return {
        "currency": currency,
        "min_per_recipient": low,
        "max_per_recipient": high,
        "recipients": recipients,
        "total_program_funding": None,
        "basis": basis,
        "annual_renewal_amount": annual,
        "renewal_years": years,
        "max_lifetime_amount": lifetime,
        "renewal_requirements": "Maintain full-time enrollment." if basis == "renewable" else None,
        "permitted_uses": ["tuition", "books"],
        "disbursement_timing": timing,
        "disbursement_restrictions": None,
    }


def _eligibility(status="stated", min_age=None, max_age=None, age_reference="unknown",
                 age_rule=None, min_grade=None, max_grade=None, graduation_years=None,
                 gpa=None, gpa_scale=4.0, residency="national", states=None,
                 citizenship="any", financial_need=False, membership=False,
                 nomination=False, coursework=None, other=None, exceptions=None,
                 notes=None):
    return {
        "status": status,
        "min_age": min_age,
        "max_age": max_age,
        "age_reference": age_reference,
        "age_rule": age_rule,
        "min_grade": min_grade,
        "max_grade": max_grade,
        "graduation_years": graduation_years or [],
        "gpa_requirement": {
            "min": gpa,
            "scale": gpa_scale if gpa is not None else None,
            "notes": None,
        },
        "coursework": coursework or [],
        "residency": {
            "requirement": residency,
            "states": states or [],
            "countries": ["US"],
            "notes": None,
        },
        "citizenship": {"requirement": citizenship, "notes": None},
        "financial_need": {"required": financial_need, "notes": None},
        "membership": {"required": membership, "notes": None},
        "nomination": {"required": nomination, "notes": None},
        "academic_interests": [],
        "other": other or [],
        "exceptions": exceptions or [],
        "notes": notes,
    }


def _application(availability="unknown", opens=None, deadline=None, time=None,
                 timezone=None, confidence="unknown", rolling=False, rounds=None,
                 notes=None):
    return {
        "availability": availability,
        "opens": opens,
        "deadline": deadline,
        "deadline_time": time,
        "deadline_timezone": timezone,
        "deadline_confidence": confidence,
        "rolling": rolling,
        "rounds": rounds or [],
        "process": "Online application.",
        "requirements": {"mandatory": ["Application form"], "optional": []},
        "essays": [],
        "recommendations": {"count": None, "notes": None},
        "transcript": {"required": True, "notes": None},
        "portfolio": {"required": False, "notes": None},
        "interviews": {"required": False, "notes": None},
        "selection_criteria": [],
        "notes": notes,
    }


def _round(name, opens, deadline, time="23:59", timezone="America/Chicago"):
    return {
        "name": name,
        "opens": opens,
        "deadline": deadline,
        "deadline_time": time,
        "deadline_timezone": timezone,
        "notes": None,
    }


def _record(record_id, cycle, title, organization, category, disciplines, summary,
            award, eligibility, application, verification=None, relevance="high",
            currency_costs="USD", fee=None, official="https://example.org/fixture/"):
    return {
        "scholarship_id": record_id,
        "cycle_id": record_id + "-" + cycle,
        "cycle": cycle,
        "title": title,
        "organization": organization,
        "category": category,
        "disciplines": disciplines,
        "summary": summary,
        "tags": ["fixture"],
        "official_url": official + record_id,
        "application_url": None,
        "sources": [official + record_id],
        "award": award,
        "costs": {
            "currency": currency_costs,
            "application_fee": fee,
            "other_costs": None,
            "notes": None,
        },
        "eligibility": eligibility,
        "application": application,
        "verification": verification or _verification(),
        "relevance": {
            "level": relevance,
            "rationale": "Fictional fixture used only by automated tests.",
        },
    }


def fixture_records():
    """Nine fictional records covering every deadline and eligibility branch."""
    return [
        # 1. Open, verified, one future deadline in a named time zone.
        _record(
            "fixture-northstar", "2027", "Fixture Northstar Engineering Award",
            "Fixture Northstar Foundation", "aerospace_aviation",
            ["aerospace", "mechanical"],
            "A fictional award with a confirmed deadline, a range and a renewable term.",
            _award(low=2500, high=10000, basis="renewable", annual=5000, years=4,
                   lifetime=20000, recipients=12, timing="deferred"),
            _eligibility(min_age=15, max_age=19, age_reference="application_deadline",
                         min_grade=10, max_grade=12, gpa=3.5),
            _application(availability="open_verified", opens="2026-11-01",
                         deadline="2027-06-15", time="17:00",
                         timezone="America/Chicago", confidence="confirmed"),
        ),
        # 2. Reported open, date-only deadline, state restriction, exceptions.
        _record(
            "fixture-riverbend", "2027", "Fixture Riverbend Local Scholarship",
            "Fixture Riverbend Foundation", "local_community", ["any_field"],
            "A fictional state-restricted award reported open by a third party.",
            _award(low=1500, high=1500, recipients=8),
            _eligibility(status="conditional", min_grade=9, max_grade=12,
                         residency="state", states=["Illinois"], nomination=True,
                         exceptions=["The nomination may be waived for homeschooled applicants."]),
            _application(availability="open_reported", opens="2026-12-01",
                         deadline="2027-05-01", confidence="reported"),
            verification=_verification(status="reported", discovered="2026-11-18",
                                       verified="2026-11-20", updated="2026-11-20"),
            relevance="moderate",
        ),
        # 3. Conditional, main deadline null, one expired round + one future round.
        _record(
            "fixture-atlas", "2027", "Fixture Atlas Aviation Cadet Award",
            "Fixture Atlas Flight Academy", "aerospace_aviation",
            ["aviation", "aerospace"],
            "A fictional two-round award with a local residency rule.",
            _award(low=1000, high=4000, basis="renewable", annual=2000, years=2,
                   lifetime=4000, timing="mixed", recipients=15),
            _eligibility(status="conditional", min_age=16, max_age=18,
                         age_reference="enrollment", min_grade=10, max_grade=12,
                         residency="local", citizenship="us_person",
                         membership=True, nomination=True,
                         exceptions=["A medical certificate may follow the application."]),
            _application(availability="conditional", opens="2026-10-01",
                         deadline=None, confidence="confirmed", rounds=[
                             _round("Round 1", "2026-10-01", "2026-12-15"),
                             _round("Round 2", "2026-12-16", "2027-07-01"),
                         ]),
            verification=_verification(status="reported"),
        ),
        # 4. Expected next cycle, no deadline, euro amount.
        _record(
            "fixture-kepler", "2028", "Fixture Kepler Mathematics Prize",
            "Fixture Kepler Society", "academic_merit", ["mathematics", "physics"],
            "A fictional announced cycle that has not opened yet.",
            _award(currency="EUR", low=500, high=500),
            _eligibility(min_grade=9, max_grade=11),
            _application(availability="expected", confidence="expected",
                         notes="Expected to open in August 2027."),
            relevance="moderate",
        ),
        # 5. Rolling, minimum only, local residency.
        _record(
            "fixture-trailhead", "ongoing", "Fixture Trailhead Training Grant",
            "Fixture Trailhead Trades Council", "technical_training",
            ["manufacturing_testing", "prototyping"],
            "A fictional rolling grant that publishes a minimum but no maximum.",
            _award(low=800, high=None, timing="reimbursement"),
            _eligibility(min_age=16, max_age=19, age_reference="application_deadline",
                         residency="local"),
            _application(availability="rolling", rolling=True,
                         notes="Reviewed monthly."),
            relevance="exploratory",
        ),
        # 6. Closed with a past deadline and a specific graduation-year list.
        _record(
            "fixture-meridian", "2026", "Fixture Meridian Space Grant",
            "Fixture Meridian Consortium", "stem_engineering",
            ["aerospace", "physics"],
            "A fictional closed cycle kept for history.",
            _award(low=5000, high=5000, recipients=5),
            _eligibility(min_grade=11, max_grade=12, graduation_years=[2027, 2028],
                         gpa=3.75, citizenship="us_citizen"),
            _application(availability="closed", opens="2026-08-15",
                         deadline="2026-11-15", time="17:00",
                         timezone="America/Denver", confidence="confirmed"),
            verification=_verification(status="stale", imported="2025-10-01",
                                       verified="2025-10-05", updated="2025-10-05",
                                       discovered="2025-09-30"),
            relevance="moderate",
        ),
        # 7. Unknown availability, no amounts, no requirements.
        _record(
            "fixture-horizon", "2027", "Fixture Open Horizon Essay Prize",
            "Fixture Open Horizon Trust", "essay_based", ["any_field"],
            "A fictional record with no published deadline, amount or requirements.",
            _award(currency=None),
            _eligibility(status="unknown", residency="unknown"),
            _application(availability="unknown"),
            verification=_verification(status="unverified", discovered="2026-12-07",
                                       verified=None, updated="2026-12-07",
                                       imported="2026-12-07"),
            relevance="exploratory",
        ),
        # 8. Stored open_verified but the only deadline has passed.
        _record(
            "fixture-lumen", "2026", "Fixture Lumen Optics Scholarship",
            "Fixture Lumen Institute", "stem_engineering", ["physics", "electronics"],
            "A fictional record whose stored availability says open but whose deadline passed.",
            _award(low=2000, high=3000),
            _eligibility(min_grade=11, max_grade=12),
            _application(availability="open_verified", opens="2026-09-01",
                         deadline="2026-11-01", time="23:59",
                         timezone="America/New_York", confidence="confirmed"),
        ),
        # 9. Open, main deadline null, only an expired round: must not be actionable.
        _record(
            "fixture-orbit", "2026", "Fixture Orbit Robotics Prize",
            "Fixture Orbit Labs", "robotics_research", ["robotics"],
            "A fictional record with one expired round and no main deadline.",
            _award(low=1000, high=2500),
            _eligibility(min_grade=9, max_grade=12),
            _application(availability="open_verified", deadline=None,
                         confidence="confirmed", rounds=[
                             _round("Only round", "2026-06-01", "2026-09-30"),
                         ]),
        ),
    ]


def fixture_dataset():
    return {
        "schema_version": "1.0",
        "kind": "snapshot",
        "generated_at": "2026-12-09T00:00:00Z",
        "cycle_focus": "2026-2027",
        "records": deepcopy(fixture_records()),
    }


def empty_dataset():
    """A valid, explicitly empty snapshot.

    The empty state is a fixture, not an assumption about the production dataset:
    the canonical snapshot is allowed to hold zero, one or many real records.
    """
    return {
        "schema_version": "1.0",
        "kind": "snapshot",
        "generated_at": "2026-12-09T00:00:00Z",
        "cycle_focus": "2026-2027",
        "records": [],
    }
