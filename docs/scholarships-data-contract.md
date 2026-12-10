# Scholarships data contract

The operational contract for `content/scholarships.json`, the dataset behind the
planned scholarship module at `/resources/scholarships/` in the Student Resources
Hub.

Read this before changing the dataset, and before connecting any external research
process to it.

**Status:** Schema `1.0`, implemented and enforced by `tools/validate_scholarships.py`
and `tools/test_scholarships.py`. The canonical dataset is an **empty, valid**
snapshot: no real scholarship has been researched yet. The page, the merge engine,
build integration and any publishing pipeline are **not implemented** — §8 and §12
define their required behaviour so they cannot be improvised later.

---

## 1. What this data is, and what it is not

- It is a **public** index of scholarships a high-school student could apply to.
- It is **research**, not a recommendation and not a verdict about any student. Every
  record states what a programme publishes and how recently that was checked, using
  `verification` (§6). A record never asserts that a given student is eligible,
  likely to win, or a good fit.
- It is **not personal**. Grades, GPA, citizenship, state of residence, financial
  need, saved items, application statuses, notes, reminders and actual award amounts
  received live only in a visitor's browser (§11). They must never appear here.
- It is **not a sweepstakes index**. Random-drawing sweepstakes, pay-to-apply
  schemes, lead-generation "scholarship" advertisements, and any listing without a
  documented sponsor and award are excluded by this contract, not merely discouraged.

Everything in this file ships publicly: `/resources/scholarships.json`, the rendered
page, and any embedded copy. Treat every field as public text.

---

## 2. Files and their roles

| Path | Role | Phase |
| --- | --- | --- |
| `schemas/scholarships.schema.json` | Source of truth for every enum and the field allowlist. The validator reads its enums directly, so schema and code cannot drift. | P1 — exists |
| `content/scholarships.json` | The **canonical snapshot**. Always complete, never a patch. Currently empty by design. | P1 — exists |
| `tools/validate_scholarships.py` | Structural validation, dependency-free. Exit `0` only when publishable. | P1 — exists |
| `tools/test_scholarships.py` | Data-layer tests: empty-state rules, identity, money, eligibility, deadlines, provenance, privacy, engineering isolation. | P1 — exists |
| `tools/merge_scholarships.py` | Future merge CLI for incremental research updates (§8). | not yet written |
| `templates/resources-scholarships.html`, `assets/css/scholarships.css`, `assets/js/scholarships*.js` | Future page, styles and browser rules. | not yet written |
| `tools/publish_datasets.py`, `.github/workflows/publish-research-updates.yml`, `.github/workflows/scholarships-inbox-notify.yml` | Unified guarded publisher and scholarship notifier (§12). | implemented locally, not activated |

This dataset is **separate from** `content/opportunities.json`. The engineering
dataset, its schema, validator, merge engine, publisher and workflows are out of
scope here and must not be modified to accommodate scholarships.

Updates are **separate inputs** (`--update some-file.json`), never a replacement for
the canonical file. Write them outside `content/` so a rejected update can never be
mistaken for the canonical snapshot.

---

## 3. Envelope

```json
{
  "schema_version": "1.0",
  "kind": "snapshot",
  "generated_at": "2026-12-09T16:56:26Z",
  "cycle_focus": "2026-2027",
  "records": []
}
```

| Field | Required | Rules |
| --- | --- | --- |
| `schema_version` | yes | Exactly `"1.0"`. Bumped only for a breaking shape change. |
| `kind` | yes | `snapshot` or `incremental`. The canonical file is always `snapshot`; research updates may be either. An **empty `snapshot` is valid**; an **empty `incremental` is rejected**. |
| `generated_at` | yes | ISO-8601 UTC (`...Z`). Must not be older than the dataset it replaces. |
| `cycle_focus` | yes | Non-empty string, e.g. `"2026-2027"`. A human-facing label for the revision. **Not identity**: the record's own `cycle` decides which award year a record belongs to. |
| `records` | yes | A list, possibly empty for a snapshot. |

No other top-level key is allowed.

### Empty dataset rules

- The canonical snapshot may be empty (`records: []`). Every view must then render an
  honest empty state ("no scholarships recorded yet") — never a placeholder record,
  a fabricated example, or an illustrative award.
- An incremental update with zero records is **always** an error. It carries no
  information and is indistinguishable from a broken submission.
- An empty snapshot produces a validator **warning**, not an error, so the build and
  the release gate stay green while research has not started.

---

## 4. Record

One record per **scholarship per application cycle**. Every field is required by the
schema; use `null` / `[]` / `"unknown"` where the source did not say, rather than
guessing. A record with every optional fact unknown is valid — unknown is a
first-class value, not an incomplete record.

### Identity

| Field | Type | Rules |
| --- | --- | --- |
| `scholarship_id` | slug | Stable identity of the scholarship **itself**. Never derived from a URL, a programme title, or a cycle. |
| `cycle_id` | slug | **Unique.** Identity of *this scholarship in this cycle*. Must be exactly `<scholarship_id>-<cycle>`. |
| `cycle` | `"YYYY"` or `"ongoing"` | Application cycle year; `ongoing` for a continuously open programme. |
| `title` | string | Programme name as published. |
| `organization` | string | Awarding or sponsoring organisation. |
| `category` | enum (17) | Coarse, student-facing grouping; see §5. |
| `disciplines` | array, ≥1, unique | Enum values only. `any_field` when the programme is genuinely open to all fields. |
| `summary` | string | One or two sentences a student can scan. |
| `tags` | array of strings | Free-form, lowercase. |

**Identity rules that the validator enforces:**

- `cycle_id` must start with `<scholarship_id>-`.
- `cycle_id` must end with `-<cycle>`, so `scholarship_id: "x"`, `cycle: "2027"`
  implies `cycle_id: "x-2027"`. This makes a wrong-year identifier impossible.
- Two records may never share a `cycle_id`.
- A URL change, a title edit or a sponsor rename must **never** change
  `scholarship_id` or `cycle_id`. Identity survives a moved website; that is the
  entire point of not deriving it from a URL.

### Links

| Field | Type | Rules |
| --- | --- | --- |
| `official_url` | url or null | `http:`/`https:` only. Any other scheme fails validation. |
| `application_url` | url or null | Only when the source distinguishes a separate form from the programme page. |
| `sources` | array of urls | Sources preserved from the review. Empty when none were recorded. |

URLs are **not** identifiers. Two scholarships may share an official site (a common
foundation page, for example), and two cycles of one scholarship certainly will.
Repeated URLs are valid and produce only an informational warning.

### Award and costs

```json
"award": {
  "currency": "USD",
  "min_per_recipient": 1000, "max_per_recipient": 5000,
  "recipients": 20, "total_program_funding": null,
  "basis": "one_time | renewable | unknown",
  "annual_renewal_amount": null, "renewal_years": null,
  "max_lifetime_amount": null, "renewal_requirements": null,
  "permitted_uses": ["tuition"],
  "disbursement_timing": "immediate | deferred | reimbursement | mixed | unknown",
  "disbursement_restrictions": null
},
"costs": {
  "currency": null, "application_fee": null, "other_costs": null, "notes": null
}
```

Rules:

- `award.currency` applies **only** to award amounts. `costs.currency` applies **only**
  to the application fee and other required costs. They are separate fields because
  the two amounts are separate facts, not because either is optional.
- **The application fee has exactly one authoritative location: `costs.application_fee`.**
  No other field repeats it. A fee greater than zero without `costs.currency` is an
  error.
- Every monetary value is a non-negative number or `null`. Structured only: a
  free-text award string such as `"$1,000–$5,000"` is rejected.
- `min_per_recipient` must not exceed `max_per_recipient`.
- Any non-zero award amount requires `award.currency`.
- **Award recurrence and disbursement timing are independent fields.** `basis`
  answers *how often* the money is awarded; `disbursement_timing` answers *when* it
  is paid. Neither may be inferred from the other.
- A non-`renewable` `basis` (`one_time` or `unknown`) may **not** carry
  `annual_renewal_amount`, `renewal_years` or `renewal_requirements`. **A renewable
  award is never assumed.**
- **A renewable award may defer disbursement.** An award that repeats each year but
  is held until college enrollment is `basis: "renewable"` +
  `disbursement_timing: "deferred"`, and both are valid together. `one_time` +
  `deferred` is equally valid: money paid once, later.
- `disbursement_timing` is `immediate`, `deferred`, `reimbursement`, `mixed` or
  `unknown`. `deferred` describes a college-savings-style award: real money, but not
  cash in hand and not available for current expenses. `reimbursement` means the
  student pays first and is paid back. `unknown` is never treated as immediate.
- `disbursement_restrictions` records published conditions only (paid to the
  institution, released at enrollment, reimbursed after purchase). It never implies
  the timing; that is `disbursement_timing`'s job.
- `max_lifetime_amount` may only repeat a figure the programme publishes. It must not
  be lower than a single year's advertised maximum or annual renewal amount.
- **Never calculate a lifetime award.** `annual_renewal_amount × renewal_years` is not
  a fact about the programme; it depends on renewal conditions that may never be met.
  Leave `max_lifetime_amount: null` unless the source states a lifetime total.
- `total_program_funding` and `recipients` are recorded only when documented. They are
  never derived from an award guess.
- Advertised award ≠ expected award ≠ amount received. Only the first two belong in
  this dataset, and only the advertised values are recorded at all. Money actually
  received lives in the browser tracker (§11).

### Eligibility — published requirements only

```json
"eligibility": {
  "status": "stated | conditional | unknown",
  "min_age": null, "max_age": null,
  "age_reference": "program_start | application_deadline | enrollment | unknown",
  "age_rule": null,
  "min_grade": 9, "max_grade": 12,
  "graduation_years": [],
  "gpa_requirement": {"min": null, "scale": null, "notes": null},
  "coursework": [],
  "residency": {"requirement": "any | national | state | local | unknown", "states": [], "countries": [], "notes": null},
  "citizenship": {"requirement": "any | us_citizen | us_person | permanent_resident | visa_holder | unknown", "notes": null},
  "financial_need": {"required": null, "notes": null},
  "membership": {"required": null, "notes": null},
  "nomination": {"required": null, "notes": null},
  "academic_interests": [], "other": [], "exceptions": [], "notes": null
}
```

Rules:

- Record **what the source published**, never a verdict about a particular student.
  There is no `eligible` field and there never will be.
- Unknown eligibility is `unknown`. It is never `eligible`, never "probably
  eligible", and never silently treated as open.
- `age_reference` is `unknown` unless the source said which date the age is measured
  against. Do not assume the programme start date.
- Ages are 0–99 integers, grades are 6–13 (13 = first year after high school), and
  min must not exceed max for either.
- `gpa_requirement` holds **one** quantitative rule. A minimum requires a scale: a
  bare "3.5" with no scale is rejected because it is meaningless. A programme with a
  weighted/unweighted distinction, a class-rank rule or a sliding scale is described
  in `coursework`, `other` or `notes` instead of being flattened into a number.
- `graduation_years` are 4-digit years, unique, only when the programme publishes a
  year list rather than a grade range.
- `residency.countries` are ISO-3166-1 alpha-2 codes; `states` are spelled as the
  source spells them.
- `citizenship.requirement`, `financial_need.required`, `membership.required` and
  `nomination.required` are **facts about the programme**, not about a student. They
  are explicitly allowed and must not be mistaken for personal data (§11).
- `exceptions` preserves published alternatives ("GPA requirement waived with a
  nomination") so an exception is never lost by a tidy summary.

### Application

```json
"application": {
  "availability": "open_verified | open_reported | expected | conditional | rolling | closed | unknown | watch",
  "opens": null, "deadline": null,
  "deadline_time": null, "deadline_timezone": null,
  "deadline_confidence": "confirmed | reported | expected | unknown",
  "rolling": false,
  "rounds": [{"name": "...", "opens": null, "deadline": null, "deadline_time": null, "deadline_timezone": null, "notes": null}],
  "process": null,
  "requirements": {"mandatory": [], "optional": []},
  "essays": [{"prompt": "...", "word_limit": 500, "required": true}],
  "recommendations": {"count": null, "notes": null},
  "transcript": {"required": null, "notes": null},
  "portfolio": {"required": null, "notes": null},
  "interviews": {"required": null, "notes": null},
  "selection_criteria": [],
  "notes": null
}
```

Rules:

- Dates are `YYYY-MM-DD` or `null`; a real calendar date is required (`2027-02-30`
  fails). `deadline` may not precede `opens`, including within a round.
- `deadline_time` is 24-hour `HH:MM` and **requires** both a `deadline` and an IANA
  `deadline_timezone` (`America/Chicago`, not `CST` or `-6`). A wall-clock time
  without its zone is meaningless across the internet, so it fails validation rather
  than being guessed.
- Round names are unique and non-empty; a round's deadline may not precede its
  opening date.
- `deadline_confidence` separates a date the programme confirmed from one a third
  party reported, one that is expected by pattern, and one that is simply unknown.
  No date is ever invented to fill a gap; `notes` carries display text for a window
  with no exact date.
- `availability` describes **whether an application exists right now**, not whether
  any particular student can use it (§6, §7). An open senior-only programme is
  `open_verified` for every reader; a younger student's future eligibility is computed
  locally and never written into the record.
- `open_verified` requires that the reviewed official source confirmed the
  application is open; `open_reported` only records a third party's report;
  `expected` records an officially announced cycle that is **not open yet**.
- **`apply_now` is never stored.** It is a computed discovery view (availability plus
  a deadline on or after today), because "now" depends on the reader's clock, not on
  a fact about the programme.
- Essay prompts are preserved verbatim when published; `word_limit` is an integer or
  `null`.
- `requirements.mandatory` / `optional` are the checklist. They are not personal
  progress; a tracker checkbox is browser state, never a record field.

### Verification and provenance

```json
"verification": {
  "status": "reported | verified | unverified | stale",
  "first_discovered": null,
  "imported_at": "2026-12-09",
  "last_verified": null,
  "last_updated": "2026-12-09",
  "material_change": null
},
"relevance": {"level": "high | moderate | exploratory | low", "rationale": "..."}
```

| Field | Meaning | Rules |
| --- | --- | --- |
| `status` | `reported` (source read, not re-checked this cycle), `verified` (re-checked against the official source), `unverified` (no source reviewed), `stale` (previously verified, past its review window) | `verified` **requires** `last_verified` and at least one `sources` entry. |
| `first_discovered` | When the scholarship was genuinely first found | `null` when that history is unknown. **Never invented.** |
| `imported_at` | When the record entered this dataset | Required. Distinct from `first_discovered`. |
| `last_verified` | Last re-check of the official source | `null` if never re-checked. |
| `last_updated` | Last **material** change | Routine re-verification must not move this. |
| `material_change` | One-line summary of the last material change | `null` on first import. |
| `relevance.level` | Editorial judgement of fit for a high-school engineering student | `rationale` is required and non-empty; the UI never shows an unexplained badge. |

**Discovery, verification and material update are three different events.** A record
found in October, re-checked in December and unchanged in substance has
`first_discovered` in October, `last_verified` in December, and `last_updated` still
in October.

---

## 5. Enums

Add a new value to `schemas/scholarships.schema.json` **first**; the validator reads
the schema and picks it up automatically. Never add a value only in data.

**`category`** (17) — `academic_merit`, `aerospace_aviation`, `stem_engineering`,
`robotics_research`, `innovation_entrepreneurship`, `leadership`,
`community_service`, `essay_based`, `local_community`, `educational_grant`,
`need_based_aid`, `college_tuition`, `deferred_funding`, `summer_research_funding`,
`program_financial_aid`, `technical_training`, `other_monetary_award`

The split matters: need-based aid, merit aid, deferred college funding, programme
financial aid and non-tuition awards are not interchangeable, and collapsing them
misleads a reader about what the money is for.

**`disciplines`** (19) — `aerospace`, `aviation`, `rocketry_propulsion`, `mechanical`,
`robotics`, `embedded_avionics`, `electronics`, `cad_simulation`, `prototyping`,
`manufacturing_testing`, `lab_research`, `computer_science`, `mathematics`, `physics`,
`chemistry`, `biology`, `environmental_science`, `general_stem`, `any_field`

**`availability`** — `open_verified | open_reported | expected | conditional |
rolling | closed | unknown | watch`

| Value | Means |
| --- | --- |
| `open_verified` | The reviewed official source confirmed the application is open. |
| `open_reported` | A third party reports it open; not independently confirmed. |
| `expected` | The programme officially announced this cycle, but it is not open yet. |
| `conditional` | Applications exist only under a published condition (invited round, nomination, membership). |
| `rolling` | Continuously open, with no closing date. |
| `closed` | The application cycle has closed; the record is kept for history. |
| `unknown` | No application status could be established. |
| `watch` | On the watchlist; no announced cycle. |

`apply_now` is deliberately **not** a value. "Now" depends on the reader's clock, so
it is a computed discovery view over availability plus a deadline. Future eligibility
is likewise computed from the published requirements plus the optional local profile
(§6).

**`award.basis`** — `one_time | renewable | unknown`
**`award.disbursement_timing`** — `immediate | deferred | reimbursement | mixed |
unknown`

**`verification.status`** — `reported | verified | unverified | stale`
**`relevance.level`** — `high | moderate | exploratory | low`
**`eligibility.status`** — `stated | conditional | unknown`
**`age_reference`** — `program_start | application_deadline | enrollment | unknown`
**`citizenship.requirement`** — `any | us_citizen | us_person | permanent_resident |
visa_holder | unknown`
**`residency.requirement`** — `any | national | state | local | unknown`
**`deadline_confidence`** — `confirmed | reported | expected | unknown`

---

## 6. Four independent axes

| Axis | Field | Answers |
| --- | --- | --- |
| Availability | `application.availability` | Is there an application open right now? |
| Eligibility | `eligibility.*` | What does the programme publish as requirements? |
| Relevance | `relevance.level` | Is it worth a student's attention? |
| Personal progress | browser only (§11) | Where is this student in their own process? |

These are separate on purpose and must never be collapsed into one status.

- **A programme can be open while its requirements exclude a given student.**
  `availability: "apply_now"` with `min_age: 16` and `residency: "state"` is a valid,
  useful record. It is presented as "here are the published requirements", never as
  "you are eligible".
- **Future eligibility is computed, never stored.** When a programme recurs and its
  published grade or graduation-year rule excludes the student only until a later
  year, the browser can label it "potential future eligibility". That view is derived
  from `availability` plus the published requirements and the optional local profile;
  it is a discovery view, not a verdict, and it must never be sorted into an
  "eligible" list.
- **A student's situation never changes availability.** An open senior-only
  scholarship stays `open_verified` for a freshman: the application is open, that
  student is not eligible yet, and both facts are shown separately.
- **"Apply now" is computed.** A view may label a record "Apply now" when its stored
  availability is open and its published deadline is still in the future (or it is
  rolling). The label is never written back to the dataset.
- **Unknown eligibility stays unknown.** A missing `min_age` is not an open door.
- **Relevance is an opinion**, labelled as one, never a claim about the programme or
  about admission odds.

---

## 7. Validation requirements

Run it directly:

```bash
python3 tools/validate_scholarships.py
python3 tools/validate_scholarships.py path/to/file.json
python3 tools/test_scholarships.py
```

Nothing is written by the validator. Exit `0` only when the dataset is publishable.

Hard errors:

- Envelope/schema-version problems, unparseable `generated_at`, empty `cycle_focus`.
- An **empty incremental update** (empty snapshots are valid).
- Unknown fields anywhere in the structure — the schema is the allowlist.
- Duplicate `cycle_id`.
- Identifier problems: not a lowercase hyphenated slug; `cycle_id` not prefixed by
  `scholarship_id`; `cycle_id` suffix not equal to `cycle`; invalid `cycle` value.
- Any enum value outside the schema.
- Non-`http(s)` URLs in `official_url`, `application_url` or `sources`.
- Invalid dates; `deadline` earlier than `opens`; a deadline time without a date or
  without an IANA zone; a malformed clock time or a time zone that does not exist.
- **A time zone that cannot be verified because the environment has no IANA
  database.** The validator fails closed rather than accepting an unverified name;
  install `tzdata` to run the release gate.
- Inverted or out-of-range pairs: award min/max, GPA min/scale, grade min/max, age
  min/max; a GPA minimum with no scale; a graduation year outside 2000–2100 or a
  duplicate year.
- Negative money, recipients or fees; a non-zero award amount with no currency; an
  application fee with no cost currency.
- Renewal terms on a non-`renewable` award (`one_time` or `unknown`); a
  `disbursement_timing` outside the enum; `renewal_years` outside 0–20; a
  `max_lifetime_amount` below a stated single-year maximum.
- `verification.status: "verified"` without `last_verified` and a source;
  `imported_at: null`.
- **Personal profile or tracker data** — any key named `progress`, `personal`,
  `personal_progress`, `application_status`, `application_progress`, `favorite`,
  `favourite`, `favorites`, `saved`, `shortlist`, `reminder`, `reminder_on`,
  `reminders`, `next_action`, `private_notes`, `decision`, `award_received`,
  `profile`, `student_profile`, `birth_date`, `birth_year`, `date_of_birth`,
  `state_of_residence`, `expected_graduation_year`, `my_gpa`, `personal_gpa`,
  `eligibility_verdict`, `my_status`, `my_notes`, at any depth.

Deliberately **not** errors:

- Repeated URLs (valid by design).
- An empty canonical snapshot (a warning).
- **Legitimate published eligibility fields**: `gpa_requirement`,
  `citizenship.requirement`, `financial_need.required`, `membership.required`,
  `nomination.required`, `graduation_years`, `coursework`, `residency.states`. These
  describe the programme and are exactly what the dataset exists to record.
- Values that merely *contain* personal-sounding words. The check is key-based and
  exact: a summary saying "no application fee is saved for later" is fine.

---

## 8. Merge semantics (implemented)

`tools/merge_scholarships.py` implements the rules below; `tools/test_scholarships_merge.py`
covers them with 45 isolated tests (identity, cycles, provenance, freshness, staleness,
conflicts, rejection paths, atomicity, locking, dry-run inertness and no-op detection).
The canonical dataset is still empty: the merge tool ships before any record does.

```
python3 tools/merge_scholarships.py --update update.json [--dry-run] [--out path] [--json]
```

`--dry-run` writes nothing. `--out` writes the merged snapshot elsewhere and leaves
the canonical file untouched. `--json` prints one machine-readable summary instead
of the human report. A rejected run exits `2` and leaves the canonical file
byte-identical.

Merge outcomes, reported per run and per record:

| Outcome | Meaning |
| --- | --- |
| `updated` | at least one record was added or materially changed |
| `reverified` | only verification data was adopted |
| `stale` | nothing was adopted: the update carried only older revisions of existing records |
| `no_change` | identical replay, or nothing to change; the canonical file is not written |
| `rejected` | invalid, empty, oversized, stale-envelope or equal-freshness conflicting input; exit `2` |

`--json` also reports per-record ids: `added`, `material`, `reverified`, `unchanged`,
`stale` and `preserved`. A discarded older revision is reported as `stale` instead of
being presented as an applied change. Replaying an already-applied submission is
`unchanged`, not `stale`: `first_discovered` and `imported_at` are merge provenance that
the merge itself rewrites, so they are excluded when deciding whether two copies are
the same revision. A run whose *records* do not change never rewrites the canonical
file, even when the envelope timestamp moved — that is what keeps a replay or a stale
update byte-identical instead of merely semantically equal.

1. The canonical dataset and the update are **both validated first**, with
   `validate_dataset`. Either failing means nothing is written.
2. An update whose `generated_at` is **older** than the canonical is rejected as
   stale. An **empty** update is rejected before any comparison.
3. Records are matched by `cycle_id` only. **Never by URL, title or scholarship_id
   alone.**
4. **An absent record is not a deletion.** Records the update does not mention are
   preserved byte-for-byte, including closed and past-cycle records.
5. Provenance wins: `first_discovered` and `imported_at` come from the existing record
   and are never rewritten by an update. A brand-new record starts with
   `material_change: null` even if the update supplied a note.
6. A changed programme fact (award, deadline, requirements, availability, links) is
   **material**: `last_updated` moves to the later of the incoming value and the
   update date, and `material_change` records the supplied summary or an automatic
   `Updated: application.deadline, award.max_per_recipient` list.
7. **Routine re-verification is not material.** If only `verification` data differs,
   `last_updated` and `material_change` are left untouched and the record is reported
   as `reverified`.
8. The merged result is validated **again**, may not contain fewer records than the
   canonical file, and is written **atomically** (temp file + `os.replace`).

### Provenance and freshness

- **Material content** is compared using `last_updated`, then `imported_at`, then the
  envelope `generated_at`.
- **Verification data** is compared using `last_verified`, then `last_updated`, then
  `imported_at`, then the envelope `generated_at`.
- **An older record never overwrites a newer one**, even when the update envelope is
  newer.
- **Equal freshness with different content is a conflict.** The CLI rejects it and
  leaves the canonical file untouched; a browser refresh keeps the existing record
  and reports the conflict.
- An identical replay at equal timestamps is a **no-op**, not a change. At an equal
  envelope timestamp an update may only add a new record or replay an existing record
  identically.

### Concurrency safeguards

- **Local merges are serialized** with an exclusive advisory lock around the whole
  read-merge-write, timing out without writing rather than risking a lost update.
- **Atomic replacement** means a crash mid-write cannot leave a partially written
  dataset.
- **Remote publishers cannot use a file lock.** They must use optimistic concurrency:
  read the current production revision, merge, re-check that the revision did not
  move, and push fast-forward only. If production advanced, re-derive the merge and
  refuse to push anything that is not byte-identical to what was built and tested.

### Historical and future cycles

- A scholarship that recurs gets a new `cycle_id` per cycle; earlier cycles are
  **kept**, with `availability: "closed"` once their deadline has passed.
- A future cycle may exist before its application opens: `availability: "expected"`
  (officially announced) or `"watch"` (no announced cycle), with
  `deadline_confidence: "expected"` and no invented date. Student-specific future
  eligibility is computed in the browser and never stored.
- A record restricted to a specific graduating class **is not assumed to recur**. A
  younger student who does not match `graduation_years` is told the known requirement
  does not match; only a published future cycle may be described as expected.
- A changed identity is a **new record**, not an edit. Reusing a `cycle_id` for a
  different `scholarship_id` is rejected.

---

## 9. Two import workflows that never cross over

The page exposes separate controls, and each rejects the other's file.

| Workflow | Accepts | Touches | Never touches |
| --- | --- | --- | --- |
| **Scholarship data** | Envelope with `schema_version: "1.0"` and `records[]` | the scholarship dataset cache, via a `cycle_id` union | Personal data |
| **Personal backup** | `{kind: "personal_backup", schema_version: "1.0", personal: {...}}` or the combined v2 backup | the personal tracker keys only, selected module(s) | The research dataset |

Importing scholarship data merges by `cycle_id` in the browser too — absent records
are preserved — so an import can never delete a record. A tracker backup validates and
cleans entries, previews the affected modules, then merges (default) or replaces the
selected personal keys. Because the two file shapes are distinct, a backup can never be
merged as research data and a dataset can never be restored as a tracker.

---

## 10. Unlisted, not private

`/resources/scholarships/` will be **unlisted but public**, exactly like
`/resources/`:

- `<meta name="robots" content="noindex, nofollow">` on the page.
- No entry in the global navigation.
- No `/resources/scholarships.html` alias and no sitemap entry.
- Anyone with the URL can read every record.

Never describe the dataset as confidential. The content is public; only a visitor's
personal tracker data stays in their browser.

---

## 11. Personal data boundaries (browser only)

The shipped keys are the ones below. Earlier drafts named
`tpr.resources.v1.scholarships.personal` with snake_case fields; that format was
never shipped. Do not migrate to it.

| Key | Contents | Written by |
| --- | --- | --- |
| `tpr.resources.v1.scholarships.tracker` | `{[cycle_id]: {status, notes, nextAction, reminder, received, currency, updatedAt}}` | Scholarship page and the unified tracker |
| `tpr.resources.v1.scholarships.profile` | Optional local profile used only for advisory matching | Scholarship page |
| `tpr.resources.v1.scholarships.prefs` | Filter, tab and detail preferences | Scholarship page |
| `tpr.resources.v1.personal` | Engineering tracker, unchanged v1 shape (owned by the engineering page) | Engineering page and the unified tracker |
| `tpr.resources.v1.datasetCache` | Last merged **engineering** public dataset (never personal) | Engineering page |

Scholarship statuses: `bookmarked`, `interested`, `preparing`, `applied`,
`interview`, `finalist`, `awarded`, `not_selected`, `not_pursuing`,
`watch_next_cycle`. `bookmarked` is the saved state; there is no `not_started`.
Engineering statuses are the v1 list and are **not** translated in storage. This is a
**separate namespace and a separate enum**, so engineering and scholarship ids can
never collide. `received` is an amount actually received and is only ever paired with
its own currency; `null` means none recorded. The tracker maps both enums to display
groups (`saved`, `active`, `submitted`, `decided`, `inactive`) without writing the group
back. A combined record is identified by `engineering:<cycle_id>` or
`scholarships:<cycle_id>`.

### Combined personal backup v2

One file covers both personal store maps. It is not a research envelope and is never
fetched or uploaded.

```json
{
  "kind": "personal_backup",
  "schema_version": "2.0",
  "exported_at": "2026-12-09T12:00:00Z",
  "personal": { "<engineering cycle_id>": { "status": "applied", "note": "…", "favorite": true, "next_action": "…", "reminder_on": "2027-01-10", "updated_at": "2026-12-09T12:00:00Z" } },
  "scholarships": { "<scholarship cycle_id>": { "status": "applied", "notes": "…", "nextAction": "…", "reminder": "2027-01-15", "received": 500, "currency": "USD", "updatedAt": "2026-12-09T12:00:00Z" } },
  "profile": { "grade": 11, "state": "IL" }
}
```

- `profile` is optional and is exported **only** when the visitor ticks the off-by-default
  option. A profile in a file is restored only when that module is selected.
- `personal` and `scholarships` are required objects, even when empty. Unknown
  top-level or entry fields are rejected, not ignored.
- Engineering v1 files (`schema_version: "1.0"`, `personal` only) still import into the
  engineering store with their exact v1 shape. A v1 file carrying scholarship fields is
  rejected.
- Excluded: public research datasets, cached opportunities, credentials, cookies,
  unrelated `localStorage`, preferences, and prototype state.
- Entry ids must match `^[a-z0-9]+(-[a-z0-9]+)*$`. Statuses must belong to their own
  module. Dates are real `YYYY-MM-DD` values; timestamps are UTC ISO-8601; amounts are
  non-negative integers within the documented cap; currencies are ISO codes.
- `__proto__`, `prototype` and `constructor` keys are rejected at any depth before any
  normalization, and payloads over 2 MB are refused. Both public dataset validators
  reject a backup envelope.

**Restore rules.** The whole file is validated before any key is touched, and a preview
lists the modules and record counts. Merge is the default. A record is added when the
local store has no entry and updated when the incoming `updated_at` / `updatedAt` is
newer. **Both** timestamps must be present and valid before a timestamp can decide:
if only one side carries a usable timestamp, neither copy can be proven newer, so the
record is an explicit conflict rather than a silent overwrite. Equal timestamps whose
personal content differs are the same kind of conflict. A newer copy that would erase
a note, next action, reminder, saved flag or recorded award that the other copy still
holds is **also** a conflict, with the affected fields named — freshness never licenses
losing personal data in either direction. Nothing is overwritten until the visitor
chooses. Replace requires a confirmation and overwrites only the selected modules.
Writes happen one key at a time; if a later key fails, earlier writes are restored from
their snapshotted raw values and the result is reported honestly, including any key
whose rollback also failed. This is not atomic across independent `localStorage` keys.

**Two open tabs.** An edit re-reads the record from `localStorage` before writing. If
another tab changed it (or created it) since this page loaded, the edit is applied to
the stored entry and the whole map is re-read before the write, so neither tab's other
records are lost; the page says so instead of silently overwriting. A `storage` event
refreshes the page when another tab writes.

**Size.** One limit applies to both directions: 2,000,000 bytes, measured as UTF-8
bytes of the exact file the page writes, so a backup that is offered is one that can be
restored. An export above the limit is still produced — the visitor's own data is never
withheld — but it is described as larger than this page can restore instead of being
presented as a usable backup.

Guarantees:

- **No personal value is ever written into** `content/scholarships.json`,
  `content/opportunities.json`, `content/data.json`, any fixture, any document or any
  generated page.
- **No full birth dates.** A birth year, if a profile ships at all, is browser-only and
  is used solely to evaluate a published age rule locally. It is never stored in a
  dataset, never sent anywhere and never put in a URL.
- **A local profile is optional and overridable.** Grade, expected graduation year,
  state and interests may order and filter views in the browser; they never change a
  record and are never transmitted.
- **Actual award money is personal.** `award_received` exists only in the tracker and
  is never merged with an advertised value, exported into a dataset, or shown as a
  programme fact.
- **Eligibility is never computed into a verdict.** The most a view may say is
  "requirement not stated" or "not stated for your year".
- Clearing browser data deletes all of it. There is no account, server or cloud sync;
  reminder dates are display-only and nothing is emailed, pushed or scheduled.
- Tests and documentation use synthetic values only.

### Leak paths to guard

- **The dataset itself** — the validator rejects the exact personal keys above.
- **The generated site** — `tools/check_privacy.py --update content/scholarships.json`
  scans the dataset and `dist/` for tracker keys, credentials and the private
  repository URL. This works today, with no code change to the guard.
- **A research submission** — a future publisher must run the same payload check on
  the inbox content *and* on the merged result before committing.
- **Browser storage** — a backup is the likeliest leak: v2 combined backups must never
  be accepted by the research-import path, and neither page may upload one. The
  reverse is also enforced: `tools/validate_scholarships.py` and
  `tools/validate_opportunities.py` reject `kind: "personal_backup"` outright, and the
  tracker rejects `kind: "snapshot"` / `kind: "incremental"` files.

The Ashtavakra repository privacy guard is unchanged; the scholarship page uses the
same gate and the same generated-output scan.

---

## 12. Publishing boundary (implemented locally, not activated)

`docs/shared-publishing-design.md` is the P5B architecture: a fixed dataset registry
inside one trusted publisher, two unprivileged notifiers, one shared commit group, one
deployment path, an authoritative deployment-revision check and verification of both
public endpoints. Its code, workflows and tests exist on
`feature/scholarship-resources`; **no scholarship inbox branch exists, no workflow is
active, nothing was deployed, and no GitHub Actions behaviour has been exercised.**
Activation is Release B in §17 of that document and needs a separate authorization.

Any implementation must reuse the **same trusted production publication boundary** as
the engineering dataset rather than inventing a second one. The requirements:

1. **One gate set, every path.** Validation, the privacy guard, the merge, the build,
   the commit and the deployment check are single implementations. A caller invokes
   them; it never re-implements them.
2. **Do not deploy an arbitrary latest `main`.** The deployed revision must be the one
   that passed *its* applicable release gates for *its* dataset. Reusing a generic
   "deploy whatever is at the tip" step is what lets an ungated change reach
   production.
3. **Distinct dataset identity per pipeline.** A scholarship inbox branch, a
   scholarship submission path, a scholarship canonical file and a scholarship
   publisher, mirroring the engineering names but never sharing its inbox.
4. **Concurrent deployments are serialized.** Engineering, scholarship and human
   deployments must share one deployment serialization point (the existing
   `pages-deploy` job group inside `pages.yml`). A publisher must not deploy a
   revision that a concurrent other-dataset commit has already superseded; re-read
   production after merging and deploy the newest gated revision.
5. **One shared commit-level group** for the publishers, so a fast-forward retry in
   one dataset never runs concurrently with the other dataset's commit. No job that
   calls a reusable workflow declares its own concurrency group.
6. **Durable inbox reconciliation, not a queue.** Every run re-reads inbox history, so
   a cancelled, failed or superseded run cannot lose a submission. An over-capacity
   backlog fails loudly rather than silently dropping the remainder.
7. **Inbox content is data, never code.** It is never checked out, imported, built,
   executed or cached. It is read as one JSON blob and validated.
8. **Nothing is reported `published` before the live endpoint is verified** to serve
   the deployed snapshot.

Until that boundary is designed and approved, the scholarship module has **no
publisher, no inbox branch, no workflow and no schedule**.

---

## 13. Update procedure

```bash
# 1. write the update OUTSIDE content/
python3 tools/validate_scholarships.py /tmp/scholarships-update.json
python3 tools/merge_scholarships.py --update /tmp/scholarships-update.json --dry-run
python3 tools/merge_scholarships.py --update /tmp/scholarships-update.json

# 2. verify
python3 tools/validate_scholarships.py content/scholarships.json
python3 tools/test_scholarships.py
python3 tools/test_scholarships_merge.py
python3 tools/check_privacy.py --update content/scholarships.json
python3 build.py

# 3. review the page over http:// — both themes, 320–1440 px
# 4. commit source only; deployment needs separate authorization
```

Review the dry-run report before writing. It must show the expected added / material /
reverified / preserved counts, and `0 added` on a replay of an already-merged update.

---

## 14. Never do this

- Add a personal status, note, favourite, reminder, profile field, birth date or
  received-award amount to the dataset.
- Derive a record identity from a URL, a title or a cycle year alone.
- Delete a record because a programme closed — set `availability: "closed"` and keep it.
- Invent a `first_discovered` date, a deadline, an eligibility rule, an award amount,
  a cost, a recipient count or a source.
- Assume a renewable award, or compute a lifetime award from an annual figure.
- Mark a record `verified` without re-reading the official source on a known date.
- Treat a repeated URL as a duplicate record, or an unknown requirement as eligible.
- Store a student's future eligibility as an `availability` value, or change a
  record's availability because of who is reading it.
- Accept a time zone because it matches a pattern. A pattern match is not proof the
  zone exists.
- Add a placeholder, illustrative or synthetic scholarship to the canonical dataset.
  Synthetic records belong only in isolated test fixtures.
- Publish the dataset by editing `dist/`.
- Put a real student note, decision, reminder or award receipt into a fixture or a
  document.
- Add a workflow step that executes, imports, builds or checks out anything from an
  inbox branch.
- Admit sweepstakes, random drawings, pay-to-apply schemes or lead-generation
  advertisements to the dataset.
