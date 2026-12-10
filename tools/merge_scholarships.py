#!/usr/bin/env python3
"""Merge a validated scholarship research update into the canonical snapshot.

`content/scholarships.json` is ALWAYS a complete snapshot. Incremental research
updates are separate inputs that get merged in — never a replacement. The rules
are the ones the engineering merge already proves (docs/scholarships-data-contract.md
§8), applied to scholarship identity:

  * Records are matched by stable ``cycle_id``. Never by URL, title or
    ``scholarship_id`` alone. ``cycle_id`` is ``<scholarship_id>-<cycle>``, so a
    scholarship that recurs gets a new record per cycle and every earlier cycle
    is kept.
  * An absent record is NOT a deletion. Records the update does not mention are
    preserved verbatim, including closed and past-cycle records.
  * Provenance is preserved: ``verification.first_discovered`` and
    ``verification.imported_at`` come from the existing record and are never
    rewritten by an update. A brand-new record takes its ``first_discovered``
    from the update (or null), its ``imported_at`` from the merge date, and
    ``material_change: null`` — there is no earlier revision to describe.
  * Routine re-verification is not a material change. If only verification data
    differs, ``last_updated`` and ``material_change`` are left untouched and the
    record is reported as ``reverified``.
  * Record-level freshness is deterministic: material content follows
    ``last_updated``, then ``imported_at``, then the envelope ``generated_at``.
    Verification follows ``last_verified``, then ``last_updated``, then
    ``imported_at``, then the envelope. An older record never overwrites a newer
    one, and a discarded older revision is reported as ``stale`` rather than
    silently presented as a change.
  * At an equal envelope timestamp an update may only add a new record or replay
    an existing record identically. Any other difference is rejected.
  * The merged result is validated in full BEFORE the canonical file is touched,
    and the write is atomic, so a bad update can never leave a broken dataset.
  * A no-op merge writes nothing, so an identical replay leaves the canonical
    file byte-identical instead of only semantically equal.
  * Local merges are serialized with the same advisory lock the engineering merge
    uses, so two processes cannot both read the canonical snapshot and lose one
    update.

Usage:
    python3 tools/merge_scholarships.py --update scholarship-update.json
    python3 tools/merge_scholarships.py --update u.json --dry-run
    python3 tools/merge_scholarships.py --update u.json --out /tmp/merged.json
    python3 tools/merge_scholarships.py --update u.json --json

Outcomes (also written by ``--json``):
    updated     the merge changed one or more records
    reverified  only verification data was adopted
    stale       nothing was adopted: every differing record was an older revision
    no_change   identical replay; the canonical file was not written

Exit codes: ``0`` merged or nothing to do, ``2`` rejected (invalid, oversized,
stale envelope, conflicting identity or freshness, lock timeout, write failure).
A rejected run leaves the canonical dataset byte-identical.
"""

import argparse
import copy
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate_scholarships import (  # noqa: E402
    DEFAULT_DATASET,
    load_schema,
    validate_dataset,
)

# Reused, not reimplemented: the engineering merge's advisory lock is the proven
# local concurrency safeguard, and importing it cannot change that tool's
# behaviour. The record-freshness rules below are scholarship-specific (identity,
# cycle history and stale-revision reporting differ), so they live here.
from merge_opportunities import MergeError, _MergeLock  # noqa: E402

#: Maximum accepted size of an incremental update. Matches the published
#: submission limit (1 MiB) so a file the merge accepts is also a file the
#: trusted publisher can read.
MAX_UPDATE_BYTES = 1_048_576

#: Outcomes reported to a caller. ``stale`` and ``no_change`` mean "nothing to
#: publish"; they are not failures.
OUTCOMES = ("updated", "reverified", "stale", "no_change")


def _load(path, max_bytes=None):
    path = Path(path)
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        raise MergeError(f"{path}: file not found")
    except OSError as exc:
        raise MergeError(f"{path}: cannot stat — {exc}")
    if max_bytes is not None and size > max_bytes:
        raise MergeError(
            f"{path}: {size} bytes exceeds the accepted maximum of {max_bytes} bytes"
        )
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except UnicodeDecodeError:
        raise MergeError(f"{path}: not valid UTF-8")
    except json.JSONDecodeError as exc:
        raise MergeError(f"{path}: invalid JSON — {exc}")


def _stamp(value):
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise MergeError(f"unparseable generated_at: {value!r}")


def _date_only(stamp):
    return str(stamp)[:10]


def _diff(old, new, prefix=""):
    """Dotted paths that differ, ignoring verification (handled separately)."""
    changed = []
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            if not prefix and key == "verification":
                continue
            path = f"{prefix}{key}"
            changed.extend(_diff(old.get(key), new.get(key), f"{path}."))
        return changed
    if isinstance(old, list) and isinstance(new, list):
        if old != new:
            changed.append(prefix.rstrip("."))
        return changed
    if old != new:
        changed.append(prefix.rstrip("."))
    return changed


def _material_payload(record):
    """The record minus verification: the actual scholarship facts."""
    payload = copy.deepcopy(record)
    payload.pop("verification", None)
    return payload


def _freshness(record, envelope_stamp, fields):
    verification = record.get("verification") or {}
    return tuple(
        [str(verification.get(field) or "") for field in fields] + [str(envelope_stamp)]
    )


def _same_revision(old, new):
    """Whether two copies describe the same revision.

    ``first_discovered`` and ``imported_at`` are merge provenance: the merge
    deliberately rewrites them, so replaying an already-applied submission always
    differs there. Ignoring them is what lets a replay be reported as
    ``unchanged`` (a no-op) instead of as a stale revision.
    """
    def comparable(record):
        payload = copy.deepcopy(record)
        for field in ("first_discovered", "imported_at"):
            payload.get("verification", {}).pop(field, None)
        return payload

    return comparable(old) == comparable(new)


def _merge_record(old, new, canonical_stamp, update_stamp):
    """Return (record, outcome) where outcome is material|reverified|unchanged|stale.

    Material content and verification data are merged independently, so a
    routine re-check cannot move ``last_updated`` and an older material revision
    cannot overwrite a newer one.
    """
    old_material = _material_payload(old)
    new_material = _material_payload(new)
    old_verification = old.get("verification") or {}
    new_verification = new.get("verification") or {}

    material_equal = old_material == new_material
    verification_equal = old_verification == new_verification

    material_source = old
    if not material_equal:
        old_freshness = _freshness(old, canonical_stamp, ("last_updated", "imported_at"))
        new_freshness = _freshness(new, update_stamp, ("last_updated", "imported_at"))
        if new_freshness == old_freshness:
            raise MergeError(
                f"conflicting material update for {old['cycle_id']}: "
                "content differs at equal record freshness"
            )
        if new_freshness > old_freshness:
            material_source = new

    verification_source = old
    if not verification_equal:
        old_freshness = _freshness(
            old, canonical_stamp, ("last_verified", "last_updated", "imported_at")
        )
        new_freshness = _freshness(
            new, update_stamp, ("last_verified", "last_updated", "imported_at")
        )
        if new_freshness == old_freshness:
            raise MergeError(
                f"conflicting verification update for {old['cycle_id']}: "
                "verification differs at equal record freshness"
            )
        if new_freshness > old_freshness:
            verification_source = new

    merged = copy.deepcopy(material_source)
    merged["verification"] = copy.deepcopy(verification_source["verification"])

    # Provenance of the original record wins; never rewritten by a later update.
    for field in ("first_discovered", "imported_at"):
        if old_verification.get(field):
            merged["verification"][field] = old_verification[field]

    # last_updated/material_change describe material content only.
    if material_equal:
        merged["verification"]["last_updated"] = old_verification.get("last_updated")
        merged["verification"]["material_change"] = old_verification.get("material_change")
    elif material_source is new:
        candidate = max(
            value
            for value in (
                new_verification.get("last_updated"),
                _date_only(update_stamp),
                old_verification.get("last_updated"),
            )
            if value
        )
        merged["verification"]["last_updated"] = candidate
        changed = _diff(old, merged)
        merged["verification"]["material_change"] = (
            new_verification.get("material_change")
            or ("Updated: " + ", ".join(changed[:6]) if changed else None)
        )
    else:
        merged["verification"]["last_updated"] = old_verification.get("last_updated")
        merged["verification"]["material_change"] = old_verification.get("material_change")

    if merged == old:
        # Nothing was adopted. An identical replay is a no-op; anything else is
        # an older revision the canonical record already supersedes.
        return merged, ("unchanged" if _same_revision(old, new) else "stale")
    if not material_equal and material_source is new:
        return merged, "material"
    return merged, "reverified"


def merge_datasets(canonical, update, schema=None):
    """Merge ``update`` into ``canonical`` and return (merged_dataset, summary).

    Raises MergeError for invalid data, an empty update, a stale envelope, a
    conflicting identity or an equal-freshness conflict. Nothing is written.
    """
    schema = schema or load_schema()

    errors, _ = validate_dataset(canonical, schema)
    if errors:
        raise MergeError(
            "canonical dataset is not valid, refusing to merge:\n  - " + "\n  - ".join(errors[:10])
        )

    errors, _ = validate_dataset(update, schema)
    if errors:
        raise MergeError(
            "update is not valid, refusing to merge:\n  - " + "\n  - ".join(errors[:10])
        )

    if not update.get("records"):
        raise MergeError(
            "update contains no records: an empty research update is never a merge, "
            "and it must not be able to rewrite the envelope"
        )

    canonical_stamp = _stamp(canonical["generated_at"])
    update_stamp = _stamp(update["generated_at"])
    if update_stamp < canonical_stamp:
        raise MergeError(
            "update is stale: generated_at "
            f"{update['generated_at']} is older than the canonical {canonical['generated_at']}"
        )

    by_id = {record["cycle_id"]: record for record in canonical["records"]}
    summary = {
        "added": [],
        "material": [],
        "reverified": [],
        "unchanged": [],
        "stale": [],
        "preserved": [],
    }

    for record in update["records"]:
        cycle_id = record["cycle_id"]
        existing = by_id.get(cycle_id)

        if existing is None:
            fresh = copy.deepcopy(record)
            fresh["verification"]["first_discovered"] = record["verification"].get(
                "first_discovered"
            )
            fresh["verification"]["imported_at"] = _date_only(update_stamp)
            # The contract makes material_change null on first import: there is no
            # earlier revision for it to describe, and a new record must not be
            # presented as a material update of an existing one.
            fresh["verification"]["material_change"] = None
            by_id[cycle_id] = fresh
            summary["added"].append(cycle_id)
            continue

        if existing["scholarship_id"] != record["scholarship_id"]:
            raise MergeError(
                f"cycle_id '{cycle_id}' already belongs to scholarship_id "
                f"'{existing['scholarship_id']}', not '{record['scholarship_id']}' — "
                "refusing to reuse an identity for a different scholarship"
            )

        merged, outcome = _merge_record(existing, record, canonical_stamp, update_stamp)
        if update_stamp == canonical_stamp and merged != existing:
            raise MergeError(
                f"equal-timestamp conflict for {cycle_id}: an update at the canonical "
                "timestamp may only add records or replay an existing record identically"
            )
        by_id[cycle_id] = merged
        summary[outcome].append(cycle_id)

    touched = set()
    for key in ("added", "material", "reverified", "unchanged", "stale"):
        touched.update(summary[key])
    summary["preserved"] = sorted(set(by_id) - touched)

    merged_dataset = {
        "schema_version": canonical["schema_version"],
        "kind": "snapshot",
        "generated_at": update["generated_at"],
        "cycle_focus": update.get("cycle_focus") or canonical["cycle_focus"],
        # Deterministic ordering, independent of the order the update supplied.
        "records": [by_id[key] for key in sorted(by_id)],
    }

    errors, _ = validate_dataset(merged_dataset, schema)
    if errors:
        raise MergeError(
            "merged dataset would be invalid, refusing to write:\n  - "
            + "\n  - ".join(errors[:10])
        )

    if len(merged_dataset["records"]) < len(canonical["records"]):
        raise MergeError("merge would remove records; this must never happen")

    return merged_dataset, summary


def dataset_changed(before, after):
    """True when the merge changes what the published dataset says.

    An envelope-only timestamp move — a stale revision, an identical replay, or
    an update that only carries an older copy of an existing record — is not a
    change, so it never rewrites the canonical file. That keeps such a run
    byte-identical instead of merely semantically equal.
    """
    return (
        before.get("records") != after.get("records")
        or before.get("cycle_focus") != after.get("cycle_focus")
    )


def classify(summary):
    """One outcome word for the summary, used by the CLI and by the publisher."""
    if summary["added"] or summary["material"]:
        return "updated"
    if summary["reverified"]:
        return "reverified"
    if summary["stale"]:
        return "stale"
    return "no_change"


def _write_atomic(path, dataset):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(dataset, indent=2, ensure_ascii=False, sort_keys=True) + "\n"

    handle, temp_path = tempfile.mkstemp(
        dir=str(path.parent), prefix=".scholarships-", suffix=".json"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    except BaseException:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        raise


def _summary_payload(
    merged, summary, canonical, canonical_path, target, update_path, dry_run, changed
):
    return {
        "outcome": classify(summary),
        "changed": changed,
        "dry_run": dry_run,
        "canonical": str(canonical_path),
        "update": str(update_path),
        "target": str(target),
        "generated_at": merged.get("generated_at"),
        "records": len(merged["records"]),
        "counts": {
            "records_before": len(canonical.get("records") or []) if isinstance(canonical, dict) else 0,
            "records_after": len(merged["records"]),
            **{key: len(value) for key, value in summary.items()},
        },
        "ids": {key: sorted(value) for key, value in summary.items() if value},
    }


def _print_summary(summary, merged, target, dry_run, changed):
    if changed and not dry_run:
        print(f"✓ merged into {target}")
    elif changed and dry_run:
        print(f"[dry run] would merge into {target}")
    else:
        print(f"• no change: {target} was not written")
    print(f"    outcome       {classify(summary)}")
    print(f"    records       {len(merged['records'])}")
    for key in ("added", "material", "reverified", "unchanged", "stale", "preserved"):
        print(f"    {key:<13} {len(summary[key])}")
    for key in ("added", "material", "reverified", "stale"):
        if summary[key]:
            print(f"    {key} ids: {', '.join(sorted(summary[key])[:8])}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Merge a validated scholarship research update into the canonical snapshot."
    )
    parser.add_argument("--update", required=True, help="incremental or snapshot research update JSON")
    parser.add_argument("--canonical", default=str(DEFAULT_DATASET), help="canonical snapshot to merge into")
    parser.add_argument("--out", default=None, help="write here instead of replacing the canonical file")
    parser.add_argument("--dry-run", action="store_true", help="validate and report without writing")
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=10.0,
        help="seconds to wait for another local merge to finish (default: 10)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=MAX_UPDATE_BYTES,
        help=f"reject an update file larger than this (default: {MAX_UPDATE_BYTES})",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print one machine-readable summary instead of the human report",
    )
    args = parser.parse_args(argv)

    target = args.out or args.canonical
    try:
        with _MergeLock(target, args.lock_timeout):
            canonical = _load(args.canonical)
            update = _load(args.update, max_bytes=args.max_bytes)
            merged, summary = merge_datasets(canonical, update)
            changed = dataset_changed(canonical, merged)
            result = _summary_payload(
                merged,
                summary,
                canonical,
                args.canonical,
                target,
                args.update,
                args.dry_run,
                changed,
            )
            write_target = (changed and not args.dry_run) or (
                args.out is not None and not args.dry_run
            )
            if write_target:
                try:
                    _write_atomic(target, merged)
                except OSError as exc:
                    raise MergeError(f"cannot write {target}: {exc}")
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                _print_summary(summary, merged, target, args.dry_run, changed)
    except MergeError as exc:
        if args.json:
            print(json.dumps({"outcome": "rejected", "detail": str(exc)}))
        print(f"✗ {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
