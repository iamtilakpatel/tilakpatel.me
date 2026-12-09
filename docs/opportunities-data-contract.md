# Opportunities data contract

The operational contract for `content/opportunities.json`, the dataset behind the
Student Resources Hub at [`/resources/`](https://tilakpatel.me/resources/).

Read this before changing the dataset, and before connecting any external research
process to it.

**Status:** Schema `2.0`, implemented and enforced by the build and by
`tools/validate_opportunities.py`. External unattended updates and automatic
publishing are **not** implemented — see §12.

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
- **Remote publishers need more.** A local file lock cannot span machines, so any
  future remote publisher must additionally enforce a repository revision check
  (optimistic concurrency: read the current commit/blob revision, merge, and reject
  the push if the revision moved).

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
| `personal` | `{[cycle_id]: {status, note, favorite, next_action, reminder_on, updated_at}}` | The visitor, on change |
| `datasetCache` | Last merged dataset envelope | The page, after a successful fetch or import |
| `prefs` | Filter and view preferences | The page |

Statuses: `not_started`, `interested`, `preparing`, `applied`, `interview`,
`waitlisted`, `accepted`, `rejected`, `not_pursuing`, `watch_next_cycle`, `completed`.

Guarantees:

- No personal value is ever written into `content/opportunities.json`, `content/data.json`,
  any test fixture, any document, or any generated page.
- No account, server, or cloud sync. Clearing browser data deletes it.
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

**No automatic publishing exists.** No credentials, API keys, scheduled job, or
research pipeline is configured. Any future automation must call the validated merge
utility above and stop there; it must not write personal data, bypass validation, or
push a commit whose dataset revision it did not read.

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
