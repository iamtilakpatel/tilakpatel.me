#!/usr/bin/env node
/**
 * Regression tests for the browser-side data rules in assets/js/resources-data.js.
 *
 * Run: node --test tools/test_resources_data.js
 *
 * These tests exercise validation, timestamp-aware merging, personal-backup
 * separation and the shared verification/URL helpers without a DOM.
 */
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const data = require('../assets/js/resources-data.js');

function record(cycleId = 'demo-program-2027', programId = 'demo-program', overrides = {}) {
  return Object.assign(
    {
      cycle_id: cycleId,
      program_id: programId,
      title: 'Demo Program',
      organization: 'Demo Organization',
      category: 'university_research',
      record_type: 'faculty_lab_research',
      disciplines: ['lab_research'],
      summary: 'A demonstration record used by the test suite.',
      responsibilities: [],
      deliverables: [],
      official_url: 'https://example.org/demo',
      application_url: null,
      sources: ['https://example.org/source'],
      cycle: '2027',
      availability: 'open_reported',
      format: 'in_person',
      location: { country: 'US', region: null, city: null, remote: false, notes: null },
      duration: { weeks_min: null, weeks_max: null, notes: null },
      dates: {
        opens: null,
        deadline: null,
        deadline_confidence: 'unknown',
        program_start: null,
        program_end: null,
        rolling: false,
        notes: null
      },
      eligibility: {
        status: 'unknown',
        min_age: null,
        max_age: null,
        age_reference: 'unknown',
        grade_min: null,
        grade_max: null,
        citizenship: { requirement: 'unknown', notes: null },
        work_authorization: { required: null, notes: null },
        residency: { requirement: 'unknown', states: [], notes: null },
        notes: null
      },
      academic_prerequisites: { required: [], recommended: [], notes: null },
      cost: {
        cost_type: 'unknown',
        currency: null,
        application_fee: null,
        tuition_min: null,
        tuition_max: null,
        additional_costs: null,
        stipend: null,
        financial_aid: null,
        notes: null
      },
      residential: { available: null, notes: null },
      selectivity: { level: 'unknown', evidence: null },
      relevance: { level: 'high', rationale: 'Relevant to the demo student.' },
      verification: {
        status: 'unverified',
        first_discovered: null,
        imported_at: '2026-12-08',
        last_verified: null,
        last_updated: '2026-12-08',
        material_change: null
      },
      tags: []
    },
    overrides
  );
}

function envelope(records, generatedAt = '2026-12-08T00:00:00Z', kind = 'snapshot') {
  return {
    schema_version: '2.0',
    kind,
    generated_at: generatedAt,
    cycle_focus: '2026-2027',
    records
  };
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

test('a complete snapshot validates', () => {
  const result = data.validateDataset(envelope([record()]), { requireSnapshot: true });
  assert.equal(result.ok, true, result.errors.join('; '));
});

test('duplicate cycle_id values are rejected', () => {
  const result = data.validateDataset(envelope([record(), record()]));
  assert.equal(result.ok, false);
  assert.ok(result.errors.some((error) => error.includes('duplicate cycle_id')));
});

test('personal tracker keys are rejected in research data', () => {
  const bad = record();
  bad.favorite = true;
  const result = data.validateDataset(envelope([bad]));
  assert.equal(result.ok, false);
  assert.ok(result.errors.some((error) => error.includes('personal application data')));
});

test('non-http URLs are rejected', () => {
  const bad = record();
  bad.official_url = 'javascript:alert(1)';
  const result = data.validateDataset(envelope([bad]));
  assert.equal(result.ok, false);
  assert.ok(result.errors.some((error) => error.includes('official_url')));
});

test('verified status requires a verification date and a source', () => {
  const bad = record();
  bad.verification.status = 'verified';
  bad.sources = [];
  const result = data.validateDataset(envelope([bad]));
  assert.equal(result.ok, false);
  assert.ok(result.errors.some((error) => error.includes('last_verified')));
  assert.ok(result.errors.some((error) => error.includes('sources')));
});

test('a published dataset must be a snapshot', () => {
  const result = data.validateDataset(envelope([record()], undefined, 'incremental'), {
    requireSnapshot: true
  });
  assert.equal(result.ok, false);
  assert.ok(result.errors.some((error) => error.includes("must be 'snapshot'")));
});

test('an older record cannot overwrite a newer one', () => {
  const newer = record();
  newer.summary = 'The newer summary.';
  newer.verification.last_updated = '2026-12-10';
  const canonical = envelope([newer], '2026-12-10T00:00:00Z');

  const older = record();
  older.summary = 'An older summary.';
  older.verification.last_updated = '2026-12-09';
  const update = envelope([older], '2026-12-11T00:00:00Z', 'incremental');

  const merged = data.mergeDatasets(canonical, update, { mode: 'import' });
  assert.equal(merged.dataset.records[0].summary, 'The newer summary.');
  assert.deepEqual(merged.summary.updated, []);
});

test('a newer record replaces an older one', () => {
  const canonical = envelope([record()], '2026-12-08T00:00:00Z');
  const update = record();
  update.summary = 'A materially new summary.';
  update.verification.last_updated = '2026-12-09';
  const merged = data.mergeDatasets(canonical, envelope([update], '2026-12-09T00:00:00Z', 'incremental'), {
    mode: 'import'
  });

  assert.equal(merged.dataset.records[0].summary, 'A materially new summary.');
  assert.deepEqual(merged.summary.updated, ['demo-program-2027']);
  assert.equal(merged.dataset.records[0].verification.last_updated, '2026-12-09');
});

test('a routine re-verification does not move last_updated', () => {
  const canonical = envelope([record()], '2026-12-08T00:00:00Z');
  const update = record();
  update.verification.status = 'verified';
  update.verification.last_verified = '2026-12-09';
  update.verification.last_updated = '2026-12-09';
  const merged = data.mergeDatasets(canonical, envelope([update], '2026-12-09T00:00:00Z', 'incremental'), {
    mode: 'import'
  });

  assert.equal(merged.dataset.records[0].verification.last_updated, '2026-12-08');
  assert.equal(merged.dataset.records[0].verification.last_verified, '2026-12-09');
  assert.deepEqual(merged.summary.reverified, ['demo-program-2027']);
});

test('records absent from an update are preserved', () => {
  const canonical = envelope([
    record('alpha-2027', 'alpha'),
    record('beta-2027', 'beta')
  ]);
  const update = envelope([record('alpha-2027', 'alpha', { summary: 'Changed.' })], '2026-12-09T00:00:00Z', 'incremental');
  const merged = data.mergeDatasets(canonical, update, { mode: 'import' });

  assert.deepEqual(
    merged.dataset.records.map((item) => item.cycle_id),
    ['alpha-2027', 'beta-2027']
  );
  assert.deepEqual(merged.summary.preserved, ['beta-2027']);
});

test('replaying the same update is idempotent', () => {
  const canonical = envelope([record()], '2026-12-01T00:00:00Z');
  const update = envelope([record(undefined, undefined, { summary: 'A materially new summary.' })], '2026-12-09T00:00:00Z', 'incremental');

  const first = data.mergeDatasets(canonical, update, { mode: 'import' });
  const second = data.mergeDatasets(first.dataset, update, { mode: 'import' });
  assert.deepEqual(second.dataset, first.dataset);
  assert.deepEqual(second.summary.added, []);
  assert.deepEqual(second.summary.updated, []);
});

test('equal-freshness conflicts are rejected by an import', () => {
  const canonical = envelope([record()], '2026-12-09T00:00:00Z');
  const conflicting = envelope(
    [record(undefined, undefined, { summary: 'A different summary.' })],
    '2026-12-09T00:00:00Z',
    'incremental'
  );
  assert.throws(
    () => data.mergeDatasets(canonical, conflicting, { mode: 'import' }),
    data.MergeError
  );
});

test('a refresh keeps the existing record on an equal-freshness conflict', () => {
  const canonical = envelope([record()], '2026-12-09T00:00:00Z');
  const conflicting = envelope(
    [record(undefined, undefined, { summary: 'A different summary.' })],
    '2026-12-09T00:00:00Z',
    'snapshot'
  );
  const merged = data.mergeDatasets(canonical, conflicting, { mode: 'refresh' });
  assert.equal(merged.dataset.records[0].summary, 'A demonstration record used by the test suite.');
  assert.deepEqual(merged.summary.conflicts, ['demo-program-2027']);
});

test('personal backups accept synthetic tracker data', () => {
  const result = data.validatePersonalBackup({
    schema_version: '1.0',
    kind: 'personal_backup',
    exported_at: '2026-12-08T00:00:00Z',
    personal: {
      'demo-program-2027': {
        status: 'interested',
        note: 'synthetic note 4f8c1',
        favorite: true,
        next_action: 'synthetic next step 9b2d7',
        reminder_on: '2027-01-01',
        updated_at: '2026-12-08'
      }
    }
  });
  assert.equal(result.ok, true, result.errors.join('; '));
});

test('a research dataset is not accepted as a tracker backup', () => {
  const result = data.validatePersonalBackup(envelope([record()]));
  assert.equal(result.ok, false);
});

test('arbitrary JSON is not accepted as a tracker backup', () => {
  const result = data.validatePersonalBackup({ hello: 'world' });
  assert.equal(result.ok, false);
});

test('a malformed tracker store is rejected rather than treated as empty', () => {
  const result = data.validatePersonalStore({
    'demo-program-2027': { status: 'made_up_status' }
  });
  assert.equal(result.ok, false);
  assert.ok(result.errors.some((error) => error.includes('invalid status')));
});

test('a tracker store cannot be a research dataset', () => {
  const result = data.validatePersonalStore(envelope([record()]));
  assert.equal(result.ok, false);
});

test('verification labels cover all four states', () => {
  assert.match(data.verificationInfo(record(undefined, undefined, { verification: { status: 'verified', last_verified: '2026-12-08' } })).text, /Verified on 2026-12-08/);
  assert.match(data.verificationInfo(record(undefined, undefined, { verification: { status: 'reported' } })).text, /independent verification pending/);
  assert.match(data.verificationInfo(record(undefined, undefined, { verification: { status: 'unverified' } })).text, /Unverified/);
  assert.match(data.verificationInfo(record(undefined, undefined, { verification: { status: 'stale', last_verified: '2025-01-01' } })).text, /Stale/);
});

test('safeUrl refuses executable and data protocols', () => {
  assert.equal(data.safeUrl('javascript:alert(1)'), null);
  assert.equal(data.safeUrl('data:text/html,<script>alert(1)</script>'), null);
  assert.equal(data.safeUrl('//evil.example/x'), null);
  assert.equal(data.safeUrl('/relative/path'), null);
  assert.equal(data.safeUrl('https://example.org/demo'), 'https://example.org/demo');
});
