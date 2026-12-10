#!/usr/bin/env python3
"""Validate a Student Resources Hub scholarship dataset.

Dependency-free on purpose: `jsonschema` is not installed in this repository and
the site build must not gain a dependency. Enums and the field allowlist are read
straight from schemas/scholarships.schema.json so the schema and the validator
cannot drift apart.

Used two ways:
  * CLI:      python3 tools/validate_scholarships.py [path]
  * imported: from validate_scholarships import validate_file, validate_dataset

Exit status is 0 only when the dataset is valid. Nothing is written here.

This validator is deliberately separate from tools/validate_opportunities.py:
the engineering dataset and its publishing pipeline are out of scope for the
scholarship module, and a shared validator would make one dataset's schema
change a risk to the other's release gate.
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schemas" / "scholarships.schema.json"
DEFAULT_DATASET = ROOT / "content" / "scholarships.json"

# Keys that would mean personal profile or tracker data leaked into the public
# research dataset. This is an EXACT-KEY check by design: legitimate published
# requirements such as `gpa_requirement`, `citizenship.requirement`,
# `financial_need.required` and `graduation_years` are programme facts and must
# stay valid. A value that merely contains a word like "saved" is never a
# violation either — only a key from this set is.
FORBIDDEN_KEYS = frozenset(
    {
        # Engineering tracker vocabulary (kept identical on purpose).
        "progress",
        "personal",
        "personal_progress",
        "application_status",
        "application_progress",
        "favorite",
        "favourite",
        "favorites",
        "saved",
        "shortlist",
        "reminder",
        "reminder_on",
        "reminders",
        "next_action",
        "private_notes",
        "decision",
        # Scholarship-specific personal vocabulary. None of these is a
        # programme field: the dataset describes requirements, never a student.
        "award_received",
        "profile",
        "student_profile",
        "birth_date",
        "birth_year",
        "date_of_birth",
        "state_of_residence",
        "expected_graduation_year",
        "my_gpa",
        "personal_gpa",
        "eligibility_verdict",
        "my_status",
        "my_notes",
    }
)

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
HTTP_URL = re.compile(r"^https?://\S+$")
CYCLE = re.compile(r"^([0-9]{4}|ongoing)$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
COUNTRY = re.compile(r"^[A-Z]{2}$")
CLOCK_TIME = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
TIMEZONE = re.compile(r"^(UTC|[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+)*)$")

ENVELOPE_KEYS = ("schema_version", "kind", "generated_at", "cycle_focus", "records")

ELIGIBILITY_FIELDS = (
    "status",
    "min_age",
    "max_age",
    "age_reference",
    "age_rule",
    "min_grade",
    "max_grade",
    "graduation_years",
    "gpa_requirement",
    "coursework",
    "residency",
    "citizenship",
    "financial_need",
    "membership",
    "nomination",
    "academic_interests",
    "other",
    "exceptions",
    "notes",
)

APPLICATION_FIELDS = (
    "availability",
    "opens",
    "deadline",
    "deadline_time",
    "deadline_timezone",
    "deadline_confidence",
    "rolling",
    "rounds",
    "process",
    "requirements",
    "essays",
    "recommendations",
    "transcript",
    "portfolio",
    "interviews",
    "selection_criteria",
    "notes",
)

ROUND_FIELDS = ("name", "opens", "deadline", "deadline_time", "deadline_timezone", "notes")


def load_schema(path=None):
    with open(path or SCHEMA_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def schema_enums(schema):
    defs = schema["$defs"]

    def values(name):
        return set(defs[name]["enum"])

    return {
        "kind": set(schema["properties"]["kind"]["enum"]),
        "category": values("category"),
        "discipline": values("discipline"),
        "availability": values("availability"),
        "award_basis": values("award_basis"),
        "disbursement_timing": values("disbursement_timing"),
        "verification_status": values("verification_status"),
        "relevance_level": values("relevance_level"),
        "eligibility_status": values("eligibility_status"),
        "age_reference": values("age_reference"),
        "citizenship_requirement": values("citizenship_requirement"),
        "residency_requirement": values("residency_requirement"),
        "deadline_confidence": values("deadline_confidence"),
    }


def _record_required(schema):
    return set(schema["$defs"]["record"]["required"])


def _record_allowed(schema):
    return set(schema["$defs"]["record"]["properties"])


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_date(value):
    if not isinstance(value, str) or not ISO_DATE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def timezone_database_available():
    """True only when a real IANA database can be consulted in this interpreter."""
    try:
        from zoneinfo import ZoneInfo, available_timezones
    except ImportError:  # pragma: no cover - Python < 3.9
        return False
    try:
        ZoneInfo("UTC")
        return bool(available_timezones())
    except Exception:
        return False


def _valid_timezone(value):
    """Accept only a real IANA zone name, and fail CLOSED when it cannot be checked.

    A shape match is not proof that a zone exists: 'Mars/Olympus_Mons' has the
    right shape. When this environment ships no tz database the value is
    unverifiable, so validation fails rather than silently accepting it — a
    release gate must never pass an unverified time zone.
    """
    if not isinstance(value, str) or not TIMEZONE.match(value):
        return False
    if not timezone_database_available():
        return False
    try:
        from zoneinfo import ZoneInfo
    except ImportError:  # pragma: no cover - Python < 3.9
        return False
    try:
        ZoneInfo(value)
    except Exception:
        return False
    return True


class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, where, message):
        self.errors.append(f"{where}: {message}")

    def warn(self, where, message):
        self.warnings.append(f"{where}: {message}")

    @property
    def ok(self):
        return not self.errors


def _scan_forbidden_keys(node, report, where="dataset"):
    """Key-based personal-data scan at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in FORBIDDEN_KEYS:
                report.error(
                    f"{where}.{key}",
                    "personal profile or tracker data is not allowed in the public dataset "
                    f"('{key}' is browser-storage vocabulary, never research data)",
                )
            _scan_forbidden_keys(value, report, f"{where}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _scan_forbidden_keys(value, report, f"{where}[{index}]")


def _check_object(node, report, where, required, allowed=None):
    if not isinstance(node, dict):
        report.error(where, f"expected an object, got {type(node).__name__}")
        return False
    if allowed is not None:
        for key in node:
            if key not in allowed:
                hint = " (personal profile or tracker data)" if key in FORBIDDEN_KEYS else ""
                report.error(f"{where}.{key}", f"unknown field{hint}")
    for key in required:
        if key not in node:
            report.error(where, f"missing required field '{key}'")
    return True


def _check_date(value, report, where):
    if value is None:
        return True
    if not _valid_date(value):
        report.error(where, f"expected YYYY-MM-DD or null, got {value!r}")
        return False
    return True


def _check_url(value, report, where):
    if value is None:
        return True
    if not isinstance(value, str) or not HTTP_URL.match(value):
        report.error(where, f"expected an http(s) URL or null, got {value!r}")
        return False
    return True


def _check_enum(value, report, where, allowed):
    if value not in allowed:
        report.error(where, f"expected one of {sorted(allowed)}, got {value!r}")
        return False
    return True


def _check_string_list(value, report, where):
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        report.error(where, "expected a list of non-empty strings")
        return False
    return True


def _check_text(value, report, where):
    if value is not None and not isinstance(value, str):
        report.error(where, "expected a string or null")
        return False
    return True


def _check_bool(value, report, where):
    if value is not None and not isinstance(value, bool):
        report.error(where, "expected a boolean or null")
        return False
    return True


def _check_money(value, report, where, kind="number"):
    """Non-negative money/quantity or null. Never a negative or a string."""
    if value is None:
        return True
    if kind == "integer":
        if not _is_int(value) or value < 0:
            report.error(where, f"expected a non-negative integer or null, got {value!r}")
            return False
        return True
    if not _is_num(value) or value < 0:
        report.error(where, f"expected a non-negative number or null, got {value!r}")
        return False
    return True


def _check_currency(value, report, where):
    if value is not None and (not isinstance(value, str) or not CURRENCY.match(value)):
        report.error(where, f"expected an ISO-4217 code or null, got {value!r}")
        return False
    return True


def _check_clock_time(value, report, where):
    if value is None:
        return True
    if not isinstance(value, str) or not CLOCK_TIME.match(value):
        report.error(where, f"expected 24-hour HH:MM or null, got {value!r}")
        return False
    return True


def _check_timezone(value, report, where):
    if value is None:
        return True
    if not isinstance(value, str) or not TIMEZONE.match(value):
        report.error(where, f"expected an IANA time-zone name or null, got {value!r}")
        return False
    if not timezone_database_available():
        report.error(
            where,
            "the IANA time-zone database is unavailable in this environment, so "
            f"{value!r} cannot be verified — refusing to accept an unverified zone "
            "(install tzdata, or remove the value; a release gate never passes it)",
        )
        return False
    if not _valid_timezone(value):
        report.error(where, f"expected a real IANA time-zone name, got {value!r}")
        return False
    return True


def validate_dataset(dataset, schema=None):
    """Return (errors, warnings). Empty errors means the dataset may be published."""
    schema = schema or load_schema()
    e = schema_enums(schema)
    required = _record_required(schema)
    allowed = _record_allowed(schema)
    report = Report()
    where = "dataset"

    _scan_forbidden_keys(dataset, report)

    if not _check_object(dataset, report, where, ENVELOPE_KEYS, allowed=set(ENVELOPE_KEYS)):
        return report.errors, report.warnings

    expected_version = schema["properties"]["schema_version"]["const"]
    if dataset.get("schema_version") != expected_version:
        report.error(
            f"{where}.schema_version",
            f"expected '{expected_version}', got {dataset.get('schema_version')!r}",
        )

    kind = dataset.get("kind")
    _check_enum(kind, report, f"{where}.kind", e["kind"])

    stamp = dataset.get("generated_at")
    if not isinstance(stamp, str) or not ISO_TS.match(stamp):
        report.error(f"{where}.generated_at", f"expected an ISO-8601 UTC timestamp, got {stamp!r}")
    else:
        try:
            datetime.strptime(stamp.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            try:
                datetime.strptime(stamp.split(".")[0] + "Z", "%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                report.error(f"{where}.generated_at", f"unparseable timestamp {stamp!r}")

    focus = dataset.get("cycle_focus")
    if not isinstance(focus, str) or not focus.strip():
        report.error(f"{where}.cycle_focus", "expected a non-empty string")

    records = dataset.get("records")
    if not isinstance(records, list):
        report.error(f"{where}.records", "expected a list")
        return report.errors, report.warnings

    if not records:
        if kind == "incremental":
            report.error(
                f"{where}.records",
                "an incremental update must contain at least one record "
                "(an empty update is never a valid no-op submission)",
            )
        elif kind == "snapshot":
            report.warn(
                f"{where}.records",
                "this snapshot has no records yet — every view must render an honest "
                "empty state, never a placeholder record",
            )
        return report.errors, report.warnings

    seen_ids = {}
    for index, record in enumerate(records):
        label = f"records[{index}]"
        if not isinstance(record, dict):
            report.error(label, "expected an object")
            continue
        cycle_id = record.get("cycle_id")
        if isinstance(cycle_id, str):
            label = f"records[{index}] ({cycle_id})"
        _validate_record(record, report, label, e, required, allowed)
        if isinstance(cycle_id, str):
            if cycle_id in seen_ids:
                report.error(
                    label,
                    f"duplicate cycle_id '{cycle_id}' (also at records[{seen_ids[cycle_id]}]) "
                    "— one record per scholarship per cycle",
                )
            else:
                seen_ids[cycle_id] = index

    # URLs are deliberately NOT unique: distinct scholarships, and distinct cycles
    # of one scholarship, may share an official website. Repeated URLs are only
    # counted so the contract can document that this is expected.
    urls = [r.get("official_url") for r in records if isinstance(r, dict) and r.get("official_url")]
    shared = {u for u in urls if urls.count(u) > 1}
    if shared:
        report.warn(
            where,
            f"{len(shared)} official URL(s) shared by multiple records — allowed by design",
        )

    return report.errors, report.warnings


def _validate_record(record, report, label, e, required, allowed):
    _check_object(record, report, label, required, allowed=allowed)

    scholarship_id = record.get("scholarship_id")
    cycle_id = record.get("cycle_id")
    cycle = record.get("cycle")

    for key, value in (("scholarship_id", scholarship_id), ("cycle_id", cycle_id)):
        if not isinstance(value, str) or not SLUG.match(value):
            report.error(f"{label}.{key}", f"expected a lowercase hyphenated slug, got {value!r}")

    if not isinstance(cycle, str) or not CYCLE.match(cycle):
        report.error(f"{label}.cycle", f"expected a 4-digit year or 'ongoing', got {cycle!r}")

    if isinstance(scholarship_id, str) and isinstance(cycle_id, str):
        prefix = f"{scholarship_id}-"
        if not cycle_id.startswith(prefix):
            report.error(
                f"{label}.cycle_id",
                f"'{cycle_id}' should start with the scholarship_id '{prefix}'",
            )
        elif isinstance(cycle, str) and CYCLE.match(cycle):
            suffix = cycle_id[len(prefix):]
            if suffix != cycle:
                report.error(
                    f"{label}.cycle_id",
                    f"'{cycle_id}' should end with '-{cycle}' to match its cycle "
                    f"(identity is '<scholarship_id>-<cycle>', never a URL)",
                )

    for key in ("title", "organization", "summary"):
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            report.error(f"{label}.{key}", "expected a non-empty string")

    _check_enum(record.get("category"), report, f"{label}.category", e["category"])

    disciplines = record.get("disciplines")
    if _check_string_list(disciplines, report, f"{label}.disciplines"):
        if not disciplines:
            report.error(f"{label}.disciplines", "expected at least one discipline")
        for value in disciplines:
            _check_enum(value, report, f"{label}.disciplines", e["discipline"])
        if len(set(disciplines)) != len(disciplines):
            report.error(f"{label}.disciplines", "expected no duplicates")

    _check_string_list(record.get("tags"), report, f"{label}.tags")

    _check_url(record.get("official_url"), report, f"{label}.official_url")
    _check_url(record.get("application_url"), report, f"{label}.application_url")

    sources = record.get("sources")
    if _check_string_list(sources, report, f"{label}.sources"):
        for source in sources:
            if not HTTP_URL.match(source):
                report.error(f"{label}.sources", f"expected only http(s) URLs, got {source!r}")

    _validate_award(record.get("award"), report, f"{label}.award", e)
    _validate_costs(record.get("costs"), report, f"{label}.costs")
    _validate_eligibility(record.get("eligibility"), report, f"{label}.eligibility", e)
    _validate_application(record.get("application"), report, f"{label}.application", e)
    _validate_verification(record, report, label, e)

    relevance = record.get("relevance")
    if _check_object(
        relevance,
        report,
        f"{label}.relevance",
        ("level", "rationale"),
        allowed={"level", "rationale"},
    ):
        _check_enum(relevance.get("level"), report, f"{label}.relevance.level", e["relevance_level"])
        rationale = relevance.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            report.error(f"{label}.relevance.rationale", "expected a non-empty justification")


def _validate_award(node, report, where, e):
    fields = (
        "currency",
        "min_per_recipient",
        "max_per_recipient",
        "recipients",
        "total_program_funding",
        "basis",
        "annual_renewal_amount",
        "renewal_years",
        "max_lifetime_amount",
        "renewal_requirements",
        "permitted_uses",
        "disbursement_timing",
        "disbursement_restrictions",
    )
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return

    _check_currency(node.get("currency"), report, f"{where}.currency")
    _check_enum(node.get("basis"), report, f"{where}.basis", e["award_basis"])
    _check_enum(
        node.get("disbursement_timing"),
        report,
        f"{where}.disbursement_timing",
        e["disbursement_timing"],
    )

    for key in (
        "min_per_recipient",
        "max_per_recipient",
        "total_program_funding",
        "annual_renewal_amount",
        "max_lifetime_amount",
    ):
        _check_money(node.get(key), report, f"{where}.{key}")
    _check_money(node.get("recipients"), report, f"{where}.recipients", kind="integer")

    renewal_years = node.get("renewal_years")
    if renewal_years is not None and (not _is_int(renewal_years) or not 0 <= renewal_years <= 20):
        report.error(
            f"{where}.renewal_years",
            f"expected an integer 0-20 or null, got {renewal_years!r}",
        )

    lo, hi = node.get("min_per_recipient"), node.get("max_per_recipient")
    if _is_num(lo) and _is_num(hi) and lo > hi:
        report.error(where, "min_per_recipient must not exceed max_per_recipient")

    if node.get("currency") is None:
        for key in (
            "min_per_recipient",
            "max_per_recipient",
            "total_program_funding",
            "annual_renewal_amount",
            "max_lifetime_amount",
        ):
            value = node.get(key)
            if _is_num(value) and value > 0:
                report.error(
                    f"{where}.currency",
                    f"'{key}' is documented but no currency is set",
                )

    # Renewal is a property of the award BASIS only. A deferred disbursement says
    # when money arrives, not that the award repeats, so both are independent.
    basis = node.get("basis")
    if basis != "renewable":
        for key in ("annual_renewal_amount", "renewal_years", "renewal_requirements"):
            if node.get(key) is not None:
                report.error(
                    f"{where}.{key}",
                    f"renewal terms are only valid for a 'renewable' award, not '{basis}' "
                    "(a deferred disbursement does not make an award renewable)",
                )

    lifetime = node.get("max_lifetime_amount")
    if _is_num(lifetime):
        for key in ("max_per_recipient", "annual_renewal_amount"):
            value = node.get(key)
            if _is_num(value) and value > lifetime:
                report.error(
                    f"{where}.max_lifetime_amount",
                    f"must not be lower than '{key}' ({value})",
                )

    _check_string_list(node.get("permitted_uses"), report, f"{where}.permitted_uses")
    _check_text(node.get("renewal_requirements"), report, f"{where}.renewal_requirements")
    _check_text(
        node.get("disbursement_restrictions"),
        report,
        f"{where}.disbursement_restrictions",
    )


def _validate_costs(node, report, where):
    fields = ("currency", "application_fee", "other_costs", "notes")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return

    _check_currency(node.get("currency"), report, f"{where}.currency")
    for key in ("application_fee", "other_costs"):
        _check_money(node.get(key), report, f"{where}.{key}")

    fee = node.get("application_fee")
    if _is_num(fee) and fee > 0 and node.get("currency") is None:
        report.error(f"{where}.currency", "an application fee requires a currency")
    _check_text(node.get("notes"), report, f"{where}.notes")


def _validate_eligibility(node, report, where, e):
    if not _check_object(node, report, where, ELIGIBILITY_FIELDS, allowed=set(ELIGIBILITY_FIELDS)):
        return

    _check_enum(node.get("status"), report, f"{where}.status", e["eligibility_status"])
    _check_enum(node.get("age_reference"), report, f"{where}.age_reference", e["age_reference"])
    _check_text(node.get("age_rule"), report, f"{where}.age_rule")

    for key in ("min_age", "max_age"):
        value = node.get(key)
        if value is not None and (not _is_int(value) or not 0 <= value <= 99):
            report.error(f"{where}.{key}", f"expected an integer age or null, got {value!r}")
    if _is_int(node.get("min_age")) and _is_int(node.get("max_age")):
        if node["min_age"] > node["max_age"]:
            report.error(where, "min_age must not exceed max_age")

    for key in ("min_grade", "max_grade"):
        value = node.get(key)
        if value is not None and (not _is_int(value) or not 6 <= value <= 13):
            report.error(f"{where}.{key}", f"expected a grade 6-13 or null, got {value!r}")
    if _is_int(node.get("min_grade")) and _is_int(node.get("max_grade")):
        if node["min_grade"] > node["max_grade"]:
            report.error(where, "min_grade must not exceed max_grade")

    years = node.get("graduation_years")
    if not isinstance(years, list):
        report.error(f"{where}.graduation_years", "expected a list of 4-digit years")
    else:
        for year in years:
            if not _is_int(year) or not 2000 <= year <= 2100:
                report.error(
                    f"{where}.graduation_years",
                    f"expected 4-digit graduation years, got {year!r}",
                )
        if len(set(years)) != len(years):
            report.error(f"{where}.graduation_years", "expected no duplicates")

    _validate_gpa(node.get("gpa_requirement"), report, f"{where}.gpa_requirement")
    _check_string_list(node.get("coursework"), report, f"{where}.coursework")

    residency = node.get("residency")
    fields = ("requirement", "states", "countries", "notes")
    if _check_object(residency, report, f"{where}.residency", fields, allowed=set(fields)):
        _check_enum(
            residency.get("requirement"),
            report,
            f"{where}.residency.requirement",
            e["residency_requirement"],
        )
        _check_string_list(residency.get("states"), report, f"{where}.residency.states")
        countries = residency.get("countries")
        if _check_string_list(countries, report, f"{where}.residency.countries"):
            for country in countries:
                if not COUNTRY.match(country):
                    report.error(
                        f"{where}.residency.countries",
                        f"expected ISO-3166-1 alpha-2 codes, got {country!r}",
                    )
        _check_text(residency.get("notes"), report, f"{where}.residency.notes")

    citizenship = node.get("citizenship")
    if _check_object(
        citizenship,
        report,
        f"{where}.citizenship",
        ("requirement", "notes"),
        allowed={"requirement", "notes"},
    ):
        _check_enum(
            citizenship.get("requirement"),
            report,
            f"{where}.citizenship.requirement",
            e["citizenship_requirement"],
        )
        _check_text(citizenship.get("notes"), report, f"{where}.citizenship.notes")

    for key in ("financial_need", "membership", "nomination"):
        nested = node.get(key)
        if _check_object(
            nested,
            report,
            f"{where}.{key}",
            ("required", "notes"),
            allowed={"required", "notes"},
        ):
            _check_bool(nested.get("required"), report, f"{where}.{key}.required")
            _check_text(nested.get("notes"), report, f"{where}.{key}.notes")

    for key in ("academic_interests", "other", "exceptions"):
        _check_string_list(node.get(key), report, f"{where}.{key}")

    _check_text(node.get("notes"), report, f"{where}.notes")


def _validate_gpa(node, report, where):
    fields = ("min", "scale", "notes")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return

    for key in ("min", "scale"):
        value = node.get(key)
        if value is not None and (not _is_num(value) or not 0 <= value <= 100):
            report.error(f"{where}.{key}", f"expected a number 0-100 or null, got {value!r}")

    low, scale = node.get("min"), node.get("scale")
    if _is_num(low) and scale is None:
        report.error(
            f"{where}.scale",
            "a minimum GPA is meaningless without its scale — set 'scale' or describe "
            "the rule in 'notes' instead",
        )
    if _is_num(low) and _is_num(scale) and low > scale:
        report.error(where, "minimum GPA must not exceed the GPA scale")
    _check_text(node.get("notes"), report, f"{where}.notes")


def _validate_application(node, report, where, e):
    if not _check_object(node, report, where, APPLICATION_FIELDS, allowed=set(APPLICATION_FIELDS)):
        return

    _check_enum(node.get("availability"), report, f"{where}.availability", e["availability"])
    _check_enum(
        node.get("deadline_confidence"),
        report,
        f"{where}.deadline_confidence",
        e["deadline_confidence"],
    )

    for key in ("opens", "deadline"):
        _check_date(node.get(key), report, f"{where}.{key}")
    _check_clock_time(node.get("deadline_time"), report, f"{where}.deadline_time")
    _check_timezone(node.get("deadline_timezone"), report, f"{where}.deadline_timezone")

    if not isinstance(node.get("rolling"), bool):
        report.error(f"{where}.rolling", "expected a boolean")

    opens, deadline = node.get("opens"), node.get("deadline")
    if _valid_date(opens) and _valid_date(deadline):
        if datetime.strptime(deadline, "%Y-%m-%d") < datetime.strptime(opens, "%Y-%m-%d"):
            report.error(where, "deadline must not precede opens")

    if node.get("deadline_time") is not None and deadline is None:
        report.error(f"{where}.deadline_time", "a deadline time requires a deadline date")
    if node.get("deadline_timezone") is not None and deadline is None:
        report.error(f"{where}.deadline_timezone", "a deadline time zone requires a deadline date")
    if node.get("deadline_time") is not None and node.get("deadline_timezone") is None:
        report.error(
            f"{where}.deadline_timezone",
            "a deadline time requires its time zone — never assume the visitor's",
        )

    _validate_rounds(node.get("rounds"), report, f"{where}.rounds")

    _check_text(node.get("process"), report, f"{where}.process")

    requirements = node.get("requirements")
    if _check_object(
        requirements,
        report,
        f"{where}.requirements",
        ("mandatory", "optional"),
        allowed={"mandatory", "optional"},
    ):
        _check_string_list(requirements.get("mandatory"), report, f"{where}.requirements.mandatory")
        _check_string_list(requirements.get("optional"), report, f"{where}.requirements.optional")

    _validate_essays(node.get("essays"), report, f"{where}.essays")

    recommendations = node.get("recommendations")
    if _check_object(
        recommendations,
        report,
        f"{where}.recommendations",
        ("count", "notes"),
        allowed={"count", "notes"},
    ):
        count = recommendations.get("count")
        if count is not None and (not _is_int(count) or not 0 <= count <= 10):
            report.error(f"{where}.recommendations.count", f"expected an integer 0-10 or null, got {count!r}")
        _check_text(recommendations.get("notes"), report, f"{where}.recommendations.notes")

    for key in ("transcript", "portfolio", "interviews"):
        nested = node.get(key)
        if _check_object(
            nested,
            report,
            f"{where}.{key}",
            ("required", "notes"),
            allowed={"required", "notes"},
        ):
            _check_bool(nested.get("required"), report, f"{where}.{key}.required")
            _check_text(nested.get("notes"), report, f"{where}.{key}.notes")

    _check_string_list(node.get("selection_criteria"), report, f"{where}.selection_criteria")
    _check_text(node.get("notes"), report, f"{where}.notes")


def _validate_rounds(rounds, report, where):
    if not isinstance(rounds, list):
        report.error(where, "expected a list")
        return
    seen_names = set()
    for index, node in enumerate(rounds):
        label = f"{where}[{index}]"
        if not _check_object(node, report, label, ROUND_FIELDS, allowed=set(ROUND_FIELDS)):
            continue
        name = node.get("name")
        if not isinstance(name, str) or not name.strip():
            report.error(f"{label}.name", "expected a non-empty round name")
        elif name in seen_names:
            report.error(f"{label}.name", f"duplicate round name {name!r}")
        else:
            seen_names.add(name)

        for key in ("opens", "deadline"):
            _check_date(node.get(key), report, f"{label}.{key}")
        _check_clock_time(node.get("deadline_time"), report, f"{label}.deadline_time")
        _check_timezone(node.get("deadline_timezone"), report, f"{label}.deadline_timezone")

        opens, deadline = node.get("opens"), node.get("deadline")
        if _valid_date(opens) and _valid_date(deadline):
            if datetime.strptime(deadline, "%Y-%m-%d") < datetime.strptime(opens, "%Y-%m-%d"):
                report.error(label, "deadline must not precede opens")

        if node.get("deadline_time") is not None and deadline is None:
            report.error(f"{label}.deadline_time", "a deadline time requires a deadline date")
        if node.get("deadline_time") is not None and node.get("deadline_timezone") is None:
            report.error(f"{label}.deadline_timezone", "a deadline time requires its time zone")
        if node.get("deadline_timezone") is not None and deadline is None:
            report.error(f"{label}.deadline_timezone", "a deadline time zone requires a deadline date")
        _check_text(node.get("notes"), report, f"{label}.notes")


def _validate_essays(essays, report, where):
    if not isinstance(essays, list):
        report.error(where, "expected a list")
        return
    for index, node in enumerate(essays):
        label = f"{where}[{index}]"
        fields = ("prompt", "word_limit", "required")
        if not _check_object(node, report, label, fields, allowed=set(fields)):
            continue
        prompt = node.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            report.error(f"{label}.prompt", "expected a non-empty prompt")
        limit = node.get("word_limit")
        if limit is not None and (not _is_int(limit) or limit < 1):
            report.error(f"{label}.word_limit", f"expected a positive integer or null, got {limit!r}")
        if not isinstance(node.get("required"), bool):
            report.error(f"{label}.required", "expected a boolean")


def _validate_verification(record, report, label, e):
    node = record.get("verification")
    fields = (
        "status",
        "first_discovered",
        "imported_at",
        "last_verified",
        "last_updated",
        "material_change",
    )
    where = f"{label}.verification"
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return

    _check_enum(node.get("status"), report, f"{where}.status", e["verification_status"])

    for key in ("first_discovered", "imported_at", "last_verified", "last_updated"):
        _check_date(node.get(key), report, f"{where}.{key}")

    if node.get("imported_at") is None:
        report.error(f"{where}.imported_at", "a record must state when it entered the dataset")

    if node.get("material_change") is not None and not isinstance(node.get("material_change"), str):
        report.error(f"{where}.material_change", "expected a string or null")

    if node.get("status") == "verified":
        if node.get("last_verified") is None:
            report.error(f"{where}.last_verified", "status 'verified' requires a last_verified date")
        if not record.get("sources"):
            report.error(f"{label}.sources", "status 'verified' requires at least one supporting source")


def validate_file(path=None, schema=None):
    path = Path(path or DEFAULT_DATASET)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            dataset = json.load(handle)
    except FileNotFoundError:
        return [f"{path}: file not found"], []
    except json.JSONDecodeError as exc:
        return [f"{path}: invalid JSON — {exc}"], []
    return validate_dataset(dataset, schema=schema)


def main(argv):
    path = argv[1] if len(argv) > 1 else DEFAULT_DATASET
    quiet = "--quiet" in argv
    errors, warnings = validate_file(path)

    if not quiet:
        for warning in warnings:
            print(f"  ! {warning}")
    if errors:
        print(f"✗ {len(errors)} problem(s) in {Path(path).name}:")
        for error in errors:
            print(f"    - {error}")
        return 1

    if not quiet:
        print(f"✓ {Path(path).name} is valid")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
