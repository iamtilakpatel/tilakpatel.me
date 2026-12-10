/**
 * Production scholarship rules — regression tests.
 *
 * Run with: node --test tools/test_scholarships_rules.js
 *
 * These tests exercise the same assets/js/scholarships-data.js the page loads, so
 * deadline, availability, eligibility, filter and currency behaviour is checked
 * without a browser.
 */
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const SCHP = require("../assets/js/scholarships-data.js");

function eligibility(over = {}) {
  return Object.assign(
    {
      status: "stated",
      min_age: null,
      max_age: null,
      age_reference: "unknown",
      age_rule: null,
      min_grade: null,
      max_grade: null,
      graduation_years: [],
      gpa_requirement: { min: null, scale: null, notes: null },
      coursework: [],
      residency: { requirement: "any", states: [], countries: ["US"], notes: null },
      citizenship: { requirement: "any", notes: null },
      financial_need: { required: false, notes: null },
      membership: { required: false, notes: null },
      nomination: { required: false, notes: null },
      academic_interests: [],
      other: [],
      exceptions: [],
      notes: null
    },
    over
  );
}

function record(over = {}) {
  return Object.assign(
    {
      scholarship_id: "test-award",
      cycle_id: "test-award-2027",
      cycle: "2027",
      title: "Test Award",
      organization: "Test Organisation",
      category: "stem_engineering",
      disciplines: ["general_stem"],
      summary: "A record used by tests.",
      tags: [],
      official_url: "https://example.org/award",
      application_url: null,
      sources: ["https://example.org/source"],
      award: {
        currency: "USD",
        min_per_recipient: null,
        max_per_recipient: null,
        recipients: null,
        total_program_funding: null,
        basis: "unknown",
        annual_renewal_amount: null,
        renewal_years: null,
        max_lifetime_amount: null,
        renewal_requirements: null,
        permitted_uses: [],
        disbursement_timing: "unknown",
        disbursement_restrictions: null
      },
      costs: { currency: "USD", application_fee: null, other_costs: null, notes: null },
      eligibility: eligibility(),
      application: {
        availability: "unknown",
        opens: null,
        deadline: null,
        deadline_time: null,
        deadline_timezone: null,
        deadline_confidence: "unknown",
        rolling: false,
        rounds: [],
        process: null,
        requirements: { mandatory: [], optional: [] },
        essays: [],
        recommendations: { count: null, notes: null },
        transcript: { required: null, notes: null },
        portfolio: { required: null, notes: null },
        interviews: { required: null, notes: null },
        selection_criteria: [],
        notes: null
      },
      verification: {
        status: "verified",
        first_discovered: "2026-10-01",
        imported_at: "2026-10-01",
        last_verified: "2026-12-01",
        last_updated: "2026-12-01",
        material_change: null
      },
      relevance: { level: "high", rationale: "Test record." }
    },
    over
  );
}

function withApp(over, appOver = {}) {
  const base = record(over);
  base.application = Object.assign({}, base.application, appOver);
  return base;
}

const ISO = (value) => new Date(value);

/* ── deadlines ─────────────────────────────────────────────────────────── */

test("an expired main deadline is not actionable and does not apply now", () => {
  const award = withApp(
    { application: {} },
    {
      availability: "open_verified",
      deadline: "2027-01-15",
      deadline_time: "23:59",
      deadline_timezone: "America/New_York",
      deadline_confidence: "confirmed"
    }
  );
  const state = SCHP.availability(award, ISO("2027-02-01T12:00:00Z"));
  assert.equal(state.expired, true);
  assert.equal(state.actionable, false);
  assert.equal(state.applyNow, false);
  assert.equal(state.label, "Deadline passed");
  assert.equal(
    SCHP.matchesFilters(award, { eligibility: "open_now" }, null, ISO("2027-02-01T12:00:00Z")),
    false
  );
});

test("expired rounds with no main deadline are not actionable (null is not unlimited)", () => {
  const award = withApp(
    {},
    {
      availability: "open_verified",
      deadline: null,
      rounds: [
        {
          name: "Only round",
          opens: "2026-06-01",
          deadline: "2026-09-30",
          deadline_time: "23:59",
          deadline_timezone: "America/Chicago",
          notes: null
        }
      ]
    }
  );
  const state = SCHP.availability(award, ISO("2026-12-09T12:00:00Z"));
  assert.equal(state.expired, true);
  assert.equal(state.actionable, false);
  assert.equal(state.applyNow, false);
  assert.equal(
    SCHP.matchesFilters(award, { eligibility: "open_now" }, null, ISO("2026-12-09T12:00:00Z")),
    false
  );
});

test("a future round keeps a record with no main deadline actionable", () => {
  const award = withApp(
    {},
    {
      availability: "open_verified",
      deadline: null,
      rounds: [
        {
          name: "Round 1",
          opens: "2026-06-01",
          deadline: "2026-09-30",
          deadline_time: "23:59",
          deadline_timezone: "America/Chicago",
          notes: null
        },
        {
          name: "Round 2",
          opens: "2026-12-16",
          deadline: "2027-07-01",
          deadline_time: "23:59",
          deadline_timezone: "America/Chicago",
          notes: null
        }
      ]
    }
  );
  // Round 2 opens on 2026-12-16, so on 9 December the application window is not
  // open yet even though the deadline itself is in the future.
  const before = SCHP.availability(award, ISO("2026-12-09T12:00:00Z"));
  assert.equal(before.expired, false);
  assert.equal(before.actionable, false);
  assert.equal(before.applyNow, false);
  assert.equal(before.nextDeadline.label, "Round 2");

  const after = SCHP.availability(award, ISO("2027-01-05T12:00:00Z"));
  assert.equal(after.actionable, true);
  assert.equal(after.applyNow, true);
});

test("deadline time-zone boundaries are respected to the minute", () => {
  // 2027-01-15 23:59 America/New_York is 2027-01-16T04:59:00Z.
  const award = withApp(
    {},
    {
      availability: "open_verified",
      deadline: "2027-01-15",
      deadline_time: "23:59",
      deadline_timezone: "America/New_York"
    }
  );
  assert.equal(SCHP.availability(award, ISO("2027-01-16T04:00:00Z")).actionable, true);
  assert.equal(SCHP.availability(award, ISO("2027-01-16T05:00:00Z")).actionable, false);
});

test("a date-only deadline lasts through that day without inventing a cutoff time", () => {
  const award = withApp({}, { availability: "open_verified", deadline: "2027-01-15" });
  assert.equal(SCHP.availability(award, ISO("2027-01-15T12:00:00Z")).actionable, true);
  assert.equal(SCHP.availability(award, ISO("2027-01-16T00:00:00Z")).actionable, false);
  assert.match(SCHP.formatDeadline(SCHP.deadlines(award)[0]), /date only/);
  assert.doesNotMatch(SCHP.formatDeadline(SCHP.deadlines(award)[0]), /\d{1,2}:\d{2}/);
});

test("an open record with no published deadline is not treated as unlimited", () => {
  const award = withApp({}, { availability: "open_verified", deadline: null, rounds: [] });
  const state = SCHP.availability(award, ISO("2026-12-09T12:00:00Z"));
  assert.equal(state.actionable, false);
  assert.equal(state.applyNow, false);
  assert.match(state.note, /official page/i);
});

test("a round that has not opened does not make the scholarship actionable", () => {
  const award = withApp(
    {},
    {
      availability: "open_verified",
      opens: "2027-08-01",
      deadline: "2027-10-01",
      deadline_time: "23:59",
      deadline_timezone: "UTC"
    }
  );
  const before = SCHP.availability(award, ISO("2027-06-01T12:00:00Z"));
  assert.equal(before.actionable, false);
  assert.equal(before.applyNow, false);
  assert.match(before.label, /^Opens /);
  assert.equal(SCHP.matchesFilters(award, { eligibility: "open_now" }, null, ISO("2027-06-01T12:00:00Z")), false);

  const during = SCHP.availability(award, ISO("2027-09-01T12:00:00Z"));
  assert.equal(during.actionable, true);
  assert.equal(during.applyNow, true);
});

test("a future round that has not opened is not actionable either", () => {
  const award = withApp(
    {},
    {
      availability: "open_verified",
      deadline: null,
      rounds: [
        {
          name: "Round 2",
          opens: "2027-08-01",
          deadline: "2027-10-01",
          deadline_time: "23:59",
          deadline_timezone: "UTC",
          notes: null
        }
      ]
    }
  );
  const state = SCHP.availability(award, ISO("2027-06-01T12:00:00Z"));
  assert.equal(state.actionable, false);
  assert.equal(state.applyNow, false);
  assert.match(state.label, /^Opens /);
});

test("rolling applications stay actionable; unknown availability does not", () => {
  const rolling = withApp({}, { availability: "rolling", rolling: true });
  const rollingState = SCHP.availability(rolling, ISO("2026-12-09T12:00:00Z"));
  assert.equal(rollingState.actionable, true);
  assert.equal(rollingState.applyNow, true);

  const unknown = withApp({}, { availability: "unknown" });
  assert.equal(SCHP.availability(unknown, ISO("2026-12-09T12:00:00Z")).actionable, false);
});

test("reported open is actionable but never labelled apply-now", () => {
  const award = withApp(
    {},
    { availability: "open_reported", deadline: "2027-06-01", deadline_time: "17:00", deadline_timezone: "America/Chicago" }
  );
  const state = SCHP.availability(award, ISO("2026-12-09T12:00:00Z"));
  assert.equal(state.actionable, true);
  assert.equal(state.applyNow, false);
});

test("conditional availability is actionable but never apply-now, and expected is not open", () => {
  const conditional = withApp(
    {},
    { availability: "conditional", deadline: "2027-06-01", deadline_time: "17:00", deadline_timezone: "America/Chicago" }
  );
  const state = SCHP.availability(conditional, ISO("2026-12-09T12:00:00Z"));
  assert.equal(state.actionable, true);
  assert.equal(state.applyNow, false);

  const expected = withApp({}, { availability: "expected" });
  assert.equal(SCHP.availability(expected, ISO("2026-12-09T12:00:00Z")).actionable, false);
});

test("a deadline window filter uses the computed instant, not the date string", () => {
  const award = withApp(
    {},
    { availability: "open_verified", deadline: "2027-01-15", deadline_time: "23:59", deadline_timezone: "America/New_York" }
  );
  assert.equal(SCHP.matchesFilters(award, { deadline: "30" }, null, ISO("2026-12-20T12:00:00Z")), true);
  assert.equal(SCHP.matchesFilters(award, { deadline: "30" }, null, ISO("2027-01-17T12:00:00Z")), false);
  assert.equal(SCHP.matchesFilters(award, { deadline: "passed" }, null, ISO("2027-01-17T12:00:00Z")), true);
});

/* ── eligibility ───────────────────────────────────────────────────────── */

test("a published exception turns a would-be mismatch into needs verification", () => {
  const award = record({
    eligibility: eligibility({ max_grade: 10, exceptions: ["A nomination may waive the grade rule."] })
  });
  const match = SCHP.evaluateMatch(award, { grade: 12 }, ISO("2026-12-09T12:00:00Z"));
  assert.equal(match.state, "verify");
  assert.ok(match.unresolved.some((item) => /exception/i.test(item)));
});

test("a mismatch with no exception stays a mismatch", () => {
  const award = record({ eligibility: eligibility({ max_grade: 10 }) });
  assert.equal(SCHP.evaluateMatch(award, { grade: 12 }, ISO("2026-12-09T12:00:00Z")).state, "mismatch");
});

test("local residency is never resolved from a state alone", () => {
  const award = record({
    eligibility: eligibility({ residency: { requirement: "local", states: [], countries: ["US"], notes: null } })
  });
  const match = SCHP.evaluateMatch(award, { state: "IL" }, ISO("2026-12-09T12:00:00Z"));
  assert.equal(match.state, "verify");
  assert.ok(match.unresolved.some((item) => /local-area/i.test(item)));
});

test("a state restriction mismatches a different state and matches the same one", () => {
  const award = record({
    eligibility: eligibility({ residency: { requirement: "state", states: ["Illinois"], countries: ["US"], notes: null } })
  });
  assert.equal(SCHP.evaluateMatch(award, { state: "TX" }, ISO("2026-12-09T12:00:00Z")).state, "mismatch");
  assert.equal(SCHP.evaluateMatch(award, { state: "IL" }, ISO("2026-12-09T12:00:00Z")).state, "compatible");
});

test("unknown residency does not silently pass a confirmed geographic filter", () => {
  const award = record({
    eligibility: eligibility({ residency: { requirement: "unknown", states: [], countries: [], notes: null } })
  });
  assert.equal(
    SCHP.matchesFilters(award, { stateOpen: "IL" }, { state: "IL" }, ISO("2026-12-09T12:00:00Z")),
    false
  );
  assert.equal(SCHP.evaluateMatch(award, { state: "IL" }, ISO("2026-12-09T12:00:00Z")).state, "verify");
});

test("a future age reference date is never treated as established", () => {
  const programmeStart = record({
    eligibility: eligibility({ min_age: 15, max_age: 19, age_reference: "program_start" })
  });
  assert.equal(
    SCHP.evaluateMatch(programmeStart, { age: 17 }, ISO("2026-12-09T12:00:00Z")).state,
    "verify"
  );
  assert.equal(
    SCHP.evaluateMatch(programmeStart, { age: 20 }, ISO("2026-12-09T12:00:00Z")).state,
    "mismatch"
  );

  const unknown = record({
    eligibility: eligibility({ min_age: 15, max_age: 19, age_reference: "unknown" })
  });
  assert.equal(SCHP.evaluateMatch(unknown, { age: 17 }, ISO("2026-12-09T12:00:00Z")).state, "verify");
});

test("age at a maximum boundary is uncertain at the reference date", () => {
  const award = record({
    eligibility: eligibility({ min_age: 16, max_age: 18, age_reference: "enrollment" })
  });
  assert.equal(SCHP.evaluateMatch(award, { age: 18 }, ISO("2026-12-09T12:00:00Z")).state, "verify");
  // Age at college enrollment cannot be established from a current age.
  assert.equal(SCHP.evaluateMatch(award, { age: 17 }, ISO("2026-12-09T12:00:00Z")).state, "verify");
  assert.equal(SCHP.evaluateMatch(award, { age: 19 }, ISO("2026-12-09T12:00:00Z")).state, "mismatch");

  const atDeadline = record({
    eligibility: eligibility({ min_age: 16, max_age: 19, age_reference: "application_deadline" })
  });
  atDeadline.application.deadline = "2027-03-01";
  atDeadline.application.deadline_time = "23:59";
  atDeadline.application.deadline_timezone = "UTC";
  assert.equal(SCHP.evaluateMatch(atDeadline, { age: 17 }, ISO("2026-12-09T12:00:00Z")).state, "compatible");
});

test("a younger student below a minimum age is future-cycle, not a mismatch", () => {
  const award = record({ eligibility: eligibility({ min_age: 16, age_reference: "application_deadline" }) });
  assert.equal(SCHP.evaluateMatch(award, { age: 15 }, ISO("2026-12-09T12:00:00Z")).state, "future");
});

test("conditional eligibility is never presented as compatible", () => {
  const award = record({ eligibility: eligibility({ status: "conditional", max_grade: 12 }) });
  const match = SCHP.evaluateMatch(award, { grade: 11 }, ISO("2026-12-09T12:00:00Z"));
  assert.equal(match.state, "verify");
  assert.ok(match.unresolved.some((item) => /conditional/i.test(item)));
});

test("a specific graduating class is a mismatch, never a recurrence", () => {
  const award = record({ eligibility: eligibility({ graduation_years: [2027, 2028] }) });
  const match = SCHP.evaluateMatch(award, { graduationYear: 2029 }, ISO("2026-12-09T12:00:00Z"));
  assert.equal(match.state, "mismatch");
  assert.ok(match.reasons.some((item) => /specific graduating class/i.test(item)));
  assert.equal(SCHP.evaluateMatch(award, { graduationYear: 2027 }, ISO("2026-12-09T12:00:00Z")).state, "compatible");
});

test("missing profile values are unresolved, never compatible", () => {
  const award = record({ eligibility: eligibility({ min_grade: 9, max_grade: 12 }) });
  assert.equal(SCHP.evaluateMatch(award, {}, ISO("2026-12-09T12:00:00Z")).state, "no_profile");
  assert.equal(SCHP.evaluateMatch(award, { age: 16 }, ISO("2026-12-09T12:00:00Z")).state, "verify");
});

test("unknown requirements remain visible in the comparison", () => {
  const award = record({
    eligibility: eligibility({ status: "unknown", citizenship: { requirement: "unknown", notes: null } })
  });
  const match = SCHP.evaluateMatch(award, { grade: 11 }, ISO("2026-12-09T12:00:00Z"));
  assert.equal(match.state, "verify");
  assert.ok(match.unresolved.length >= 2);
});

/* ── money and filters ─────────────────────────────────────────────────── */

test("an award floor only honours a published maximum", () => {
  const minimumOnly = record({ award: Object.assign(record().award, { min_per_recipient: 1000, max_per_recipient: null }) });
  assert.equal(SCHP.matchesFilters(minimumOnly, { awardFloor: 1000 }, null, ISO("2026-12-09T12:00:00Z")), false);

  const ranged = record({ award: Object.assign(record().award, { min_per_recipient: 2500, max_per_recipient: 10000 }) });
  assert.equal(SCHP.matchesFilters(ranged, { awardFloor: 5000 }, null, ISO("2026-12-09T12:00:00Z")), true);
});

test("an upper-limit filter never substitutes a known minimum for an unknown maximum", () => {
  const minimumOnly = record({ award: Object.assign(record().award, { min_per_recipient: 800, max_per_recipient: null }) });
  assert.equal(SCHP.matchesFilters(minimumOnly, { awardMaxBelow: 2000 }, null, ISO("2026-12-09T12:00:00Z")), false);

  const bounded = record({ award: Object.assign(record().award, { max_per_recipient: 1500 }) });
  assert.equal(SCHP.matchesFilters(bounded, { awardMaxBelow: 2000 }, null, ISO("2026-12-09T12:00:00Z")), true);
});

test("a deferred-funding filter is conservative about mixed timing", () => {
  const deferred = record({
    award: Object.assign(record().award, { disbursement_timing: "deferred", disbursement_restrictions: "Held until enrollment." })
  });
  assert.equal(SCHP.matchesFilters(deferred, { deferredOnly: true }, null, ISO("2026-12-09T12:00:00Z")), true);

  const mixedDocumented = record({
    award: Object.assign(record().award, {
      disbursement_timing: "mixed",
      disbursement_restrictions: "Half is paid at enrollment; the rest is deferred until the second year."
    })
  });
  assert.equal(SCHP.matchesFilters(mixedDocumented, { deferredOnly: true }, null, ISO("2026-12-09T12:00:00Z")), true);

  const mixedUndocumented = record({
    award: Object.assign(record().award, { disbursement_timing: "mixed", disbursement_restrictions: null })
  });
  assert.equal(SCHP.matchesFilters(mixedUndocumented, { deferredOnly: true }, null, ISO("2026-12-09T12:00:00Z")), false);
});

test("unknown amounts are never displayed as zero", () => {
  const award = record({ award: Object.assign(record().award, { currency: null }) });
  assert.equal(SCHP.formatAward(award.award), "Amount not stated");
  assert.equal(
    SCHP.formatAward(Object.assign(award.award, { min_per_recipient: 500 })),
    "From 500 (currency not stated)"
  );
});

test("different currencies are formatted independently and never merged", () => {
  const eur = SCHP.formatAward({ currency: "EUR", min_per_recipient: 500, max_per_recipient: 500 });
  const usd = SCHP.formatAward({ currency: "USD", min_per_recipient: 500, max_per_recipient: 500 });
  assert.match(eur, /€|EUR/);
  assert.doesNotMatch(eur, /\$/);
  assert.match(usd, /\$/);
  assert.equal(SCHP.matchesFilters(record({ award: Object.assign(record().award, { currency: "EUR" }) }), { currency: "USD" }, null, ISO("2026-12-09T12:00:00Z")), false);
});

test("a documented lifetime maximum is shown; an undocumented one is not calculated", () => {
  const award = record({
    award: Object.assign(record().award, {
      currency: "USD",
      min_per_recipient: 2500,
      max_per_recipient: 10000,
      basis: "renewable",
      annual_renewal_amount: 5000,
      renewal_years: 4,
      max_lifetime_amount: null
    })
  });
  assert.equal(SCHP.formatLifetime(award.award), null);
  assert.equal(SCHP.formatAward(award.award), "$2,500 – $10,000");
});

/* ── links, sorting, dataset ───────────────────────────────────────────── */

test("only absolute http(s) URLs become links", () => {
  assert.equal(SCHP.safeHttpUrl("https://example.org/a"), "https://example.org/a");
  assert.equal(SCHP.safeHttpUrl("http://example.org/a"), "http://example.org/a");
  assert.equal(SCHP.safeHttpUrl("javascript:alert(1)"), null);
  assert.equal(SCHP.safeHttpUrl("data:text/html,<script>alert(1)</script>"), null);
  assert.equal(SCHP.safeHttpUrl("/relative"), null);
  assert.equal(SCHP.safeHttpUrl("//example.org/a"), null);
});

test("sorting by deadline puts unknown and expired deadlines last", () => {
  const soon = withApp({ title: "Soon", cycle_id: "soon-2027" }, {
    availability: "open_verified",
    deadline: "2027-01-01",
    deadline_time: "23:59",
    deadline_timezone: "UTC"
  });
  const later = withApp({ title: "Later", cycle_id: "later-2027" }, {
    availability: "open_verified",
    deadline: "2027-06-01",
    deadline_time: "23:59",
    deadline_timezone: "UTC"
  });
  const none = withApp({ title: "None", cycle_id: "none-2027" }, { availability: "unknown" });
  const sorted = SCHP.sortRecords([none, later, soon], "deadline", ISO("2026-12-09T12:00:00Z"));
  assert.deepEqual(sorted.map((item) => item.title), ["Soon", "Later", "None"]);
});

test("the embedded dataset validator rejects an empty record list only when the shape is wrong", () => {
  assert.equal(SCHP.validateDataset({ schema_version: "1.0", records: [] }).ok, true);
  const broken = SCHP.validateDataset({ schema_version: "1.0", records: [{ title: "x" }] });
  assert.equal(broken.ok, false);
  assert.ok(broken.errors.length > 0);
});
