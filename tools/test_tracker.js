/**
 * Unified tracker and personal-backup rules — regression tests.
 *
 * Run with: node --test tools/test_tracker.js
 */
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const TRK = require("../assets/js/tracker-data.js");

const TS = "2026-12-09T12:00:00Z";

function engineeringEntry(over = {}) {
  return Object.assign(
    {
      status: "applied",
      note: "Sent transcript.",
      favorite: true,
      next_action: "Ask for a recommendation",
      reminder_on: "2027-01-05",
      updated_at: TS
    },
    over
  );
}

function scholarshipEntry(over = {}) {
  return Object.assign(
    {
      status: "applied",
      notes: "Draft ready.",
      nextAction: "Upload essay",
      reminder: "2027-02-01",
      received: null,
      currency: "USD",
      updatedAt: TS
    },
    over
  );
}

function backup(over = {}) {
  return Object.assign(
    {
      kind: "personal_backup",
      schema_version: "2.0",
      exported_at: TS,
      personal: { "nasa-challenge-2027": engineeringEntry() },
      scholarships: { "riverbend-2027": scholarshipEntry() }
    },
    over
  );
}

function engineeringRecord(over = {}) {
  return Object.assign(
    {
      cycle_id: "nasa-challenge-2027",
      title: "NASA Challenge",
      organization: "NASA",
      official_url: "https://example.org/nasa",
      application_url: "https://example.org/nasa/apply",
      dates: { deadline: "2027-03-01", rolling: false }
    },
    over
  );
}

function scholarshipRecord(over = {}) {
  return Object.assign(
    {
      cycle_id: "riverbend-2027",
      title: "Riverbend Scholarship",
      organization: "Riverbend Foundation",
      official_url: "https://example.org/riverbend",
      application_url: null,
      award: { currency: "USD" },
      application: { deadline: "2027-02-01", deadline_time: null, deadline_timezone: null, rolling: false, rounds: [] }
    },
    over
  );
}

/* ── normalisation and v1 compatibility ───────────────────────────────── */

test("engineering v1 entries keep their exact format", () => {
  const result = TRK.normalizeEngineering({ "nasa-challenge-2027": engineeringEntry() }, { strict: true });
  assert.equal(result.ok, true);
  assert.deepEqual(result.entries["nasa-challenge-2027"], engineeringEntry());
});

test("a v1 personal backup is still accepted and restored as engineering data", () => {
  const parsed = TRK.parseBackup({
    kind: "personal_backup",
    schema_version: "1.0",
    exported_at: TS,
    personal: { "nasa-challenge-2027": engineeringEntry() }
  });
  assert.equal(parsed.ok, true);
  assert.equal(parsed.version, "1.0");
  assert.equal(parsed.engineering["nasa-challenge-2027"].note, "Sent transcript.");
  assert.deepEqual(parsed.scholarships, {});
});

test("a v1 backup with scholarship fields is rejected rather than silently losing them", () => {
  const parsed = TRK.parseBackup(backup({ schema_version: "1.0" }));
  assert.equal(parsed.ok, false);
  assert.ok(parsed.errors.some((error) => /v1 backups only/i.test(error)));
});

test("unknown entry fields are rejected in strict mode", () => {
  const result = TRK.normalizeEngineering(
    { "nasa-challenge-2027": engineeringEntry({ personal_progress: "x" }) },
    { strict: true }
  );
  assert.equal(result.ok, false);
});

/* ── v2 round trip and export options ─────────────────────────────────── */

test("a combined v2 backup round-trips without losing either module", () => {
  const parsed = TRK.parseBackup(backup());
  assert.equal(parsed.ok, true);
  const exported = TRK.exportBackup({
    engineering: parsed.engineering,
    scholarships: parsed.scholarships,
    exportedAt: TS
  });
  assert.equal(exported.schema_version, "2.0");
  assert.deepEqual(exported.personal, parsed.engineering);
  assert.deepEqual(exported.scholarships, parsed.scholarships);
  const again = TRK.parseBackup(exported);
  assert.equal(again.ok, true);
  assert.deepEqual(again.engineering, parsed.engineering);
  assert.deepEqual(again.scholarships, parsed.scholarships);
});

test("the scholarship profile is exported only when explicitly requested", () => {
  const without = TRK.exportBackup({
    engineering: {},
    scholarships: {},
    profile: { grade: 11, state: "IL" },
    exportedAt: TS
  });
  assert.equal("profile" in without, false);

  const withProfile = TRK.exportBackup({
    engineering: {},
    scholarships: {},
    profile: { grade: 11, state: "IL" },
    includeProfile: true,
    exportedAt: TS
  });
  assert.deepEqual(withProfile.profile, { grade: 11, state: "IL" });
});

test("a scholarship-only backup is valid", () => {
  const parsed = TRK.parseBackup(backup({ personal: {} }));
  assert.equal(parsed.ok, true);
  assert.deepEqual(parsed.engineering, {});
  assert.equal(Object.keys(parsed.scholarships).length, 1);
});

test("export never includes cached datasets, prefs or prototype state", () => {
  const exported = TRK.exportBackup({ engineering: {}, scholarships: {}, exportedAt: TS });
  assert.deepEqual(Object.keys(exported).sort(), ["exported_at", "kind", "personal", "schema_version", "scholarships"]);
});

/* ── validation and hostile inputs ────────────────────────────────────── */

test("unknown versions and envelope types are rejected", () => {
  assert.equal(TRK.parseBackup(backup({ schema_version: "3.0" })).ok, false);
  assert.equal(TRK.parseBackup(backup({ kind: "dataset" })).ok, false);
  assert.equal(TRK.parseBackup({ kind: "personal_backup", schema_version: "2.0", exported_at: "not-a-date" }).ok, false);
});

test("a research dataset cannot be restored as a personal backup", () => {
  const dataset = { schema_version: "2.0", kind: "snapshot", generated_at: TS, records: [], cycle_focus: "2026" };
  assert.equal(TRK.parseBackup(dataset).ok, false);
  const withRecords = backup({ records: [] });
  const parsed = TRK.parseBackup(withRecords);
  assert.equal(parsed.ok, false);
  assert.ok(parsed.errors.some((error) => /research data/i.test(error)));
});

test("unexpected top-level fields are rejected", () => {
  assert.equal(TRK.parseBackup(backup({ cookies: [] })).ok, false);
});

test("dangerous object keys are rejected", () => {
  const payload = JSON.parse('{"kind":"personal_backup","schema_version":"2.0","exported_at":"' + TS + '","personal":{"__proto__":{"polluted":true}},"scholarships":{}}');
  const parsed = TRK.parseBackup(payload);
  assert.equal(parsed.ok, false);
  assert.equal({}.polluted, undefined);
});

test("malformed identifiers, statuses, dates and amounts are rejected", () => {
  assert.equal(TRK.parseBackup(backup({ personal: { "../escape": engineeringEntry() } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ personal: { "nasa-challenge-2027": engineeringEntry({ status: "hacked" }) } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ personal: { "nasa-challenge-2027": engineeringEntry({ reminder_on: "2027-13-40" }) } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ scholarships: { "riverbend-2027": scholarshipEntry({ received: -5 }) } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ scholarships: { "riverbend-2027": scholarshipEntry({ currency: "usd" }) } })).ok, false);
});

test("unknown or invalid profile fields are rejected", () => {
  assert.equal(TRK.parseBackup(backup({ profile: { evil: true } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ profile: { age: "11" } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ profile: { grade: 14 } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ profile: { gpaScale: 7 } })).ok, false);
  assert.equal(TRK.parseBackup(backup({ profile: { interests: ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k"] } })).ok, false);
  const valid = TRK.parseBackup(backup({ profile: { age: 17, grade: 12, state: "IL", gpa: 3.9, gpaScale: 4, interests: ["aerospace"] } }));
  assert.equal(valid.ok, true);
  assert.deepEqual(valid.profile, { age: 17, grade: 12, state: "IL", gpa: 3.9, gpaScale: 4, interests: ["aerospace"] });
});

test("an oversized payload is rejected", () => {
  const parsed = TRK.parseBackup(backup(), { maxBytes: 100 });
  assert.equal(parsed.ok, false);
  assert.ok(parsed.errors.some((error) => /too large/i.test(error)));
});

/* ── restore planning ─────────────────────────────────────────────────── */

test("merge adds new records and keeps the newer existing record", () => {
  const plan = TRK.planRestore({
    current: {
      engineering: { "nasa-challenge-2027": engineeringEntry({ note: "newer", updated_at: "2026-12-08T00:00:00Z" }) },
      scholarships: {}
    },
    incoming: {
      engineering: {
        "nasa-challenge-2027": engineeringEntry({ note: "older", updated_at: "2026-12-01T00:00:00Z" }),
        "summer-lab-2027": engineeringEntry({ updated_at: "2026-12-09T00:00:00Z" })
      },
      scholarships: { "riverbend-2027": scholarshipEntry() }
    },
    mode: "merge"
  });
  assert.equal(plan.summary.added, 2);
  assert.equal(plan.summary.kept, 1);
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "newer");
});

test("merge applies an incoming record only when it is newer", () => {
  const plan = TRK.planRestore({
    current: { engineering: { "nasa-challenge-2027": engineeringEntry({ note: "old", updated_at: "2026-12-01T00:00:00Z" }) }, scholarships: {} },
    incoming: { engineering: { "nasa-challenge-2027": engineeringEntry({ note: "new", updated_at: "2026-12-09T00:00:00Z" }) }, scholarships: {} },
    mode: "merge"
  });
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "new");
  assert.equal(plan.summary.updated, 1);
});

test("equal timestamps with different content are an explicit conflict", () => {
  const plan = TRK.planRestore({
    current: { engineering: { "nasa-challenge-2027": engineeringEntry({ note: "mine" }) }, scholarships: {} },
    incoming: { engineering: { "nasa-challenge-2027": engineeringEntry({ note: "theirs" }) }, scholarships: {} },
    mode: "merge"
  });
  assert.equal(plan.ok, false);
  assert.equal(plan.conflicts.length, 1);
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "mine");

  const resolved = TRK.planRestore({
    current: { engineering: { "nasa-challenge-2027": engineeringEntry({ note: "mine" }) }, scholarships: {} },
    incoming: { engineering: { "nasa-challenge-2027": engineeringEntry({ note: "theirs" }) }, scholarships: {} },
    mode: "merge",
    resolutions: { "engineering:nasa-challenge-2027": "incoming" }
  });
  assert.equal(resolved.ok, true);
  assert.equal(resolved.states.engineering["nasa-challenge-2027"].note, "theirs");
});

test("missing timestamps with different content are a conflict, not a silent overwrite", () => {
  const plan = TRK.planRestore({
    current: { engineering: { "nasa-challenge-2027": engineeringEntry({ updated_at: null }) }, scholarships: {} },
    incoming: { engineering: { "nasa-challenge-2027": engineeringEntry({ updated_at: null, note: "different" }) }, scholarships: {} },
    mode: "merge"
  });
  assert.equal(plan.conflicts.length, 1);
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "Sent transcript.");
});

test("replace overwrites only the selected modules", () => {
  const plan = TRK.planRestore({
    current: {
      engineering: { "keep-me-2027": engineeringEntry() },
      scholarships: { "riverbend-2027": scholarshipEntry({ notes: "mine" }) }
    },
    incoming: {
      engineering: { "nasa-challenge-2027": engineeringEntry() },
      scholarships: { "riverbend-2027": scholarshipEntry({ notes: "restored" }) }
    },
    modules: ["scholarships"],
    mode: "replace"
  });
  assert.deepEqual(Object.keys(plan.states.engineering), ["keep-me-2027"]);
  assert.equal(plan.states.scholarships["riverbend-2027"].notes, "restored");
});

test("selective merge restores only the chosen module", () => {
  const plan = TRK.planRestore({
    current: { engineering: {}, scholarships: {} },
    incoming: { engineering: { "nasa-challenge-2027": engineeringEntry() }, scholarships: { "riverbend-2027": scholarshipEntry() } },
    modules: ["engineering"],
    mode: "merge"
  });
  assert.equal(Object.keys(plan.states.engineering).length, 1);
  assert.equal(Object.keys(plan.states.scholarships).length, 0);
});

test("a differing profile is an explicit conflict", () => {
  const plan = TRK.planRestore({
    current: { engineering: {}, scholarships: {}, profile: { grade: 10 } },
    incoming: { engineering: {}, scholarships: {}, profile: { grade: 11 } },
    modules: ["profile"],
    mode: "merge"
  });
  assert.equal(plan.ok, false);
  assert.equal(plan.conflicts.length, 1);
  assert.equal(plan.states.profile.grade, 10);
});

/* ── combined view ────────────────────────────────────────────────────── */

function items() {
  return TRK.buildItems({
    engineering: { "nasa-challenge-2027": engineeringEntry() },
    scholarships: { "riverbend-2027": scholarshipEntry({ received: 500, currency: "USD" }) },
    engineeringRecords: [engineeringRecord()],
    scholarshipRecords: [scholarshipRecord()]
  });
}

test("combined records use collision-safe identifiers", () => {
  const combined = TRK.buildItems({
    engineering: { "same-id-2027": engineeringEntry() },
    scholarships: { "same-id-2027": scholarshipEntry() },
    engineeringRecords: [engineeringRecord({ cycle_id: "same-id-2027" })],
    scholarshipRecords: [scholarshipRecord({ cycle_id: "same-id-2027" })]
  });
  assert.deepEqual(combined.map((item) => item.key).sort(), ["engineering:same-id-2027", "scholarships:same-id-2027"]);
});

test("status vocabularies map to shared groups without changing the stored status", () => {
  const built = items();
  const engineering = built.find((item) => item.module === "engineering");
  const scholarship = built.find((item) => item.module === "scholarships");
  assert.equal(engineering.status, "applied");
  assert.equal(engineering.statusGroup, "submitted");
  assert.equal(scholarship.status, "applied");
  assert.equal(scholarship.statusGroup, "submitted");
});

test("a saved record whose public entry is missing is preserved and labelled", () => {
  const built = TRK.buildItems({
    engineering: { "gone-2027": engineeringEntry({ note: "keep this note" }) },
    scholarships: {},
    engineeringRecords: [],
    scholarshipRecords: []
  });
  assert.equal(built.length, 1);
  assert.equal(built[0].orphan, true);
  assert.equal(built[0].note, "keep this note");
  assert.match(built[0].title, /unavailable/);
});

test("an untouched not-started engineering record is not shown", () => {
  const built = TRK.buildItems({
    engineering: { "empty-2027": engineeringEntry({ status: "not_started", favorite: false, note: "", next_action: "", reminder_on: "" }) },
    scholarships: {},
    engineeringRecords: [],
    scholarshipRecords: []
  });
  assert.equal(built.length, 0);
});

test("an engineering favourite with no status is still shown", () => {
  const built = TRK.buildItems({
    engineering: { "saved-2027": engineeringEntry({ status: "not_started", favorite: true, note: "", next_action: "", reminder_on: "" }) },
    scholarships: {},
    engineeringRecords: [],
    scholarshipRecords: []
  });
  assert.equal(built.length, 1);
  assert.equal(built[0].statusGroup, "saved");
});

/* ── metrics ──────────────────────────────────────────────────────────── */

test("metrics count each record once and separate currencies", () => {
  const built = TRK.buildItems({
    engineering: {
      "nasa-challenge-2027": engineeringEntry({ status: "applied" }),
      "accepted-internship-2027": engineeringEntry({ status: "accepted" })
    },
    scholarships: {
      "usd-award-2027": scholarshipEntry({ status: "awarded", received: 500, currency: "USD" }),
      "eur-award-2027": scholarshipEntry({ status: "awarded", received: 300, currency: "EUR" })
    },
    engineeringRecords: [
      engineeringRecord(),
      engineeringRecord({ cycle_id: "accepted-internship-2027", dates: { deadline: "2027-05-01", rolling: false } })
    ],
    scholarshipRecords: [
      scholarshipRecord({ cycle_id: "usd-award-2027" }),
      scholarshipRecord({ cycle_id: "eur-award-2027", award: { currency: "EUR" } })
    ]
  });
  const totals = TRK.metrics(built, "2026-12-09");
  assert.equal(totals.saved, 4);
  assert.equal(totals.submitted, 4);
  assert.deepEqual(totals.awards, { USD: 500, EUR: 300 });
  assert.deepEqual(TRK.awardLines(totals.awards), ["€300", "$500"]);
});

test("an accepted internship is never counted as a scholarship award", () => {
  const built = TRK.buildItems({
    engineering: { "internship-2027": engineeringEntry({ status: "accepted" }) },
    scholarships: {},
    engineeringRecords: [engineeringRecord({ cycle_id: "internship-2027" })],
    scholarshipRecords: []
  });
  assert.deepEqual(TRK.metrics(built, "2026-12-09").awards, {});
});

test("upcoming deadlines exclude submitted, decided and inactive records", () => {
  const built = TRK.buildItems({
    engineering: {
      "active-2027": engineeringEntry({ status: "interested" }),
      "submitted-2027": engineeringEntry({ status: "applied" }),
      "inactive-2027": engineeringEntry({ status: "not_pursuing" })
    },
    scholarships: {},
    engineeringRecords: [
      engineeringRecord(),
      engineeringRecord({ cycle_id: "active-2027", dates: { deadline: "2027-03-01", rolling: false } }),
      engineeringRecord({ cycle_id: "submitted-2027", dates: { deadline: "2027-03-01", rolling: false } }),
      engineeringRecord({ cycle_id: "inactive-2027", dates: { deadline: "2027-03-01", rolling: false } })
    ],
    scholarshipRecords: []
  });
  assert.equal(TRK.metrics(built, "2026-12-09").upcoming, 1);
});

/* ── filtering and sorting ────────────────────────────────────────────── */

test("filtering combines module, status, search and deadline", () => {
  const built = items();
  assert.equal(TRK.filterItems(built, { module: "scholarships" }, "2026-12-09").length, 1);
  assert.equal(TRK.filterItems(built, { statusGroup: "submitted" }, "2026-12-09").length, 2);
  assert.equal(TRK.filterItems(built, { search: "riverbend" }, "2026-12-09").length, 1);
  assert.equal(TRK.filterItems(built, { deadline: "30" }, "2026-12-09").length, 0);
});

test("deadline sorting puts future deadlines first and undated items last", () => {
  const built = TRK.buildItems({
    engineering: {
      "later-2027": engineeringEntry(),
      "none-2027": engineeringEntry(),
      "soon-2027": engineeringEntry()
    },
    scholarships: {},
    engineeringRecords: [
      engineeringRecord({ cycle_id: "later-2027", dates: { deadline: "2027-09-01", rolling: false } }),
      engineeringRecord({ cycle_id: "none-2027", dates: { deadline: null, rolling: false } }),
      engineeringRecord({ cycle_id: "soon-2027", dates: { deadline: "2027-01-01", rolling: false } })
    ],
    scholarshipRecords: []
  });
  const sorted = TRK.sortItems(built, "deadline");
  assert.deepEqual(sorted.map((item) => item.id), ["soon-2027", "later-2027", "none-2027"]);
});

/* ── hardening: one-sided timestamps ──────────────────────────────────── */

function blankEngineering(over = {}) {
  return Object.assign(
    {
      status: "applied",
      note: "",
      favorite: false,
      next_action: "",
      reminder_on: "",
      updated_at: null
    },
    over
  );
}

function oneSided(currentEntry, incomingEntry) {
  return TRK.planRestore({
    current: { engineering: { "nasa-challenge-2027": currentEntry }, scholarships: {} },
    incoming: { engineering: { "nasa-challenge-2027": incomingEntry }, scholarships: {} },
    mode: "merge"
  });
}

test("a timestamp on the incoming record alone cannot prove it is newer", () => {
  const plan = oneSided(
    blankEngineering({ note: "kept in the browser" }),
    blankEngineering({ note: "from the file", updated_at: "2026-12-09T00:00:00Z" })
  );
  assert.equal(plan.ok, false);
  assert.equal(plan.conflicts.length, 1);
  assert.equal(plan.conflicts[0].reason, "unverifiable-timestamp");
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "kept in the browser");
});

test("a timestamp on the browser record alone cannot prove it is newer", () => {
  const plan = oneSided(
    blankEngineering({ note: "kept in the browser", updated_at: "2026-12-01T00:00:00Z" }),
    blankEngineering({ note: "from the file" })
  );
  assert.equal(plan.conflicts.length, 1);
  assert.equal(plan.conflicts[0].reason, "unverifiable-timestamp");
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "kept in the browser");
});

test("a timestamp that is not an ISO instant counts as missing", () => {
  const plan = oneSided(
    blankEngineering({ note: "browser", updated_at: "2026-12-01" }),
    blankEngineering({ note: "file", updated_at: "2026-12-09T00:00:00Z" })
  );
  assert.equal(plan.conflicts[0].reason, "unverifiable-timestamp");
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "browser");
});

test("a one-sided conflict can still be resolved explicitly", () => {
  const plan = TRK.planRestore({
    current: { engineering: { "nasa-challenge-2027": blankEngineering({ note: "browser" }) }, scholarships: {} },
    incoming: {
      engineering: { "nasa-challenge-2027": blankEngineering({ note: "file", updated_at: "2026-12-09T00:00:00Z" }) }
    },
    mode: "merge",
    resolutions: { "engineering:nasa-challenge-2027": "incoming" }
  });
  assert.equal(plan.ok, true);
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "file");
});

/* ── hardening: never discard personal data silently ──────────────────── */

test("a newer copy that would erase a note becomes an explicit conflict", () => {
  const plan = oneSided(
    blankEngineering({ note: "Ask Ms. Rivera for a recommendation", updated_at: "2026-12-01T00:00:00Z" }),
    blankEngineering({ updated_at: "2026-12-09T00:00:00Z" })
  );
  assert.equal(plan.ok, false);
  assert.equal(plan.conflicts.length, 1);
  assert.equal(plan.conflicts[0].reason, "would-erase");
  assert.deepEqual(plan.conflicts[0].fields, ["note"]);
  assert.equal(
    plan.states.engineering["nasa-challenge-2027"].note,
    "Ask Ms. Rivera for a recommendation"
  );
});

test("an older copy holding a note the newer one lacks becomes a conflict", () => {
  const plan = oneSided(
    blankEngineering({ updated_at: "2026-12-09T00:00:00Z" }),
    blankEngineering({ note: "Only the file has this", updated_at: "2026-12-01T00:00:00Z" })
  );
  assert.equal(plan.conflicts.length, 1);
  assert.equal(plan.conflicts[0].reason, "would-ignore");
  assert.deepEqual(plan.conflicts[0].fields, ["note"]);
});

test("a newer copy that would drop a saved flag or award is a conflict", () => {
  const engineering = oneSided(
    blankEngineering({ favorite: true, updated_at: "2026-12-01T00:00:00Z" }),
    blankEngineering({ updated_at: "2026-12-09T00:00:00Z" })
  );
  assert.equal(engineering.conflicts[0].reason, "would-erase");
  assert.deepEqual(engineering.conflicts[0].fields, ["favorite"]);

  const scholarship = TRK.planRestore({
    current: {
      engineering: {},
      scholarships: {
        "riverbend-2027": scholarshipEntry({ received: 500, currency: "USD", updatedAt: "2026-12-01T00:00:00Z" })
      }
    },
    incoming: {
      engineering: {},
      scholarships: {
        "riverbend-2027": scholarshipEntry({ received: null, currency: "", updatedAt: "2026-12-09T00:00:00Z" })
      }
    },
    mode: "merge"
  });
  assert.equal(scholarship.conflicts[0].reason, "would-erase");
  assert.deepEqual(scholarship.conflicts[0].fields, ["received", "currency"]);
  assert.equal(scholarship.states.scholarships["riverbend-2027"].received, 500);
});

test("a superseded older copy with no unique content is still kept quietly", () => {
  const plan = oneSided(
    blankEngineering({ note: "newer note", updated_at: "2026-12-09T00:00:00Z" }),
    blankEngineering({ note: "older note", updated_at: "2026-12-01T00:00:00Z" })
  );
  assert.equal(plan.ok, true);
  assert.equal(plan.summary.kept, 1);
  assert.equal(plan.states.engineering["nasa-challenge-2027"].note, "newer note");
});

/* ── hardening: an outdated tab must not overwrite newer data ─────────── */

test("an edit preserves a value another tab wrote to the same record", () => {
  const memory = blankEngineering({ note: "old note", updated_at: "2026-12-01T00:00:00Z" });
  const stored = Object.assign({}, memory, {
    status: "accepted",
    next_action: "Accept the offer",
    updated_at: "2026-12-09T00:00:00Z"
  });
  const result = TRK.applyEntryEdit({
    memory: memory,
    stored: stored,
    patch: { note: "mine" },
    timestampField: "updated_at",
    now: "2026-12-10T00:00:00Z"
  });
  assert.equal(result.ok, true);
  assert.equal(result.stale, true);
  assert.equal(result.entry.note, "mine");
  assert.equal(result.entry.status, "accepted");
  assert.equal(result.entry.next_action, "Accept the offer");
  assert.equal(result.entry.updated_at, "2026-12-10T00:00:00Z");
});

test("an edit with no outside change uses the loaded record", () => {
  const memory = blankEngineering({ note: "old", updated_at: "2026-12-01T00:00:00Z" });
  const result = TRK.applyEntryEdit({
    memory: memory,
    stored: JSON.parse(JSON.stringify(memory)),
    patch: { note: "new" },
    timestampField: "updated_at",
    now: "2026-12-10T00:00:00Z"
  });
  assert.equal(result.stale, false);
  assert.equal(result.entry.note, "new");
});

test("an edit to a record another tab created keeps every stored field", () => {
  const stored = blankEngineering({
    status: "preparing",
    note: "Written in the other tab",
    updated_at: "2026-12-09T00:00:00Z"
  });
  const result = TRK.applyEntryEdit({
    memory: null,
    stored: stored,
    patch: { reminder_on: "2027-03-01" },
    timestampField: "updated_at",
    now: "2026-12-10T00:00:00Z"
  });
  assert.equal(result.stale, true);
  assert.equal(result.entry.note, "Written in the other tab");
  assert.equal(result.entry.status, "preparing");
  assert.equal(result.entry.reminder_on, "2027-03-01");
});

test("a patch cannot introduce a dangerous key", () => {
  const patch = JSON.parse('{"__proto__":{"polluted":true},"note":"ok"}');
  const result = TRK.applyEntryEdit({
    memory: null,
    stored: null,
    patch: patch,
    defaults: blankEngineering(),
    timestampField: "updated_at",
    now: "2026-12-10T00:00:00Z"
  });
  assert.equal(result.entry.note, "ok");
  assert.equal(Object.prototype.hasOwnProperty.call(result.entry, "__proto__"), false);
  assert.equal({}.polluted, undefined);
});

/* ── hardening: the export limit is the import limit ──────────────────── */

test("backup size is measured in UTF-8 bytes of the exported file", () => {
  assert.equal(TRK.utf8ByteLength("abc"), 3);
  assert.equal(TRK.utf8ByteLength("ééé"), 6);
  const payload = TRK.exportBackup({
    engineering: { "nasa-challenge-2027": engineeringEntry({ note: "café" }) },
    scholarships: {},
    exportedAt: TS
  });
  assert.equal(TRK.backupByteSize(payload), TRK.utf8ByteLength(JSON.stringify(payload, null, 2)));
  assert.ok(TRK.backupByteSize(payload) > JSON.stringify(payload).length);
});

test("a normal backup is inside the limit and round-trips", () => {
  const payload = TRK.exportBackup({
    engineering: { "nasa-challenge-2027": engineeringEntry() },
    scholarships: { "riverbend-2027": scholarshipEntry() },
    exportedAt: TS
  });
  assert.ok(TRK.backupByteSize(payload) < TRK.MAX_BACKUP_BYTES);
  assert.equal(TRK.parseBackup(payload).ok, true);
});

test("an exported backup larger than the limit is rejected on import", () => {
  const personal = {};
  for (let index = 0; index < 2000; index += 1) {
    personal["record-" + index + "-2027"] = blankEngineering({ note: "x".repeat(1000) });
  }
  const payload = TRK.exportBackup({ engineering: personal, scholarships: {}, exportedAt: TS });
  assert.ok(TRK.backupByteSize(payload) > TRK.MAX_BACKUP_BYTES);
  const parsed = TRK.parseBackup(payload);
  assert.equal(parsed.ok, false);
  assert.ok(parsed.errors.some((error) => /too large/i.test(error)));
});
