#!/usr/bin/env python3
"""Merge a validated research update into the canonical opportunity snapshot.

The canonical file (content/opportunities.json) is ALWAYS a complete snapshot.
Incremental research updates are separate inputs that get merged in — never a
replacement. Merge rules, per the approved Phase 2 corrections:

  * Records are matched by stable cycle_id. No URL matching, ever: distinct
    programs and distinct cycles of one program may share an official website.
  * An absent record is NOT a deletion. Records the update does not mention are
    preserved verbatim; closed opportunities stay in the dataset.
  * Provenance is preserved: verification.first_discovered and
    verification.imported_at come from the existing record.
  * Routine re-verification is not a material change. If only verification data
    differs, verification.last_updated and material_change are left alone.
  * Record-level freshness is deterministic: material content follows
    verification.last_updated, then verification.imported_at, then the envelope
    generated_at. Verification follows last_verified, then last_updated, then
    imported_at, then the envelope. An older record never overwrites a newer one.
  * At an equal envelope timestamp an update may only add a new record or replay
    an existing record identically. Any other difference is rejected.
  * The merged result is validated in full BEFORE the canonical file is touched,
    and the write is atomic, so a bad update can never leave a broken dataset.
  * Local merges are serialized with an advisory lock file so two processes
    cannot both read the same canonical snapshot and lose one update.

Usage:
    python3 tools/merge_opportunities.py --update research-update.json
    python3 tools/merge_opportunities.py --update u.json --dry-run
    python3 tools/merge_opportunities.py --update u.json --out /tmp/merged.json
"""

import argparse
import copy
import fcntl
import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate_opportunities import (  # noqa: E402
    DEFAULT_DATASET,
    load_schema,
    validate_dataset,
)


class MergeError(Exception):
    """Raised when an update must be rejected. The canonical file is untouched."""


def _load(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise MergeError(f"{path}: file not found")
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
    """The record minus verification: the actual program facts."""
    payload = copy.deepcopy(record)
    payload.pop("verification", None)
    return payload


def _freshness(record, envelope_stamp, fields):
    verification = record.get("verification") or {}
    return tuple([str(verification.get(field) or "") for field in fields] + [str(envelope_stamp)])


def _merge_record(old, new, canonical_stamp, update_stamp):
    """Return (record, outcome) where outcome is material|reverified|unchanged.

    Material content and verification data are merged independently, so a
    routine re-check cannot move last_updated and an older material revision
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
    if old_verification.get("first_discovered"):
        merged["verification"]["first_discovered"] = old_verification["first_discovered"]
    if old_verification.get("imported_at"):
        merged["verification"]["imported_at"] = old_verification["imported_at"]

    # last_updated/material_change describe material content only.
    if material_equal:
        merged["verification"]["last_updated"] = old_verification.get("last_updated")
        merged["verification"]["material_change"] = old_verification.get("material_change")
    elif material_source is new:
        update_date = _date_only(update_stamp)
        candidate = max(
            value
            for value in (
                new_verification.get("last_updated"),
                update_date,
                old_verification.get("last_updated"),
            )
            if value
        )
        merged["verification"]["last_updated"] = candidate
        changed = _diff(old, merged)
        merged["verification"]["material_change"] = (
            new_verification.get("material_change")
            or "Updated: " + ", ".join(changed[:6])
            or None
        )
    else:
        merged["verification"]["last_updated"] = old_verification.get("last_updated")
        merged["verification"]["material_change"] = old_verification.get("material_change")

    if merged == old:
        return merged, "unchanged"
    if not material_equal and material_source is new:
        return merged, "material"
    return merged, "reverified"


def merge_datasets(canonical, update, schema=None):
    """Merge `update` into `canonical` and return (merged_dataset, summary).

    Raises MergeError for invalid data, a stale update, or a conflicting identity.
    Nothing is written.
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

    canonical_stamp = _stamp(canonical["generated_at"])
    update_stamp = _stamp(update["generated_at"])
    if update_stamp < canonical_stamp:
        raise MergeError(
            "update is stale: generated_at "
            f"{update['generated_at']} is older than the canonical {canonical['generated_at']}"
        )

    by_id = {record["cycle_id"]: record for record in canonical["records"]}
    summary = {"added": [], "material": [], "reverified": [], "unchanged": [], "preserved": []}

    for record in update["records"]:
        cycle_id = record["cycle_id"]
        existing = by_id.get(cycle_id)

        if existing is None:
            fresh = copy.deepcopy(record)
            fresh["verification"]["first_discovered"] = record["verification"].get("first_discovered")
            fresh["verification"]["imported_at"] = _date_only(update_stamp)
            # The contract makes material_change null on first import: there is no
            # earlier revision for it to describe, and a new record must not be
            # presented as a material update of an existing one.
            fresh["verification"]["material_change"] = None
            by_id[cycle_id] = fresh
            summary["added"].append(cycle_id)
            continue

        if existing["program_id"] != record["program_id"]:
            raise MergeError(
                f"cycle_id '{cycle_id}' already belongs to program_id "
                f"'{existing['program_id']}', not '{record['program_id']}' — refusing to "
                "reuse an identity for a different program"
            )

        merged, outcome = _merge_record(existing, record, canonical_stamp, update_stamp)
        if update_stamp == canonical_stamp and merged != existing:
            raise MergeError(
                f"equal-timestamp conflict for {cycle_id}: an update at the canonical "
                "timestamp may only add records or replay an existing record identically"
            )
        by_id[cycle_id] = merged
        summary[outcome].append(cycle_id)

    touched = set(summary["added"]) | set(summary["material"]) | set(summary["reverified"]) | set(summary["unchanged"])
    summary["preserved"] = sorted(set(by_id) - touched)

    merged_dataset = {
        "schema_version": canonical["schema_version"],
        "kind": "snapshot",
        "generated_at": update["generated_at"],
        "cycle_focus": update.get("cycle_focus") or canonical["cycle_focus"],
        "records": [by_id[key] for key in sorted(by_id)],
    }

    errors, _ = validate_dataset(merged_dataset, schema)
    if errors:
        raise MergeError(
            "merged dataset would be invalid, refusing to write:\n  - " + "\n  - ".join(errors[:10])
        )

    if len(merged_dataset["records"]) < len(canonical["records"]):
        raise MergeError("merge would remove records; this must never happen")

    return merged_dataset, summary


class _MergeLock:
    """Advisory exclusive lock around one read-merge-write operation.

    `flock` serializes cooperating local processes on the same canonical file.
    It is deliberately a local safety mechanism, not a substitute for the
    repository revision check that a future remote publisher must perform.
    """

    def __init__(self, target, timeout=10.0):
        self.target = Path(target)
        self.timeout = timeout
        self.path = self.target.with_name("." + self.target.name + ".lock")
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "a+", encoding="utf-8")
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    self.handle.close()
                    self.handle = None
                    raise MergeError(
                        f"another merge is holding {self.path}; timed out after {self.timeout:g}s"
                    )
                time.sleep(0.05)

    def __exit__(self, exc_type, exc, tb):
        if self.handle is not None:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.handle.close()
                self.handle = None
        return False


def _write_atomic(path, dataset):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(dataset, indent=2, ensure_ascii=False, sort_keys=True) + "\n"

    handle, temp_path = tempfile.mkstemp(dir=str(path.parent), prefix=".opportunities-", suffix=".json")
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


def _print_summary(summary, dataset, target, dry_run):
    total = len(dataset["records"])
    print(f"{'[dry run] would merge' if dry_run else '✓ merged'} into {target}")
    print(f"    records       {total}")
    for key in ("added", "material", "reverified", "unchanged", "preserved"):
        print(f"    {key:<13} {len(summary[key])}")
    if summary["added"]:
        print(f"    new ids:      {', '.join(sorted(summary['added'])[:8])}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Merge a validated research update into the canonical snapshot.")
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
    args = parser.parse_args(argv)

    target = args.out or args.canonical
    try:
        with _MergeLock(target, args.lock_timeout):
            canonical = _load(args.canonical)
            update = _load(args.update)
            merged, summary = merge_datasets(canonical, update)
            if not args.dry_run:
                _write_atomic(target, merged)
    except MergeError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2

    _print_summary(summary, merged, target, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
