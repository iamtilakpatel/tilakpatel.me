#!/usr/bin/env python3
"""Fail-closed preflight for the shared release gate.

Every deployment path — a human push to ``main``, a manual ``workflow_dispatch``
of ``pages.yml``, and the automated research publisher through ``workflow_call``
— runs the same gate. A gate is only worth as much as the environment it runs
in: if Jinja2 is missing the build silently does less, if the IANA time-zone
database is absent the scholarship validator cannot verify a zone, and if Node is
missing the JavaScript data-rule suites must not be skipped.

This module proves the environment *before* any check runs, and exits non-zero
when a capability the gate relies on is unavailable. It imports no project code
and reads no dataset, so it cannot be influenced by research input.

Usage::

    python3 tools/preflight.py --require-node --require-pyyaml
    python3 tools/preflight.py                      # build dependencies only

Exit codes: ``0`` every required capability is present, ``1`` at least one is
missing (the gate must not continue).
"""

from __future__ import annotations

import argparse
import importlib
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_MINIMUM_PYTHON = (3, 11)
DEFAULT_MINIMUM_NODE_MAJOR = 18

#: Modules ``build.py`` imports unconditionally. A missing one means a silent
#: partial build, so it is required in every mode.
DEFAULT_MODULES = ("jinja2", "markdown")

#: Zones the scholarship validator and the release gate exercise. They cover a
#: fixed offset and a DST-observing zone, so a stub tzdata cannot pass.
REQUIRED_ZONES = ("UTC", "America/New_York", "Europe/London")


def _parse_version(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in text.strip().lstrip("v").split("."):
        digits = ""
        for character in chunk:
            if character.isdigit():
                digits += character
            else:
                break
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def check_python(minimum: tuple[int, int], errors: list[str]) -> str:
    if sys.version_info[:2] < minimum:
        errors.append(
            f"Python {minimum[0]}.{minimum[1]} or newer is required; "
            f"this interpreter is {sys.version.split()[0]}"
        )
    return f"python {sys.version.split()[0]}"


def check_modules(names: tuple[str, ...], errors: list[str]) -> str:
    for name in names:
        try:
            importlib.import_module(name)
        except Exception as exc:  # missing, broken or import-time failure
            errors.append(
                f"Python module '{name}' is unavailable ({type(exc).__name__}: {exc}); "
                "install it before running the release gate"
            )
    return "modules " + ", ".join(names)


def check_time_zones(errors: list[str]) -> str:
    for zone in REQUIRED_ZONES:
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            errors.append(
                f"IANA time zone '{zone}' is not available ({type(exc).__name__}: {exc}); "
                "the scholarship validator fails closed without a real tz database"
            )
    return "tz " + ", ".join(REQUIRED_ZONES)


def check_node(minimum_major: int, errors: list[str]) -> str:
    executable = shutil.which("node")
    if not executable:
        errors.append("Node is not installed; the JavaScript data-rule suites cannot run")
        return "node missing"
    try:
        proc = subprocess.run(
            [executable, "--version"], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError) as exc:
        errors.append(f"Node could not be executed ({type(exc).__name__}: {exc})")
        return "node unusable"
    version = proc.stdout.strip()
    if proc.returncode != 0:
        errors.append(f"'node --version' failed with exit {proc.returncode}")
        return "node unusable"
    parsed = _parse_version(version)
    if not parsed or parsed[0] < minimum_major:
        errors.append(f"Node {minimum_major}+ is required; found {version or 'unknown'}")
    return f"node {version}"


def run(
    *,
    modules: tuple[str, ...] = DEFAULT_MODULES,
    require_node: bool = False,
    require_pyyaml: bool = False,
    minimum_python: tuple[int, int] = DEFAULT_MINIMUM_PYTHON,
    minimum_node_major: int = DEFAULT_MINIMUM_NODE_MAJOR,
) -> tuple[int, list[str], list[str]]:
    """Return ``(exit_code, verified, errors)`` without printing anything."""
    errors: list[str] = []
    verified = [check_python(minimum_python, errors)]
    required = tuple(modules) + (("yaml",) if require_pyyaml else ())
    verified.append(check_modules(required, errors))
    verified.append(check_time_zones(errors))
    if require_node:
        verified.append(check_node(minimum_node_major, errors))
    return (1 if errors else 0), verified, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--require-module",
        action="append",
        default=list(DEFAULT_MODULES),
        help=f"Python module the gate needs (repeatable; default {', '.join(DEFAULT_MODULES)})",
    )
    parser.add_argument(
        "--require-pyyaml",
        action="store_true",
        help="also require PyYAML (the workflow contract tests fail, never skip, without it)",
    )
    parser.add_argument(
        "--require-node", action="store_true", help="also require a usable Node runtime"
    )
    parser.add_argument(
        "--min-python",
        default=".".join(str(part) for part in DEFAULT_MINIMUM_PYTHON),
        help=f"minimum Python version (default {'.'.join(str(p) for p in DEFAULT_MINIMUM_PYTHON)})",
    )
    parser.add_argument("--min-node-major", type=int, default=DEFAULT_MINIMUM_NODE_MAJOR)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    minimum = _parse_version(args.min_python)
    if len(minimum) < 2:
        print(f"✗ preflight: --min-python {args.min_python!r} is not a version", file=sys.stderr)
        return 1

    code, verified, errors = run(
        modules=tuple(args.require_module),
        require_node=args.require_node,
        require_pyyaml=args.require_pyyaml,
        minimum_python=(minimum[0], minimum[1]),
        minimum_node_major=args.min_node_major,
    )
    if errors:
        print(f"✗ release-gate preflight failed ({len(errors)} problem(s)):", file=sys.stderr)
        for error in errors:
            print(f"    - {error}", file=sys.stderr)
        return code
    if not args.quiet:
        print("✓ release-gate preflight passed: " + " · ".join(verified))
    return 0


if __name__ == "__main__":
    sys.exit(main())
