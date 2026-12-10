# Scholarship module — development checkpoint

Working notes for extending the Student Resources Hub (`/resources/`) with
scholarships. Update this file when a decision in it changes, and remove sections
once they are superseded by an approved contract document.

**Phase status:** discovery complete and approved; **P1 is implemented with the
award, availability, eligibility and time-zone corrections applied**; the **P2
prototype was approved after independent inspection of the review ZIP**; the **P3
production dashboard**, the **P4 unified tracker with backup v2**, the **P5A
tracker hardening plus scholarship merge engine** and the **P5B unified publisher with
the audit corrections** are implemented locally and awaiting the local release gate.
The canonical scholarship dataset is still empty. Nothing is activated: no scholarship
inbox branch, remote workflow, deployment, schedule or dataset change exists, and no
GitHub Actions behaviour has been exercised. See §13–§18 and
`docs/shared-publishing-design.md` §17 for the Release A / Release B split.

---

## 1. Repository state and production revision

| Item | Value |
| --- | --- |
| Branch | `feature/scholarship-resources` (new, cut from `website-redesign`) |
| Base commit / production revision | `3957f5a5774fcde9fd2f5b0c8610751947554d13` — "feat: automate validated engineering opportunity publishing" |
| `origin/main` | same SHA; `0` ahead, `0` behind |
| Live dataset | `https://tilakpatel.me/resources/opportunities.json` serves exactly `content/opportunities.json` (37 records, `generated_at` `2026-12-09T02:25:00Z`, byte-identical) |
| Untracked files preserved | `student-resources-final-preview.zip`, `student-resources-final-source.zip` (not ours; left in place) |

**Automated publication status — outstanding.** The inbox branch
`automation/opportunities-inbox` holds only two rehearsal commits
(`422aa43` connection test, `bbd0f16` no-op replay). No publisher-authored
commit exists on `main`, and the live dataset still equals the human-committed
snapshot. Contract §15 step 10 (first genuine research update reported
`published` after live-endpoint verification) has therefore **not** occurred.
Do not describe the engineering publisher as production-proven.

## 2. Baseline verification (executed on the base commit)

`python3 build.py` → 0; `tools/test_opportunities.py` → 0;
`tools/test_build_recovery.py` → 0; `tools/test_resources_render.py` → 0;
`tools/test_publish_workflow.py` → 0 (44 tests);
`node --test tools/test_resources_data.js` → 0;
`tools/check_privacy.py --dist dist` → 0 (33 generated files, 1 dataset, 0 leaks).

## 3. Reusable components

Reuse unchanged:

- `build.py` staged pipeline — `validate → render into .build-tmp/ → commit_output()`.
  A second dataset slots into the same shape (`load_*`, `render_*`, write JSON to `dist/`).
- `tools/validate_opportunities.py` *pattern* — reads enums from
  `schemas/*.schema.json` so schema and code cannot drift; dependency-free; always
  preceded by validation before `dist/` is touched.
- `tools/merge_opportunities.py` semantics — identity by cycle id, absence is not
  deletion, record-level freshness, equal-freshness conflict rejection,
  `_MergeLock`, `_write_atomic`, `merge_datasets(canonical, update, schema=None)`.
- `tools/publish_opportunities.py` architecture — inbox-as-data, `prepare/publish/
  verify/report`, scope check (`_scope_error`), fast-forward re-merge, no-op
  detection, deployment repair.
- `check_privacy.py` — `--dist` scan plus repeatable `--update` payloads. A second
  dataset can be gated **today** with
  `--update content/scholarships.json`, no code change required.
- `assets/css/resources.css` (`.ress-` scope, existing tokens), tab/anchor
  progressive-enhancement pattern in `assets/js/resources.js`, server-rendered
  fallback in `templates/resources.html`.
- Test harnesses: `test_opportunities.py` (data layer incl. merge/lock/privacy),
  `test_resources_data.js` (browser rules), `test_resources_render.py`
  (autoescape/URL/verification labels/upcoming-deadline), `test_publish_workflow.py`
  (throwaway-repo publishing + static workflow guards).

Extend (do not fork):

- `assets/js/resources-data.js` — pure rules module; scholarship rules belong in a
  sibling module because `validateRecord`/`validateDataset` hard-code opportunity
  fields (`program_id`, `disciplines`, `cycle`).
- `build.py` — add a scholarship load/render/write block next to the resources one.
- Tracker storage layer — `personal` map shape is reusable; the status enum is not
  (see §7).

Keep isolated:

- `content/opportunities.json`, `schemas/opportunities.schema.json`, the
  opportunity publisher workflow, and `content/data.json`.

## 4. Recommended architecture

New files, mirroring existing conventions:

| Path | Role |
| --- | --- |
| `schemas/scholarships.schema.json` | Scholarship Schema `1.0`; enum source of truth |
| `docs/scholarships-data-contract.md` | Operational contract, mirrors the opportunities contract |
| `content/scholarships.json` | Canonical snapshot; **valid empty** (`records: []`) |
| `tools/validate_scholarships.py` | Validator reading enums from the schema |
| `tools/merge_scholarships.py` | Merge CLI over shared semantics |
| `tools/test_scholarships.py` | Data-layer tests |
| `templates/resources-scholarships.html` | Second Resources page |
| `assets/css/scholarships.css` | `.sch-` scoped, existing tokens only |
| `assets/js/scholarships-data.js` | Browser validation/merge for scholarship records |
| `assets/js/scholarships.js` | Page progressive enhancement (tabs, filters, tracker) |

Outputs: `/resources/scholarships/` and `/resources/scholarships.json`.

**Sharing the merge engine is a later, separately-approved step.** During initial
scholarship development the engineering publisher must not be modified, so
`merge_scholarships.py` should initially reuse the semantics through a thin
wrapper of `merge_datasets` only if that proves parameterizable without editing
it; otherwise duplicate the ~40 lines of record-freshness logic behind the same
tests, and extract a shared `tools/dataset_core.py` in the publishing phase with
the engineering contract tests re-run. Do not silently fork behaviour either way:
the scholarship tests must cover the same eight merge invariants.

## 5. Scholarship Schema 1.0 (implemented in P1 — see §13)

Envelope: `{schema_version: "1.0", kind, generated_at, cycle_focus, records[]}`.
**`records` allows `minItems: 0`** — an empty canonical snapshot is valid, so the
page can ship before any real research exists. It must render an honest empty
state, never a placeholder record.

Record sections:

- **Identity** — `scholarship_id` (slug, stable across URL changes),
  `cycle_id` (slug, unique, must start with `scholarship_id-`), `cycle`
  (`YYYY` | `ongoing`), `title`, `sponsor`, `category`, `disciplines[]`,
  `summary`, `geography {scope, states[], countries[], notes}`.
- **Money** — `award {currency, min_per_recipient, max_per_recipient, recipients,
  total_program_funding, basis: one_time|renewable|unknown,
  annual_renewal_amount, renewal_years, max_lifetime_amount, renewal_requirements,
  permitted_uses[], disbursement_timing: immediate|deferred|reimbursement|mixed|
  unknown, disbursement_restrictions}`,
  `costs {currency, application_fee, other_costs, notes}`.
  **Recurrence (`basis`) and payment timing (`disbursement_timing`) are independent**:
  a renewable award may defer disbursement until enrollment. Advertised award ≠
  expected funding ≠ received award; the last lives only in the browser tracker.
- **Eligibility** (published requirements only, never a verdict) —
  `{status: stated|conditional|unknown, min_age, max_age, age_reference,
  grade_min, grade_max, graduation_years[], gpa {min|null, scale|null,
  notes}|null, coursework[], residency {requirement: any|national|state|local|
  unknown, states[], notes}, citizenship {requirement, notes},
  financial_need {required: bool|null, notes}, membership {required: bool|null,
  notes}, nomination {required: bool|null, notes}, other[], notes}`.
- **Application** — `{availability, opens, deadline, deadline_timezone|null,
  deadline_confidence: confirmed|reported|expected|unknown, rolling,
  essays [{prompt, word_limit|null}], recommendations {count|null, notes},
  transcript {required|null, notes}, portfolio {required|null, notes},
  interview {required|null, notes}, selection_criteria[], notes}`.
- **Links** — `official_url`, `application_url`, `sources[]` (http(s) only).
- **Provenance** — `verification {status, first_discovered, imported_at,
  last_verified, last_updated, material_change}`, `relevance {level, rationale}`.

`availability` for scholarships: `open_verified | open_reported | expected |
conditional | rolling | closed | unknown | watch`. `open_verified` means the reviewed
official source confirmed the application is open; `expected` means the programme
officially announced a cycle that is not open yet. **`apply_now` and future
eligibility are not availability values.** They depend on the reader's clock and
situation, so the browser computes them from availability, the deadline and the
published requirements. An open senior-only programme stays `open_verified` for every
reader.

`category` (from the product brief, grouped to keep filters usable):
`academic_merit`, `aerospace_aviation`, `stem_engineering`, `robotics_research`,
`innovation_entrepreneurship`, `leadership`, `community_service`, `essay_based`,
`local_community`, `educational_grant`, `need_based_aid`, `college_tuition`,
`deferred_funding`, `summer_research_funding`, `program_financial_aid`,
`technical_training`, `other_monetary_award`.

Rejected by contract, not by prose: sweepstakes, random drawings, pay-to-apply
schemes, and advertisements without a documented award and sponsor.

## 6. Recommended navigation and UX

Two sibling pages sharing one shell, not one mega-page:

- `/resources/` — unchanged engineering dashboard (Overview · Explore · My tracker ·
  Watchlist).
- `/resources/scholarships/` — same header/meta/tab conventions with
  Overview · Explore · Future eligibility · My tracker.
- A shared cross-link strip ("Engineering opportunities · Scholarships"), plus one
  tracker component that reads both stores so "My tracker" is one place.

Rationale: `templates/resources.html` is 904 lines and `resources.js` 2045 lines;
merging a fourth dataset into them would double both and risk the approved
engineering dashboard. A sibling page reuses the CSS tokens, tab pattern and
server-rendered fallback with far less regression surface.

Scholarship Explore: same filter grammar as the engineering page (search, category,
discipline, availability, geography/state, grade, deadline window, award range,
sort) and the same verification/freshness labels. Detail view adds award value and
its caveat, requirements checklist, and official links.

Optional browser-local profile (grade, expected graduation year, state, interests,
GPA; birth year only if an age rule cannot be evaluated otherwise): used **only** to
order and filter views in the browser. It is never stored in a dataset, never sent
anywhere, never put in a URL, and always overridable. Unknown eligibility must
render as "requirement not stated" or "not stated for your year", never as
"eligible".

## 7. Tracker compatibility strategy

Existing (unchanged): `tpr.resources.v1.personal` keyed by `cycle_id`, entries
`{status, note, favorite, next_action, reminder_on, updated_at}`, statuses
`not_started, interested, preparing, applied, interview, waitlisted, accepted,
rejected, not_pursuing, watch_next_cycle, completed`.

Decision: **separate key, separate enum** — `tpr.resources.v1.scholarships.personal`,
keyed by `scholarship cycle_id`, statuses `not_started, interested, preparing,
applied, interview, finalist, awarded, not_selected, not_pursuing,
watch_next_cycle`, plus `award_received {amount|null, currency|null}` (actual money,
never merged with advertised values). Namespaced storage makes engineering and
scholarship ids collision-safe without rewriting existing data.

Backup: today `validatePersonalBackup` requires `kind: "personal_backup"` and
rejects `schema_version !== "1.0"`. Extend to accept v1 byte-for-byte and emit v2
`{kind: "personal_backup", schema_version: "2.0", exported_at, personal: {...},
scholarships: {...}}`. v1 files keep importing; v2 files must be rejected by the
research-import path and vice versa, as today.

Preferences stay in `tpr.resources.v1.prefs` with `view` extended for the new page.

## 8. Publishing strategy (assessment only — not implemented)

Mirror the engineering pipeline with a distinct identity per dataset:

| Concern | Engineering | Scholarships |
| --- | --- | --- |
| Inbox branch | `automation/opportunities-inbox` | `automation/scholarships-inbox` |
| Submission path | `research-updates/incoming.json` | `research-updates/scholarships-incoming.json` |
| Canonical | `content/opportunities.json` | `content/scholarships.json` |
| Endpoint | `/resources/opportunities.json` | `/resources/scholarships.json` |
| Notifier | `inbox-notify.yml` | `scholarships-inbox-notify.yml` |
| Publisher | `update-opportunities.yml` (current) | unified `publish-research-updates.yml` (§18) |

Shared: `pages.yml` (one deployment path, both release gates), the `pages-deploy`
job group, and the trusted-publisher shape (`prepare/publish/verify/report`, inbox
read as data via `git cat-file`, fast-forward-only push, no-op detection,
`repaired_deployment`). The inbox branch never selects paths, scripts, workflows or
branches: the publisher holds the dataset config as a constant and the submission
may only change its one file.

**Concurrency:** the implemented design keeps the retired publisher's group
(`opportunities-publish`) for the unified workflow, so a run still queued at cutover
is serialized with the new one, while `pages-deploy` keeps deployments serialized.
Distinct canonical files mean the two research agents cannot overwrite each other's
data, but an exact-base revision check is still required for `main` — and that check
is now fail-closed (§18).

**Risk to resolve before activation:** a publisher deploying its own `deploy_ref`
while the other dataset's commit landed afterwards would briefly serve a site
missing that commit's records. Mitigation: after a successful merge, re-read
`main` and deploy the newest revision, or keep the two publishers' deployments
serialized behind the same group and re-verify the endpoint.

## 9. Privacy and personal-data risks

- Every scholarship field ships publicly (`/resources/scholarships.json`, embedded
  JSON, page). Eligibility text is a **fact about the programme**, never a student's
  citizenship, need, GPA or state.
- Personal profile and tracker values live only in `localStorage`. They must never
  appear in `content/*.json`, fixtures, docs, commits, generated pages, or a
  publishing payload — the existing `PERSONAL_KEYS` scan plus validator key
  rejection must be applied to the scholarship dataset (a repeatable
  `check_privacy.py --update content/scholarships.json` covers it, and
  `--update` should also receive the inbox submission).
- New personal-key vocabulary must be added deliberately (`award_received`,
  `profile`, `grade`, `gpa`, `state_of_residence`, `birth_year`, `citizenship` as a
  *personal* key). Watch the false-positive direction: programme fields such as
  `gpa_min`, `financial_need.required` and `citizenship.requirement` are public
  facts and must stay valid — the existing check is exact-key, so keep personal
  keys distinct from programme field names rather than banning substrings.
- Backups are the likeliest leak path: v2 backups must stay browser-only, and the
  research-import path must keep rejecting them.
- The private Ashtavakra repository URL guard is unchanged; the new page uses the
  same `guard_private_repo_links` and the same shared gate.

## 10. Implementation phases

| Phase | Scope | Acceptance |
| --- | --- | --- |
| P0 ✅ | This discovery + checkpoint | Report approved; branch isolated |
| P1 ✅ | Schema `1.0`, validator, contract doc, empty canonical snapshot, data tests | `build.py` green with `records: []`; schema enums drive validator; empty snapshot accepted, invalid record rejected; no personal key passes |
| P2 🟡 | **Standalone interactive prototype** (fictional data) — delivered; production page not started | Seven views, filters, sorts, detail dialog, optional local profile, private tracker; 69 headless-browser checks; 320/375/768/1024/1440 px both themes; engineering page untouched |
| P3 ✅ | Tracker extension + backup v2 | Engineering data and v1 backups import unchanged; v2 round-trips; ids collision-safe; actual award stored separately from advertised |
| P4 ✅ | Unified tracker, backup v2 and the P3 edge-case corrections | 119 browser/user-facing checks over both suites; no canonical dataset change |
| P5A ✅ | Tracker hardening, scholarship merge engine, publishing design | Merge tool green with an empty canonical snapshot; no workflow, dataset or `pages.yml` change |
| P5B ✅ | Shared publisher, both notifiers, shared gate, deploy-revision guard and the audit corrections | `docs/shared-publishing-design.md` §14 and §17 inventories; local release gate |
| P5 | First genuine scholarship publication | `published` outcome only after live endpoint verification |

## 11. Unresolved product decisions

The P1 authorization (§12) settles items 1–3. Items 4–8 are still open.

1. Sibling page vs. third tab inside `/resources/` (recommendation: sibling page).
2. Whether the browser-local profile ships at all, and if so which fields —
   grade/graduation year/state only, or GPA too.
3. Age handling: collect birth year (needed for age rules) or show age-gated
   programmes as "check the age requirement" without a profile field.
4. Award display: show advertised range with a caveat, or sort by "documented
   minimum award" only.
5. Whether deferred college funding (529-style) records belong in the same dataset
   or a separate group.
6. Whether need-based aid records include FAFSA-linked programmes whose real
   eligibility depends on personal financial data (public record, personal verdict
   still forbidden).
7. Whether `cycle_focus` for scholarships should span multiple graduation years
   (e.g. `2027-2030`) rather than a single application cycle.
8. Whether the scholarship publisher launches before the engineering publisher's
   first genuine publication is proven (recommendation: prove engineering first).

## 12. Approved decisions (P1 authorization)

The discovery report was accepted with these decisions, which supersede the open
questions in §11 where they overlap:

- Sibling page `/resources/scholarships/`; the engineering dashboard is unchanged.
- Shared navigation and the existing visual system, applied in the later UX phase.
- Dedicated Scholarship Schema `1.0` and a separate canonical dataset.
- Stable `scholarship_id` plus `cycle_id`; historical and future cycles are retained.
- Student eligibility, profile, notes, favourites and progress stay browser-local;
  **no full birth dates**; unknown eligibility is never treated as eligible.
- Separate personal storage namespace; engineering tracker and v1 backup compatibility
  preserved; combined **v2** backup only in the later tracker phase.
- An **empty** canonical snapshot is allowed; an **empty incremental** submission is
  rejected.
- Work stays on `feature/scholarship-resources`.

P1 corrections and P2 authorization add:

- **Award basis and disbursement timing are separate fields.** `deferred_funding` is no
  longer a basis; a renewable award may also defer payment.
- **`apply_now` and `future_eligibility` are removed from the public availability
  enum** and are computed in the browser instead. `open_verified` replaces `apply_now`;
  `expected` covers an officially announced cycle that is not open yet.
- **Seniority vocabulary:** `open_reported` is a third party's report and is never
  advertised as “apply now”.
- **Time-zone validation fails closed**: no IANA database means the release gate fails
  rather than accepting an unverified zone.
- **P2 is a standalone prototype**, not a build integration: fictional records only,
  its own storage namespace, no change to the canonical dataset.

## 13. P1 delivered (schema and data layer, with corrections)

| Path | Role |
| --- | --- |
| `schemas/scholarships.schema.json` | Schema `1.0`: envelope, 18-field record, award/costs, eligibility, application, provenance. Enum source of truth; `records` allows `minItems: 0`. |
| `content/scholarships.json` | Valid empty snapshot (`records: []`), `cycle_focus: "2026-2027"`. No synthetic or illustrative record. |
| `docs/scholarships-data-contract.md` | Operational contract: semantics, award restrictions, identity, merge rules, privacy boundary, publishing requirements. |
| `tools/validate_scholarships.py` | Dependency-free validator; reads enums and the record allowlist from the schema. |
| `tools/test_scholarships.py` | 98 focused tests over the 15 required areas plus engineering isolation. |

Design decisions worth remembering:

- **Identity is `<scholarship_id>-<cycle>`**, enforced (prefix *and* suffix), so a
  wrong-year identifier cannot exist and a URL change never re-identifies a record.
- **`costs.application_fee` is the single authoritative fee field**; `award.currency`
  and `costs.currency` are namespaced to their own amounts.
- **Award recurrence and payment timing are independent.** `basis` is
  `one_time | renewable | unknown`; `disbursement_timing` is
  `immediate | deferred | reimbursement | mixed | unknown`. Renewal terms are rejected
  on any non-renewable basis, while a renewable award may defer payment until college.
  A lifetime total may never be computed. `verified` still requires a date and a source.
- **A GPA minimum requires its scale**, and grade/age/award min–max pairs are checked.
  Complex GPA rules are pushed into text rather than flattened.
- **Deadline times require a date and a real IANA zone**; `CST`, a bare `17:00` or a
  shape-valid but nonexistent zone fails. If the interpreter has no tz database the
  check **fails closed** instead of accepting an unverified name.
- **Personal-data rejection is exact-key**, extended with scholarship-specific names
  (`award_received`, `profile`, `birth_date`, `state_of_residence`, `my_gpa` …) while
  `gpa_requirement`, `citizenship.requirement`, `financial_need.required` and
  `graduation_years` stay valid programme facts.
- Empty snapshot warns; empty incremental fails; enums drift-tested against a modified
  in-memory schema copy so the validator cannot develop a private list.

Verification for P1 plus the corrections (executed): `python3 tools/validate_scholarships.py`
→ 0; `python3 tools/test_scholarships.py` → 0 (**98 tests**); `python3 build.py` → 0;
engineering suites (`test_opportunities`, `test_build_recovery`, `test_resources_render`,
`test_publish_workflow`, `node --test tools/test_resources_data.js`) → 0;
`tools/check_privacy.py --update content/scholarships.json` → 0;
`content/opportunities.json` byte-identical (`3fe86bce…`); `git diff --check` clean.

## 14. P2 prototype delivered (standalone, fictional)

| Path | Role |
| --- | --- |
| `prototype/scholarships.html` | Standalone page: tabs (Engineering · Scholarships · My tracker), profile, seven views, filters, sort, results, detail `<dialog>`, tracker panel, `noindex`. |
| `prototype/scholarships.css` | `.schp-` scoped styles using only existing tokens (`--bg`, `--surface`, `--accent`, `--line`, Manrope/Inter/IBM Plex Mono). |
| `prototype/scholarships-data.js` | Nine **fictional** records in the corrected Schema 1.0 shape plus pure rules: award formatting, deadlines, `evaluateMatch`, `isApplyNow`, filters, sorts, safe URLs. Loadable in Node for tests. |
| `prototype/scholarships.js` | Progressive enhancement: views, filters, dialog focus management, local profile, tracker, tabs, theme. |
| `tools/test_scholarships_prototype.js` | 24 rules tests (`node --test`) for the availability vocabulary and the eligibility comparison, including graduation years. |

Open it with the repository served over HTTP (the page loads `../assets/css/style.css`):

```bash
python3 -m http.server 8799 --bind 127.0.0.1
# then open http://127.0.0.1:8799/prototype/scholarships.html
```

It is deliberately **not** wired into `build.py`, `dist/`, the global navigation or
`content/scholarships.json`. The canonical snapshot is still `records: []`.

Design decisions worth remembering:

- **Fixed demo date (2026-12-09).** Deadlines are evaluated against it, and the page
  says so, so the demo does not decay into an all-expired list as real time passes.
- **Fictional records are labelled three ways**: ids/titles start with "Fictional", a
  banner states the page is invented, and every card/detail carries a "Fictional
  record" chip.
- **Matching is a comparison, never a verdict.** `evaluateMatch` returns
  `compatible`, `mismatch`, `future`, `verify` or `no_profile`; unresolved criteria
  (citizenship, need, membership, nomination, coursework, GPA without a comparable
  scale) always produce `verify`, never `compatible`.
- **Computed "Apply now"** appears as its own chip only when stored availability is
  `open_verified` (or `rolling`) and the deadline has not passed. A reported-open
  record is never labelled that way; the stored status is always shown separately.
- **A specific graduating class is never assumed to recur.** A student outside a
  published `graduation_years` list is a **known mismatch**, not "future".
  Future-cycle eligibility comes only from age/grade minima, where the student is below
  a published floor and no graduation-year list excludes them.
- **Missing requirements are unresolved.** A published grade, age or graduation-year
  rule with no matching profile value yields `verify`, never `compatible`.
- **Published exceptions are informational.** They neither block a compatible match nor
  repair a known mismatch.
- **Unknown amounts sort last and never match an amount filter**; the award filter
  compares a published maximum, and a max-only award is kept.
- **Past deadlines** are labelled "deadline passed … kept for history" and excluded
  from Upcoming and from every actionable view; rolling programmes are never given a
  fake deadline.
- **Storage is isolated**: `tpr.resources.prototype.scholarships.{tracker,profile,prefs}`.
  No `tpr.resources.v1.*` key is read or written, no value is transmitted, and no
  amount received is ever added to a record.
- **Safe links only**: `safeHttpUrl` requires an absolute http(s) URL; anything else is
  rendered as text.

Browser verification (executed with headless Chrome over CDP, **76 checks**): no
console errors; 9 records; every view's count and contents; stored availability uses
the new vocabulary and `apply_now` never appears as a stored chip class; computed
“Apply now · computed” is a separate label; an `expected` record is not shown as open;
the availability filter offers verified/expected and never “Apply now”; unknown amount
≠ $0; empty search state; discipline/availability/award filters; sort note names the
sorted value and missing amounts sort last; Upcoming excludes the passed deadline and
returns 5; Recently discovered sorts an unrecorded date last; profile saved to the
isolated key and no engineering key created; compatible/future/verify transitions when
the profile changes; dialog opens modally, is labelled, moves focus, separates stored
availability from computed apply-now, contains all 11 sections and restores focus on
Escape; tracker save/list/remove round-trip; arrow-key tab navigation; no horizontal
overflow at 320, 375, 768, 1024, 1440 px; light and dark theme backgrounds differ.
Screenshots reviewed for desktop 1440 (both themes), cards, the dialog, the profile,
the tracker, mobile 390 both themes and mobile 320.

### Review package

`scholarship-prototype-review.zip` (repository root, **untracked**, ~2 MB) contains the
standalone prototype, a read-only copy of `assets/css/style.css` (design tokens), the
README launch instructions and 13 screenshots. It was extracted to a clean directory,
served over HTTP and re-checked in a browser (9/9 checks: 9 records, both local
stylesheets loaded, Manrope tokens applied, no console errors, empty tracker, working
Upcoming view). It contains no `.git`, dataset, `dist/`, workflow, credential, private
repository reference or unrelated archive.

## 15. P3 production dashboard delivered

### Files

| Path | Role |
| --- | --- |
| `templates/resources-scholarships.html` | Production page. Server-renders every record, its requirements, sources and a no-JavaScript fallback; ships the escaped dataset payload. |
| `templates/partials/resources-nav.html` | Shared hub navigation (Engineering opportunities · Scholarships), included by both hub pages. |
| `assets/css/scholarships.css` | Approved prototype visual language, switched to the site header/shell, plus filters, metrics, tracker and dialog refinements. Existing tokens only. |
| `assets/js/scholarships-data.js` | Pure rules: deadline instants, time zones, rounds, actionability, eligibility comparison, filters, sorting, award formatting. Loadable in Node. |
| `assets/js/scholarships.js` | Progressive enhancement: cards, filters, detail dialog, profile, tracker, tabs. No `innerHTML`. |
| `tools/scholarship_fixtures.py` | Nine fictional, schema-valid fixtures. Test-only; never read by `build.py`. |
| `tools/test_scholarships_rules.js` | 33 Node tests for the shared rules (four added by the P4 edge-case review). |
| `tools/test_scholarships_render.py` | 15 server-rendering, escaping, empty-state and build-gate tests. |
| `tools/test_scholarships_browser.py` | 58-check committed headless-Chrome regression harness. |
| `build.py` (modified) | Loads and validates both datasets before staging, renders `/resources/scholarships/` and `/resources/scholarships.json`, rejects fictional/test records. |
| `templates/resources.html` (modified) | One include for the shared hub navigation. Nothing else on the engineering dashboard changed. |
| `assets/css/resources.css` (modified) | `.ress-hubnav` pill styles shared by both hub pages. |
| `tools/test_build_recovery.py` (modified) | Call sites updated for the extra `build_into_stage()` argument; assertions unchanged. |

### Architecture

- **Routes:** `/resources/scholarships/` and `/resources/scholarships.json`. A
  sibling of `/resources/`, sharing its header, navigation, typography, themes and
  footer. Unlisted: `noindex, nofollow`, absent from the global navigation and from
  any sitemap.
- **Build:** `load_scholarships()` validates the canonical snapshot before
  `.build-tmp/` is touched, so an invalid dataset leaves the last valid `dist/` in
  place. Rendering still happens into staging and is swapped in by `commit_output()`.
  The page and the public JSON are generated from the same in-memory snapshot.
- **Data flow:** the snapshot is serialised once by the build, with `<`, `>` and `&`
  escaped, into `<script type="application/json" id="schp-dataset">`. The page
  validates that payload before use. No record reaches the DOM through a string of
  HTML.
- **No-JavaScript baseline:** every record is server-rendered with its award,
  deadline, requirements and sources in an expandable `<details>`. The script
  replaces the list with interactive cards and upgrades the tabs to an ARIA tab
  pattern.
- **Rules module:** `availability()` is the single source of truth for filters, view
  counts, cards and the detail view. `evaluateMatch()` returns
  `compatible | mismatch | future | verify | no_profile` and is always advisory.
- **Storage:** profile `tpr.resources.v1.scholarships.profile`, tracker
  `tpr.resources.v1.scholarships.tracker`, preferences
  `tpr.resources.v1.scholarships.prefs`. The engineering keys are never read or
  written, and prototype state is never imported.

### Corrections for the independent review findings

| Finding | Correction |
| --- | --- |
| Fixed demonstration date | All comparisons use the visitor's real clock. Deadlines are absolute instants; a published `deadline_time` is paired with its IANA zone, including on every round. Date-only deadlines last through that calendar day and are displayed as “date only; no cutoff time published”, so no cutoff time is invented. |
| Expired rounds with a null main deadline | `availability()` treats a record as expired when every published deadline (main or round) has passed. The prototype's `|| !deadline` shortcut is gone, so a null main deadline can never make an expired record actionable. A future round keeps it actionable. |
| Inconsistent actionability | One `availability()` result drives the eligibility filter, the deadline filter, view counts, cards and the detail view. A stored open status whose deadline has passed is labelled “Deadline passed” and excluded from actionable views. |
| Published exceptions | A would-be mismatch becomes “needs verification” with the exception quoted when the record publishes an exception or alternative pathway; it never silently becomes compatible. |
| Local residency | A `local` service area is always unresolved (“verify the service area”), because a state cannot establish it. |
| Unknown residency | An unknown or local restriction never passes the “open to my state” filter. A `state` restriction matches only a listed state. |
| Age reference | Age is compared with the published reference. A student exactly at a maximum age is unresolved because age only increases; being below a minimum is future-cycle eligibility. |
| Conditional eligibility | `status: conditional` can never yield `compatible`; it is capped at “needs verification”. |
| Graduation-year lists | A published list is that specific graduating class. A different year is a known mismatch, never a promise the award recurs. |
| Future vs. permanent mismatch | A known mismatch wins unless a published exception makes it unresolved. |
| Aggregate advertised maximum | Removed. The tracker reports saved scholarships, upcoming deadlines, applications submitted and awards actually received, summed only within the same currency, with unknown currency kept separate. |
| Amount filters | A floor uses only a published maximum. An upper-limit filter never substitutes a known minimum for an unknown maximum. |
| Lifetime totals | Shown only when documented; never calculated from annual amount × years. |
| Mixed payment timing | `basis` and `disbursement_timing` remain separate, and the detail view states deferred and reimbursed components explicitly. |
| Unknown amounts | Never rendered as zero, never included in an amount filter, never counted as funding. |
| Currency | Every amount is formatted with its own ISO code; unknown currency stays “currency not stated”. Nothing sums across currencies. |
| Prototype leakage | `build.py` rejects records whose id starts `fixture-`, whose tags mention fixture/fictional/prototype, or whose title says fixture/fictional. Test fixtures live only in `tools/`, and no prototype file is copied into `dist/`. |

### P4 pre-work: P3 edge-case corrections

The P3 review asked for five focused checks. All five were reproduced and fixed
without refactoring the page:

| Edge case | Correction | Regression test |
| --- | --- | --- |
| An unopened upcoming round made a record actionable | `availability()` now requires a window that has opened (`opens <= today <= deadline`) or a rolling/confirmed-open state. A future round yields `Opens <date>`, never “open now”. | rules: future round and future main deadline cases |
| A future age reference could claim compatibility | When the reference date is in the future or unknown, age cannot be established: a boundary age or an undated reference becomes `verify`; only a provable `age > max_age` is a mismatch. | rules: future/unknown reference and boundary cases |
| Mixed disbursement in deferred filters | The deferred filter includes `deferred` and includes `mixed` only when the record documents a deferred, held, released-at-enrollment or savings restriction. | rules: mixed timing filters |
| Storage failures were silent | Tracker/bookmark/profile writes report a visible message when `localStorage` rejects them; the page keeps working in memory and does not pretend the write succeeded. | browser storage-failure check |
| Date-only deadlines implied a cutoff | Date-only deadlines display “date only; no cutoff time published”; no timezone instant is fabricated. | render + rules date-only cases |

The committed browser harness remains part of the source inventory
(`tools/test_scholarships_browser.py`, 58 checks).

### Verification (executed)

| Check | Result |
| --- | --- |
| `python3 tools/validate_scholarships.py content/scholarships.json` | 0 (expected empty-snapshot warning) |
| `python3 tools/test_scholarships.py` | 98 tests, OK |
| `node --test tools/test_scholarships_rules.js` | 29 pass, 0 fail |
| `python3 tools/test_scholarships_render.py` | 15 tests, OK |
| `python3 tools/test_scholarships_browser.py` | 58/58 checks, “ALL SCHOLARSHIP BROWSER CHECKS PASSED” |
| `python3 build.py` | 0 |
| `tools/test_opportunities.py`, `test_build_recovery.py`, `test_resources_render.py`, `test_publish_workflow.py` | all 0 |
| `node --test tools/test_resources_data.js` | 0 |
| `node --check` on both scholarship scripts; `py_compile` on changed Python | 0 |
| `tools/check_privacy.py --dist dist --update content/scholarships.json` | 0 — 38 generated files, 2 datasets, 0 leaks |
| `tools/cdp_check.py` on `/resources/` and `/resources/scholarships/` | no horizontal overflow at 1440, 768, 390, 320 px |
| `content/opportunities.json` SHA-256 | `3fe86bce…acafb87c`, unchanged |
| `content/scholarships.json` | `records: []`, unchanged (`04be1fb9…a210f`) |
| `dist/` scan for fixture/fictional/prototype references | none |

The browser harness covers: expired main deadline, expired rounds with no main deadline,
time-zone boundary minutes, date-only deadlines, unknown and rolling deadlines,
reported vs. verified vs. conditional availability, the state/exception/age-reference/
graduation-year eligibility branches, currency and unknown-maximum filters, keyboard
tab navigation, dialog focus and restore, bookmark persistence, tracker status and
notes persistence, profile matching, a simulated storage failure, JavaScript-disabled
rendering, and widths 320/375/768/1024/1440.

Review screenshots (local, not committed, not in `dist/`): `/tmp/p3-shots/` —
empty and populated pages at 1440 px and 390 px in both themes, plus a detail dialog.

### Limitations

- The canonical dataset is still empty, so populated behaviour is verified against
  `tools/scholarship_fixtures.py`, not real research.
- Browser verification is headless Chrome only; no real screen reader, Firefox,
  Safari or physical-device pass.
- Reminders are display-only: nothing is emailed, pushed or scheduled.
- The P3 page itself still does not export or import a backup; that lives on the unified tracker (P4).
- Publishing is not wired. The merge engine, publishing tooling and release-gate
  workflow changes remain separately authorized work.
- `pages.yml` is deliberately unchanged. Before scholarship data may be published it
  should gain an explicit `validate_scholarships.py` step and pass
  `content/scholarships.json` to `check_privacy.py --update`, in addition to the
  existing build and `dist/` scan, plus the three scholarship suites.

## 16. P4 unified tracker and backup v2 delivered

### Files

| Path | Role |
| --- | --- |
| `templates/resources-tracker.html` | `/resources/tracker/` shell: metrics, filters, empty state, backup export/import preview, embedded public datasets. Unlisted and `noindex, nofollow`. |
| `assets/css/tracker.css` | `.trk-` scoped styles using existing tokens only; both themes and 320–1440 px. |
| `assets/js/tracker-data.js` | Pure data layer: both store shapes, status groups, v1/v2 backup parsing and export, restore planning/conflicts, combined items, filters, sorting, metrics, safe URLs. Loadable in Node. |
| `assets/js/tracker.js` | Progressive enhancement: combined list, per-module writes, filters, export, preview, merge/replace, conflict choices, selective restore, rollback and feedback. No `innerHTML`, no network. |
| `templates/partials/resources-nav.html` | Shared hub navigation now links Engineering · Scholarships · My Tracker and marks the current page. |
| `build.py` | Renders the tracker page after the scholarship page; validates both datasets and the fictional-record guard before staging. |
| `tools/test_tracker.js` | 32 Node tests for normalization, v1 compatibility, v2 round-trip, rejection paths (including profile fields), merge/replace/conflicts, metrics, filters and orphans. |
| `tools/test_tracker_render.py` | 10 rendering/build tests: shell, shared nav, noindex, embedded public data, no personal keys, canonical fixture exclusion, dataset-boundary rejection. |
| `tools/test_tracker_browser.py` | 77-check headless-Chrome harness for the combined UI, storage isolation, import flows, rollback, hostile files, accessibility and responsive behaviour. |
| `docs/scholarships-data-contract.md` | §11 corrected to the shipped keys/fields and extended with the v2 contract. |
| `docs/opportunities-data-contract.md` | §11 points at the shared tracker and v2 while retaining v1. |

### Architecture

- **One page, two stores.** The tracker reads `tpr.resources.v1.personal` and
  `tpr.resources.v1.scholarships.tracker` separately, presents them as
  `engineering:<id>` / `scholarships:<id>`, and writes each edit back in that module's
  own shape and enum. It never merges the maps or rewrites a status vocabulary.
- **No orphan deletion.** A saved entry whose public record is absent is still shown,
  labelled “public record unavailable”, and left untouched in storage.
- **Metrics are documented in the page.** Saved = every tracked record once; upcoming =
  saved/in-progress records with a future published deadline; submitted = the explicit
  engineering/scholarship status sets; awards = only recorded `received` amounts, per
  currency. Advertised awards and accepted internships are never counted.
- **Backup v2.** `{kind, schema_version: "2.0", exported_at, personal, scholarships}`
  plus an optional `profile` only when the visitor opts in. v1 files still restore as
  engineering-only. Unknown fields, versions, kinds, ids, statuses, dates, amounts,
  dangerous keys and payloads over 2 MB are rejected before any write.
- **Restore.** Whole-file validation → preview with module/record counts → merge
  (default) or replace (confirmation) → per-key writes with raw snapshots. Ambiguous
  equal/missing timestamps are conflicts requiring an explicit choice. A failed later
  write rolls back earlier keys and reports any rollback failure honestly; restoration
  is not claimed to be atomic across keys.
- **Privacy.** No request, upload, account or backend. Exported files are described as
  private. Research imports and personal backups reject each other's shapes, and both
  public validators reject a personal backup envelope.

### Verification (executed)

| Check | Result |
| --- | --- |
| `python3 build.py` | 0 |
| `python3 tools/test_opportunities.py` | 54 tests, OK |
| `python3 tools/test_scholarships.py` | 98 tests, OK |
| `node --test tools/test_scholarships_rules.js` | 33 pass, 0 fail |
| `python3 tools/test_scholarships_render.py` | 15 tests, OK |
| `python3 tools/test_scholarships_browser.py` | 58/58 checks passed |
| `node --test tools/test_tracker.js` | 32 pass, 0 fail |
| `python3 tools/test_tracker_render.py` | 10 tests, OK |
| `python3 tools/test_tracker_browser.py` | 77/77 checks passed |
| `python3 tools/test_build_recovery.py`, `test_resources_render.py`, `test_publish_workflow.py` | all 0 |
| `node --test tools/test_resources_data.js` | 20 pass, 0 fail |
| `tools/check_privacy.py --dist dist --update content/scholarships.json` | 0 — 42 generated files, 2 datasets, 0 leaks |
| `content/opportunities.json` SHA-256 | `3fe86bce…acafb87c`, 37 records, unchanged |
| `content/scholarships.json` SHA-256 | `04be1fb9…a210f`, `records: []`, unchanged |
| `git diff --check` | 0 |

Screenshots (local, not committed, not in `dist/`): `/tmp/p4-shots/` —
`tracker-desktop-light.png`, `tracker-desktop-dark.png`,
`tracker-mobile-light.png`, `tracker-mobile-dark.png`.

### Limitations

- Populated tracker behaviour is verified with fictional scholarship fixtures and
  synthetic personal values; the canonical scholarship dataset remains empty.
- Headless Chrome only. No Safari, Firefox, real screen reader or physical-device
  pass was run.
- Reminders remain display-only; exports are manual files with no scheduling or sync.
- The engineering page keeps its own v1 import/export. It does not gain the v2 UI in
  P4; the tracker is the combined entry point.
- Restore cannot be atomic across independent `localStorage` keys. Rollback is best
  effort and is reported truthfully if a key refuses to be restored.
- Scholarship publishing remains unwired; `pages.yml` and both publishers are
  unchanged.

### Recommended P5 publishing integration (superseded by §17)

The list below was the P4 recommendation. The approved P5B design in
`docs/shared-publishing-design.md` supersedes it: one trusted publisher with a fixed
dataset registry, rather than a second mirrored pipeline.

Mirror the engineering pipeline rather than inventing a second one:

1. **Separate inputs:** `scholarship-research-inbox` branch and
   `research-updates/scholarships/README.md`, never shared with engineering research.
2. **One trusted publisher:** `tools/publish_scholarships.py` with
   `prepare | publish | verify`, validating the submission and the merged snapshot,
   merging by `cycle_id`, preserving absent records, and refusing credentials, personal
   data or unknown fields. No schedule, no API key, no third-party credential.
3. **One workflow** (superseded name `update-scholarships.yml`; the implemented
   workflow is `publish-research-updates.yml`) calling the reusable `pages.yml`, with
   the same action pins, least-privilege permissions and serialized deployment. The
   inbox is read as one JSON blob and never executed.
4. **Extend the shared gate:** add `validate_scholarships.py` and
   `check_privacy.py --update content/scholarships.json` to the same pre-upload gate,
   plus the scholarship suites. Keep one deployment path for humans and automation.
5. **Activation evidence:** a dry run on a non-empty snapshot, verified live endpoint,
   and explicit owner authorization before the first publication.

P4 stopped at the approval gate. No commit, push, deployment, canonical dataset change
or workflow activation was performed.

## 17. P5A tracker hardening, scholarship merge engine and publishing design

### Files

| Path | Role |
| --- | --- |
| `tools/merge_scholarships.py` | Merge CLI: validate → merge by `cycle_id` → validate → atomic write, with per-record `added/material/reverified/unchanged/stale/preserved` reporting, `--dry-run`, `--out`, `--json`, a byte cap, the shared advisory lock and a no-op path that never rewrites the canonical file. Reuses `merge_opportunities.MergeError` and `_MergeLock` by import; the engineering module is untouched. |
| `tools/test_scholarships_merge.py` | 45 isolated tests over synthetic fixtures in temporary directories. |
| `docs/shared-publishing-design.md` | P5B architecture, concurrency and reconciliation strategy, release-gate changes, minimal file inventory. |
| `assets/js/tracker-data.js` | One backup byte limit for export and import, UTF-8 measurement, `applyEntryEdit` (stale-tab-safe write), lossy-overwrite conflict detection and conflict reasons. |
| `assets/js/tracker.js` | Re-reads the record and the whole map before writing, reports an edit that landed on a newer version, refreshes on the `storage` event, warns when an export exceeds the restore limit, and explains each conflict. |
| `tools/test_tracker.js` | 47 tests (15 added): one-sided/missing timestamps, lossy overwrite conflicts, stale-tab edits, dangerous keys in a patch, byte-accurate limits. |
| `tools/test_tracker_browser.py` | 86 checks (9 added): export size message, simulated outdated tab, both stores and the other module preserved. |
| `docs/scholarships-data-contract.md` | §8 is now the implemented merge contract with its outcome vocabulary; §11 documents the timestamp, lossy-conflict, two-tab and size rules; §12 and §13 point at the design and the shipped tool. |

### Tracker hardening

| Case | Before | Now |
| --- | --- | --- |
| Only one record has a usable timestamp | A missing timestamp fell through to a conflict, but nothing distinguished it from an equal-timestamp conflict and the UI said only "the timestamps do not settle which is newer". | The reason is explicit (`unverifiable-timestamp`), the browser copy is preserved, and the choice stays explicit. A value that is not an ISO instant counts as missing rather than as fresh. |
| A newer copy silently deleting personal data | A newer `updated_at` replaced the whole entry, dropping a note, next action, reminder, saved flag or recorded award the backup did not carry. | A would-be erase is an explicit conflict naming the affected fields; so is the reverse (an older copy holding data the newer one lacks). Freshness decides only when nothing is lost. |
| An outdated tab overwriting newer data | `patchEntry` mutated the map loaded at page load and wrote the whole map, so a second tab's newer values (or a record it created) were lost. | The entry and then the whole map are re-read before writing; the edit is applied to the stored entry, the other tab's fields survive, and the page says the record moved. A `storage` listener refreshes open pages. |
| An exported backup above the import limit | Export had no size check and import measured UTF-16 code units, so the two disagreed and the page could hand over a file it would refuse. | One constant and one measurement (UTF-8 bytes of the written file) for both. An over-limit export is still produced — never withhold the visitor's data — but is described as too large to restore here. |

### Verification (executed)

| Check | Result |
| --- | --- |
| `python3 tools/test_scholarships_merge.py` | 45 tests, OK |
| `node --test tools/test_tracker.js` | 47 pass, 0 fail |
| `python3 tools/test_tracker_browser.py` | 86/86 checks passed |
| `python3 tools/test_scholarships_browser.py` | 58/58 checks passed |
| `python3 tools/test_scholarships.py` | 98 tests, OK |
| `node --test tools/test_scholarships_rules.js` | 33 pass, 0 fail |
| `python3 tools/test_scholarships_render.py` | 15 tests, OK |
| `python3 tools/test_tracker_render.py` | 10 tests, OK |
| `python3 tools/validate_scholarships.py` | 0 (expected empty-snapshot warning) |
| `python3 tools/test_opportunities.py` | 54 tests, OK |
| `python3 tools/test_build_recovery.py`, `test_resources_render.py`, `test_publish_workflow.py` | 6, 10 and 44 tests, all OK |
| `node --test tools/test_resources_data.js` | 20 pass, 0 fail |
| `python3 build.py` | 0 |
| `tools/check_privacy.py --dist dist --update content/scholarships.json` | 0 — 42 generated files, 2 datasets, 0 leaks |
| `content/opportunities.json` SHA-256 | `3fe86bce…acafb87c`, 37 records, unchanged |
| `content/scholarships.json` SHA-256 | `04be1fb9…a210f`, `records: []`, unchanged |
| `dist/` fixture scan | no fixture, fictional or prototype reference |
| `git diff --check` | 0 |

### Limitations

- The canonical scholarship dataset is still empty, so the merge is proven against
  synthetic fixtures, not real research. No record was invented.
- Merge tests are local-process only: the lock is proven in-process by a second
  `flock`, not against a genuinely separate machine. Remote concurrency is a design
  property (§7 of the design doc), not something P5A could exercise.
- The export-over-limit path is tested at the rules level (a 2,000-record store) and
  in the browser only for the normal-size message; a 2 MB store was not seeded into
  headless Chrome.
- The multi-tab check simulates another tab by writing `localStorage` directly; it
  covers the stale-write path but not two real browser targets. (P5B adds a real
  second target; see §18.)
- Headless Chrome only; no Safari, Firefox, screen reader or physical-device pass.
- `pages.yml`, both existing workflows, the engineering publisher, the engineering
  dataset and repository settings are unchanged. No staging, commit, push, deploy or
  remote branch was created.

## 18. P5B unified publishing implemented locally

### Files

| Path | Role |
| --- | --- |
| `tools/publish_datasets.py` | The single trusted publication orchestrator. A frozen `Dataset` registry holds exactly two entries (`opportunities`, `scholarships`); `prepare` / `publish` / `verify` / `report` reconcile both inbox histories, re-derive the merge on a moved production revision, commit only the canonical files that changed, deploy only the exact tested revision, and verify both endpoints. |
| `tools/test_publish_datasets.py` | 62 tests in throwaway bare-origin repositories with two inbox branches and a human clone: registry identity, engineering publication, first scholarship publication from the empty snapshot, both datasets in one run, byte-identity of the untouched dataset, replay no-op, live-drift repair, absent inbox, rejected-then-valid submission, oversized/multi-file/workflow-file/backup/foreign-schema rejection, stale envelope, stale-inbox-does-not-block-the-other-dataset, wrong/cross-repository triggers, production race, concurrent canonical edit, competing dataset commit, superseded-commit deferral, dry-run refusal, both-endpoint verification and the full outcome matrix. |
| `tools/publish_opportunities.py` | Additive only: `inspect_submission(..., inbox_path=, validate=)` and `resolve_candidates(..., inbox_path=)` so the same file/mode/size/UTF-8/JSON/schema/privacy rules serve both datasets. Defaults preserve engineering behaviour. |
| `.github/workflows/publish-research-updates.yml` | One trusted publisher: `workflow_run` on **both** notifiers, `workflow_dispatch` with `datasets`/`dry_run`, workflow-level `concurrency: opportunities-publish` (the retired publisher's group, kept for cutover continuity), `contents: write` only on the publish job, both inboxes reconciled every run, `workflow_call` of `pages.yml`, both endpoints verified, one combined report. |
| `.github/workflows/scholarships-inbox-notify.yml` | Untrusted notifier for `automation/scholarships-inbox`: `permissions: {}`, no checkout, no secrets, no submitted code. |
| `.github/workflows/update-opportunities.yml` | Removed locally: two publishers over one inbox is the one state the design forbids. |
| `.github/workflows/pages.yml` | Validation of both canonical datasets before the build; the privacy gate scans the generated site, `content/data.json` and both canonical datasets. Triggers, permissions, action pins and the `pages-deploy` group unchanged. |
| `tools/test_publish_workflow.py` | 54 guards (retargeted + new: referenced-tool existence, required-suite coverage, notifier→inbox binding, in-queue revision check, deferral propagation): both notifiers unprivileged, one notifier per registry inbox, unified trigger branches, two-dataset gate ordering, single `contents: write` workflow, publisher reads both inboxes from trusted code only. |
| `tools/test_tracker_browser.py` | 95 checks (86 + 9): a **real second browser target** for cross-tab behaviour and the oversized-export warning driven through the real export button. |

### Reconciliation and concurrency rules

| Situation | Behaviour |
| --- | --- |
| Only one inbox changed | Both histories are read; only the changed dataset is staged, the other stays byte-identical. |
| Bad submission in one inbox | It is rejected and reported for its dataset. A run triggered by that submission publishes nothing; a run triggered by the other dataset still publishes it, so one broken submission cannot block the other dataset. |
| Production advanced (any file, before the push) | Fail closed: `stale_or_conflict`, nothing pushed, the submission stays in the inbox. The merge is never rebased onto a revision whose application code has not passed its own human deployment gate. |
| Same canonical file edited meanwhile | Same fail-closed result: the planned base is no longer production, so the run refuses rather than merging blind over the edit. |
| Another run committed the other dataset | The next run re-reads and revalidates on that revision; a run already in flight refuses and is re-prepared instead of committing on top. |
| Production moved after a successful push | The run does **not** deploy its older revision; it reports `deployment_deferred` with `deferred_to`, leaving deployment to the newer gated revision. |
| Production advanced while the deployment was queued | `pages.yml` compares the artifact revision with production inside `pages-deploy` and refuses, reporting `deferred`; verification does not run and `published` is never reported. |
| Canonical commit ok, deployment failed | The dataset is current in git, so the next run reports `repaired_deployment` and deploys the current `main` — no redundant canonical commit. |

### Verification (executed locally)

| Check | Result |
| --- | --- |
| `python3 tools/test_publish_datasets.py` | 62 tests, OK |
| `python3 tools/test_publish_workflow.py` | 54 tests, OK |
| `python3 tools/test_opportunities.py` | 54 tests, OK |
| `python3 tools/test_scholarships_merge.py` | 45 tests, OK |
| `python3 tools/test_scholarships.py` | 98 tests, OK |
| `python3 tools/test_scholarships_render.py` | 15 tests, OK |
| `python3 tools/test_tracker_render.py` | 10 tests, OK |
| `python3 tools/test_build_recovery.py` | 6 tests, OK |
| `python3 tools/test_resources_render.py` | 10 tests, OK |
| `node --test tools/test_scholarships_rules.js` | 33 pass, 0 fail |
| `node --test tools/test_tracker.js` | 47 pass, 0 fail |
| `node --test tools/test_resources_data.js` | 20 pass, 0 fail |
| `python3 tools/test_tracker_browser.py` | 95/95 checks passed |
| `python3 tools/test_scholarships_browser.py` | 58/58 checks passed |
| `python3 tools/validate_opportunities.py`, `validate_scholarships.py` | 0 (expected empty-snapshot warning) |
| `python3 build.py` | 0 |
| `python3 tools/check_privacy.py --dist dist --dataset content/opportunities.json --update content/scholarships.json` | 0 — 42 generated files, 2 datasets, 0 leaks |
| `content/opportunities.json` SHA-256 | `3fe86bce…acafb87c`, 37 records, unchanged |
| `content/scholarships.json` SHA-256 | `04be1fb9…a210f`, `records: []`, unchanged |
| `git diff --check` | 0 |

### Limitations

- These are **local orchestration simulations**. GitHub Actions concurrency, `workflow_run` delivery, Pages deployment ordering and environment protection were not exercised; only a remote rehearsal can prove them.
- The engineering publisher on `main` is untouched and still the only production path. The unified workflow, the scholarship notifier and the `pages.yml` gate are **candidates** in this branch, not activated, and the scholarship inbox branch was not created.
- The multi-tab guarantee is **not transactional**: two tabs store to the same `localStorage` keys, and synchronization is the `storage` event plus a re-read-before-write. A tab closed mid-write, or two writes in the same millisecond, can still lose one edit. The browser test proves live sync and merged writes, not atomicity.
- The export ceiling (2 MB) is unreachable through the UI because a note is capped at 4000 characters and the record set is the published dataset, so the browser check lowers the ceiling to exercise the warning branch; the real-size path is covered by the rules tests.
- A pre-publication worktree check, a separate scholarship inbox branch, and any schedule or third-party credential remain out of scope.
- Headless Chrome only; no Safari, Firefox, screen reader or physical-device pass.
- No staging, commit, push, merge, remote branch, workflow dispatch or deployment was performed.

### P5B audit corrections (F1–F9)

The first P5B delivery was blocked by an independent audit. These corrections are
implemented locally; nothing was activated.

| Finding | Correction | Evidence |
| --- | --- | --- |
| F1 — the trusted gate ran `node --test tools/test_tracker_data.js`, which never existed | Corrected to `tools/test_tracker.js`; `tools/test_scholarships_rules.js` added; a static guard now fails when a workflow names a missing `tools/` file | `test_publish_workflow.py::test_every_tool_a_workflow_runs_actually_exists` |
| F2 — a committed-but-deferred publication reported `internal_error` | `deployment_deferred` is a first-class outcome with exit `0`, reachable from both `deferred_to` and the new `deploy_outcome=deferred` | `test_publish_datasets.py::OutcomeTests`, `ReportCliTests` |
| F3 — a stale artifact could deploy over a newer production revision | Authoritative revision check inside `pages-deploy`, immediately before `deploy-pages`; `verify` requires `deploy_outcome == 'deployed'` | `DeploymentRevisionTests`, workflow guards |
| F4 — publishing could ride on an unvalidated production base | Exact tested base, fail closed on any production advance | `RaceTests::test_production_advancing_before_publish_is_refused` |
| F5 — a rejected triggering submission withdrew the other dataset's valid work | Per-dataset isolation: valid staged work still publishes; the rejection is reported | `SubmissionIsolationTests` (both directions, plus an older valid submission in the same inbox) |
| F6 — the fixed history window silently truncated | `HistorySaturated` fails loudly at `history + 1` candidates; bounded recovery by `--history` or `--update-commit`, inbox untouched | `DurabilityTests` |
| F7 — no fail-closed dependency gate in `pages.yml` | `tools/preflight.py` + both-dataset validation + data/render/rule suites before upload | workflow guard + local preflight run |
| F8 — the renamed group left a cutover window | The unified publisher keeps `opportunities-publish`, and the cutover requires pausing research and confirming no in-flight run | `test_the_publisher_keeps_the_retired_publishers_concurrency_group`; design §15 |
| F9 — stale workflow names and claims in the documentation | `AGENTS.md`, both notifiers, `research-updates/README.md`, the contracts and this checkpoint updated; local versus remote evidence separated | this document and `docs/shared-publishing-design.md` §18 |

Verification after the corrections (executed locally): `tools/test_publish_datasets.py`
62 tests OK; `tools/test_publish_workflow.py` 54 tests OK; the full engineering,
scholarship, tracker, merge, rendering and publisher suite set green;
`tools/preflight.py --require-node --require-pyyaml` green and a missing module fails
closed; `build.py` green; the privacy gate green over 2 datasets and the generated
site. No GitHub Actions run, dispatch, remote branch or deployment occurred.

## 19. Release preparation: isolated release proof (executed)

Both releases were proved **outside** the working repository. Method: take
`git archive 3957f5a5774fcde9fd2f5b0c8610751947554d13` into a throwaway Git
repository, commit Release A, then Release B on top. Nothing here was staged,
committed, pushed or deployed in the real repository, and no real dataset, inbox or
branch was written.

### Release results

| Check | Release A | Release B |
| --- | --- | --- |
| Gate commands from its own workflows | 16/16 pass | 18/18 pass |
| `test_publish_workflow.py` | baseline version + one ordering hunk, 44 tests | 54 tests |
| `test_publish_datasets.py` | not present (Release B) | 62 tests |
| Browser suites | 58/58 scholarship, 95/95 tracker | unchanged |
| `build.py`, both validators, privacy gate | 0, 0, 0 (40 files, 2 datasets) | 0, 0, 0 (40 files, 2 datasets) |
| Public endpoints | `/resources/opportunities.json` and `/resources/scholarships.json` generated; scholarship snapshot `records: []` | both endpoints generated |
| Legacy publisher | `update-opportunities.yml` remains the only `contents: write` workflow and still calls `pages.yml` with `checkout_ref` only | removed; `publish-research-updates.yml` is the only writer |

Release A deliberately does **not** contain the unified publisher, its suite, its
notifier or the Release B documentation. Release B changes no canonical dataset
(`git diff --stat -- content/` empty).

### Rehearsal (throwaway origin, two inbox branches, synthetic fixtures)

Engineering publication `committed` (one changed path,
`github-actions[bot]` author), then scholarship publication `committed` (one changed
path, engineering dataset byte-identical), then both endpoints verified against the
deployed revision. Rollback was `git revert <release-b>`: it restored
`update-opportunities.yml`, removed the unified publisher, left `pages.yml` untouched,
and **both datasets kept the published records**. The reverted tree built, served both
endpoints with the published records, and kept both-dataset validation and the privacy
gate active.

### Blocking defects found (not present in either release's activation path)

| Id | Defect | Evidence | Blocks |
| --- | --- | --- | --- |
| B1 | `tools/test_scholarships.py`, `test_scholarships_render.py` and `test_tracker_render.py` assert the canonical scholarship snapshot **is empty**. The publisher stages the merged file into the worktree and then runs exactly those suites, so the first scholarship record makes its own pre-publish gate fail. | With a merged record staged: all three suites exit `1` at the `prepare` → pre-publish-test point; with the snapshot restored to `records: []` they exit `0`. | P5 (first scholarship publication) — **not** Release A/B activation |
| B2 | `test_publish_workflow.py` pins fixture stamps to `2026-12-10T02:00:00Z` … `2026-12-12T02:00:00Z` and copies the **staged** canonical dataset, whose `generated_at` moves with every publication. Once it passes those stamps, the publisher treats every fixture as stale. | Pristine `HEAD`: suite passes with today's dataset; changing only `generated_at` to `2026-12-12T02:00:00Z` produces 15 failures (`prepare` exit `3`). | The next genuine engineering publication after **2026-12-10T02:00:00Z**, including through the current production publisher |

Both are test-harness assumptions about dataset state, not product code. Suggested
minimal fixes: for B1, assert “no synthetic marker” (plus the existing `build.py`
fictional-record guard) instead of `len(records) == 0`, or skip the empty-state
assertions when the published snapshot is non-empty; for B2, derive the fixture stamps
from the canonical `generated_at` instead of hard-coding them.

### Inventory corrections discovered while proving the split

| Item | Correction |
| --- | --- |
| `tools/test_publish_workflow.py` | Carries **both** releases: the `pages.yml` gate-ordering guard is a Release A hunk (the baseline guard fails once validation moves before the build); only the unified-publisher guards are Release B. |
| `tools/check_privacy.py` | One docstring line is Release B; it was missing from both earlier inventories. |
| `tools/test_scholarships_prototype.js` | Prototype-only: it cannot run when `prototype/` is excluded from the release, so both are dropped. |
| `docs/scholarships-data-contract.md` | Ships with Release A (its §12 publishing boundary is labelled “implemented locally, not activated”); the design doc and this checkpoint ship with Release B. |
| `AGENTS.md` | Split by hunk: A takes the two gate-tool rows, the scholarship dataset row and the gate/revision bullets; B takes the publisher, notifier and test rows plus three publisher bullets. |

### Remote and working-tree state at the gate

`origin/main` = `3957f5a…` (unchanged); `automation/opportunities-inbox` =
`bbd0f16…` (two rehearsal commits, no genuine submission); no
`automation/scholarships-inbox`; the live engineering endpoint still serves
`content/opportunities.json` byte-for-byte (`3fe86bce…`); `/resources/scholarships.json`
is `404`. Working tree: 46 entries (13 modified/deleted, 33 untracked), nothing staged,
nothing committed, nothing deployed.

## 20. Data-independent release gate corrections (executed, not released)

Revalidated after an interrupted session. Branch `feature/scholarship-resources`,
`HEAD` = `3957f5a` (unchanged), nothing staged, nothing committed, no remote change.
The two defects recorded in §19 are now fixed in the working tree, and the release
boundaries were re-derived and re-proved from the *current* remote `main`.

### B1 — the gate no longer assumes an empty canonical snapshot

| File | Change |
| --- | --- |
| `tools/scholarship_fixtures.py` | `empty_dataset()` — a valid, explicitly empty snapshot used as a fixture |
| `tools/test_scholarships.py` | `assert_snapshot_integrity()` and `assert_no_synthetic_record()` assert schema, identity uniqueness, cycles, provenance and the absence of fixture markers at *any* record count; `CanonicalDatasetTests` no longer asserts emptiness and a size test covers empty/one/many |
| `tools/test_scholarships_render.py` | `EmptySnapshotStateTestCase` (empty fixture) and `PopulatedSnapshotStateTestCase` (one and many records) replace the production-empty assumption; gate tests run for empty, one record and the real snapshot |
| `tools/test_tracker_render.py` | the embedded payload must equal the canonical records; canonical records must be valid and uniquely identified; `PopulatedTrackerRenderTests` covers a populated build |

The production snapshot is still allowed to be empty — that is now a state the tests
*prove*, not an invariant they require.

### B2 — the gate no longer depends on a calendar date

Fixture stamps are derived from the committed canonical `generated_at` with explicit
day offsets, so freshness, stale-update rejection, conflict handling and replay
protection keep their meaning while the snapshot moves forward.

| File | Change |
| --- | --- |
| `tools/test_publish_workflow.py` | `CANONICAL_STAMP` + `_offset_stamp()`; `BASE_STAMP`/`NEXT_STAMP`/`LATER_STAMP` (+1/+2/+3 days) and `STALE_STAMP` (−1); every `2020-01-01…`/`2026-01-01…` literal replaced |
| `tools/test_publish_datasets.py` | both datasets' baselines derived; `SCH_STAMP`, `SCH_NEXT`, `SCH_STALE_STAMP`, `_submissions()` and the import stamps derived; four fixed scholarship counts became baseline-relative (`scholarship_before + n`); `Sandbox.seed_canonical()` + `empty_scholarship_snapshot()` keep the first-publication path proving an empty start without assuming production is empty |
| `tools/test_opportunities.py` | the fixed 37-record assertion asserts unique identities and legacy-id survival instead |

### Future-date regression matrix (10 suites + build + privacy per case)

Each case copied the working tree to an isolated directory, rewrote both canonical
`generated_at` values and optionally seeded synthetic, publishable scholarship records.
No working-tree file was modified.

| Case | `generated_at` | Scholarship records | Result |
| --- | --- | --- | --- |
| current | as committed (`2026-12-09T…`) | 0 | 11/11 exit 0 |
| december-2026 | `2026-12-12T02:00:00Z` | 1 | 11/11 exit 0 |
| june-2027 | `2027-06-01T00:00:00Z` | 3 | 11/11 exit 0 |
| december-2030 | `2030-12-15T12:00:00Z` | 1 | 11/11 exit 0 |
| far-future | `2099-03-04T05:06:07Z` | 3 | 11/11 exit 0 |

### Release 0 — engineering-only maintenance patch

Built from `git archive origin/main` with only two files changed (+29/−9):

| Path | Change |
| --- | --- |
| `tools/test_publish_workflow.py` | canonical-derived stamps (import, derived block, four literal call sites) |
| `tools/test_opportunities.py` | identity/survival assertions instead of a fixed record total |

Verified on `main`'s own code (no scholarship files present): build,
`validate_opportunities`, `test_opportunities`, `test_publish_workflow`,
`test_resources_data.js` and the `--dist` privacy gate exit `0` with the canonical
timestamp as committed, `2027-06-01`, `2030-12-15` and `2099-03-04`.

### Release A and Release B rebuilt with corrected boundaries

Both are commits on a throwaway clone of `main` (`Release 0` is a prerequisite commit
in the same history):

| Release | Files | Gate run at the current dataset | Gate run at future dates |
| --- | --- | --- | --- |
| Release 0 | 2 (+29/−9) | 6/6 exit 0 | 6/6 exit 0 at 2027-06, 2030-12, 2099-03 |
| Release A | 32 (+15,169/−28) | 16/16 exit 0 | 16/16 at 2027-06 with 1 record, 16/16 at 2030-12 with 3 records |
| Release B | 13 (+5,319/−123) | 18/18 exit 0 | 18/18 at 2027-06 with 3 records, 18/18 at 2099-03 with 1 record |

Boundary corrections (see design §17): `tools/test_publish_workflow.py` carries a
Release A hunk (Pages-gate ordering) as well as Release B content;
`tools/test_scholarships_prototype.js` and `prototype/` are excluded from both
releases; `docs/scholarships-data-contract.md` ships with Release A while the design
doc and this checkpoint ship with Release B; `tools/check_privacy.py` (docstring only)
is Release B. Release B's tree is byte-identical to the working tree apart from
`prototype/`, `tools/test_scholarships_prototype.js`, `design-reference/`, editor
artifacts and `dist/`.

### Lifecycle rehearsal (throwaway origin, two inbox branches, synthetic records)

| Stage | Result |
| --- | --- |
| 0 baseline | build, validate, `test_opportunities`, `test_publish_workflow`, rule suite, privacy gate all exit 0 |
| 1 Release 0 | both files changed; same gate 0; `test_opportunities`/`test_publish_workflow` also exit 0 with `generated_at` set to 2027-06 |
| 2 engineering publication 1 | `prepare` `ready`, `publish` `committed`, one path (`content/opportunities.json`), gate 0 |
| 3 engineering publication 2 (later timestamp) | `committed`, one path, gate 0 |
| 4 Release A | gate 16/16 |
| 5 Release B | gate 18/18 |
| 6 first scholarship publication | both datasets `ready`, one commit touching both, outcome `committed` |
| 7 subsequent scholarship publication | engineering `no_change`, scholarship `ready`, one path, `committed` |
| 8 engineering publication with populated scholarships | scholarship bytes unchanged, `committed` |
| 9 simultaneous both-inbox submissions | both `ready`, single commit with both paths, `committed` |
| 10 Release B rollback | `git revert` of the Release B commit: restored `update-opportunities.yml`, removed `publish_datasets.py`, `pages.yml` untouched, both datasets and all three scholarship records preserved, post-rollback gate 16/16, and a normal engineering publication afterwards still `committed` |

Synthetic records were scrubbed of every fixture marker before publication, because
the canonical-dataset suites must reject fixture-shaped rows — that rejection is
correct behaviour, and it was reproduced (two suites exit `1`) before the scrub.

### Legacy publisher deferral — assessed, not patched

The deferred-deployment state exists only between Release A and Release B, when
`pages.yml` can report `deployment_deferred` while `update-opportunities.yml` still
owns publication. In that window the legacy path cannot express it:

- `report_outcome()` in `tools/publish_opportunities.py` accepts no deferral input and
  maps `deploy_result != "success"` **and** `verify_result != "success"` to
  `internal_error` (exit `9`).
- The legacy `report` CLI has no `--deferred-to` flag (verified on the Release 0 tree
  after the rollback), and its `verify` job has no deferral guard.

Rehearsed: a normal publication with a deferred deployment and a skipped verification
reports `final outcome: internal_error`, exit `9`.

A correct fix needs three coordinated changes (a deferral outcome and exit code in
`report_outcome`, a workflow output from `pages.yml` passed into `report`, and an `if`
guard on `verify`). That is new functionality in a file Release B deletes, so it stays
a documented limitation rather than a Release 0 patch. Normal publications are
unaffected: after the rollback the legacy publisher still committed successfully.

### State at the release authorization gate

- `origin/main` = `3957f5a` (unchanged); `automation/opportunities-inbox` =
  `bbd0f16`; `automation/opportunities-test` = `f3ebf50`; no scholarships inbox.
- Canonical datasets unchanged: `content/opportunities.json` 37 records,
  `generated_at` `2026-12-09T02:25:00Z`; `content/scholarships.json` `records: []`,
  `generated_at` `2026-12-09T16:56:26Z`.
- Working tree: source edits only, nothing staged, nothing committed, nothing
  deployed, no workflow dispatched, no repository setting changed.

## 21. Release 0 deployed to production (engineering-only maintenance)

Release 0 was authorised and shipped on its own. Releases A and B remain
**undeployed**, and the scholarship branch was neither merged, reset nor rebased.
This section supersedes the "state at the gate" bullets above for the purpose of
preparing A and B; §19–§20 stay as the historical record of the gate itself.

### Production revision

| Item | Value |
| --- | --- |
| Previous production SHA | `3957f5a5774fcde9fd2f5b0c8610751947554d13` (rollback reference, still intact in history) |
| Release 0 commit | `c88cc8a59b83c79c0616239b992d424b02537b8f` — "test: make publishing regression fixtures independent of production dates" |
| Changed files | `tools/test_opportunities.py`, `tools/test_publish_workflow.py` (+29 / −9) |
| Push | fast-forward `3957f5a..c88cc8a` to `main`; no force, no bypass |
| Deployment | Pages run [48572303026](https://github.com/iamtilakpatel/tilakpatel.me/actions/runs/48572303026) — `build` and `deploy` both `success` |

Nothing else changed: `content/opportunities.json` (37 records, `generated_at`
`2026-12-09T02:25:00Z`, sha256 `3fe86bce…acafb87c`), `content/scholarships.json`,
both workflows, `pages.yml` and `tools/publish_opportunities.py` are byte-identical
to `3957f5a`. The live endpoint still serves exactly that snapshot, and
`/resources/scholarships.json` is still `404`.

Release 0 was rehearsed from a detached worktree of the then-current `origin/main`:
the patch applied cleanly, the eight engineering gate commands (five suites, the
node rule suite, `build.py`, the `--dist` privacy gate) passed 8/8 at the committed
stamp and at `2026-12-12`, `2027-06-01`, `2030-12-15` and `2099-03-04`, and the
control case proved the defect — unpatched `main` at a `2030-12-15` stamp fails 16
of the 44 publishing tests, the patched tree passes all 44.

### What this changes for Release A and Release B

| Item | Consequence |
| --- | --- |
| Base revision | A and B must now be rebuilt on `c88cc8a`, not `3957f5a`. Release 0 is already in `main`, so it must **not** appear as a prerequisite commit again. |
| Release A inventory | Drops `tools/test_publish_workflow.py` (stamp hunk) and `tools/test_opportunities.py` entirely — both are already production. Release A keeps only its own hunk of `test_publish_workflow.py`, the `pages.yml` gate-ordering guard. |
| Release B inventory | Unchanged in content; its `test_publish_workflow.py` payload is now measured against the Release 0 baseline. |
| Scholarship branch | Still at `3957f5a`, 1 commit behind `main`, 0 ahead; 47 uncommitted entries untouched. It will need a rebase onto `c88cc8a` when A/B work resumes — deliberately not done here. |

Rebuilding A and B on the new base and re-running their gates are the first
prerequisites before either can be proposed.

## 22. Release A/B refreshed onto the Release 0 baseline (executed, not activated)

Production was re-read before doing anything: `origin/main` still `c88cc8a`,
`automation/opportunities-inbox` still `bbd0f16` (no genuine submission), the last
publisher run still the `no-op replay` on `3957f5a`, and the canonical engineering
dataset still `3fe86bce…acafb87c` (37 records, `2026-12-09T02:25:00Z`). No research
update was waiting, so nothing had to be preserved or reconciled.

### Method

An isolated repository at `/tmp/release-audit/refresh` was seeded from
`git archive c88cc8a`, then the previously accepted deltas were replayed on top of
it — Release 0's own blobs are byte-identical in both environments
(`22bdf88…` / `4bd47c3…`), so no correction was duplicated or reversed.

| Ref | Commit | Contents |
| --- | --- | --- |
| baseline | `96d5633` | exact tree of production `c88cc8a` |
| Release A | `ef7340f` | 32 paths, +15,169 / −28 |
| Release B | `94ac8af` | 13 paths, +5,477 / −123 |

Both rebuilt trees are **byte-identical** to the previously accepted releases
(`diff -r` against `49a0c0f` and `e497213`, zero differences). The changed list
therefore carries no surprises; only the base moved.

### What Release 0 changed about the inventories

- Release A no longer contains `tools/test_opportunities.py` at all, and its
  `tools/test_publish_workflow.py` delta is now only the Pages-gate ordering
  assertion (11 +/4 − against production). The canonical-derived stamp block is
  inherited from production and left untouched.
- Release B's `tools/test_publish_workflow.py` delta is measured against the
  Release 0 baseline, so the publisher guards simply add to it.
- `.github/workflows/update-opportunities.yml` and `tools/publish_opportunities.py`
  are unchanged by Release A, so the engineering publisher stays authoritative
  until Release B deliberately replaces it.

Patches: `/tmp/release-audit/release-a-refresh.patch` (627,082 bytes) and
`/tmp/release-audit/release-b-refresh.patch` (322,041 bytes). Both were re-checked
against a fresh `c88cc8a` export: A applies cleanly, B applies cleanly on A.
Manifest: `/tmp/release-audit/refresh-manifests.md`.

### Verification executed

| Check | Result |
| --- | --- |
| Release A gate, current datasets | 16/16 |
| Release B gate, current datasets | 18/18 |
| A @ `2026-12-12` (1 record), A @ `2030-12-15` (3 records) | 16/16 both; both endpoints and both pages generated |
| B @ `2027-06-01` (3), B @ `2099-03-04` (3) | 18/18 both; both endpoints and both pages generated |
| Suite sizes at B | `test_publish_workflow` 54, `test_publish_datasets` 62, rules 33, tracker 47, resources-data 20 — all pass |
| Release 0 effectiveness in all trees | `CANONICAL_STAMP`/`_offset_stamp` present, zero hard-coded stamps, zero fixed-total assertions |
| Canonical datasets | engineering dataset identical to production in A, B and post-revert; scholarship snapshot added empty (`records: []`) by A and never modified by B |
| Publishers at B | exactly one `contents: write` workflow (`publish-research-updates.yml`); legacy file removed |
| Release B rollback | `git revert` restored the legacy publisher, removed `publish_datasets.py`, left `pages.yml` untouched, preserved both datasets, and the post-rollback Release A gate passed 16/16 |

Because the rebuilt patches are byte-identical in content to the previously
rehearsed ones, the earlier 11-stage lifecycle rehearsal and its rollback evidence
still apply; only the base revision changed.

### State at the deployment authorization gate

Production is `c88cc8a`. `feature/scholarship-resources` is still at `3957f5a`
with its 47 uncommitted entries, nothing staged, no stashes, no branch created
deleted or rebased, and no remote branch, setting, workflow dispatch or dataset
touched. Release A and Release B remain **prepared but not activated**.

## 23. Release A deployed to production (scholarship dashboard, tracker, shared gate)

Release A was authorised and shipped on its own. Release B remains
**undeployed**: no unified publisher, no scholarship inbox, no datasets written.

### Production revision

| Item | Value |
| --- | --- |
| Rollback SHA (previous production) | `cffee6457a69f63282776014926ac78e0d480fee` — the first genuine automated engineering publication (`chore(data): publish opportunities update 2026-12-10T15:13:34Z`) |
| Release A commit | `59f1013a230fc695dbd98fc184d8a5d9715b7274` — "feat: add scholarship dashboard, unified tracker and shared release gate" |
| Changed files | 32 paths, +15,169 / −28 (see §22 for the exact manifest; unchanged by the rebase onto `cffee64`) |
| Push | fast-forward `cffee64..59f1013` to `main`; no force, no bypass, no branch created |
| Deployment | Pages run [48579805067](https://github.com/iamtilakpatel/tilakpatel.me/actions/runs/48579805067) — `build` and `deploy` both `success` |
| Gate inside the deploy job | "Authoritative revision check inside the deployment queue" passed; no deferred outcome |

### What the deployment preserved

- `content/opportunities.json` is **byte-identical** to the published snapshot
  (`53e44600…bf7c466`, 37 records, `generated_at` `2026-12-10T15:13:34Z`); the live
  endpoint serves exactly those bytes.
- `content/scholarships.json` was **added as a valid empty snapshot**
  (`records: []`, `schema_version` `1.0`, `generated_at` `2026-12-09T16:56:26Z`);
  the live endpoint is semantic-identical, only key order differs (the build
  serialises sorted keys).
- `.github/workflows/update-opportunities.yml` and `tools/publish_opportunities.py`
  are untouched — the engineering publisher remains the only workflow holding
  `contents: write` on `main`.
- No Release B file reached `main` (`publish_datasets.py`,
  `publish-research-updates.yml`, `scholarships-inbox-notify.yml`, the design and
  checkpoint docs are all still absent from `main`).

### Verification executed before the push

Release A gate 16/16; scholarship browser suite 58/58; tracker browser suite 95/95;
privacy gate 40 generated files, 2 datasets, 0 leaks; all five hub endpoints plus
every portfolio route generated; screenshots at 1440 and 390 with zero horizontal
overflow.

### Rollback

`git revert 59f1013` restores the pre-Release-A site. It removes only the
scholarship surface and the added gate tools; `content/opportunities.json`,
`content/scholarships.json`, both canonical datasets and the engineering
publisher are never touched by the revert. Rehearsed on the Refresh chain (§22).

### State after this release

`main` = `59f1013`. `feature/scholarship-resources` is still at `3957f5a` with its
uncommitted working tree intact, 3 commits behind `main` and 0 ahead, with no
stash, reset or rebase. Releases B remains prepared but **not activated**.

## 24. Release B activated (unified publisher)

Activation is a single commit on `main` whose parent is `59f1013`, the Release A
revision recorded in §23. It is the cutover point for the publishing pipeline:
`publish-research-updates.yml` replaces `update-opportunities.yml` **in the same
commit**, so at no revision do two workflows process the engineering inbox.

| Item | Value |
| --- | --- |
| Rollback reference | `59f1013a230fc695dbd98fc184d8a5d9715b7274` (§23) |
| Inventory | 13 paths, +5,483 / −123; `update-opportunities.yml` → `publish-research-updates.yml` is a rename |
| Datasets | `content/opportunities.json` and `content/scholarships.json` **untouched** |
| `pages.yml` | not modified by Release B; the Release A gate and in-queue revision check are unchanged |

Local pre-activation evidence: Release B gate 18/18 commands (preflight, both
validators, ten suites, build, three node rule suites, dual-dataset privacy at 40
files / 2 datasets / 0 leaks, plus the default privacy invocation at 1 dataset).
`tools/test_publish_datasets.py` 62 tests and `tools/test_publish_workflow.py`
54 tests green against the released tree.

Remote acceptance (dry run, engineering no-op replay, deployment protections, live
endpoint integrity) is recorded in §25 once executed.

## 25. Release B remote acceptance (executed on production)

Release B is activated and the controlled remote acceptance sequence has run. Every
statement below is taken from an actual workflow run, not from a local simulation.

| Step | Evidence | Result |
| --- | --- | --- |
| Release B activation | `1aad5e9` (parent `59f1013`), 13 paths, +5,661 / −123 | pushed fast-forward `59f1013..1aad5e9` |
| Activation deployment | Pages run 48582098432 | `build` and `deploy` both `success` |
| Workflow inventory | 4 active: `Research inbox notify`, `Deploy to GitHub Pages`, `Publish research updates`, `Scholarship inbox notify` | `update-opportunities.yml` returns 404 on `main` |
| Scholarship inbox | branch tip `1aad5e9` | notifier present, `research-updates/scholarships-incoming.json` absent (no payload) |
| First dry run | run 48582380203 | **failed closed** in pre-publish tests; no commit, no deployment |
| Report-step defect + fix | `060c7b1` | report command indexed `GITHUB_REPOSITORY` whenever `GITHUB_RUN_ID` was exported; both report builders now require the whole triple, with a regression test |
| Fix deployment | Pages run 48592713571 | `success`; guard logged `✓ deploying 060c7b146310: it is the current production revision` |
| Remote dry run | run 48592970550, `datasets: all`, `dry_run: true` | `validated_only`; engineering merge identical to canonical, scholarship unchanged; deploy/verify skipped; `main` unchanged |
| Engineering no-op replay | inbox commit `544ee91`, one file, byte-identical `fermilab-saturday-morning-quantum-2027` record, fresh `generated_at` | notifier 48593415769 `success`; publisher auto-triggered as 48593449117 `workflow_run` |
| Publisher outcome | run 48593449117 | `no_change` with `opportunities=no_change`, `scholarships=no_change`; deploy and verify skipped; no canonical commit; no new Pages run |
| Dataset integrity | `/resources/opportunities.json` 37 records, `2026-12-10T15:13:34Z`, sha256 `53e44600…`; `/resources/scholarships.json` 0 records | both byte/semantically equal to canonical at `060c7b1`; blobs `d1bf80df…`, `7944f032…` |
| Deployment protections | `github-pages` environment branch policy lists only `main`; revision check runs inside `pages-deploy` before the deploy action | confirmed remotely by inspection, settings unchanged |

Gate results actually executed on the released tree: Release B gate 18/18
(preflight, both validators, ten suites, build, three node rule suites, dual-dataset
privacy at 40 files / 2 datasets / 0 leaks, default privacy at 1 dataset);
`test_publish_datasets.py` 63 tests green in three environment shapes (partial
`GITHUB_RUN_ID`, full production triple, sanitized); `test_publish_workflow.py` and
`test_opportunities.py` green.

Rollback: `git revert 060c7b1` then `git revert 1aad5e9` (or a single revert of the
two commits) restores the engineering publisher and removes the unified one. The
rollback boundary was rehearsed locally on the activation commit: the revert kept
`pages.yml`, every Release A file and both datasets byte-identical, and the Release A
gate still passed 16/16. Datasets are never reverted.

Remaining limitations: no genuine scholarship publication has occurred (the canonical
scholarship dataset is still an empty snapshot); no deployment of a non-`main`
revision was attempted (the environment policy that would refuse it was inspected, not
exercised); the engineering no-op replay exercises the automatic path but not a
material change; `pages.yml` still pins actions that target Node.js 20, which Actions
reports as a deprecation warning.

---

## 26. First genuine scholarship publication (executed on production)

The first real scholarship submission failed inside the trusted publisher because a
canonical-integrity invariant demanded discovery evidence the schema allows to be
unknown. The correction was approved, deployed, and the existing submission was then
reconciled through the unchanged publisher. Scholarship publishing is now live.

### Maintenance correction

| Item | Value |
| --- | --- |
| Commit | `ae1282c0271977b1ffdd70d7ca2eca91d8215fcf` — "test: align scholarship provenance and populated dataset regression checks with schema" |
| Changed files | `tools/test_scholarships.py`, `tools/test_publish_datasets.py` — 2 paths, +105 / −8. Nothing else. |
| Root cause | `assert_snapshot_integrity()` required a truthy `verification.first_discovered` for `verified`/`reported` records, but the schema types it date-or-null and the contract forbids inventing one, so three genuinely verified records carrying `null` failed during pre-publish tests (run [48596288716](https://github.com/iamtilakpatel/tilakpatel.me/actions/runs/48596288716)). |
| Correction | `first_discovered` may be null; a populated value must be a real calendar date; `imported_at` stays required and must be a date; `verified` still requires `last_verified` and at least one source. |
| Adjacent defects found by the required gate | `cycle_focus` was asserted against a year pattern although the schema asks only for a non-empty string, and `test_routine_reverification_moves_no_material_provenance` read `records[0]`, which only held while the dataset was empty. Both now encode the contract, not the dataset's size. |
| Regression tests added | `test_integrity_invariants_accept_an_unknown_first_discovered`, `test_integrity_invariants_keep_required_verification_evidence` (101 scholarship tests, up from 99). |
| Gate before push | 18/18 with the real payload merged (3 records) and the scholarship suite green against the empty canonical snapshot. |
| Push | fast-forward `50afbdc..ae1282c`; no force, no bypass |
| Deployment | Pages run [48603640739](https://github.com/iamtilakpatel/tilakpatel.me/actions/runs/48603640739) — `build` and `deploy` both `success` |

### Reconciliation of the pending submission

Created no new submission and changed no research field. The existing inbox commit
`5b30ef46075b1fa4137dbf5f192fde4d7bb6d4b7` (`research-updates/scholarships-incoming.json`,
blob `a2631245…`) was reconciled by a fresh `workflow_dispatch` of the trusted
publisher on `main`, not by re-running the failed execution.

| Item | Value |
| --- | --- |
| Run | [48604108070](https://github.com/iamtilakpatel/tilakpatel.me/actions/runs/48604108070) — `workflow_dispatch`, `datasets=all`, `dry_run=false`, `update_commit` blank |
| Jobs | Validate/merge/commit `55s`, deploy build `28s`, deploy `12s`, verify `7s`, report `7s` — all `success` |
| Prepare | `outcome ready`; opportunities `no_change` (identical to canonical), scholarships `3 added, 0 material, 0 reverified, 0 preserved` |
| Pre-publish tests | every suite green: 54, 45, 101, 6, 10, 19, 11, 54 Python tests and 3 Node suites |
| Privacy gate | passed before the commit (dual dataset) |
| Canonical commit | `768b38f550fd906660fcffc6196f57f5c283f347` — "chore(data): publish scholarships update 2026-12-10T16:42:08Z", changed paths: `content/scholarships.json` only (+471 / −4) |
| Deployed ref | `768b38f550fd906660fcffc6196f57f5c283f347` — the in-queue guard logged "deploying 768b38f550fd: it is the current production revision" |
| Endpoint verification | `verified` on the first attempt: both live datasets match their canonical snapshots |
| Final outcome | `published` (3 applied, 0 rejected, 40 records) |

### State after the publication

- `content/scholarships.json` (blob `cedbae2b…`) holds **3 records**, `generated_at`
  `2026-12-10T16:42:08Z`: `carson-scholars-2027`, `davidson-fellows-2027`,
  `mit-think-2027`. All three are `verified` with `last_verified` `2026-12-10`,
  `imported_at` `2026-12-10`, 1–5 sources, and `first_discovered: null` — the history
  is unknown and was not invented.
- `content/opportunities.json` is **byte-identical** to the published engineering
  snapshot (`d1bf80df…`, 37 records, `generated_at` `2026-12-10T15:13:34Z`); the live
  endpoint serves exactly those bytes (`sha256 53e44600…`).
- Inbox revisions are unchanged: `automation/scholarships-inbox` `5b30ef4`,
  `automation/opportunities-inbox` `544ee91`. Neither submission was resubmitted,
  edited or re-run.
- Scholarship inbox history is intact; nothing was checked out, imported or executed
  from it.

### Live acceptance

Hub pages and endpoints return `200`; `/resources/scholarships.json` serves the three
records and is semantically identical to the canonical file (the build re-serialises
sorted keys). The dashboard renders 3 scholarship cards with count "3 scholarships"
instead of the empty state; the `open_verified` availability filter narrows to 2 and
resets correctly; detail views show award terms, eligibility, deadline with time zone,
verification date, "First discovered: Not recorded" and the official links. The unified
tracker lists a saved scholarship with its published deadline and status (exercised
with a synthetic, browser-local entry in an isolated profile, then cleared). Both the
dashboard and detail view were captured at 1440 px and 390 px with zero horizontal
overflow and no console errors. `<meta name="robots" content="noindex, nofollow">` is
present and no global navigation entry was introduced.

### Rollback

`git revert 768b38f` restores the empty scholarship snapshot without touching
`content/opportunities.json` or any tooling. `git revert ae1282c` restores the previous
test invariants; the two reverts are independent.

### Remaining follow-ups

- Node-20 action pins still emit deprecation warnings on every run.
- Per-dataset outcome surfacing in the run summary is still a single overall outcome.
- The CDP browser suites were not part of this acceptance pass; rendering was checked
  against the live site at two widths only.

## 27. Overview duplicate-presentation correction (accepted and deployed)

Accepted brief: each opportunity appears at most once in the Overview and in the
Watchlist; the other classifications stay visible; both renderers agree in order.

### Baseline and consolidation

- Production `main` at the start of the release: `97158eec8caf4e0926e5a567cc320cfa9170391c`
  (the expected previous baseline). Nothing had been published since; no publishing or
  Pages run was active or pending when the push was made.
- Inbox tips were unchanged: `automation/opportunities-inbox` `544ee91`,
  `automation/scholarships-inbox` `5b30ef4`. Nothing was checked out, imported or run
  from either.
- The earlier development working tree (`website-redesign` branch, 47 uncommitted
  draft files) was left untouched; all work happened in an isolated worktree detached
  at `97158ee`.

### Change (commit `5719b4e`)

`templates/resources.html`, `assets/js/resources.js`, `assets/css/resources.css`,
`build.py`, `tools/test_resources_render.py` — presentation and regression tests only;
no dataset, schema, inbox, workflow or repository setting was modified.

- **Claim by `cycle_id`.** The Overview sections claim a record in priority order
  (upcoming deadlines → high-relevance picks → material updates → recently added); the
  Watchlist claims expected openings, then closed records, then direct outreach. A
  claimer renders one card; every other classification the record matches becomes a
  compact `.ress-flag` label on that card. Nothing is dropped or re-identified.
- **30-day provenance windows**, measured back from `dataset.generated_at` (the
  revision's own date), not the visitor's clock, in both the Jinja template
  (`offset_date(-30)`) and the script (`RECENT_WINDOW_DAYS = 30`). The in-page hint now
  says the windows move with the revision. `build.make_resources_env()` shares the
  filter between the build and the render tests.
- **Deterministic order** on both sides: deadlines ascending with a title tie-break,
  provenance columns newest first with the same tie-break, Watchlist lists title
  ordered. The script compares lowercased codepoints, matching Python.

### Verification (actually executed on the released tree)

- Release gate: preflight; `validate_opportunities.py`; `validate_scholarships.py`;
  `build.py`; `test_opportunities` 54; `test_scholarships` 101;
  `test_scholarships_merge` 45; `test_scholarships_render` 19; `test_tracker_render` 11;
  `test_build_recovery` 6; `test_resources_render` 19; `test_publish_workflow` 54;
  `test_publish_datasets` 63; `node --test` 20 / 33 / 47 all passing; dual-dataset
  privacy check `40 generated file(s), 2 dataset(s), 0 leaks`; `git diff --check` clean.
  `test_resources_render.py` gained ordered-sequence assertions and Watchlist coverage,
  including a direct-outreach record that is also an expected or closed opening.
- Browser (headless Chrome, live production as "before", local build as "after"):
  production `before` repeats `fermilab-saturday-morning-quantum-2027`,
  `gmu-assip-2027` and `uchicago-dsi-summer-lab-2027` (16 cards for 13 records);
  the corrected build renders 13 cards / 13 unique ids with 12 labels, and the script
  and server-rendered Overview columns and Watchlist sections are *element-for-element
  identical in order*. Cached overlapping dataset: 3 refreshes, 17 cards / 23 labels,
  no duplicates, no console errors. Incremental import accepted ("2 new records"),
  Explore 37 → 39, still unique. Aged revision: both provenance columns empty with
  visible empty states and zero labels. Window boundary: +29 days still recent,
  +53 days outside the 30-day window in both renderers.
- Responsive: `/resources/`, `/resources/scholarships/`, `/resources/tracker/` at
  320 / 390 / 600 / 768 / 980 / 1440 px in light and dark — 36/36 OK, zero horizontal
  overflow, single-line 23 px labels.
- Sibling dashboards: scholarship dashboard renders 3 unique records; unified tracker
  renders one card per saved item; no same-class defect found.

### Production acceptance

Pages run 48622843246 (`success`, build + deploy) published `5719b4e`. Live checks:
`/resources/`, `/resources/opportunities.json`, `/resources/scholarships/`,
`/resources/scholarships.json`, `/resources/tracker/` all `200`; live opportunity and
scholarship JSON match the canonical records and revision timestamp
(`2026-12-10T15:13:34Z`, 37 records; 3 scholarships); Overview and Watchlist have zero
duplicate `cycle_id`s; Explore still lists all 37; 12 classification labels remain;
metrics unchanged (28 / 10 / 17 / 7); `noindex, nofollow` present; no horizontal
overflow at 1440 px and 390 px; no console errors.

### Screenshots

Local, git-excluded: `design-reference/review-screenshots/overview-dedup/` (production
before, corrected after, mobile, dark, aged-empty, live post-deploy).

### Rollback

`git revert 5719b4e` restores the previous selection logic; it touches only the five
presentation/test files, so the canonical datasets and publishing pipeline are
unaffected either way.

### Remaining follow-ups

- Node-20 action pins still emit deprecation warnings on every Pages run.
- The metric label reads "1 OPPORTUNITIES AND PROGRAMMES" for a single record (no
  singularisation); pre-existing, left as is.
- Browser verification used headless Chrome at 1440 px and 390 px for interactions and
  a 320–1440 px sweep for layout; no real-device or Safari/Firefox pass was run.

## 28. Development working-tree reconciliation (executed)

After Release A, Release B, the first genuine scholarship publication and the Overview
duplicate-presentation correction were all in production, the original development
working tree still carried its uncommitted draft. This section records that the draft
was audited **file by file** and closed out. No production behaviour, dataset, schema,
workflow or publishing rule was changed by the audit.

### Baseline (re-read, not assumed)

| Item | Value |
| --- | --- |
| Production `origin/main` | `b91ec41` — "docs: record the duplicate-presentation correction and its production acceptance" |
| Stale development branch | `feature/scholarship-resources` at `3957f5a`, 12 commits behind, 0 ahead |
| Worktrees | one (the development tree); no stashes |
| Pending entries | **51** unique (48 `git status` lines with the `prototype/` directory collapsed) |
| Live endpoints | `/resources/opportunities.json` and `/resources/scholarships.json` byte-identical to the canonical snapshots at `b91ec41` |

The local `main` ref was 12 commits behind `origin/main` and held **0** unique commits,
so it was fast-forwarded to `b91ec41`.

### Method

`git status` was treated as a hint only. Every pending path was compared with
`origin/main` by Git blob hash (`git hash-object` against `git ls-tree origin/main`),
and each path that differed was read as a diff to establish which side was newer.

| Classification | Count | Action |
| --- | --- | --- |
| Already published and identical | 39 | nothing to commit |
| Published, locally outdated (superseded) | 5 | production kept; draft retired |
| Not in production | 7 | 1 already-applied deletion, 1 local npm artifact, 5 prototype files |

### The five superseded paths

Each was strictly **older** than production; no unpublished improvement existed in the
draft.

| Path | Production has, the draft lacks |
| --- | --- |
| `templates/resources.html` | Overview claim-by-`cycle_id` selection, `.ress-flag` labels, 30-day provenance windows and their empty states (§27) |
| `build.py` | `make_resources_env()` and the `offset_date` filter the corrected template needs |
| `assets/css/resources.css` | `.ress-row-flags` / `.ress-flag` styles for those labels |
| `content/scholarships.json` | the published snapshot (3 records, `2026-12-10T16:42:08Z`) instead of `records: []` |
| `docs/scholarship-development-checkpoint.md` | §24–§27 (Release B activation, remote acceptance, first publication, duplicate-presentation correction) |

Restoring any of them would have regressed production and overwritten canonical research
data, so none was committed.

### The seven paths absent from production

| Path | Reason it stays out |
| --- | --- |
| `.github/workflows/update-opportunities.yml` (deleted in the draft) | Release B already removed it in production; the deletion needed no new commit. |
| `package-lock.json` | empty 92-byte npm artifact (`packages: {}`); the repository has no `package.json` or npm dependencies. |
| `prototype/scholarships.{html,css,js,data.js}` | approved P2 experiment, deliberately excluded from both releases (§19–§20) and still not wired into `build.py`. |
| `tools/test_scholarships_prototype.js` | cannot run without `prototype/`; excluded with it. |

### Recoverability

| Item | Value |
| --- | --- |
| Backup | `../tilakpatel.me-reconciliation-2026-12-10/` (outside the repository, never committed) |
| `pending-files.tar.gz` | 50 existing pending files, 334 124 bytes |
| `MANIFEST.sha256` | one SHA-256 per archived file |
| `working-tree-vs-3957f5a.patch` | 89 220-byte binary patch of the tracked draft |
| `STATE.md` | branches, worktrees, stashes, remote refs and `git status` at audit time |
| Restore proof | archive extracted to a scratch directory and verified against `MANIFEST.sha256` (all 50 match); patch checked with `git apply --check` against a clean `3957f5a` export (applies cleanly) |

No `reset`, `clean`, `stash`, branch deletion or force-push was used. The development
branch and its working tree are untouched on disk, so the prototype work still exists
in two independent places.

### Clean baseline

The development tree was left exactly as it was and a **successor worktree** was created
from production instead of mutating it:

```bash
git worktree add ../tilakpatel.me-production main   # b91ec41, clean
```

That worktree is the baseline for future work. New development should branch from it,
not from `feature/scholarship-resources`, whose content is superseded except for
`prototype/`.

### Verification (executed in the clean worktree at `b91ec41`)

| Check | Result |
| --- | --- |
| `tools/preflight.py --require-node --require-pyyaml` | 0 |
| `validate_opportunities.py`, `validate_scholarships.py` | 0, 0 |
| `build.py` | 0 |
| `test_opportunities`, `test_scholarships`, `test_scholarships_merge`, `test_scholarships_render`, `test_tracker_render`, `test_build_recovery`, `test_resources_render`, `test_publish_workflow`, `test_publish_datasets` | all 0 |
| `node --test` rule suites (resources-data, scholarship rules, tracker) | all 0 |
| `check_privacy.py --dist dist --dataset content/opportunities.json --update content/scholarships.json` | 0 — 0 leaks |
| Canonical datasets | `53e44600…bf7c466` (37 records), `1bb40e98…682ea2b` (3 records) |
| Live endpoints | both `200`, byte-identical to the canonical files |
| Routes | `/`, `/about.html`, `/blog.html`, `/projects/`, `/projects/aero-lite/`, `/projects/ashtavakra/`, `/resources/`, `/resources/scholarships/`, `/resources/tracker/` all `200` |

### Outcome

Zero genuinely unpublished improvements were found, so this reconciliation published no
code, test, workflow or dataset change. The only commit it adds is this record.
`feature/scholarship-resources` remains a historical branch holding the prototype;
neither it nor any worktree was deleted.
