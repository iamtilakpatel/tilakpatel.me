# Shared publishing architecture — P5B design

Status: **implemented locally on `feature/scholarship-resources`; not activated.**
The publisher, both notifiers and the shared `pages.yml` gate exist in the working
tree, and every claim below about their behaviour is backed by a local test. No
remote workflow is active, no scholarship inbox branch exists, nothing was
deployed, and no concurrent GitHub Actions behaviour has been exercised. Anything
marked **remote acceptance** still needs an authorized run on GitHub. Release A
(application + shared gate) and Release B (publisher activation) are separate
inventories — see §17.

This document answers one question: how do two research datasets — engineering
opportunities and scholarships — reach production through **one** trusted
publication boundary, without duplicating the publisher, without letting an
inbox choose anything executable, and without one dataset's publication rolling
back or omitting the other's records?

Approved identities (do not rename without a documented reason):

| Concern | Engineering | Scholarships |
| --- | --- | --- |
| Submission branch | `automation/opportunities-inbox` | `automation/scholarships-inbox` |
| Submission file | `research-updates/incoming.json` | `research-updates/scholarships-incoming.json` |
| Canonical dataset | `content/opportunities.json` | `content/scholarships.json` |
| Public endpoint | `/resources/opportunities.json` | `/resources/scholarships.json` |
| Schema | Opportunities 1.0 | Scholarship 1.0 |

---

## 1. Shape of the change

Extend the trusted publisher with a **fixed dataset registry** instead of
duplicating it. One module owns the sequence *read → validate → merge → build →
test → gate → commit → push → deploy → verify → report*; the registry only
supplies what differs per dataset.

```
tools/publish_datasets.py         # registry + prepare/publish/verify/report
tools/test_publish_datasets.py    # isolated tests (throwaway git repos)
```

Each registry entry is a constant in trusted code:

```python
@dataclass(frozen=True)
class Dataset:
    key: str                 # "opportunities" | "scholarships"
    canonical: str           # content/<name>.json
    inbox_branch: str
    inbox_path: str
    live_url: str
    validate: Callable       # tools.validate_*.validate_dataset
    merge: Callable          # tools.merge_*.merge_datasets
    suites: tuple[str, ...]  # dataset-specific test commands
```

**Nothing from an inbox can reach this structure.** The branch, path, URL,
validator, merger and test list are literals compiled into `main`. A submission
contributes exactly one JSON document that is validated against a schema the
trusted code already holds; it cannot name a dataset, a path, a command, a
branch, a workflow, a credential or a test. `--datasets` is a CLI argument
supplied by the *workflow file on `main`*, not by a submission.

There is no shared `dataset_core.py` extraction in P5B: the engineering
validator and merge stay byte-identical, and the scholarship pair already exists
(`tools/validate_scholarships.py`, `tools/merge_scholarships.py`). The registry
calls both through the same interface, which is what "shared orchestration with
dataset-specific validation and merge logic" means here.

## 2. Unprivileged inbox notification

Per dataset, one notifier job modelled on `.github/workflows/inbox-notify.yml`:
`permissions: {}` (no `contents`, no secrets, no checkout of the submission),
`workflow_run`-free, triggered by `push` to that inbox branch only, and doing
nothing except signal completion. It cannot write, comment or deploy. Its only
purpose is to give the trusted workflow a completion event it is allowed to
trust.

## 3. Trusted workflow execution from `main`

The publisher runs from `publish-research-updates.yml`, triggered by
`workflow_run` on **both** notifiers. The guard requires the notifier run to have
succeeded, to have been a `push` event, to come from this repository, and to be the
**exact notifier approved for that inbox** — `Research inbox notify` only for
`automation/opportunities-inbox`, `Scholarship inbox notify` only for
`automation/scholarships-inbox`. The same mapping is enforced again in
`tools/publish_datasets.py` (`NOTIFIER_INBOXES`), together with a check that the
triggering commit is reachable from that inbox branch.

`workflow_run` runs the default branch's code with `GITHUB_REF=main`. That is the
security property the whole design rests on: inbox-controlled YAML is never
executed, and the `github-pages` environment still permits the deployment.

`workflow_dispatch` stays available for trusted manual reconciliation, defaulting
to a dry run.

## 4. Submission commit and path verification

Before a submission is read, the publisher checks, per commit:

1. `git diff-tree --name-status -r` reports **exactly one** changed path, equal to
   that dataset's `inbox_path`, and it is not a merge commit.
2. The tree entry is a regular blob (`100644`/`100755`, kind `blob`), not a
   symlink, submodule or directory.
3. `git cat-file -s` is within the dataset's byte cap (`1 MiB`), and non-zero.
4. The blob has no NUL bytes, decodes as UTF-8, and parses as one JSON object.
5. `generated_at` is a valid timestamp, and the schema validation of the payload
   passes (`validate_dataset`).
6. `tools/check_privacy.py:check_payload` finds no personal key, credential-shaped
   string or private repository URL.

Any failure is a rejection **for that commit only**: it is reported and never
stops a later submission from being applied.

## 5. Durable reconciliation of both inbox histories

Every run re-reads each inbox branch's history up to the dataset's
`--history` window and re-applies **every still-unapplied submission** in order.
The inbox branch is the queue; GitHub Actions concurrency is not.

- A queued run that GitHub replaces with a newer pending run loses nothing: the
  next run re-reads the same history.
- A cancelled run loses nothing for the same reason.
- A failed run loses nothing; the commits are still on the inbox branch.
- A submission whose merge is rejected stays on the branch and is re-reported on
  each later run; it is never deleted or rewritten by the publisher.
- A backlog larger than `--max-submissions` fails loudly. It is never truncated,
  so submissions cannot be silently dropped.
- `workflow_dispatch` with no SHA reconciles everything, which is the manual
  recovery path after any number of missed runs.

The publisher never writes to an inbox branch. It has no push permission there.

## 6. Dataset-specific validation and merging

Each dataset is validated and merged with its own modules:

| Dataset | Validator | Merge | Identity | Absent record | Route |
| --- | --- | --- | --- | --- | --- |
| opportunities | `validate_opportunities.validate_dataset` | `merge_opportunities.merge_datasets` | `cycle_id` | preserved | unchanged |
| scholarships | `validate_scholarships.validate_dataset` | `merge_scholarships.merge_datasets` | `cycle_id` (`<scholarship_id>-<cycle>`) | preserved | new |

Every submission is merged **onto the revision that will actually be published**,
in submission order, and the merged result is validated again. The engineering
path is exercised by `tools/test_opportunities.py` and
`tools/test_publish_workflow.py` today; the scholarship path is exercised by
`tools/test_scholarships_merge.py` (45 tests: identity, cycles, provenance,
staleness, replay as a no-op, atomicity, locking) and will be exercised through the
publisher by `tools/test_publish_datasets.py`.

## 7. Shared production revision and concurrency protection

- One commit-level group, `opportunities-publish`, declared by the trusted
  publisher workflow (not by a job that calls `pages.yml`). The name is the one the
  retired engineering publisher used, deliberately: concurrency groups are
  repository-scoped, so a run still queued from the old publisher and a run of the
  unified one are serialized during the cutover. Deployment serialization stays on
  the `pages-deploy` job inside `pages.yml`, which applies to every invocation.
- Each run starts from the **current** `origin/main` revision, not from the
  worktree and not from the SHA that triggered it. It resets hard, reads the
  canonical file **at that revision** (`git show <rev>:<path>`), merges, and
  requires the staged file to be byte-identical to what was built and tested.
- **Exact tested base, fail closed.** The revision captured before validation is
  the only revision this run may commit on. If production moved at all before the
  push — including a change to an unrelated application file — the run stops with
  `stale_or_conflict` and pushes nothing. It never rebases onto a revision whose
  application code has not passed its own human deployment gate, and it never
  publishes because the canonical dataset bytes happened to stay identical. The
  submission remains durable in the inbox and the next authorized run reconciles it
  against the new revision.
- The commit contains **only** that dataset's canonical file, enforced by a scope
  check on `git status --porcelain` before committing. Any other worktree change
  (including the other dataset's file) aborts the run.
- Push is fast-forward only (`HEAD:refs/heads/main`, never `--force`). A
  non-fast-forward rejection is retried with a fresh read of production, not
  forced.

Because each publisher resets to the newest `main` before writing its own file,
a second publication necessarily includes the first one's commit: it cannot roll
back or omit the other dataset's records. The registry also supports a single
run that stages **both** files in one commit, which is the end state once the
engineering publisher has a verified genuine publication (see §10).

## 8. Release testing and privacy checks for both datasets

The trusted workflow runs, before any commit:

```
python3 tools/preflight.py --require-node --require-pyyaml
python3 tools/test_opportunities.py
python3 tools/test_scholarships.py
python3 tools/test_scholarships_merge.py
python3 tools/test_scholarships_render.py
python3 tools/test_tracker_render.py
python3 tools/test_build_recovery.py
python3 tools/test_resources_render.py
python3 tools/test_publish_workflow.py
python3 tools/test_publish_datasets.py
node --test tools/test_resources_data.js
node --test tools/test_scholarships_rules.js
node --test tools/test_tracker.js
python3 build.py
python3 tools/check_privacy.py --dist dist \
  --dataset content/opportunities.json \
  --update content/scholarships.json
```

The JavaScript suite is `tools/test_tracker.js`; the previously referenced
`tools/test_tracker_data.js` never existed, and a static guard now fails when any
workflow names a `tools/` file that is missing.

`check_privacy.py` already accepts repeatable `--update` payloads, so both
canonical datasets and (in the publisher) both inbox submissions are scanned by
the same implementation, plus the generated `dist/`.

Browser suites (`test_scholarships_browser.py`, `test_tracker_browser.py`) stay
out of the publishing workflow: they need a headless browser, they do not gate
data correctness, and adding Chrome to the publisher would widen the trusted
surface for no publication benefit. They remain the release-checklist gate for
UI changes.

## 9. Fast-forward commits, exact revision deployment, verification

1. Commit with `github-actions[bot]` identity, `--no-gpg-sign`, one canonical
   file.
2. Push `HEAD:refs/heads/main` (fast-forward only).
3. Read back the new production revision and pass it as `deploy_ref` to
   `pages.yml` (`workflow_call`, `checkout_ref`). The deployment therefore builds
   the **exact** commit whose bytes were tested, not "whatever is latest".
4. `verify` polls **both** public endpoints and compares each with the canonical
   file committed at the deployed revision.
   - a mismatch is `verification_failure`;
   - a network error is "could not tell" and never reported as success.

## 10. No-op detection, deployment repair, failure reporting

- **No-op:** a run whose merged records and `cycle_focus` equal the committed
  dataset commits nothing (`no_change`). An identical replay never creates a
  commit.
- **Deployment repair:** when git is already current but the live endpoint serves
  an older dataset, the outcome is `repaired_deployment` and the run deploys the
  current production revision. This is how a superseded or failed deployment is
  fixed without a data change.
- **Failure reporting:** the existing vocabulary is kept per dataset —
  `published`, `no_change`, `repaired_deployment`, `validated_only`,
  `invalid_update`, `stale_or_conflict`, `permission_failure`, `build_failure`,
  `push_failure`, `deploy_failure`, `verification_failure`, `internal_error` —
  with a per-dataset stage record plus one combined outcome. `published` is only
  reported when the commit was pushed, deployed and **both** endpoints verified.
  A partially published run names the dataset that published and the one that
  did not; it never reports a single `published`.

## 11. Overlapping updates, human deployments, superseded runs

| Event | Behaviour |
| --- | --- |
| Engineering and scholarship submissions arrive together | Two runs share `opportunities-publish`; the second starts from the first's commit, so both datasets land. Neither can drop the other's records. |
| A pending run is replaced by a newer pending run | Nothing is lost: the next run re-reads both inbox histories. |
| A run is cancelled mid-deploy | The commit (if pushed) stands; the next run detects the stale endpoint and repairs the deployment. |
| A stale submission (older `generated_at`) arrives | Skipped and reported `stale_or_conflict`; never applied and never deleted from the inbox. |
| A human pushes to `main` during a run | The run refuses to commit: `stale_or_conflict`, nothing pushed. A re-run revalidates on the human revision. Human work is never overwritten and an unvalidated application revision is never adopted. |
| A human deploys after a publisher commit | Verification compares the endpoint with the committed dataset at `deploy_ref`; a stale endpoint is repaired by the next run, and the publisher never runs a second unverified deployment in a loop. |
| Production advances while a deployment is queued | The `pages.yml` deploy job compares the artifact's revision with current production **inside** `pages-deploy`. It refuses to deploy the older artifact, reports `deployment_deferred`, and the newer revision's own gated deployment owns the site. The newer revision is never rolled back. |
| Two runs finish out of order | The later commit is a child of the earlier one, so a deployment of either revision serves both datasets. Verification is per-revision and both endpoints must match that revision. |

## 12. Backward compatibility with the engineering pipeline

The engineering merge engine is **not rewritten**. It is reused behind a
compatibility boundary instead:

- `tools/publish_opportunities.py` keeps every proven rule (`Git`,
  `inspect_submission`, `resolve_candidates`, `live_matches`,
  `serialize_dataset`, the outcome vocabulary). The unified publisher imports
  those helpers and passes `inbox_path=` / `validate=` for the second dataset,
  so both datasets get the *same* file, mode, size, UTF-8, JSON-object, schema
  and privacy checks instead of a parallel reimplementation.
- The two additive keyword arguments default to the engineering values, so the
  existing engineering entry point and its 44 contract tests behave identically.
- **One production publishing engine after activation.**
  `publish-research-updates.yml` reconciles both inbox histories in one run and
  is the only workflow with `contents: write`; `update-opportunities.yml` is
  removed in the same activation commit. No two workflows process the same
  engineering submission.
- Until activation, the deployed engineering publisher on `main` is untouched and
  remains the only production path. The migration and rollback sequence is §15.

Why an adapter is safer than restructuring: the engineering publisher is proven
by its contract tests, while its first genuine publication is still unproven.
Rewriting it to be generic would change the only production path in the same
step that introduces a second dataset. One registry, one serializer, one privacy
guard, one build and one deployment remove the duplication risk without moving
the merge engine.

## 13. Release gate: implemented `pages.yml` changes

Applied locally in P5B. Every deployment — human push, `workflow_dispatch`, and
the publisher through `workflow_call` — passes the same gate:

```yaml
# build job, in order
- name: Release gate preflight
  run: python3 tools/preflight.py --require-node --require-pyyaml

- name: Validate the canonical datasets
  run: |
    python3 tools/validate_opportunities.py
    python3 tools/validate_scholarships.py

- name: Build site
  run: python3 build.py

- name: Data and rendering suites
  run: |
    python3 tools/test_opportunities.py
    python3 tools/test_scholarships.py
    python3 tools/test_scholarships_merge.py
    python3 tools/test_scholarships_render.py
    python3 tools/test_tracker_render.py
    python3 tools/test_build_recovery.py
    python3 tools/test_resources_render.py
    python3 tools/test_publish_workflow.py
    node --test tools/test_resources_data.js
    node --test tools/test_scholarships_rules.js
    node --test tools/test_tracker.js

- name: Privacy and dataset release gate
  run: python3 tools/check_privacy.py --dist dist \
    --dataset content/opportunities.json \
    --update content/scholarships.json

# deploy job, inside the pages-deploy group, immediately before the deployment
- name: Authoritative revision check inside the deployment queue
  run: python3 tools/check_deploy_revision.py --artifact-ref "$ARTIFACT_REF"

- name: Deploy to GitHub Pages
  if: steps.guard.outputs.deploy_outcome == 'deployed'
```

Rules for the gate:

- One gate, every path: human push, manual dispatch and the automated publisher
  all enter `pages.yml`, and no caller re-implements a check.
- The preflight **fails closed** before anything else runs: Python version,
  Jinja2, Markdown, PyYAML (the workflow guard fails rather than skips without
  it), Node, and the IANA time-zone database. A missing capability is a failed
  gate, never a skipped check.
- Validation happens before the build, so a broken dataset fails before any
  rendering work.
- Both datasets are validated and scanned on every path; a dataset may not be
  omitted because "this change did not touch it".
- Everything above the artifact upload gates the deployment, and the revision
  check gates the deployment *action* after the queue is acquired. A verification
  step can only report `published` when the deployment actually happened.
- The publisher's own git-sandbox orchestration suites
  (`test_publish_workflow.py`'s repository tests, `test_publish_datasets.py`) run in
  the publisher before it commits; the gate runs the data, merge, rendering and
  rule suites that describe the artifact, so the same protection is not paid for
  twice.
- Action pins, least privilege, `permissions`, and the `pages-deploy` job group
  are unchanged. No job that calls `pages.yml` declares its own concurrency
  group.

## 14. P5B file-change inventory (implemented locally)

| Path | Change | Why |
| --- | --- | --- |
| `tools/publish_datasets.py` | new | Fixed two-dataset registry + `prepare`/`publish`/`verify`/`report`, reusing the proven engineering helpers. Exact tested base, notifier→inbox binding, per-dataset isolation, `deployment_deferred` reporting. |
| `tools/test_publish_datasets.py` | new | 62 tests in throwaway repositories: registry, one- and two-dataset runs, byte-identity of the untouched dataset, replay no-op, deployment repair, both-inbox reconciliation, every rejection class, cross-repository/cross-branch/cross-notifier triggers, production races (including a non-dataset change), commit scope, dry-run refusal, history saturation and recovery, backlog exhaustion, submission isolation, the deployment-revision guard and outcome mapping. |
| `tools/publish_opportunities.py` | modified (additive) | `inspect_submission`/`resolve_candidates` accept `inbox_path=` and `validate=`; a saturated history raises `HistorySaturated` instead of truncating; `deployment_deferred` joins the exit-code table. Defaults preserve engineering behaviour. |
| `tools/preflight.py` | new | Fail-closed release-gate preflight: Python version, Jinja2, Markdown, optional PyYAML, Node and IANA time zones. |
| `tools/check_deploy_revision.py` | new | Authoritative, inside-the-queue revision comparison for the `pages.yml` deploy job; `deployed` or `deferred`, exit `3` when no decision is possible. |
| `.github/workflows/publish-research-updates.yml` | new | The single trusted publisher: `workflow_run` on **both** notifiers with the exact notifier→branch binding, workflow-level `concurrency: opportunities-publish` (the retired publisher's name, kept for cutover continuity), `contents: write` only on the publish job, both inboxes reconciled per run, `workflow_call` of `pages.yml`, both endpoints verified, one report that names a deferral. |
| `.github/workflows/update-opportunities.yml` | deleted | Superseded; leaving it active would mean two publishers over one inbox. |
| `.github/workflows/scholarships-inbox-notify.yml` | new | Untrusted notifier for `automation/scholarships-inbox`: `permissions: {}`, no checkout, no secrets. |
| `.github/workflows/pages.yml` | modified | Preflight, both canonical datasets validated before the build, data/merge/rendering/rule suites, the privacy gate against the generated site and both datasets, and an authoritative revision check inside `pages-deploy` before the deployment action. Triggers, permissions, action pins and the `pages-deploy` group unchanged. |
| `tools/test_publish_workflow.py` | modified | 54 static guards: retargeted to the unified workflow and both notifiers, plus referenced-tool existence, required-suite coverage, notifier→inbox binding, the in-queue revision guard and deferral propagation. |
| `tools/test_tracker_browser.py` | modified | 95 checks: a real second browser target for cross-tab behaviour, plus the oversized-export warning. |
| `research-updates/README.md` | modified | Both submission paths, one file per submission. |
| `content/scholarships.json`, `content/opportunities.json` | **unchanged** | Byte-identical; the scholarship dataset stays a valid empty snapshot until real research exists. |
| `docs/opportunities-data-contract.md`, `docs/scholarships-data-contract.md`, `docs/scholarship-development-checkpoint.md`, this file | modified | Record the unified publisher, the migration and the P5B evidence. |

Not in P5B: any schedule, any third-party credential or API key, any remote
branch, any production activation, and any dataset content.

## 15. Migration and rollback sequence

**Rollback reference:** `3957f5a5774fcde9fd2f5b0c8610751947554d13` — the last
revision whose production publisher and Pages gate are known good, and the
revision that last modified both workflow files.

Activation is **one commit on `main`** that:

1. adds `publish-research-updates.yml` and `scholarships-inbox-notify.yml`;
2. deletes `update-opportunities.yml` (two publishers over one inbox is the one
   state this design forbids);
3. applies the `pages.yml` shared gate and revision check;
4. carries no dataset change — both canonical files stay byte-identical.

Because that commit removes a workflow file, the cutover is sequenced, not just
merged:

1. **Pause research submissions.** Tell the research process to stop pushing to
   `automation/opportunities-inbox` before the activation commit is merged, so no
   submission arrives while two publishers could exist.
2. **Confirm nothing is in flight.** Check both workflows' run lists: no queued or
   running `update-opportunities.yml` run, no queued or running deployment. Record
   the current production revision and both inbox tip revisions (`git ls-remote`),
   and record the live dataset hashes.
3. **Land activation.** Merge the activation commit and wait for its normal
   `pages.yml` deployment to succeed.
4. **Confirm no overlapping authoritative workflow.** The only workflow holding
   `contents: write` is `publish-research-updates.yml`; `update-opportunities.yml`
   is absent from the default branch. A stale run of the old workflow cannot start
   from a deleted file, and the shared `opportunities-publish` group serializes one
   that was already queued.
5. **Create the scholarship inbox** from the deployed revision, so its notifier
   cannot fire before its publisher exists.
6. **Resume research submissions** only after the engineering inbox is reconciled
   by the new publisher.

The engineering inbox branch and its history are never deleted or rewritten. Until
step 3 lands, the deployed engineering publisher remains the only production path;
nothing in this document is activated by merging this branch.

Rollback is a **revert commit**, never a force-push and never a reset:

1. `git revert <activation-sha>` on `main` restores the previous workflows and
   `pages.yml`; the engineering publisher resumes from its own code.
2. Canonical datasets are **not** reverted: research published after activation
   stays. The engineering publisher reads the current snapshot and only appends,
   so it reconciles anything still unapplied in the engineering inbox.
3. If the revert itself cannot deploy, deployment is repaired from the reverted
   revision with `workflow_dispatch` on `pages.yml`; no new canonical commit is
   needed.
4. If a dataset published after activation would fail the reverted gate, the
   revert stops and the failure is investigated — the datasets are the source of
   truth, not the workflow.
5. Pause research again during the revert, then re-confirm no overlapping
   publisher before resuming.

## 16. Activation evidence required before the first scholarship publication

1. `tools/test_publish_datasets.py` green, including both-inbox and
   one-dataset-only runs in throwaway repositories.
2. A `workflow_dispatch` dry run that reports `validated_only` with a real,
   non-empty scholarship update merged onto an empty canonical snapshot, in a
   scratch branch or fork — never on production data.
3. `python3 build.py` and the §13 gate green on that merged snapshot.
4. The owner explicitly authorizing the first live publication.
5. `published` reported only after **both** endpoints are verified.

Until then the scholarship dataset is not published, and no workflow is active.

## 17. Release inventories and rollback boundaries

Three separate releases, prepared (not committed) here. Release 0 is an
engineering-only maintenance patch that both later releases build on.

### Release 0 — data-independent engineering publishing tests

The engineering publishing suites must keep testing the same things after a real
publication moves the canonical snapshot forward: freshness, stale-update
rejection, conflict handling and replay protection are all *relative*, so a
calendar-date fixture silently turns into a "stale" submission once
`content/opportunities.json`'s `generated_at` passes it. Release 0 contains no
scholarship code, no workflow change, no unified publisher and no dataset change;
it can be applied to `main` on its own and reverted on its own.

| Path | Change |
| --- | --- |
| `tools/test_publish_workflow.py` | modified — publishing fixture stamps derived from the committed `generated_at` with explicit day offsets (`BASE_STAMP`, `NEXT_STAMP`, `LATER_STAMP`, `STALE_STAMP`); every hard-coded calendar date removed |
| `tools/test_opportunities.py` | modified — the legacy-record test asserts unique identities and legacy-id survival instead of a fixed 37-record total |

Verified on a clean copy of `main` with the canonical `generated_at` left as
committed, then set to `2027-06-01`, `2030-12-15` and `2099-03-04`; the
engineering suites and the `main` gate pass in every case.

### Release A — scholarship application and the shared release gate

Publishes the dashboard, the tracker, the schema and both datasets behind a gate
that is stronger than before. It does **not** change how research reaches
production: `update-opportunities.yml` stays the authoritative engineering
publisher.

| Path | Change |
| --- | --- |
| `schemas/scholarships.schema.json` | new — schema `1.0`, enum source of truth |
| `content/scholarships.json` | new — valid empty snapshot (`records: []`) |
| `tools/validate_scholarships.py`, `tools/merge_scholarships.py` | new — validator and merge CLI |
| `tools/scholarship_fixtures.py` | new — synthetic test fixtures only |
| `tools/test_scholarships.py`, `test_scholarships_merge.py`, `test_scholarships_render.py`, `test_scholarships_rules.js`, `test_scholarships_browser.py` | new — data, merge, render, rule and browser suites. Integrity tests assert snapshot invariants and support a populated dataset; the empty state is proved from an explicit fixture (`empty_dataset()`), never from the committed snapshot |
| `tools/test_tracker.js`, `tools/test_tracker_render.py`, `tools/test_tracker_browser.py` | new — unified tracker suites |
| `templates/resources-scholarships.html`, `templates/resources-tracker.html`, `templates/partials/resources-nav.html` | new — scholarship page, tracker view, shared hub navigation |
| `templates/resources.html`, `assets/css/resources.css`, `assets/css/scholarships.css`, `assets/css/tracker.css` | modified/new — hub navigation and scoped styles |
| `assets/js/scholarships-data.js`, `assets/js/scholarships.js`, `assets/js/tracker-data.js`, `assets/js/tracker.js` | new — rules and progressive enhancement |
| `build.py` | modified — load/validate/render/write the scholarship page and JSON |
| `.github/workflows/pages.yml` | modified — preflight, both-dataset validation, data/render/rule suites, privacy gate for both datasets, in-queue revision check |
| `tools/preflight.py`, `tools/check_deploy_revision.py` | new — shared gate helpers (Release A owns them; Release B only consumes the outputs) |
| `tools/test_build_recovery.py` | modified — call sites for the second dataset |
| `tools/test_publish_workflow.py` | modified — the Pages-gate ordering assertion (validation before build, both datasets in the privacy run). Release A owns the gate, so it owns the assertion; the publisher contract tests stay in Release B |
| `docs/scholarships-data-contract.md` | new — scholarship data contract |
| `prototype/`, `tools/test_scholarships_prototype.js` | **excluded** — the prototype suite reads `prototype/`, which is not part of either release, so neither file ships |

### Release B — unified publishing activation

| Path | Change |
| --- | --- |
| `tools/publish_datasets.py`, `tools/test_publish_datasets.py` | new — unified publisher and its isolated suite |
| `tools/publish_opportunities.py` | modified — shared helpers accept `inbox_path=`/`validate=`, saturation detection, `deployment_deferred` exit code |
| `.github/workflows/publish-research-updates.yml`, `.github/workflows/scholarships-inbox-notify.yml` | new — trusted publisher and scholarship notifier |
| `.github/workflows/update-opportunities.yml` | deleted — the old authoritative publisher |
| `.github/workflows/inbox-notify.yml`, `research-updates/README.md` | modified — point at the unified publisher and its outcomes |
| `docs/opportunities-data-contract.md`, `docs/scholarships-data-contract.md`, this file, `docs/scholarship-development-checkpoint.md` | modified — publishing section, cutover, deferral semantics |
| `tools/test_publish_workflow.py` | modified — notifier binding, suite coverage, tool-existence, revision-guard and deferral guards, and the canonical-derived fixture stamps carried in from Release 0 |
| `tools/check_privacy.py` | modified — docstring only: the retired publisher is no longer named as a call site |
| `AGENTS.md` | modified — publisher rows and publication non-negotiables |

### Files that carry both releases

`AGENTS.md`, `docs/scholarship-development-checkpoint.md` and
`tools/test_publish_workflow.py` contain both kinds of change. Prepare the two
commits by staging explicit paths and splitting those three by hunk. Release 0 is
a prerequisite for both: it owns `tools/test_opportunities.py` and the
fixture-stamp hunks of `tools/test_publish_workflow.py`, and it must land first so
the Release A/B gates run against data-independent fixtures.

```bash
git add -- tools/test_opportunities.py tools/test_publish_workflow.py   # Release 0 hunks
git diff --cached --name-status        # Release 0 only
git commit -m "test(publishing): derive fixture stamps from the canonical snapshot"
git add -- <Release A paths>
git diff --cached --name-status        # Release A only
git commit -m "feat(resources): scholarship dashboard, tracker and shared gate"
git add -- <Release B paths>
git diff --cached --name-status        # Release B only
git commit -m "feat(publishing): unified research publisher"
```

`pages.yml` belongs to Release A only: it exposes `deploy_outcome`/
`production_ref` outputs that Release B consumes, and those outputs are harmless
while nothing calls the workflow. Keeping the whole gate in Release A means a
Release B rollback cannot weaken the deployment gate.

### Non-destructive rollback of Release B

Never reset, never force-push, never revert the datasets.

1. Revert the Release B commit with `git revert <release-b-commit>`. That restores
   `update-opportunities.yml`, removes the unified publisher, and leaves
   `pages.yml` untouched.
2. If the two releases were squashed into one commit, apply the inverse of only the
   Release B paths instead of reverting everything:
   `git diff <parent> <activation> -- <Release B paths> | git apply -R` — this keeps
   every Release A file, including the scholarship page, tracker, schema, validator
   and the shared gate.
3. Rollback preserves, and must be checked to preserve: the scholarship dashboard,
   the unified tracker, the scholarship schema and validator, both canonical
   datasets, both public endpoints, dual-dataset validation and the privacy gate,
   and every legitimate research record published after either release.
4. A rollback is not a data migration: the canonical files are never reverted, and
   the reverted engineering publisher reconciles the current snapshot rather than
   replaying old bytes.

## 18. Deployment states, deferral and what is not yet proven

Four states are reported separately and must never be conflated:

| State | Meaning | Reported as |
| --- | --- | --- |
| Committed | The canonical file is on `main` at revision C. | `committed` stage detail |
| Deployment deferred | C was not deployed because production advanced; no older revision was forced over the newer one. | `deployment_deferred` |
| Deployed | `pages.yml` deployed the exact artifact revision C. | `deploy_outcome: deployed` |
| Live-verified | Both endpoints serve the datasets committed at the deployed revision. | `published` |

`deployment_deferred` exits `0`: the commit stands, nothing was overwritten and the
newer revision's own gated deployment owns the site. It is **not** a publication —
`verify` does not run, and the summary states `deferred_to`. Recovery is automatic on
the newer revision's run; if the site is stale afterwards, a `workflow_dispatch` with
`dry_run: false` reconciles to the current revision and reports
`repaired_deployment`.

### Locally simulated versus remote-only

| Safeguard | Evidence |
| --- | --- |
| Exact-base refusal, submission isolation, saturation, notifier binding, deferral mapping, revision guard | Local suites (`test_publish_datasets.py`, `test_publish_workflow.py`, `test_publish_opportunities` contract tests) in throwaway repositories |
| Gate ordering (preflight → validate → build → suites → privacy → upload) and the guard's position before `deploy-pages` | Static workflow guards plus a local run of every command the workflows execute |
| GitHub Actions concurrency groups, `workflow_run` delivery, the `github-pages` environment policy, artifact retention, real Pages propagation | **Remote acceptance only** — never exercised here |

### Remote acceptance sequence (not executed)

Refresh the real remote state first; do not assume the recorded SHA, dataset hashes
or inbox tips are still current.

1. Confirm the existing engineering publication is live and matches
   `content/opportunities.json`; record `main`, both inbox tips and both live hashes.
2. Deploy Release A by human push and confirm the gate passes and both endpoints stay
   correct.
3. Re-check both endpoints and run the privacy gate against the deployed build.
4. Land Release B with research paused, then confirm only one `contents: write`
   workflow remains and no deployment is in flight (`opportunities-publish` carries
   any queued old run).
5. Create the scholarship inbox from the deployed revision.
6. Remote dry run (`dry_run: true`, empty inbox): expect `validated_only`, no commit,
   no deployment.
7. Replay an existing engineering record (byte-identical, fresh `generated_at`):
   expect `no_change` through the automatic notifier path.
8. First genuine scholarship submission: expect `published` only after both endpoints
   verify.
9. Genuine engineering update through the unified publisher: same expectation, and the
   scholarship dataset stays byte-identical.
10. Verify both live endpoints independently (`/resources/opportunities.json`,
    `/resources/scholarships.json`).
11. Attempt a deployment of a non-`main` revision and confirm it is refused.
12. Exercise ordering: land two revisions close together and confirm the older
    deployment reports `deployment_deferred` and the newer one deploys and verifies.

Never use synthetic records in an operational inbox; the no-op replay is the only
rehearsal that touches it.
