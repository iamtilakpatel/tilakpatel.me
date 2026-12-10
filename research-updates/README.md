# Research update inboxes

This folder is the only channel an external research process may use to propose changes
to the Student Resources Hub datasets. There are two, and they never mix:

| Dataset | Branch | File | Published as |
| --- | --- | --- | --- |
| Engineering opportunities (Schema 2.0) | `automation/opportunities-inbox` | `research-updates/incoming.json` | `/resources/opportunities.json` |
| Scholarships (Schema 1.0) | `automation/scholarships-inbox` | `research-updates/scholarships-incoming.json` | `/resources/scholarships.json` |

A submission goes to exactly one branch and changes exactly one file. A file for the
other dataset, a personal tracker backup or any additional path is rejected; it is
never silently ignored, and it never blocks valid submissions in either inbox. It is a transport, not a workspace: whatever is
pushed here is read as **data** by the trusted publishing workflow and then merged,
tested and deployed from `main`.

The full contract is [`docs/opportunities-data-contract.md`](../docs/opportunities-data-contract.md)
§15. This file is the short version.

## How to submit

1. Work on the branch for your dataset (`automation/opportunities-inbox`, or
   `automation/scholarships-inbox` for scholarships). Never submit to `main`.
2. Write the update to that branch's file (`research-updates/incoming.json`, or
   `research-updates/scholarships-incoming.json`).
3. Make **one commit that changes only that file**, then push it.
4. Do not edit this README, add scripts, add workflow files, commit lockfiles, or push
   binary files to this branch. A commit that touches anything other than that
   dataset's own submission file is rejected on its own. A rejected submission is
   reported and never withdraws valid work from the other dataset.

## What the file must contain

- A single JSON object with `schema_version: "2.0"` and `kind` set to `incremental`
  (or `snapshot` for a full replacement-shaped update — absent records are still
  preserved).
- `generated_at` in UTC, for example `2026-12-10T02:00:00Z`. It must not be older than
  the current `content/opportunities.json` value. Use a new timestamp for every
  submission; an old timestamp is reported and skipped.
- `records`: only the records that changed. Each record must carry its full set of
  required fields and its own `verification` block. Copy the structure of an existing
  record from `content/opportunities.json` rather than inventing fields.
- Records are identified by `cycle_id`, never by URL. Reusing a `cycle_id` for a
  different `program_id` is rejected.
- No personal tracker data (`saved`, `status`, `notes`, `next_action`, `reminder`), no
  credentials, no private repository links.

```jsonc
{
  "schema_version": "2.0",
  "kind": "incremental",
  "generated_at": "2026-12-10T02:00:00Z",
  "cycle_focus": "2027",
  "records": [
    // one complete record, exactly as it should appear in the published snapshot
  ]
}
```

Limits: the file must be a regular file, valid UTF-8, non-empty, and at most **1 MiB**.

### Scholarships differ

A scholarship submission uses `schema_version: "1.0"` and one complete scholarship
record per changed record, identified by `cycle_id`. The full rules are in
[`docs/scholarships-data-contract.md`](../docs/scholarships-data-contract.md); the
short version is the same: only changed records, a fresh `generated_at`, no personal
tracker data, no credentials, no private links, and no invented deadline, eligibility
rule, cost, source or verification date.

## Activation and rehearsal order

A push to this branch is a **real publishing attempt**, not a test: it fires the
notifier and starts the trusted publisher with `dry_run` defaulting to `false`. Never
push a synthetic or illustrative record to prove the connection. The approved order
is in [`docs/opportunities-data-contract.md`](../docs/opportunities-data-contract.md)
§15; in short:

1. Workflow files published to `main`, and the normal Pages deployment verified.
2. Inbox branch created from the approved production revision.
3. Remote dry run with `dry_run: true` and an **empty** inbox — no input, and three
   independent guards mean it cannot commit, push or deploy.
4. Automatic **no-op replay**: a byte-identical copy of one existing canonical record
   with a fresh `generated_at`. It must report `no_change`, with no commit and no
   deployment.
5. Only then the first genuine research update, reported `published` once the live
   endpoint matches the deployed dataset.

## What happens next

Pushing starts the branch's notifier (`inbox-notify.yml` or
`scholarships-inbox-notify.yml`), which does nothing but acknowledge. The trusted
publisher then **reconciles both inboxes**, validates each submission, merges it into
that dataset only, runs the dataset tests, builds the site, checks the privacy guard,
commits only the canonical files that actually changed, deploys, and polls both live
endpoints until they match the deployed revision. A dataset that did not change stays
byte-identical.

The publisher commits only on the exact production revision it validated. If `main`
moves during the run — even by a file unrelated to both datasets — it stops with
`stale_or_conflict` and pushes nothing; the submission stays in the inbox and the next
authorized run reconciles it. Inbox history is never truncated: a backlog larger than
the scan window fails loudly and is recovered with a bounded wider scan, never by
deleting or rewriting the branch.

The run summary and the `publish-outcome` artifact name one combined outcome plus a
state per dataset, drawn from:
`published`, `no_change`, `repaired_deployment`, `deployment_deferred`,
`invalid_update`, `stale_or_conflict`, `permission_failure`, `build_failure`,
`push_failure`, `deploy_failure` or `verification_failure`.

`published` means committed, deployed **and** both live endpoints verified. A commit
whose deployment was deliberately skipped is `deployment_deferred`: production
advanced past it, so its older artifact is never deployed and the newer revision's own
gated deployment is what goes live. It is not a publication and the site may briefly
serve the newer revision without the deferred run's records, so treat `deferred` as
"not yet live" until a later run verifies the endpoint.

A rejected submission is **not** deleted from the inbox. It stays in history and is
reported again on later runs, so fix it with a new submission instead of rewriting
history.

## Rules that never bend

- Routine re-verification publishes, but never claims a material programme change.
- An absent record is not a deletion; closed programmes stay with
  `availability: "closed"`.
- Availability, eligibility, relevance and personal progress are independent axes.
- Never invent a deadline, eligibility rule, cost, source or verification date.
