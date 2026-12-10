# Opportunities data contract

The operational contract for `content/opportunities.json`, the dataset behind the
Student Resources Hub at [`/resources/`](https://tilakpatel.me/resources/).

Read this before changing the dataset, and before connecting any external research
process to it.

**Status:** Schema `2.0`, implemented and enforced by the build and by
`tools/validate_opportunities.py`. Unattended research updates are accepted through a
guarded GitHub Actions pipeline described in §15: an untrusted submission inbox, a
trusted merge-and-publish job, and live-endpoint verification. There is no schedule,
no third-party service and no long-lived credential.

---

## 1. What this data is, and what it is not

- It is a **public** index of engineering opportunities for high-school students.
- It is **research**, not a personal recommendation and not a verdict about any
  student. Every record states what a programme publishes and how recently that was
  checked, using `verification` (§4). A record never asserts that a given student is
  eligible, admitted, or likely to succeed.
- It is **not personal**. Saved items, application statuses, notes, next actions and
  reminder dates live only in a visitor's browser (§11) and must never appear here.

Everything in this file ships to the public: the JSON is served at
`/resources/opportunities.json`, embedded in the page, and readable by anyone.
Treat every field as public text.

---

## 2. Files and their roles

| Path | Role |
| --- | --- |
| `schemas/opportunities.schema.json` | Source of truth for every enum and the field allowlist. The validator reads its enums directly, so schema and code cannot drift. |
| `content/opportunities.json` | The **canonical snapshot**. Always complete, never a patch. |
| `tools/validate_opportunities.py` | Structural validation. Also imported by `build.py`. Dependency-free; exit `0` only when publishable. |
| `tools/merge_opportunities.py` | Merges a research update into the canonical snapshot; serialized with a local advisory lock; exits `2` on rejection and leaves the canonical file untouched. |
| `tools/migrate_legacy_opportunities.py` | One-time, auditable record of each legacy row's classification. Kept as an audit trail; not part of the publishing path. |
| `tools/test_opportunities.py` | Data-layer tests: validation, merge freshness, locking, privacy, canonical dataset, build gate. |
| `tools/test_build_recovery.py` | Isolated staged-build and directory-replacement tests. |
| `tools/test_resources_data.js` | Browser data-rule tests (`node --test tools/test_resources_data.js`). |
| `tools/test_resources_render.py` | Server-rendering, escaping and URL-safety tests. |

Updates are **separate inputs** (`--update some-file.json`), never a replacement for
the canonical file.

---

## 3. Envelope

```json
{
  "schema_version": "2.0",
  "kind": "snapshot",
  "generated_at": "2026-12-09T02:25:00Z",
  "cycle_focus": "2026-2027",
  "records": []
}
```

| Field | Required | Rules |
| --- | --- | --- |
| `schema_version` | yes | Exactly `"2.0"`. Bumped only for a breaking shape change. |
| `kind` | yes | `snapshot` or `incremental`. The canonical file is always `snapshot`; updates may be either. |
| `generated_at` | yes | ISO-8601 UTC (`...Z`). **Must not be older** than the dataset it replaces. |
| `cycle_focus` | yes | Non-empty string, e.g. `"2026-2027"`. |
| `records` | yes | At least one record. |

No other top-level key is allowed.

---

## 4. Record

One record per **programme per application cycle**. Every field is required by the
schema; use `null` / `[]` / `"unknown"` where evidence is missing rather than
guessing.

### Identity

| Field | Type | Rules |
| --- | --- | --- |
| `cycle_id` | slug | **Unique.** Identity of *this programme in this cycle*. Must start with `<program_id>-`. Never derived from a URL. |
| `program_id` | slug | Identifies the underlying programme across cycles. Several `cycle_id`s may share one `program_id`. |
| `cycle` | `"YYYY"` or `"ongoing"` | Application cycle. Rolling programmes use `ongoing`. |

### Content

| Field | Type | Rules |
| --- | --- | --- |
| `title` | string | Programme name as published. |
| `organization` | string | Awarding or hosting organisation. |
| `category` | enum (9) | Coarse, student-facing grouping; see §5. |
| `record_type` | enum (11) | Finer shape; see §5. |
| `disciplines` | array, ≥1, unique | Enum values only. |
| `summary` | string | One or two sentences a student can scan. |
| `responsibilities` | array of strings | What the student actually does. Empty when the source did not say. |
| `deliverables` | array of strings | Expected technical output. Empty when unknown. |
| `tags` | array of strings | Free-form, lowercase. |

### Links

| Field | Type | Rules |
| --- | --- | --- |
| `official_url` | url or null | `http:`/`https:` only. Any other scheme fails validation. |
| `application_url` | url or null | Only when the source distinguishes a separate form from the programme page. |
| `sources` | array of urls | Supporting sources preserved from the review. Empty when none were recorded. |

**URLs are not identifiers.** Two programmes may share an official site, and two
cycles of one programme certainly will. Repeated URLs are valid and produce only an
informational warning.

### Logistics

`location` — `{country (ISO-2|null), region, city, remote (bool|null), notes}`

`duration` — `{weeks_min, weeks_max, notes}` (numbers or null; min ≤ max)

`dates` — `{opens, deadline, deadline_confidence, program_start, program_end, rolling, notes}`

- Dates are `YYYY-MM-DD` or `null`.
- `deadline_confidence`: `confirmed | reported | expected | unknown`.
- `notes` carries display text for windows with no exact date (e.g. "Applications
  were expected to open around January–February 2027"). No date is ever invented to
  fill a gap.

`availability` — `open_verified | open_reported | expected | conditional | rolling | closed | unknown | watch | not_applicable`

`format` — `in_person | hybrid | remote | unknown`

### Eligibility — published requirements only

```json
{
  "status": "stated | conditional | unknown",
  "min_age": 14, "max_age": 17,
  "age_reference": "program_start | application_deadline | unknown",
  "grade_min": 9, "grade_max": 12,
  "citizenship": {"requirement": "any | us_citizen | us_person | unknown", "notes": null},
  "work_authorization": {"required": null, "notes": null},
  "residency": {"requirement": "any | national | state | local | unknown", "states": [], "notes": null},
  "notes": null
}
```

Rules:

- Record **what the source published**, never a verdict on a particular student.
- `age_reference` is `unknown` unless the source said which date the age is measured
  against. Do not assume the programme start date.
- Do not assume citizenship, residency or work authorisation. `unknown` is the
  correct value when unstated; `required: null` means "not established".
- `status: stated` means the requirements are documented, not that they are complete.

`academic_prerequisites` — `{required: [], recommended: [], notes}`

### Money

```json
{
  "cost_type": "free | paid | stipend | mixed | unknown",
  "currency": "USD",
  "application_fee": null, "tuition_min": null, "tuition_max": null,
  "additional_costs": null, "stipend": null,
  "financial_aid": null, "notes": null
}
```

Always structured — a free-text cost string is rejected. Cost, stipend and city are
separate fields; never combine them into one string.

### Judgement and provenance

`residential` — `{available: bool|null, notes}`

`selectivity` — `{level: "open | competitive | highly_selective | unknown", evidence}`.
`unknown` whenever no acceptance data was published.

`relevance` — `{level: "high | moderate | exploratory | low", rationale}`.
`rationale` is required and non-empty: the UI never shows an unexplained badge.
Relevance is an editorial opinion, not a claim about the programme.

`verification` — `{status, first_discovered, imported_at, last_verified, last_updated, material_change}`

| Field | Meaning | Rules |
| --- | --- | --- |
| `status` | `reported` (source read, not re-checked), `verified` (re-checked), `unverified` (no source reviewed), `stale` (past review window) | `verified` **requires** `last_verified` and at least one source. |
| `first_discovered` | When the opportunity was genuinely first found | `null` when that history is unknown. **Never invent it.** |
| `imported_at` | When the record entered this dataset | Required. Distinct from `first_discovered`. |
| `last_verified` | Last re-check | `null` if never re-checked. |
| `last_updated` | Last **material** change | Routine re-verification must not move this. |
| `material_change` | One-line summary of the last material change | `null` on first import. |

---

## 5. Enums

**`category`** (9) — `employment_internship`, `engineering_apprenticeship`,
`university_research`, `mentored_research_program`, `mentored_technical_project`,
`educational_program`, `competition`, `community_organization`, `outreach_target`

This deliberately separates the kinds a single-letter scheme would conflate:
employment internships, university research, paid mentored research programmes,
educational programmes, competitions, and direct outreach.

**`record_type`** (11) — `internship`, `apprenticeship`, `faculty_lab_research`,
`summer_research_program`, `mentored_technical_project`, `competition`,
`summer_camp`, `workshop_series`, `experiential_program`, `club_organization`,
`outreach_contact`

**`disciplines`** — `aerospace`, `rocketry_propulsion`, `mechanical`, `robotics`,
`embedded_avionics`, `electronics`, `cad_simulation`, `prototyping`,
`manufacturing_testing`, `lab_research`

**`verification.status`** — see §4.
**`relevance.level`** — `high | moderate | exploratory | low`
**`eligibility.status`** — `stated | conditional | unknown`
**`age_reference`** — `program_start | application_deadline | unknown`
**citizenship / residency requirements** — `any | us_citizen | us_person | unknown` /
`any | national | state | local | unknown`
**`cost_type`** — `free | paid | stipend | mixed | unknown`
**`selectivity.level`** — `open | competitive | highly_selective | unknown`
**`deadline_confidence`** — `confirmed | reported | expected | unknown`

Add a new enum value to `schemas/opportunities.schema.json` **first**; the validator
picks it up automatically. Never add a value only in data.

---

## 6. Four independent axes

These are separate on purpose and must not be collapsed into one status:

| Axis | Field | Answers |
| --- | --- | --- |
| Availability | `availability` | Is there an application open right now? |
| Eligibility | `eligibility.*` | What does the programme publish as requirements? |
| Relevance | `relevance.level` | Is it worth a student's attention? |
| Personal progress | browser only (§11) | Where is this student in their own process? |

A programme can be `open_reported` while its published requirements exclude a given
student (`min_age: 16`, `residency: local`). That is a valid record. It must be
presented as "here are the published requirements", never as "you are eligible".

`availability: "not_applicable"` is reserved for `outreach_target` records, which
have no application process at all and are shown in their own group.

---

## 7. Validation requirements

`build.py` validates before it touches the previous output. A failure exits non-zero
and leaves `dist/` untouched, so the last good site stays live.

Hard errors:

- Envelope/schema-version problems, unparseable `generated_at`, empty `records`.
- Unknown fields anywhere in a record (the schema is the allowlist).
- Duplicate `cycle_id`; `cycle_id` not prefixed by its `program_id`.
- A `cycle_id` re-pointed at a different `program_id`.
- Any enum value outside the schema.
- Non-`http(s)` URLs in `official_url`, `application_url`, or `sources`.
- Invalid dates; `deadline` earlier than `opens`; contradicted min/max pairs.
- Free-text `cost`.
- `verification.status: "verified"` without `last_verified` and a source.
- A date that postdates the record's own `imported_at` where the schema forbids it.
- **Personal application data** — any key named `progress`, `personal`,
  `personal_progress`, `application_status`, `application_progress`, `favorite`,
  `favourite`, `favorites`, `saved`, `shortlist`, `reminder`, `reminder_on`,
  `reminders`, `next_action`, `private_notes`, or `decision`, at any depth.

Deliberately **not** errors:

- Repeated URLs (valid by design).
- Values that merely *contain* phrases like "Not pursuing" — those are legitimate
  public words, and the check is key-based, never string-based.
- Public `availability`, `verification.status`, `eligibility.status` and
  `eligibility.notes` fields.

Run it directly:

```bash
python3 tools/validate_opportunities.py
python3 tools/validate_opportunities.py path/to/file.json
```

---

## 8. Merge semantics

```bash
python3 tools/merge_opportunities.py --update research-update.json
python3 tools/merge_opportunities.py --update u.json --dry-run
python3 tools/merge_opportunities.py --update u.json --out /tmp/merged.json
```

1. The canonical dataset and the update are **both validated first**. Either failing
   means nothing is written.
2. A **stale** update (`generated_at` older than the canonical) is rejected.
3. Records are matched by `cycle_id` only. No URL matching, ever.
4. **An absent record is not a deletion.** Records the update does not mention are
   preserved verbatim, including closed opportunities.
5. Provenance wins: `first_discovered` and `imported_at` come from the existing
   record and are never rewritten by an update. A brand-new record starts with
   `material_change: null` even if the update supplied a note.
6. A changed data field counts as material: `last_updated` moves to the later of the
   incoming `last_updated` / update date, and `material_change` is set to the provided
   summary, or to an automatic `Updated: dates.deadline, availability` list.
7. **Routine re-verification is not material.** If only `verification` data differs,
   `last_updated` and `material_change` are left alone and the record is reported as
   `reverified`.
8. The merged result is validated **again**, must not contain fewer records than the
   canonical file, and is written **atomically** (temp file + `os.replace`).

Exit codes: `0` merged, `2` rejected. Manual and automated callers must treat
anything non-zero as "canonical unchanged".

### Provenance and freshness rules

Record-level provenance, not just envelope freshness, decides every merge — in the
Python tool and in the browser:

- **Material content** is compared using `last_updated`, then `imported_at`, then the
  envelope `generated_at`.
- **Verification data** is compared using `last_verified`, then `last_updated`, then
  `imported_at`, then the envelope `generated_at`.
- A record that is older at the record level **never overwrites** a newer one, even
  when the update envelope is newer.
- **Equal freshness with different content is a conflict.** An import (or the CLI)
  rejects it and leaves the canonical file untouched; a browser refresh keeps the
  existing record and reports the conflict.
- An identical replay at equal timestamps is accepted as a no-op. At an equal
  envelope timestamp an update may only add a new record or replay an existing
  record identically.

### Concurrency safeguards

- **Local merges are serialized.** The CLI takes an exclusive advisory `flock` on
  `.<name>.lock` around the whole read-merge-write and waits up to `--lock-timeout`
  seconds (default 10). On timeout it exits `2` without writing. The lock file is a
  local scratch artifact and is never committed.
- **Atomic replacement.** The canonical file is replaced with a temp file and
  `os.replace`, so a crash mid-write cannot leave a partially written dataset.
- **Remote publishers need more.** A local file lock cannot span machines, so the
  remote publisher in §15 instead uses optimistic concurrency: it reads the current
  production revision, merges, re-checks that the revision did not move, and pushes
  fast-forward only. If production advanced, it re-derives the merge and refuses to
  push anything that is not byte-identical to what was built and tested.

---

## 9. Two import workflows that never cross over

The page exposes them as separate controls, and the formats are mutually rejected.

| Workflow | Accepts | Touches | Never touches |
| --- | --- | --- | --- |
| **Opportunity data** | Envelope with `schema_version: "2.0"` and `records[]` | `tpr.resources.v1.datasetCache`, via a `cycle_id` union | Personal data |
| **Personal backup** | `{kind: "personal_backup", personal: {...}}` | `tpr.resources.v1.personal` | The research dataset |

Importing opportunity data merges by `cycle_id` in the browser too — absent records
are preserved — so an import can never delete a record, and personal entries are
untouched because they live in a different key. The browser merge applies the same
record-level freshness rules as the Python tool (§8). Restoring a tracker backup
validates and cleans entries, then replaces only the personal key.

The published dataset is also merged into the browser copy, never written over it. A
cached copy with newer record-level provenance wins at load time, and a refresh unions
the two by `cycle_id`, so an older published dataset can never silently remove or
downgrade records that were imported locally.

---

## 10. Unlisted, not private

`/resources/` is deliberately **unlisted but public**:

- `<meta name="robots" content="noindex, nofollow">` on the page.
- No entry in the global navigation.
- No `/resources.html` alias and no sitemap entry.
- Anyone with the URL can read every record.

Never describe the dataset as confidential. The content is public; only a visitor's
personal tracker data stays in their browser.

---

## 11. Personal data (browser only)

Separate `localStorage` keys under `tpr.resources.v1.`:

| Key | Contents | Written by |
| --- | --- | --- |
| `personal` | `{[cycle_id]: {status, note, favorite, next_action, reminder_on, updated_at}}` | The visitor, on change, and the unified tracker |
| `datasetCache` | Last merged **public** dataset envelope | The page, after a successful fetch or import |
| `prefs` | Filter and view preferences | The page |

Statuses: `not_started`, `interested`, `preparing`, `applied`, `interview`,
`waitlisted`, `accepted`, `rejected`, `not_pursuing`, `watch_next_cycle`, `completed`.

Scholarships use their own keys and enum, documented in
[`scholarships-data-contract.md`](scholarships-data-contract.md) §11. The unified
tracker at `/resources/tracker/` reads and writes both maps without merging them, and
writes each edit back in that module's existing shape.

**Backups.** Engineering v1 files (`kind: "personal_backup"`,
`schema_version: "1.0"`, `personal`) still import unchanged on the engineering page and
the tracker. The tracker can also export and restore the combined
`schema_version: "2.0"` file (`personal` + `scholarships`, optional profile). v2 is a
personal-only envelope: it is never accepted as research data, and the tracker rejects
research snapshots. Merge is the default; a timestamp only decides when **both**
records carry a valid one, and any conflict — including a newer copy that would erase a
note or recorded award — is presented for an explicit choice rather than overwritten.
Replace requires confirmation and affects only the selected modules. One byte limit
applies to export and import alike, and an edit made in an outdated tab is applied to
the freshly re-read record instead of clobbering it. See the scholarship contract §11
for the full validation, concurrency and rollback rules.

Guarantees:

- No personal value is ever written into `content/opportunities.json`, `content/data.json`,
  any test fixture, any document, or any generated page.
- No account, server, or cloud sync. Clearing browser data deletes it. Exported backup
  files are the visitor's responsibility and may contain private notes.
- Reminder dates are display-only. Nothing is emailed, pushed, or scheduled.
- Tests and documentation use synthetic values only.

---

## 12. Build, output and publishing safety

A build must never destroy the last working site.

1. `content/opportunities.json` is validated **before** any output path is touched, so
   invalid data stops the build while `dist/` keeps its previous contents.
2. Pages are rendered into `.build-tmp/`, not `dist/`. Any failure while generating
   pages or copying assets removes the partial staging tree and leaves `dist/`
   byte-identical.
3. `os.replace()` cannot atomically replace an **existing non-empty directory**
   (`ENOTEMPTY`). `commit_output()` therefore moves `dist/` to `.build-prev/`, moves
   staging into place, then deletes the backup. If the second rename fails, the backup
   is moved back and the exception is re-raised.
4. `.build-tmp/` and `.build-prev/` are Git-ignored; a stale `.build-prev/` from a
   crashed run is cleared on the next successful commit.

The published dataset is written to `dist/resources/opportunities.json` from the
canonical file. Never edit `dist/` as a source of a fix.

**Automatic publishing is narrow and guarded.** Research updates arrive through the
inbox branches described in §15 and are merged, tested, built, privacy-scanned and
verified by the trusted publisher. Until the unified publisher is activated
(Release B, `docs/shared-publishing-design.md` §17), that is
`.github/workflows/update-opportunities.yml` for the engineering dataset; the
candidate replacement is `.github/workflows/publish-research-updates.yml`, which
reconciles both inboxes and commits either canonical file. Either pipeline may commit
only a canonical dataset file, only from trusted code on `main`, and only after a
validator and merge utility accepted the input. It has no access to personal data and
cannot deploy a dataset it did not just build. No other automation exists: nothing
runs on a timer, no API key is stored, and no third party can write to the dataset.

**One release gate for every deployment path.** `pages.yml` is the only deployment
workflow, and it is shared by a human push to `main`, a manual dispatch and the
automated publisher (through `workflow_call`). Its build job runs a fail-closed
preflight (Python, Jinja2, Markdown, PyYAML, Node, IANA time zones), validates **both**
canonical datasets, builds, runs the data/merge/rendering/rule suites, and then runs
`tools/check_privacy.py` against the freshly generated site and both datasets
**before** the artifact is uploaded. A failed guard fails the build job, so no
artifact exists and nothing is deployed — on any path, not only the automated one.
Inside the `pages-deploy` queue, the deploy job compares the artifact's revision with
current production and refuses to deploy an older revision over a newer one. There is
exactly one implementation of each check; callers invoke the tools, they do not
re-implement them.

---

## 13. Update procedure

```bash
# 1. research update (kind snapshot or incremental, new generated_at)
#    written outside content/, so a rejected update is never canonical
python3 tools/validate_opportunities.py /tmp/research-update.json
python3 tools/merge_opportunities.py --update /tmp/research-update.json --dry-run
python3 tools/merge_opportunities.py --update /tmp/research-update.json

# 2. verify and build
python3 tools/validate_opportunities.py content/opportunities.json
python3 tools/test_opportunities.py
python3 tools/test_build_recovery.py
python3 tools/test_resources_render.py
node --test tools/test_resources_data.js
python3 build.py

# 3. review dist/resources/ over http:// — both themes, 320-1440 px
# 4. commit source only; deployment needs separate authorization
```

Review the dry-run report before writing. It must show the expected added / material /
reverified / preserved counts, and `0 added` on a replay of an already-merged update.

---

## 14. Never do this

- Add a personal status, note, favourite, reminder or next action to the dataset.
- Derive a record identity from a URL.
- Delete a record because a programme closed — set `availability: "closed"` and keep it.
- Invent a `first_discovered` date, a deadline, an eligibility rule, a cost, or a source.
- Mark a record `verified` without re-reading the official page on a known date.
- Treat a repeated URL as a duplicate record.
- Publish the dataset by editing `dist/`.
- Put a real student note, decision or reminder into a test fixture or document.
- Add a workflow step that executes, imports or checks out anything from the inbox branch.

---

## 15. Unattended research updates

> **Candidate change, implemented locally, not activated.**
> [`docs/shared-publishing-design.md`](shared-publishing-design.md) §14–§18 describe
> the unified publisher (`publish-research-updates.yml`) that replaces
> `update-opportunities.yml` for **both** datasets on activation. Until that commit is
> deployed, the pipeline described below is the production path. On activation this
> section is superseded: one workflow, workflow-level group `opportunities-publish`
> (the retired publisher's group name, kept so a queued old run serializes with the
> new one), both inbox histories reconciled on every run, both endpoints verified, and
> only the two canonical files committable. Nothing below is remotely verified yet.

An external research assistant (currently ChatGPT, working from a personal account)
may propose updates without a human editing files. The pipeline that accepts them is
deliberately split into an **untrusted transport** and a **trusted publisher**, and it
can only ever change one file: `content/opportunities.json`.

### Submission contract

Push **exactly one commit** to the branch `automation/opportunities-inbox` that changes
**exactly one path**: `research-updates/incoming.json`. Nothing else in that commit may
change; do not add scripts, workflow files, lockfiles, dependencies or binary assets.

The file must be:

| Requirement | Rule |
| --- | --- |
| Type | Regular file. Symlinks and submodules are rejected. |
| Encoding | UTF-8, no NUL bytes, optional BOM tolerated. |
| Size | Non-empty and at most **1 MiB** (the current full snapshot is ~110 KiB). |
| Format | A single JSON object, schema `2.0`, accepted by `tools/validate_opportunities.py`. |
| Kind | `incremental` or `snapshot`. Records absent from the update are preserved. |
| Freshness | `generated_at` must not be older than the canonical dataset. Strictly older is reported and skipped. |
| Identity | Records matched by `cycle_id` only. Reusing one `cycle_id` for a different `program_id` is rejected. |
| Personal data | No tracker keys (`saved`, `status`, `notes`, `next_action`, `reminder` …), no credentials, no private repository URL. |

At an equal `generated_at` an update may only add a record or replay an existing record
byte-for-byte; any other difference is rejected as `stale_or_conflict`. Routine
re-verification is published but never sets `verification.material_change` (§8).

### How a submitted update is processed

1. `inbox-notify.yml` runs on the inbox push. It has `permissions: {}`, checks out
   nothing, reads no secret, and only logs an acknowledgement. GitHub executes a
   `push` workflow from the pushed commit, so this file must stay incapable of harm.
2. The trusted publisher starts on that workflow's `completed` event. A
   `workflow_run` run uses the default branch's code and `GITHUB_REF=main`, which is
   what the `github-pages` environment requires. The job starts only when the
   notifier succeeded, the event was a `push`, the notifier is the one approved for
   the branch it names (`Research inbox notify` ↔ `automation/opportunities-inbox`,
   `Scholarship inbox notify` ↔ `automation/scholarships-inbox`), the triggering
   commit is reachable from that inbox branch, and the repository matches.
3. The job checks out **trusted `main`**, never the inbox branch. It fetches the inbox
   ref and reads the submission blob with `git cat-file`, as data.
4. The prepare stage inspects every submission commit in the inbox scan window (100
   by default), oldest first, and validates each one. Rejected commits are reported
   individually; they never block a later valid submission and never withdraw valid
   staged work from the other dataset. The scan is not silently truncated: more than
   100 matching commits fails loudly with `stale_or_conflict` and applies nothing,
   and is recovered with a bounded `--history` (≤ 500) or a single `--update-commit`.
5. Valid submissions are merged onto the current production dataset with
   `merge_datasets`, then staged in the worktree.
6. The existing test suite, `build.py` and the privacy guard run against the staged
   result. Only then is `content/opportunities.json` committed and pushed
   fast-forward. A push rejected because production moved triggers a re-merge; if the
   merged bytes would differ from what was built and tested, the run stops as
   `stale_or_conflict` instead of publishing untested output.
7. The deploy job calls `pages.yml` through `workflow_call` with the exact production
   commit, because a `GITHUB_TOKEN` push does not trigger `push` workflows.
8. `verify` polls `https://tilakpatel.me/resources/opportunities.json` until it serves
   the deployed snapshot. Publication is **never** reported before this succeeds.

### Reconciliation, not a queue

The inbox branch is durable storage; a run is not a queue item. Every run re-reads
inbox history, so a cancelled, failed or superseded run cannot lose a submission: the
next run applies whatever is still unapplied. Concurrency group
`opportunities-publish` with `cancel-in-progress: false` prevents two reconcilers, and
the `pages` group is shared with human deploys.

A backlog larger than one run can process (40 unapplied submissions) fails **loudly**
with `stale_or_conflict` and applies nothing, rather than silently dropping the
remainder. A submission older than the canonical `generated_at` is reported and
skipped, never applied out of order.

### No-change and repair semantics

- An identical replay, or an update that only moves the envelope `generated_at`,
  changes no records: no commit, no deployment. Outcome `no_change`.
- When git is current but the live endpoint serves an older dataset, the run deploys
  again without committing anything. Outcome `repaired_deployment`. This is the
  recovery path for a deployment that failed after a successful push.
- A deployment failure after a commit leaves `main` updated and the site stale. The
  next run repairs it through the same path.

### Outcomes

| Outcome | Meaning |
| --- | --- |
| `published` | Committed, deployed and live-verified. |
| `no_change` | Nothing to publish; live dataset already current. |
| `repaired_deployment` | Dataset already current in git; deployment was repaired and verified. |
| `validated_only` | Manual dry run: validated and built, nothing pushed. |
| `invalid_update` | Malformed, oversized, unsafe or schema-invalid submission. |
| `stale_or_conflict` | Stale, conflicting, equally-fresh, or over-capacity backlog. |
| `permission_failure` | The token may not push to the production branch. |
| `build_failure` | Tests, build or privacy guard failed; nothing pushed. |
| `push_failure` | Push rejected for a non-permission, non-race reason. |
| `deploy_failure` | Deployment failed after a successful commit. |
| `verification_failure` | Deployed, but the live endpoint did not serve the dataset. |
| `internal_error` | Unexpected failure; inspect the `publish-diagnostics` artifact. |

`deployment_deferred` means the canonical commit stands but was not deployed, because
production advanced past it before the deployment queue was reached. The older
revision is never forced over the newer one, `verify` does not run, and the outcome is
never reported as `published`. Recovery is automatic on the newer revision's own run;
a stale site afterwards is repaired by a `workflow_dispatch` with `dry_run: false`
(`repaired_deployment`).

Exit codes used by the tool: `0` success (including `deployment_deferred`), `2`
invalid, `3` stale/conflict, `4` permission, `5` build, `6` push, `7` deploy, `8`
verification, `9` internal. The `report` job runs `if: always()` and writes a
`publish-outcome` artifact plus a run summary, so a failure in an earlier stage still
produces a machine-readable outcome.

### Permissions

The repository-wide default is `contents: read`, and nothing here requires raising
it. Only the publishing job raises `contents: write`, and only for its own duration.
The deploy job gets `contents: read`, `pages: write` and `id-token: write`;
validation, verification and reporting stay read-only. No personal access token,
secret or third-party credential is stored, and no artifact or cache crosses from the
notifier to the publisher.

| Run / job | `contents` | `pages` | `id-token` |
| --- | --- | --- | --- |
| `inbox-notify.yml` (whole run) | none (`permissions: {}`) | — | — |
| trusted publisher (workflow default) | read | — | — |
| ↳ `publish` job | write | — | — |
| ↳ `deploy` job (calls `pages.yml`) | read | write | write |
| ↳ `verify` job | read | — | — |
| ↳ `report` job | read | — | — |
| `pages.yml` (push / dispatch / called) | read | write | write |

Nothing in the repository settings needs to be widened beyond that: the publisher
requests `contents: write` itself, and both deployment paths already hold
`pages: write`. Repository-wide workflow permissions can stay restricted.

### Deployment concurrency

Serialization is deliberately split, because a `workflow_call` job and the workflow
it calls are the same run:

- The trusted publisher declares the workflow-level group
  `opportunities-publish` (`cancel-in-progress: false`) — the name the retired
  engineering publisher used, so a run still queued at cutover is serialized with
  the new one. Two reconcilers never run at once, and every run re-reads inbox
  history, so nothing is lost by waiting.
- The publisher's `deploy` job declares **no** `concurrency`. A
  caller job that claims the same group its callee declares is the nesting that can
  make a reusable call queue behind, or cancel, its own run. It is not used here.
- `pages.yml` keeps the workflow-level group `pages` (`cancel-in-progress: false`)
  for whole top-level runs (human push, manual dispatch).
- The `deploy` job **inside** `pages.yml` declares the job-level group
  `pages-deploy` (`cancel-in-progress: false`). Job-level concurrency is evaluated
  when the job starts and therefore applies to a top-level run and to a
  `workflow_call` invocation alike, so a human deployment and an automated one
  share one queue and never overlap.

**Not yet verified by execution.** GitHub does not appear to re-apply a reusable
workflow's own workflow-level concurrency to a nested call, but this design does not
depend on that: the `pages-deploy` job group is the authoritative serialization
point, and the caller declares nothing. The behavior above is stated as the intended
design and must be confirmed against the first real automated and human deployment
runs; until both have completed, do not describe the concurrency behavior as
verified.

### Activation and manual operation

A push to the inbox branch is **not inert**: it fires `workflow_run`, which starts the
trusted publisher with `dry_run` defaulting to `false`. A synthetic submission on a
live inbox is therefore a real publishing attempt. The sequence below exists so that
every rehearsal either carries no input at all or is provably a no-op.

1. Complete all local corrections and run every local check (§13).
2. Obtain approval to commit and publish the infrastructure.
3. Publish the trusted workflow files to `main`.
4. Verify the normal `pages.yml` deployment triggered by that push succeeds.
5. Create the inbox branch from the approved production revision:
   `git push origin <approved-main-sha>:refs/heads/automation/opportunities-inbox`.
6. **Remote dry run with no input.** Dispatch **Publish opportunities research
   update** with `dry_run: true` and `update_commit` blank while the inbox branch is
   empty. It exercises checkout, dependency install, `prepare`, the full test suite,
   `build.py` and both release gates, and reports `validated_only`. Three independent
   mechanisms keep it inert: the publish step requires `has_changes == 'true'` **and**
   `dry_run != 'true'`; `publish` refuses a plan that carries `dry_run` even if that
   condition is mis-edited; and the deploy job requires `should_deploy == 'true'`,
   which a dry run never sets. The live-endpoint check is skipped for a dry run.
7. Verify the dry-run report: no new commit on `main`, no Pages deployment, and
   `content/opportunities.json` byte-identical to production.
8. **Automatic no-op replay.** Push exactly one commit to the inbox branch changing
   only `research-updates/incoming.json`, containing a byte-identical copy of one
   existing canonical record in an `incremental` envelope with a fresh
   `generated_at`. The merge classifies it `unchanged`, `dataset_changed()` is false,
   and the run reports `no_change` with no commit and no deployment. This is the only
   rehearsal intended to trigger the notifier, and the only one that proves the
   automatic path.
9. Confirm the automatic run reported `no_change`, and that `main` and the live site
   did not change.
10. First genuine research update: one commit, one file, a new `generated_at`, changed
    records only.
11. Confirm the outcome is `published` **only after** `verify` polled
    `https://tilakpatel.me/resources/opportunities.json` and matched the deployed
    snapshot.

Never push a synthetic or illustrative record to the live inbox: a record the merge
would accept would be published on step 8 instead of the replay.

To reconcile by hand at any time, run **Publish opportunities research update** with
`dry_run: true` (default) to validate and build without publishing, or `dry_run: false`
to reconcile and publish. Leave `update_commit` blank to process all unapplied
submissions, or pass an inbox commit SHA to test one. `update_commit` must be an
ancestor of the inbox branch, so it can only select an existing submission; it cannot
pull input from another branch. Only trusted code on `main` can run this workflow, and
it always reads submissions as data.

To recover a stale site after a failed deployment, dispatch the same workflow with
`dry_run: false`; the `repaired_deployment` path redeploys without a dataset commit.
