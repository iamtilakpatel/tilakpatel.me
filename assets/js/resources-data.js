/**
 * Student Resources Hub — pure data rules.
 *
 * This file deliberately has no DOM dependency. It is loaded before
 * resources.js and is also require()d by tools/test_resources_data.js, so the
 * browser validation and merge rules can be exercised without a browser.
 *
 * The rules mirror the committed Python validator and the data contract:
 *  - schema 2.0, snapshot/incremental envelopes, the full record allowlist;
 *  - record identity is cycle_id, never a URL;
 *  - an absent record is not a deletion;
 *  - record-level freshness comes from verification provenance, not from the
 *    envelope timestamp alone;
 *  - an older record never overwrites a newer record;
 *  - equal-freshness conflicts are rejected by imports and kept by refreshes;
 *  - personal tracker data is validated separately and never enters research
 *    data.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TPRResourcesData = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var SCHEMA_VERSION = '2.0';

  var ENUMS = {
    kind: ['snapshot', 'incremental'],
    category: [
      'employment_internship',
      'engineering_apprenticeship',
      'university_research',
      'mentored_research_program',
      'mentored_technical_project',
      'educational_program',
      'competition',
      'community_organization',
      'outreach_target'
    ],
    record_type: [
      'internship',
      'apprenticeship',
      'faculty_lab_research',
      'summer_research_program',
      'mentored_technical_project',
      'competition',
      'summer_camp',
      'workshop_series',
      'experiential_program',
      'club_organization',
      'outreach_contact'
    ],
    availability: [
      'open_verified',
      'open_reported',
      'expected',
      'conditional',
      'rolling',
      'closed',
      'unknown',
      'watch',
      'not_applicable'
    ],
    format: ['in_person', 'hybrid', 'remote', 'unknown'],
    verification_status: ['reported', 'verified', 'unverified', 'stale'],
    relevance_level: ['high', 'moderate', 'exploratory', 'low'],
    eligibility_status: ['stated', 'conditional', 'unknown'],
    age_reference: ['program_start', 'application_deadline', 'unknown'],
    citizenship_requirement: ['any', 'us_citizen', 'us_person', 'unknown'],
    residency_requirement: ['any', 'national', 'state', 'local', 'unknown'],
    cost_type: ['free', 'paid', 'stipend', 'mixed', 'unknown'],
    selectivity_level: ['open', 'competitive', 'highly_selective', 'unknown'],
    deadline_confidence: ['confirmed', 'reported', 'expected', 'unknown'],
    discipline: [
      'aerospace',
      'rocketry_propulsion',
      'mechanical',
      'robotics',
      'embedded_avionics',
      'electronics',
      'cad_simulation',
      'prototyping',
      'manufacturing_testing',
      'lab_research'
    ]
  };

  var ENVELOPE_KEYS = ['schema_version', 'kind', 'generated_at', 'cycle_focus', 'records'];

  var RECORD_KEYS = [
    'cycle_id',
    'program_id',
    'title',
    'organization',
    'category',
    'record_type',
    'disciplines',
    'summary',
    'responsibilities',
    'deliverables',
    'official_url',
    'application_url',
    'sources',
    'cycle',
    'availability',
    'format',
    'location',
    'duration',
    'dates',
    'eligibility',
    'academic_prerequisites',
    'cost',
    'residential',
    'selectivity',
    'relevance',
    'verification',
    'tags'
  ];

  var FORBIDDEN_KEYS = {
    progress: true,
    personal: true,
    personal_progress: true,
    application_status: true,
    application_progress: true,
    favorite: true,
    favourite: true,
    favorites: true,
    saved: true,
    shortlist: true,
    reminder: true,
    reminder_on: true,
    reminders: true,
    next_action: true,
    private_notes: true,
    decision: true
  };

  var DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
  var TIMESTAMP_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;
  var SLUG_RE = /^[a-z0-9]+(-[a-z0-9]+)*$/;
  var HTTP_URL_RE = /^https?:\/\/\S+$/;
  var CYCLE_RE = /^([0-9]{4}|ongoing)$/;
  var CURRENCY_RE = /^[A-Z]{3}$/;
  var COUNTRY_RE = /^[A-Z]{2}$/;

  function MergeError(message) {
    this.name = 'MergeError';
    this.message = message;
  }
  MergeError.prototype = Object.create(Error.prototype);
  MergeError.prototype.constructor = MergeError;

  function isObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  function isNonEmptyString(value) {
    return typeof value === 'string' && value.trim().length > 0;
  }

  function isInteger(value) {
    return typeof value === 'number' && Number.isInteger(value);
  }

  function isNumber(value) {
    return typeof value === 'number' && isFinite(value);
  }

  function validDate(value) {
    if (typeof value !== 'string' || !DATE_RE.test(value)) return false;
    var parts = value.split('-').map(Number);
    var date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    return (
      date.getUTCFullYear() === parts[0] &&
      date.getUTCMonth() === parts[1] - 1 &&
      date.getUTCDate() === parts[2]
    );
  }

  function validTimestamp(value) {
    return (
      typeof value === 'string' &&
      TIMESTAMP_RE.test(value) &&
      !isNaN(Date.parse(value))
    );
  }

  function validHttpUrl(value) {
    if (typeof value !== 'string' || !HTTP_URL_RE.test(value)) return false;
    try {
      var url = new URL(value);
      return url.protocol === 'http:' || url.protocol === 'https:';
    } catch (error) {
      return false;
    }
  }

  function push(errors, path, message) {
    errors.push(path + ': ' + message);
  }

  function checkObject(value, path, errors, required, allowed) {
    if (!isObject(value)) {
      push(errors, path, 'expected an object');
      return false;
    }
    if (allowed) {
      Object.keys(value).forEach(function (key) {
        if (allowed.indexOf(key) === -1) {
          push(errors, path + '.' + key, 'unknown field');
        }
      });
    }
    if (required) {
      required.forEach(function (key) {
        if (!Object.prototype.hasOwnProperty.call(value, key)) {
          push(errors, path, "missing required field '" + key + "'");
        }
      });
    }
    return true;
  }

  function checkDate(value, path, errors) {
    if (value === null) return;
    if (!validDate(value)) push(errors, path, 'expected YYYY-MM-DD or null');
  }

  function checkTimestamp(value, path, errors) {
    if (!validTimestamp(value)) {
      push(errors, path, 'expected an ISO-8601 UTC timestamp');
    }
  }

  function checkEnum(value, path, errors, allowed) {
    if (allowed.indexOf(value) === -1) {
      push(errors, path, 'expected one of ' + allowed.join(', '));
    }
  }

  function checkString(value, path, errors) {
    if (!isNonEmptyString(value)) push(errors, path, 'expected a non-empty string');
  }

  function checkStringArray(value, path, errors, nonEmpty) {
    if (!Array.isArray(value)) {
      push(errors, path, 'expected an array of non-empty strings');
      return false;
    }
    if (nonEmpty && value.length === 0) {
      push(errors, path, 'expected at least one value');
    }
    value.forEach(function (item, index) {
      if (!isNonEmptyString(item)) {
        push(errors, path + '[' + index + ']', 'expected a non-empty string');
      }
    });
    return true;
  }

  function checkUrl(value, path, errors) {
    if (value === null) return;
    if (!validHttpUrl(value)) push(errors, path, 'expected an http(s) URL or null');
  }

  function checkNumberOrNull(value, path, errors, minimum) {
    if (value === null) return;
    if (!isNumber(value) || value < minimum) {
      push(errors, path, 'expected a number >= ' + minimum + ' or null');
    }
  }

  function checkIntegerOrNull(value, path, errors, minimum, maximum) {
    if (value === null) return;
    if (!isInteger(value) || value < minimum || value > maximum) {
      push(errors, path, 'expected an integer between ' + minimum + ' and ' + maximum + ' or null');
    }
  }

  function checkStringOrNull(value, path, errors) {
    if (value !== null && typeof value !== 'string') {
      push(errors, path, 'expected a string or null');
    }
  }

  function scanForbiddenKeys(node, path, errors) {
    if (Array.isArray(node)) {
      node.forEach(function (item, index) {
        scanForbiddenKeys(item, path + '[' + index + ']', errors);
      });
      return;
    }
    if (!isObject(node)) return;
    Object.keys(node).forEach(function (key) {
      if (FORBIDDEN_KEYS[key]) {
        push(
          errors,
          path + '.' + key,
          'personal application data is not allowed in research data'
        );
      }
      scanForbiddenKeys(node[key], path + '.' + key, errors);
    });
  }

  function validateLocation(value, path, errors) {
    var fields = ['country', 'region', 'city', 'remote', 'notes'];
    if (!checkObject(value, path, errors, fields, fields)) return;
    if (value.country !== null && (typeof value.country !== 'string' || !COUNTRY_RE.test(value.country))) {
      push(errors, path + '.country', 'expected a 2-letter country code or null');
    }
    ['region', 'city', 'notes'].forEach(function (key) {
      checkStringOrNull(value[key], path + '.' + key, errors);
    });
    if (value.remote !== null && typeof value.remote !== 'boolean') {
      push(errors, path + '.remote', 'expected a boolean or null');
    }
  }

  function validateDuration(value, path, errors) {
    var fields = ['weeks_min', 'weeks_max', 'notes'];
    if (!checkObject(value, path, errors, fields, fields)) return;
    ['weeks_min', 'weeks_max'].forEach(function (key) {
      checkNumberOrNull(value[key], path + '.' + key, errors, 0);
    });
    if (isNumber(value.weeks_min) && isNumber(value.weeks_max) && value.weeks_min > value.weeks_max) {
      push(errors, path, 'weeks_min must not exceed weeks_max');
    }
    checkStringOrNull(value.notes, path + '.notes', errors);
  }

  function validateDates(value, path, errors) {
    var fields = ['opens', 'deadline', 'deadline_confidence', 'program_start', 'program_end', 'rolling', 'notes'];
    if (!checkObject(value, path, errors, fields, fields)) return;
    ['opens', 'deadline', 'program_start', 'program_end'].forEach(function (key) {
      checkDate(value[key], path + '.' + key, errors);
    });
    checkEnum(value.deadline_confidence, path + '.deadline_confidence', errors, ENUMS.deadline_confidence);
    if (typeof value.rolling !== 'boolean') push(errors, path + '.rolling', 'expected a boolean');
    checkStringOrNull(value.notes, path + '.notes', errors);
    if (validDate(value.opens) && validDate(value.deadline) && value.deadline < value.opens) {
      push(errors, path, 'deadline must not precede opens');
    }
    if (
      validDate(value.program_start) &&
      validDate(value.program_end) &&
      value.program_end < value.program_start
    ) {
      push(errors, path, 'program_end must not precede program_start');
    }
  }

  function validateEligibility(value, path, errors) {
    var fields = [
      'status',
      'min_age',
      'max_age',
      'age_reference',
      'grade_min',
      'grade_max',
      'citizenship',
      'work_authorization',
      'residency',
      'notes'
    ];
    if (!checkObject(value, path, errors, fields, fields)) return;
    checkEnum(value.status, path + '.status', errors, ENUMS.eligibility_status);
    checkEnum(value.age_reference, path + '.age_reference', errors, ENUMS.age_reference);
    ['min_age', 'max_age'].forEach(function (key) {
      checkIntegerOrNull(value[key], path + '.' + key, errors, 0, 99);
    });
    if (isInteger(value.min_age) && isInteger(value.max_age) && value.min_age > value.max_age) {
      push(errors, path, 'min_age must not exceed max_age');
    }
    ['grade_min', 'grade_max'].forEach(function (key) {
      checkIntegerOrNull(value[key], path + '.' + key, errors, 6, 13);
    });
    if (isInteger(value.grade_min) && isInteger(value.grade_max) && value.grade_min > value.grade_max) {
      push(errors, path, 'grade_min must not exceed grade_max');
    }

    var citizenship = value.citizenship;
    if (checkObject(citizenship, path + '.citizenship', errors, ['requirement', 'notes'], ['requirement', 'notes'])) {
      checkEnum(citizenship.requirement, path + '.citizenship.requirement', errors, ENUMS.citizenship_requirement);
      checkStringOrNull(citizenship.notes, path + '.citizenship.notes', errors);
    }

    var work = value.work_authorization;
    if (checkObject(work, path + '.work_authorization', errors, ['required', 'notes'], ['required', 'notes'])) {
      if (work.required !== null && typeof work.required !== 'boolean') {
        push(errors, path + '.work_authorization.required', 'expected a boolean or null');
      }
      checkStringOrNull(work.notes, path + '.work_authorization.notes', errors);
    }

    var residency = value.residency;
    if (checkObject(residency, path + '.residency', errors, ['requirement', 'states', 'notes'], ['requirement', 'states', 'notes'])) {
      checkEnum(residency.requirement, path + '.residency.requirement', errors, ENUMS.residency_requirement);
      checkStringArray(residency.states, path + '.residency.states', errors, false);
      checkStringOrNull(residency.notes, path + '.residency.notes', errors);
    }

    checkStringOrNull(value.notes, path + '.notes', errors);
  }

  function validatePrerequisites(value, path, errors) {
    var fields = ['required', 'recommended', 'notes'];
    if (!checkObject(value, path, errors, fields, fields)) return;
    checkStringArray(value.required, path + '.required', errors, false);
    checkStringArray(value.recommended, path + '.recommended', errors, false);
    checkStringOrNull(value.notes, path + '.notes', errors);
  }

  function validateCost(value, path, errors) {
    var fields = [
      'cost_type',
      'currency',
      'application_fee',
      'tuition_min',
      'tuition_max',
      'additional_costs',
      'stipend',
      'financial_aid',
      'notes'
    ];
    if (!checkObject(value, path, errors, fields, fields)) return;
    checkEnum(value.cost_type, path + '.cost_type', errors, ENUMS.cost_type);
    if (value.currency !== null && (typeof value.currency !== 'string' || !CURRENCY_RE.test(value.currency))) {
      push(errors, path + '.currency', 'expected a 3-letter currency code or null');
    }
    ['application_fee', 'tuition_min', 'tuition_max', 'additional_costs', 'stipend'].forEach(function (key) {
      checkNumberOrNull(value[key], path + '.' + key, errors, 0);
    });
    if (isNumber(value.tuition_min) && isNumber(value.tuition_max) && value.tuition_min > value.tuition_max) {
      push(errors, path, 'tuition_min must not exceed tuition_max');
    }
    checkStringOrNull(value.financial_aid, path + '.financial_aid', errors);
    checkStringOrNull(value.notes, path + '.notes', errors);
  }

  function validateResidential(value, path, errors) {
    var fields = ['available', 'notes'];
    if (!checkObject(value, path, errors, fields, fields)) return;
    if (value.available !== null && typeof value.available !== 'boolean') {
      push(errors, path + '.available', 'expected a boolean or null');
    }
    checkStringOrNull(value.notes, path + '.notes', errors);
  }

  function validateSelectivity(value, path, errors) {
    var fields = ['level', 'evidence'];
    if (!checkObject(value, path, errors, fields, fields)) return;
    checkEnum(value.level, path + '.level', errors, ENUMS.selectivity_level);
    checkStringOrNull(value.evidence, path + '.evidence', errors);
  }

  function validateRelevance(value, path, errors) {
    var fields = ['level', 'rationale'];
    if (!checkObject(value, path, errors, fields, fields)) return;
    checkEnum(value.level, path + '.level', errors, ENUMS.relevance_level);
    checkString(value.rationale, path + '.rationale', errors);
  }

  function validateVerification(record, value, path, errors) {
    var fields = [
      'status',
      'first_discovered',
      'imported_at',
      'last_verified',
      'last_updated',
      'material_change'
    ];
    if (!checkObject(value, path, errors, fields, fields)) return;
    checkEnum(value.status, path + '.status', errors, ENUMS.verification_status);
    ['first_discovered', 'imported_at', 'last_verified', 'last_updated'].forEach(function (key) {
      checkDate(value[key], path + '.' + key, errors);
    });
    if (value.imported_at === null) {
      push(errors, path + '.imported_at', 'a record must state when it entered the dataset');
    }
    if (value.material_change !== null && !isNonEmptyString(value.material_change)) {
      push(errors, path + '.material_change', 'expected a non-empty string or null');
    }
    if (value.status === 'verified') {
      if (value.last_verified === null) {
        push(errors, path + '.last_verified', "status 'verified' requires a last_verified date");
      }
      if (!Array.isArray(record.sources) || record.sources.length === 0) {
        push(errors, path.replace(/\.verification$/, '') + '.sources', "status 'verified' requires at least one source");
      }
    }
  }

  function validateRecord(record, path, errors) {
    if (!checkObject(record, path, errors, RECORD_KEYS, RECORD_KEYS)) return;

    ['cycle_id', 'program_id'].forEach(function (key) {
      if (typeof record[key] !== 'string' || !SLUG_RE.test(record[key])) {
        push(errors, path + '.' + key, 'expected a lowercase hyphenated slug');
      }
    });
    if (
      typeof record.cycle_id === 'string' &&
      typeof record.program_id === 'string' &&
      record.cycle_id.indexOf(record.program_id + '-') !== 0
    ) {
      push(errors, path + '.cycle_id', 'must start with the program_id followed by a hyphen');
    }

    ['title', 'organization', 'summary'].forEach(function (key) {
      checkString(record[key], path + '.' + key, errors);
    });
    checkEnum(record.category, path + '.category', errors, ENUMS.category);
    checkEnum(record.record_type, path + '.record_type', errors, ENUMS.record_type);
    checkEnum(record.availability, path + '.availability', errors, ENUMS.availability);
    checkEnum(record.format, path + '.format', errors, ENUMS.format);
    if (typeof record.cycle !== 'string' || !CYCLE_RE.test(record.cycle)) {
      push(errors, path + '.cycle', "expected a 4-digit year or 'ongoing'");
    }

    if (checkStringArray(record.disciplines, path + '.disciplines', errors, true)) {
      record.disciplines.forEach(function (discipline, index) {
        checkEnum(discipline, path + '.disciplines[' + index + ']', errors, ENUMS.discipline);
      });
      if (new Set(record.disciplines).size !== record.disciplines.length) {
        push(errors, path + '.disciplines', 'expected no duplicates');
      }
    }

    ['responsibilities', 'deliverables', 'tags'].forEach(function (key) {
      checkStringArray(record[key], path + '.' + key, errors, false);
    });

    checkUrl(record.official_url, path + '.official_url', errors);
    checkUrl(record.application_url, path + '.application_url', errors);
    if (Array.isArray(record.sources)) {
      record.sources.forEach(function (source, index) {
        if (!validHttpUrl(source)) {
          push(errors, path + '.sources[' + index + ']', 'expected an http(s) URL');
        }
      });
    } else {
      push(errors, path + '.sources', 'expected an array of http(s) URLs');
    }

    validateLocation(record.location, path + '.location', errors);
    validateDuration(record.duration, path + '.duration', errors);
    validateDates(record.dates, path + '.dates', errors);
    validateEligibility(record.eligibility, path + '.eligibility', errors);
    validatePrerequisites(record.academic_prerequisites, path + '.academic_prerequisites', errors);
    validateCost(record.cost, path + '.cost', errors);
    validateResidential(record.residential, path + '.residential', errors);
    validateSelectivity(record.selectivity, path + '.selectivity', errors);
    validateRelevance(record.relevance, path + '.relevance', errors);
    validateVerification(record, record.verification, path + '.verification', errors);
  }

  /**
   * Validate a complete dataset envelope. Returns {ok, errors, warnings}.
   * `options.requireSnapshot` is used for the published/embedded/cached copy;
   * a manual import may be a snapshot or an incremental update.
   */
  function validateDataset(payload, options) {
    options = options || {};
    var errors = [];
    var warnings = [];

    if (!isObject(payload)) {
      return { ok: false, errors: ['dataset: expected an object'], warnings: warnings };
    }

    scanForbiddenKeys(payload, 'dataset', errors);
    checkObject(payload, 'dataset', errors, ENVELOPE_KEYS, ENVELOPE_KEYS);

    if (payload.schema_version !== SCHEMA_VERSION) {
      push(errors, 'dataset.schema_version', "expected '" + SCHEMA_VERSION + "'");
    }
    checkEnum(payload.kind, 'dataset.kind', errors, ENUMS.kind);
    checkTimestamp(payload.generated_at, 'dataset.generated_at', errors);
    checkString(payload.cycle_focus, 'dataset.cycle_focus', errors);
    if (options.requireSnapshot && payload.kind !== 'snapshot') {
      push(errors, 'dataset.kind', "published datasets must be 'snapshot'");
    }

    if (!Array.isArray(payload.records)) {
      push(errors, 'dataset.records', 'expected an array');
      return { ok: errors.length === 0, errors: errors, warnings: warnings };
    }
    if (payload.records.length === 0) {
      push(errors, 'dataset.records', 'expected at least one record');
    }

    var seen = {};
    payload.records.forEach(function (record, index) {
      var path = 'records[' + index + ']';
      if (isObject(record) && typeof record.cycle_id === 'string') {
        path = 'records[' + index + '] (' + record.cycle_id + ')';
      }
      validateRecord(record, path, errors);
      if (isObject(record) && typeof record.cycle_id === 'string') {
        if (Object.prototype.hasOwnProperty.call(seen, record.cycle_id)) {
          push(errors, path, "duplicate cycle_id (also at records[" + seen[record.cycle_id] + '])');
        } else {
          seen[record.cycle_id] = index;
        }
      }
    });

    return { ok: errors.length === 0, errors: errors, warnings: warnings };
  }

  function assertValidDataset(payload, options, label) {
    var result = validateDataset(payload, options);
    if (!result.ok) {
      throw new MergeError(
        (label || 'dataset') + ' is not valid: ' + result.errors.slice(0, 8).join('; ')
      );
    }
    return payload;
  }

  function deepCopy(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function deepEqual(a, b) {
    if (a === b) return true;
    if (Array.isArray(a) && Array.isArray(b)) {
      if (a.length !== b.length) return false;
      for (var i = 0; i < a.length; i += 1) {
        if (!deepEqual(a[i], b[i])) return false;
      }
      return true;
    }
    if (isObject(a) && isObject(b)) {
      var aKeys = Object.keys(a).sort();
      var bKeys = Object.keys(b).sort();
      if (aKeys.length !== bKeys.length) return false;
      for (var j = 0; j < aKeys.length; j += 1) {
        if (aKeys[j] !== bKeys[j] || !deepEqual(a[aKeys[j]], b[bKeys[j]])) return false;
      }
      return true;
    }
    return false;
  }

  function materialPayload(record) {
    var copy = deepCopy(record);
    delete copy.verification;
    return copy;
  }

  function stampCompare(a, b) {
    var left = a || '';
    var right = b || '';
    if (left === right) return 0;
    return left > right ? 1 : -1;
  }

  function compareMaterialFreshness(a, b, aEnvelope, bEnvelope) {
    var fields = ['last_updated', 'imported_at'];
    for (var i = 0; i < fields.length; i += 1) {
      var cmp = stampCompare(
        a.verification && a.verification[fields[i]],
        b.verification && b.verification[fields[i]]
      );
      if (cmp !== 0) return cmp;
    }
    return stampCompare(aEnvelope, bEnvelope);
  }

  function compareVerificationFreshness(a, b, aEnvelope, bEnvelope) {
    var fields = ['last_verified', 'last_updated', 'imported_at'];
    for (var i = 0; i < fields.length; i += 1) {
      var cmp = stampCompare(
        a.verification && a.verification[fields[i]],
        b.verification && b.verification[fields[i]]
      );
      if (cmp !== 0) return cmp;
    }
    return stampCompare(aEnvelope, bEnvelope);
  }

  /**
   * Merge one record with field-aware freshness.
   *
   * Material content (everything except `verification`) and verification data
   * are compared separately. A routine re-check therefore cannot move
   * `last_updated`, and an older material revision cannot overwrite a newer
   * one. Equal freshness with different content is a conflict.
   */
  function mergeRecord(existing, incoming, existingEnvelope, incomingEnvelope) {
    var materialEqual = deepEqual(materialPayload(existing), materialPayload(incoming));
    var verificationEqual = deepEqual(existing.verification, incoming.verification);

    var materialSource = existing;
    if (!materialEqual) {
      var materialCmp = compareMaterialFreshness(
        existing,
        incoming,
        existingEnvelope,
        incomingEnvelope
      );
      if (materialCmp === 0) {
        return { conflict: 'material fields differ at equal record freshness' };
      }
      materialSource = materialCmp < 0 ? incoming : existing;
    }

    var verificationSource = existing;
    if (!verificationEqual) {
      var verificationCmp = compareVerificationFreshness(
        existing,
        incoming,
        existingEnvelope,
        incomingEnvelope
      );
      if (verificationCmp === 0) {
        return { conflict: 'verification fields differ at equal record freshness' };
      }
      verificationSource = verificationCmp < 0 ? incoming : existing;
    }

    var merged = deepCopy(materialSource);
    merged.verification = deepCopy(verificationSource.verification);

    // Provenance belongs to the record, not to the update that mentions it.
    merged.verification.first_discovered =
      (existing.verification && existing.verification.first_discovered) ||
      (incoming.verification && incoming.verification.first_discovered) ||
      null;
    merged.verification.imported_at =
      (existing.verification && existing.verification.imported_at) ||
      (incoming.verification && incoming.verification.imported_at) ||
      null;

    // `last_updated` / `material_change` describe material content only.
    if (materialEqual) {
      merged.verification.last_updated = existing.verification.last_updated;
      merged.verification.material_change = existing.verification.material_change;
    } else if (materialSource === incoming) {
      var updateDate = String(incomingEnvelope || '').slice(0, 10);
      var candidate = incoming.verification.last_updated || updateDate;
      merged.verification.last_updated =
        stampCompare(candidate, existing.verification.last_updated) > 0
          ? candidate
          : existing.verification.last_updated;
      merged.verification.material_change = incoming.verification.material_change || null;
    } else {
      merged.verification.last_updated = existing.verification.last_updated;
      merged.verification.material_change = existing.verification.material_change;
    }

    merged.verification.last_verified =
      verificationSource.verification && verificationSource.verification.last_verified;
    merged.verification.status =
      verificationSource.verification && verificationSource.verification.status;

    var materialChanged = !deepEqual(materialPayload(existing), materialPayload(merged));
    var verificationChanged = !deepEqual(existing.verification, merged.verification);
    return {
      record: merged,
      outcome: materialChanged ? 'updated' : verificationChanged ? 'reverified' : 'unchanged'
    };
  }

  /**
   * Merge two datasets.
   *
   * options.mode:
   *   'import'  — reject equal-freshness conflicts and invalid results;
   *   'refresh' — keep the existing record when freshness is equal and content
   *               differs, and report the conflict;
   *   'load'    — same conflict policy as refresh (base is the published copy).
   *
   * Records only in one dataset are preserved. The merged envelope is always a
   * snapshot whose generated_at is the newer of the two input timestamps.
   */
  function mergeDatasets(base, incoming, options) {
    options = options || {};
    var mode = options.mode || 'import';
    var rejectConflicts = mode === 'import';

    assertValidDataset(base, {}, 'existing dataset');
    assertValidDataset(incoming, {}, 'incoming dataset');

    var baseStamp = base.generated_at;
    var incomingStamp = incoming.generated_at;

    var byId = {};
    base.records.forEach(function (record) {
      byId[record.cycle_id] = record;
    });

    var summary = {
      added: [],
      updated: [],
      reverified: [],
      unchanged: [],
      preserved: [],
      conflicts: []
    };

    incoming.records.forEach(function (record) {
      var existing = byId[record.cycle_id];
      if (!existing) {
        byId[record.cycle_id] = deepCopy(record);
        summary.added.push(record.cycle_id);
        return;
      }

      var result = mergeRecord(existing, record, baseStamp, incomingStamp);
      if (result.conflict) {
        if (rejectConflicts) {
          throw new MergeError(
            'conflicting update for ' + record.cycle_id + ': ' + result.conflict
          );
        }
        summary.conflicts.push(record.cycle_id);
        return;
      }

      byId[record.cycle_id] = result.record;
      summary[result.outcome].push(record.cycle_id);
    });

    var touched = {};
    summary.added
      .concat(summary.updated, summary.reverified, summary.unchanged, summary.conflicts)
      .forEach(function (id) {
        touched[id] = true;
      });
    summary.preserved = Object.keys(byId)
      .filter(function (id) {
        return !touched[id];
      })
      .sort();

    var merged = {
      schema_version: SCHEMA_VERSION,
      kind: 'snapshot',
      generated_at: stampCompare(incomingStamp, baseStamp) >= 0 ? incomingStamp : baseStamp,
      cycle_focus:
        stampCompare(incomingStamp, baseStamp) >= 0 ? incoming.cycle_focus : base.cycle_focus,
      records: Object.keys(byId)
        .sort()
        .map(function (id) {
          return byId[id];
        })
    };

    assertValidDataset(merged, { requireSnapshot: true }, 'merged dataset');
    return { dataset: merged, summary: summary };
  }

  /**
   * Validate and clean the personal tracker map. The map is keyed by cycle_id
   * and contains only application progress, never research facts.
   */
  function cleanPersonalEntries(entries, label) {
    var errors = [];
    var validStatuses = {
      not_started: true,
      interested: true,
      preparing: true,
      applied: true,
      interview: true,
      waitlisted: true,
      accepted: true,
      rejected: true,
      not_pursuing: true,
      watch_next_cycle: true,
      completed: true
    };

    var cleaned = {};
    Object.keys(entries).forEach(function (cycleId) {
      var entry = entries[cycleId];
      if (!isNonEmptyString(cycleId) || !isObject(entry)) {
        errors.push(label + ': invalid entry for ' + cycleId);
        return;
      }
      if (entry.status !== undefined && !validStatuses[entry.status]) {
        errors.push(label + ': invalid status for ' + cycleId);
      }
      if (entry.favorite !== undefined && typeof entry.favorite !== 'boolean') {
        errors.push(label + ': favorite must be a boolean for ' + cycleId);
      }
      ['note', 'next_action', 'reminder_on'].forEach(function (key) {
        if (entry[key] !== undefined && typeof entry[key] !== 'string') {
          errors.push(label + ': ' + key + ' must be a string for ' + cycleId);
        }
      });
      if (entry.updated_at !== undefined && entry.updated_at !== null && typeof entry.updated_at !== 'string') {
        errors.push(label + ': updated_at must be a string or null for ' + cycleId);
      }
      if (entry.reminder_on !== undefined && entry.reminder_on !== '' && !validDate(entry.reminder_on)) {
        errors.push(label + ': reminder_on must be YYYY-MM-DD for ' + cycleId);
      }
      cleaned[cycleId] = {
        status: validStatuses[entry.status] ? entry.status : 'not_started',
        note: typeof entry.note === 'string' ? entry.note : '',
        favorite: Boolean(entry.favorite),
        next_action: typeof entry.next_action === 'string' ? entry.next_action : '',
        reminder_on: typeof entry.reminder_on === 'string' ? entry.reminder_on : '',
        updated_at: typeof entry.updated_at === 'string' ? entry.updated_at : null
      };
    });

    if (errors.length) return { ok: false, errors: errors, personal: null };
    return { ok: true, errors: [], personal: cleaned };
  }

  /**
   * Validate the browser's stored personal map. A malformed or arbitrary object
   * is rejected instead of being silently treated as an empty tracker.
   */
  function validatePersonalStore(payload) {
    if (!isObject(payload)) {
      return { ok: false, errors: ['tracker store: expected an object'], personal: null };
    }
    if (Array.isArray(payload.records) || payload.kind === 'snapshot' || payload.kind === 'incremental') {
      return {
        ok: false,
        errors: ['tracker store: research data is not a tracker store'],
        personal: null
      };
    }
    return cleanPersonalEntries(payload, 'tracker store');
  }

  /**
   * Validate and clean a personal tracker backup. The format is intentionally
   * separate from research data: {kind: "personal_backup", personal: {...}}.
   */
  function validatePersonalBackup(payload) {
    var errors = [];
    if (!isObject(payload)) {
      return { ok: false, errors: ['tracker backup: expected an object'], personal: null };
    }
    if (payload.kind !== 'personal_backup') {
      errors.push("tracker backup: expected kind 'personal_backup'");
    }
    if (Array.isArray(payload.records)) {
      errors.push('tracker backup: this is a research dataset, not a tracker backup');
    }
    if (!isObject(payload.personal)) {
      errors.push('tracker backup: expected a personal object');
    }
    if (payload.schema_version !== undefined && payload.schema_version !== '1.0') {
      errors.push("tracker backup: expected schema_version '1.0'");
    }
    if (payload.exported_at !== undefined && !validTimestamp(payload.exported_at)) {
      errors.push('tracker backup: exported_at must be an ISO-8601 UTC timestamp');
    }
    if (errors.length) return { ok: false, errors: errors, personal: null };

    return cleanPersonalEntries(payload.personal, 'tracker backup');
  }

  function isTrackedEntry(entry) {
    if (!entry || typeof entry !== 'object') return false;
    return Boolean(
      entry.favorite ||
        (entry.status && entry.status !== 'not_started') ||
        entry.note ||
        entry.next_action ||
        entry.reminder_on
    );
  }

  function verificationInfo(record) {
    var verification = (record && record.verification) || {};
    var status = verification.status;
    if (status === 'verified') {
      return {
        status: status,
        label: 'Verified',
        text:
          'Verified' +
          (verification.last_verified ? ' on ' + verification.last_verified : '') +
          ' — re-check details on the official site.'
      };
    }
    if (status === 'stale') {
      return {
        status: status,
        label: 'Stale',
        text:
          'Stale' +
          (verification.last_verified ? ' (last verified ' + verification.last_verified + ')' : '') +
          ' — re-check before applying.'
      };
    }
    if (status === 'reported') {
      return {
        status: status,
        label: 'Reported',
        text: 'Reported — independent verification pending; confirm details on the official site.'
      };
    }
    return {
      status: status || 'unknown',
      label: 'Unverified',
      text: 'Unverified — no source reviewed; confirm details on the official site.'
    };
  }

  function safeUrl(raw, base) {
    if (!raw || typeof raw !== 'string') return null;
    // Only absolute http(s) URLs may become links. This mirrors the server-side
    // `safe_url` filter and refuses protocol-relative or relative input even if
    // a record ever slipped past validation.
    if (!/^https?:\/\//i.test(raw)) return null;
    try {
      var url = new URL(raw);
      if (url.protocol === 'http:' || url.protocol === 'https:') return url.href;
      return null;
    } catch (error) {
      return null;
    }
  }

  return {
    SCHEMA_VERSION: SCHEMA_VERSION,
    ENUMS: ENUMS,
    RECORD_KEYS: RECORD_KEYS,
    FORBIDDEN_KEYS: FORBIDDEN_KEYS,
    MergeError: MergeError,
    validateDataset: validateDataset,
    validatePersonalBackup: validatePersonalBackup,
    validatePersonalStore: validatePersonalStore,
    mergeDatasets: mergeDatasets,
    deepEqual: deepEqual,
    isTrackedEntry: isTrackedEntry,
    verificationInfo: verificationInfo,
    safeUrl: safeUrl
  };
});
