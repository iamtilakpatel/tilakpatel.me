#!/usr/bin/env python3
"""Authoritative deployment-revision guard for the Pages deploy job.

The publisher checks production freshness twice (before the commit and after the
push), but a check that runs *before* the deployment queue is acquired can be
overtaken while the run waits. This guard is evaluated **inside** the
``pages-deploy`` concurrency group, immediately before ``actions/deploy-pages``:

* production still points at the revision the artifact was built from → deploy;
* production advanced → refuse, and report ``deferred`` so the newer revision's
  own gated deployment owns the site. An older artifact can never overwrite a
  newer production revision, and the artifact's content is never swapped for
  "whatever is at the tip".

The artifact is what gets deployed; this check only decides *whether* it may be.

Usage (from the deploy job, after checkout, inside the group)::

    python3 tools/check_deploy_revision.py \
      --artifact-ref "$ARTIFACT_REF" --repo-root . --gh-output "$GITHUB_OUTPUT"

Exit codes: ``0`` a decision was written (``deployed`` or ``deferred``),
``2`` invalid usage, ``3`` the decision cannot be made (missing or unknown
revision) — the job must then fail without deploying anything.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")


def write_outputs(path: str | None, values: dict[str, str]) -> None:
    if not path:
        return
    target = Path(path)
    with open(target, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def rev_parse(root: Path, ref: str) -> str | None:
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", f"{ref}^{{commit}}"],
        cwd=str(root),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def decide(artifact_ref: str, production_ref: str) -> str:
    """``deployed`` only when both revisions are known and identical."""
    if not artifact_ref or not production_ref:
        return "deferred"
    return "deployed" if artifact_ref == production_ref else "deferred"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--artifact-ref",
        default=os.environ.get("ARTIFACT_REF", ""),
        help="exact commit the Pages artifact was built from",
    )
    parser.add_argument("--repo-root", default=".", help="checkout of production")
    parser.add_argument(
        "--production-ref",
        default="",
        help="production revision (default: HEAD of the checked-out branch)",
    )
    parser.add_argument("--gh-output", default=os.environ.get("GITHUB_OUTPUT") or None)
    args = parser.parse_args(argv)

    artifact = (args.artifact_ref or "").strip().lower()
    if not SHA.fullmatch(artifact):
        print(
            "✗ deploy revision unknown: --artifact-ref must be the 40-character commit "
            f"the artifact was built from (got {args.artifact_ref!r}); nothing is deployed",
            file=sys.stderr,
        )
        return 3

    root = Path(args.repo_root)
    production = (args.production_ref or "").strip().lower()
    if not production:
        production = (rev_parse(root, "HEAD") or "").lower()
    if not SHA.fullmatch(production):
        print(
            "✗ deploy revision unknown: cannot resolve the production tip; nothing is deployed",
            file=sys.stderr,
        )
        return 3
    outcome = decide(artifact, production)
    write_outputs(
        args.gh_output,
        {
            "deploy_outcome": outcome,
            "artifact_ref": artifact,
            "production_ref": production,
        },
    )
    if outcome == "deployed":
        print(f"✓ deploying {artifact[:12]}: it is the current production revision")
        return 0

    print(
        f"• deployment deferred: production is {production[:12]} but the artifact was "
        f"built from {artifact[:12]}; refusing to deploy an older revision over a newer one"
    )
    print(
        "  The newer revision's own gated deployment owns the site. This run reports "
        "deployment_deferred, not published."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
