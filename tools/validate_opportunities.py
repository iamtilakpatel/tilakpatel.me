#!/usr/bin/env python3
"""Validate a Student Resources Hub opportunity dataset.

Dependency-free on purpose: `jsonschema` is not installed in this repository and
the site build must not gain a dependency. Enums and the field allowlist are read
straight from schemas/opportunities.schema.json so the schema and the validator
cannot drift apart.

Used two ways:
  * CLI:      python3 tools/validate_opportunities.py [path]
  * imported: from validate_opportunities import validate_file, validate_dataset

Exit status is 0 only when the dataset is valid. Nothing is written here.
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schemas" / "opportunities.schema.json"
DEFAULT_DATASET = ROOT / "content" / "opportunities.json"

# Keys that would mean personal application data leaked into the public research
# dataset. This is a key-based check by design: a legitimate public value such as
# the label "Not pursuing" must never be treated as a violation.
FORBIDDEN_KEYS = {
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
}

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
HTTP_URL = re.compile(r"^https?://\S+$")
CYCLE = re.compile(r"^([0-9]{4}|ongoing)$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
COUNTRY = re.compile(r"^[A-Z]{2}$")

ENVELOPE_KEYS = ("schema_version", "kind", "generated_at", "cycle_focus", "records")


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
        "record_type": values("record_type"),
        "availability": values("availability"),
        "format": values("format"),
        "verification_status": values("verification_status"),
        "relevance_level": values("relevance_level"),
        "eligibility_status": values("eligibility_status"),
        "age_reference": values("age_reference"),
        "citizenship_requirement": values("citizenship_requirement"),
        "residency_requirement": values("residency_requirement"),
        "cost_type": values("cost_type"),
        "selectivity_level": values("selectivity_level"),
        "deadline_confidence": values("deadline_confidence"),
        "discipline": values("discipline"),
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
                    "personal application data is not allowed in the public dataset "
                    f"('{key}' is a browser-storage field, never research data)",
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
                hint = " (personal application data)" if key in FORBIDDEN_KEYS else ""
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

    if dataset.get("schema_version") != schema["properties"]["schema_version"]["const"]:
        report.error(
            f"{where}.schema_version",
            f"expected '{schema['properties']['schema_version']['const']}', "
            f"got {dataset.get('schema_version')!r}",
        )

    _check_enum(dataset.get("kind"), report, f"{where}.kind", e["kind"])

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
        report.error(f"{where}.records", "expected at least one record")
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
                    f"duplicate cycle_id '{cycle_id}' (also at records[{seen_ids[cycle_id]}])",
                )
            else:
                seen_ids[cycle_id] = index

    # URLs are deliberately NOT unique: distinct programs and distinct cycles of
    # one program may share an official website. Repeated URLs are only counted so
    # the contract can document that this is expected, never as an error.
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

    for key in ("cycle_id", "program_id"):
        value = record.get(key)
        if not isinstance(value, str) or not SLUG.match(value):
            report.error(f"{label}.{key}", f"expected a lowercase hyphenated slug, got {value!r}")

    cycle_id = record.get("cycle_id")
    program_id = record.get("program_id")
    if isinstance(cycle_id, str) and isinstance(program_id, str):
        if not cycle_id.startswith(f"{program_id}-"):
            report.error(
                f"{label}.cycle_id",
                f"'{cycle_id}' should start with the program_id '{program_id}-'",
            )

    for key in ("title", "organization", "summary"):
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            report.error(f"{label}.{key}", "expected a non-empty string")

    _check_enum(record.get("category"), report, f"{label}.category", e["category"])
    _check_enum(record.get("record_type"), report, f"{label}.record_type", e["record_type"])
    _check_enum(record.get("availability"), report, f"{label}.availability", e["availability"])
    _check_enum(record.get("format"), report, f"{label}.format", e["format"])

    cycle = record.get("cycle")
    if not isinstance(cycle, str) or not CYCLE.match(cycle):
        report.error(f"{label}.cycle", f"expected a 4-digit year or 'ongoing', got {cycle!r}")

    disciplines = record.get("disciplines")
    if _check_string_list(disciplines, report, f"{label}.disciplines"):
        if not disciplines:
            report.error(f"{label}.disciplines", "expected at least one discipline")
        for value in disciplines:
            _check_enum(value, report, f"{label}.disciplines", e["discipline"])
        if len(set(disciplines)) != len(disciplines):
            report.error(f"{label}.disciplines", "expected no duplicates")

    for key in ("responsibilities", "deliverables", "tags"):
        _check_string_list(record.get(key), report, f"{label}.{key}")

    _check_url(record.get("official_url"), report, f"{label}.official_url")
    _check_url(record.get("application_url"), report, f"{label}.application_url")

    sources = record.get("sources")
    if _check_string_list(sources, report, f"{label}.sources"):
        for source in sources:
            if not HTTP_URL.match(source):
                report.error(f"{label}.sources", f"expected only http(s) URLs, got {source!r}")

    _validate_location(record.get("location"), report, f"{label}.location")
    _validate_duration(record.get("duration"), report, f"{label}.duration")
    _validate_dates(record.get("dates"), report, f"{label}.dates", e)
    _validate_eligibility(record.get("eligibility"), report, f"{label}.eligibility", e)
    _validate_prerequisites(record.get("academic_prerequisites"), report, f"{label}.academic_prerequisites")
    _validate_cost(record.get("cost"), report, f"{label}.cost", e)
    _validate_residential(record.get("residential"), report, f"{label}.residential")
    _validate_selectivity(record.get("selectivity"), report, f"{label}.selectivity", e)

    relevance = record.get("relevance")
    if _check_object(relevance, report, f"{label}.relevance", ("level", "rationale"), allowed={"level", "rationale"}):
        _check_enum(relevance.get("level"), report, f"{label}.relevance.level", e["relevance_level"])
        rationale = relevance.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            report.error(f"{label}.relevance.rationale", "expected a non-empty justification")

    _validate_verification(record, report, label, e)


def _validate_location(node, report, where):
    fields = ("country", "region", "city", "remote", "notes")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return
    country = node.get("country")
    if country is not None and (not isinstance(country, str) or not COUNTRY.match(country)):
        report.error(f"{where}.country", f"expected a 2-letter country code or null, got {country!r}")
    for key in ("region", "city", "notes"):
        value = node.get(key)
        if value is not None and not isinstance(value, str):
            report.error(f"{where}.{key}", "expected a string or null")
    if node.get("remote") is not None and not isinstance(node.get("remote"), bool):
        report.error(f"{where}.remote", "expected a boolean or null")


def _validate_duration(node, report, where):
    fields = ("weeks_min", "weeks_max", "notes")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return
    for key in ("weeks_min", "weeks_max"):
        value = node.get(key)
        if value is not None and (not _is_num(value) or value < 0):
            report.error(f"{where}.{key}", f"expected a non-negative number or null, got {value!r}")
    lo, hi = node.get("weeks_min"), node.get("weeks_max")
    if _is_num(lo) and _is_num(hi) and lo > hi:
        report.error(where, "weeks_min must not exceed weeks_max")
    if node.get("notes") is not None and not isinstance(node.get("notes"), str):
        report.error(f"{where}.notes", "expected a string or null")


def _validate_dates(node, report, where, e):
    fields = ("opens", "deadline", "deadline_confidence", "program_start", "program_end", "rolling", "notes")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return
    for key in ("opens", "deadline", "program_start", "program_end"):
        _check_date(node.get(key), report, f"{where}.{key}")
    _check_enum(
        node.get("deadline_confidence"),
        report,
        f"{where}.deadline_confidence",
        e["deadline_confidence"],
    )
    if not isinstance(node.get("rolling"), bool):
        report.error(f"{where}.rolling", "expected a boolean")
    if node.get("notes") is not None and not isinstance(node.get("notes"), str):
        report.error(f"{where}.notes", "expected a string or null")
    opens, deadline = node.get("opens"), node.get("deadline")
    if _valid_date(opens) and _valid_date(deadline):
        if datetime.strptime(deadline, "%Y-%m-%d") < datetime.strptime(opens, "%Y-%m-%d"):
            report.error(where, "deadline must not precede opens")


def _validate_eligibility(node, report, where, e):
    fields = (
        "status",
        "min_age",
        "max_age",
        "age_reference",
        "grade_min",
        "grade_max",
        "citizenship",
        "work_authorization",
        "residency",
        "notes",
    )
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return

    _check_enum(node.get("status"), report, f"{where}.status", e["eligibility_status"])
    _check_enum(node.get("age_reference"), report, f"{where}.age_reference", e["age_reference"])

    for key in ("min_age", "max_age"):
        value = node.get(key)
        if value is not None and (not _is_int(value) or not 0 <= value <= 99):
            report.error(f"{where}.{key}", f"expected an integer age or null, got {value!r}")
    if _is_int(node.get("min_age")) and _is_int(node.get("max_age")):
        if node["min_age"] > node["max_age"]:
            report.error(where, "min_age must not exceed max_age")

    for key in ("grade_min", "grade_max"):
        value = node.get(key)
        if value is not None and (not _is_int(value) or not 6 <= value <= 13):
            report.error(f"{where}.{key}", f"expected a grade 6-13 or null, got {value!r}")
    if _is_int(node.get("grade_min")) and _is_int(node.get("grade_max")):
        if node["grade_min"] > node["grade_max"]:
            report.error(where, "grade_min must not exceed grade_max")

    citizenship = node.get("citizenship")
    if _check_object(citizenship, report, f"{where}.citizenship", ("requirement", "notes"), {"requirement", "notes"}):
        _check_enum(
            citizenship.get("requirement"),
            report,
            f"{where}.citizenship.requirement",
            e["citizenship_requirement"],
        )
        if citizenship.get("notes") is not None and not isinstance(citizenship.get("notes"), str):
            report.error(f"{where}.citizenship.notes", "expected a string or null")

    work = node.get("work_authorization")
    if _check_object(work, report, f"{where}.work_authorization", ("required", "notes"), {"required", "notes"}):
        if work.get("required") is not None and not isinstance(work.get("required"), bool):
            report.error(f"{where}.work_authorization.required", "expected a boolean or null")
        if work.get("notes") is not None and not isinstance(work.get("notes"), str):
            report.error(f"{where}.work_authorization.notes", "expected a string or null")

    residency = node.get("residency")
    if _check_object(residency, report, f"{where}.residency", ("requirement", "states", "notes"), {"requirement", "states", "notes"}):
        _check_enum(
            residency.get("requirement"),
            report,
            f"{where}.residency.requirement",
            e["residency_requirement"],
        )
        _check_string_list(residency.get("states"), report, f"{where}.residency.states")
        if residency.get("notes") is not None and not isinstance(residency.get("notes"), str):
            report.error(f"{where}.residency.notes", "expected a string or null")

    if node.get("notes") is not None and not isinstance(node.get("notes"), str):
        report.error(f"{where}.notes", "expected a string or null")


def _validate_prerequisites(node, report, where):
    fields = ("required", "recommended", "notes")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return
    _check_string_list(node.get("required"), report, f"{where}.required")
    _check_string_list(node.get("recommended"), report, f"{where}.recommended")
    if node.get("notes") is not None and not isinstance(node.get("notes"), str):
        report.error(f"{where}.notes", "expected a string or null")


def _validate_cost(node, report, where, e):
    fields = (
        "cost_type",
        "currency",
        "application_fee",
        "tuition_min",
        "tuition_max",
        "additional_costs",
        "stipend",
        "financial_aid",
        "notes",
    )
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return

    _check_enum(node.get("cost_type"), report, f"{where}.cost_type", e["cost_type"])

    currency = node.get("currency")
    if currency is not None and (not isinstance(currency, str) or not CURRENCY.match(currency)):
        report.error(f"{where}.currency", f"expected a 3-letter currency code or null, got {currency!r}")

    for key in ("application_fee", "tuition_min", "tuition_max", "additional_costs", "stipend"):
        value = node.get(key)
        if value is not None and (not _is_num(value) or value < 0):
            report.error(f"{where}.{key}", f"expected a non-negative number or null, got {value!r}")
    lo, hi = node.get("tuition_min"), node.get("tuition_max")
    if _is_num(lo) and _is_num(hi) and lo > hi:
        report.error(where, "tuition_min must not exceed tuition_max")

    for key in ("financial_aid", "notes"):
        if node.get(key) is not None and not isinstance(node.get(key), str):
            report.error(f"{where}.{key}", "expected a string or null")


def _validate_residential(node, report, where):
    fields = ("available", "notes")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return
    if node.get("available") is not None and not isinstance(node.get("available"), bool):
        report.error(f"{where}.available", "expected a boolean or null")
    if node.get("notes") is not None and not isinstance(node.get("notes"), str):
        report.error(f"{where}.notes", "expected a string or null")


def _validate_selectivity(node, report, where, e):
    fields = ("level", "evidence")
    if not _check_object(node, report, where, fields, allowed=set(fields)):
        return
    _check_enum(node.get("level"), report, f"{where}.level", e["selectivity_level"])
    if node.get("evidence") is not None and not isinstance(node.get("evidence"), str):
        report.error(f"{where}.evidence", "expected a string or null")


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


def validate_file(path=None):
    path = Path(path or DEFAULT_DATASET)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            dataset = json.load(handle)
    except FileNotFoundError:
        return [f"{path}: file not found"], []
    except json.JSONDecodeError as exc:
        return [f"{path}: invalid JSON — {exc}"], []
    return validate_dataset(dataset)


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
