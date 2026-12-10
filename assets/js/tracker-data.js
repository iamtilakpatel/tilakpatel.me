/**
 * Student Resources Hub — unified personal tracker and backup rules.
 *
 * Pure functions only: no DOM, no storage, no network. The page owns writing to
 * localStorage; this module owns what is allowed to be written.
 *
 * Two independent personal stores are read, never merged:
 *   tpr.resources.v1.personal              engineering tracker (v1 format)
 *   tpr.resources.v1.scholarships.tracker  scholarship tracker
 *
 * The module maps the two status vocabularies into a shared *presentation* group
 * (saved, active, submitted, decided, inactive) without changing either enum.
 * Identifiers are namespaced (`engineering:<cycle_id>`, `scholarships:<cycle_id>`)
 * so a shared cycle_id can never collide.
 *
 * Backup format v2:
 *   {kind: "personal_backup", schema_version: "2.0", exported_at,
 *    personal: {...}, scholarships: {...}, profile?: {...}}
 *
 * v1 ({kind: "personal_backup", schema_version: "1.0", personal: {...}}) is still
 * accepted and restored into the engineering key unchanged in shape.
 */
(function () {
  "use strict";

  var ENGINEERING_STORE = "tpr.resources.v1.personal";
  var SCHOLARSHIP_STORE = "tpr.resources.v1.scholarships.tracker";
  var PROFILE_STORE = "tpr.resources.v1.scholarships.profile";
  var DATASET_CACHE = "tpr.resources.v1.datasetCache";

  var MODULES = ["engineering", "scholarships"];

  var ENGINEERING_STATUSES = [
    { id: "not_started", label: "Not started", group: "saved" },
    { id: "interested", label: "Interested", group: "active" },
    { id: "preparing", label: "Preparing", group: "active" },
    { id: "applied", label: "Applied", group: "submitted" },
    { id: "interview", label: "Interview", group: "submitted" },
    { id: "waitlisted", label: "Waitlisted", group: "submitted" },
    { id: "accepted", label: "Accepted", group: "decided" },
    { id: "rejected", label: "Rejected", group: "decided" },
    { id: "not_pursuing", label: "Not pursuing", group: "inactive" },
    { id: "watch_next_cycle", label: "Watch next cycle", group: "inactive" },
    { id: "completed", label: "Completed", group: "decided" }
  ];

  var SCHOLARSHIP_STATUSES = [
    { id: "bookmarked", label: "Bookmarked", group: "saved" },
    { id: "interested", label: "Interested", group: "active" },
    { id: "preparing", label: "Preparing", group: "active" },
    { id: "applied", label: "Applied", group: "submitted" },
    { id: "interview", label: "Interview", group: "submitted" },
    { id: "finalist", label: "Finalist", group: "submitted" },
    { id: "awarded", label: "Awarded", group: "decided" },
    { id: "not_selected", label: "Not selected", group: "decided" },
    { id: "not_pursuing", label: "Not pursuing", group: "inactive" },
    { id: "watch_next_cycle", label: "Watch next cycle", group: "inactive" }
  ];

  var STATUS_BY_MODULE = {
    engineering: ENGINEERING_STATUSES,
    scholarships: SCHOLARSHIP_STATUSES
  };

  // Documented in the page and checkpoint: exactly these statuses count as an
  // application already submitted. Advertised awards are never counted at all.
  var SUBMITTED_STATUSES = {
    engineering: ["applied", "interview", "waitlisted", "accepted", "rejected", "completed"],
    scholarships: ["applied", "interview", "finalist", "awarded", "not_selected"]
  };

  // Deadlines on records already submitted or closed are not "upcoming" actions.
  var UPCOMING_GROUPS = ["saved", "active"];

  var GROUP_LABELS = {
    saved: "Saved",
    active: "In progress",
    submitted: "Submitted",
    decided: "Decision",
    inactive: "Inactive"
  };

  var ID_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;
  var ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
  var ISO_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;
  // Built without an object literal: a `__proto__` literal key sets the object's
  // prototype instead of creating a property, which would silently miss the
  // most important pollution vector.
  var DANGEROUS_KEYS = Object.create(null);
  ["__proto__", "prototype", "constructor"].forEach(function (key) {
    DANGEROUS_KEYS[key] = true;
  });
  var MAX_ENTRIES = 2000;
  var MAX_NOTE = 4000;
  var MAX_ACTION = 500;
  var MAX_AMOUNT = 10000000;
  // One limit for exporting AND importing. Measured as UTF-8 bytes of the file
  // the page writes, so a backup that is offered is one that can be restored.
  var MAX_BACKUP_BYTES = 2000000;

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function isPlainObject(value) {
    if (!isObject(value)) return false;
    var proto = Object.getPrototypeOf(value);
    return proto === Object.prototype || proto === null;
  }

  function hasDangerousKeys(value, depth) {
    if (depth > 8) return true;
    if (Array.isArray(value)) {
      return value.some(function (item) {
        return hasDangerousKeys(item, depth + 1);
      });
    }
    if (!isObject(value)) return false;
    var keys = Object.getOwnPropertyNames(value);
    return keys.some(function (key) {
      if (DANGEROUS_KEYS[key] === true) return true;
      return hasDangerousKeys(value[key], depth + 1);
    });
  }

  function validId(id) {
    return typeof id === "string" && id.length > 0 && id.length <= 120 && ID_PATTERN.test(id) && !DANGEROUS_KEYS[id];
  }

  function validDate(value) {
    if (typeof value !== "string" || !ISO_DATE.test(value)) return false;
    var parsed = new Date(value + "T00:00:00Z");
    return !isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
  }

  function validTimestamp(value) {
    return typeof value === "string" && ISO_TIMESTAMP.test(value) && !isNaN(Date.parse(value));
  }

  function utf8ByteLength(text) {
    var value = String(text);
    var bytes = 0;
    for (var i = 0; i < value.length; i += 1) {
      var code = value.charCodeAt(i);
      if (code < 0x80) bytes += 1;
      else if (code < 0x800) bytes += 2;
      else if (code >= 0xd800 && code <= 0xdbff) {
        bytes += 4;
        i += 1;
      } else bytes += 3;
    }
    return bytes;
  }

  /** Bytes of the exact file an export writes (indented, UTF-8). */
  function backupByteSize(payload) {
    return utf8ByteLength(JSON.stringify(payload, null, 2));
  }

  function statusFor(module, id) {
    var list = STATUS_BY_MODULE[module] || [];
    for (var i = 0; i < list.length; i += 1) {
      if (list[i].id === id) return list[i];
    }
    return null;
  }

  function statusGroup(module, status) {
    var found = statusFor(module, status);
    return found ? found.group : "saved";
  }

  function statusLabel(module, status) {
    var found = statusFor(module, status);
    return found ? found.label : "Saved";
  }

  /* ── entry normalisation ───────────────────────────────────────────────── */

  function normalizeEngineering(value, options) {
    var strict = options && options.strict;
    var errors = [];
    var cleaned = {};
    if (!isObject(value)) {
      return { ok: false, errors: ["engineering tracker: expected an object"], entries: {} };
    }
    var ids = Object.keys(value);
    if (ids.length > MAX_ENTRIES) {
      return { ok: false, errors: ["engineering tracker: too many records"], entries: {} };
    }
    ids.forEach(function (id) {
      var entry = value[id];
      if (!validId(id)) {
        errors.push("engineering tracker: invalid record identifier");
        return;
      }
      if (!isObject(entry)) {
        errors.push("engineering tracker: invalid entry for " + id);
        return;
      }
      var allowed = { status: 1, note: 1, favorite: 1, next_action: 1, reminder_on: 1, updated_at: 1 };
      Object.keys(entry).forEach(function (key) {
        if (!allowed[key]) errors.push("engineering tracker: unexpected field '" + key + "' for " + id);
      });
      var status = entry.status === undefined ? "not_started" : entry.status;
      if (!statusFor("engineering", status)) errors.push("engineering tracker: invalid status for " + id);
      if (entry.favorite !== undefined && typeof entry.favorite !== "boolean") {
        errors.push("engineering tracker: favorite must be a boolean for " + id);
      }
      ["note", "next_action", "reminder_on"].forEach(function (key) {
        if (entry[key] !== undefined && typeof entry[key] !== "string") {
          errors.push("engineering tracker: " + key + " must be text for " + id);
        }
      });
      if (entry.reminder_on !== undefined && entry.reminder_on !== "" && !validDate(entry.reminder_on)) {
        errors.push("engineering tracker: reminder_on must be YYYY-MM-DD for " + id);
      }
      if (entry.updated_at !== undefined && entry.updated_at !== null && !validTimestamp(entry.updated_at)) {
        errors.push("engineering tracker: updated_at must be an ISO timestamp for " + id);
      }
      if (typeof entry.note === "string" && entry.note.length > MAX_NOTE) {
        errors.push("engineering tracker: note is too long for " + id);
      }
      if (typeof entry.next_action === "string" && entry.next_action.length > MAX_ACTION) {
        errors.push("engineering tracker: next action is too long for " + id);
      }
      cleaned[id] = {
        status: statusFor("engineering", status) ? status : "not_started",
        note: typeof entry.note === "string" ? entry.note : "",
        favorite: entry.favorite === true,
        next_action: typeof entry.next_action === "string" ? entry.next_action : "",
        reminder_on: typeof entry.reminder_on === "string" ? entry.reminder_on : "",
        updated_at: typeof entry.updated_at === "string" ? entry.updated_at : null
      };
    });
    if (strict && errors.length) return { ok: false, errors: errors, entries: {} };
    return { ok: true, errors: errors, entries: cleaned };
  }

  function normalizeScholarships(value, options) {
    var strict = options && options.strict;
    var errors = [];
    var cleaned = {};
    if (!isObject(value)) {
      return { ok: false, errors: ["scholarship tracker: expected an object"], entries: {} };
    }
    var ids = Object.keys(value);
    if (ids.length > MAX_ENTRIES) {
      return { ok: false, errors: ["scholarship tracker: too many records"], entries: {} };
    }
    ids.forEach(function (id) {
      var entry = value[id];
      if (!validId(id)) {
        errors.push("scholarship tracker: invalid record identifier");
        return;
      }
      if (!isObject(entry)) {
        errors.push("scholarship tracker: invalid entry for " + id);
        return;
      }
      var allowed = { status: 1, notes: 1, nextAction: 1, reminder: 1, received: 1, currency: 1, updatedAt: 1 };
      Object.keys(entry).forEach(function (key) {
        if (!allowed[key]) errors.push("scholarship tracker: unexpected field '" + key + "' for " + id);
      });
      var status = entry.status === undefined ? "bookmarked" : entry.status;
      if (!statusFor("scholarships", status)) errors.push("scholarship tracker: invalid status for " + id);
      ["notes", "nextAction", "reminder"].forEach(function (key) {
        if (entry[key] !== undefined && typeof entry[key] !== "string") {
          errors.push("scholarship tracker: " + key + " must be text for " + id);
        }
      });
      if (entry.reminder !== undefined && entry.reminder !== "" && !validDate(entry.reminder)) {
        errors.push("scholarship tracker: reminder must be YYYY-MM-DD for " + id);
      }
      if (entry.received !== undefined && entry.received !== null) {
        if (typeof entry.received !== "number" || !isFinite(entry.received) || entry.received < 0 || entry.received > MAX_AMOUNT) {
          errors.push("scholarship tracker: invalid award amount for " + id);
        }
      }
      if (entry.currency !== undefined && entry.currency !== "" && !/^[A-Z]{3}$/.test(entry.currency)) {
        errors.push("scholarship tracker: invalid currency for " + id);
      }
      if (entry.updatedAt !== undefined && entry.updatedAt !== null && !validTimestamp(entry.updatedAt)) {
        errors.push("scholarship tracker: updatedAt must be an ISO timestamp for " + id);
      }
      if (typeof entry.notes === "string" && entry.notes.length > MAX_NOTE) {
        errors.push("scholarship tracker: notes are too long for " + id);
      }
      if (typeof entry.nextAction === "string" && entry.nextAction.length > MAX_ACTION) {
        errors.push("scholarship tracker: next action is too long for " + id);
      }
      cleaned[id] = {
        status: statusFor("scholarships", status) ? status : "bookmarked",
        notes: typeof entry.notes === "string" ? entry.notes : "",
        nextAction: typeof entry.nextAction === "string" ? entry.nextAction : "",
        reminder: typeof entry.reminder === "string" ? entry.reminder : "",
        received: typeof entry.received === "number" && isFinite(entry.received) ? entry.received : null,
        currency: typeof entry.currency === "string" ? entry.currency : "",
        updatedAt: typeof entry.updatedAt === "string" ? entry.updatedAt : null
      };
    });
    if (strict && errors.length) return { ok: false, errors: errors, entries: {} };
    return { ok: true, errors: errors, entries: cleaned };
  }

  function normalizeProfile(value) {
    if (!isObject(value)) return null;
    var clean = {};
    if (typeof value.age === "number" && value.age >= 10 && value.age <= 30) clean.age = Math.round(value.age);
    if (typeof value.grade === "number" && value.grade >= 9 && value.grade <= 13) clean.grade = Math.round(value.grade);
    if (typeof value.graduationYear === "number" && value.graduationYear >= 2000 && value.graduationYear <= 2100) {
      clean.graduationYear = Math.round(value.graduationYear);
    }
    if (typeof value.state === "string" && value.state.length <= 40) clean.state = value.state;
    if (typeof value.gpa === "number" && value.gpa >= 0 && value.gpa <= 100) clean.gpa = value.gpa;
    if ([4, 4.33, 5, 100].indexOf(value.gpaScale) !== -1) clean.gpaScale = value.gpaScale;
    if (Array.isArray(value.interests)) {
      clean.interests = value.interests
        .filter(function (item) {
          return typeof item === "string" && item.length > 0 && item.length <= 40;
        })
        .slice(0, 10);
    }
    return Object.keys(clean).length ? clean : null;
  }

  /* ── backup parsing ────────────────────────────────────────────────────── */

  var ENVELOPE_KEYS = {
    kind: 1,
    schema_version: 1,
    exported_at: 1,
    personal: 1,
    scholarships: 1,
    profile: 1
  };

  function parseBackup(payload, options) {
    var errors = [];
    var maxBytes = (options && options.maxBytes) || 2000000;
    if (!isObject(payload)) {
      return { ok: false, errors: ["Backup: expected a JSON object"], engineering: {}, scholarships: {}, profile: null };
    }
    if (hasDangerousKeys(payload, 0)) {
      return { ok: false, errors: ["Backup: dangerous object keys are not allowed"], engineering: {}, scholarships: {}, profile: null };
    }
    Object.keys(payload).forEach(function (key) {
      if (!ENVELOPE_KEYS[key]) errors.push("Backup: unexpected field '" + key + "'");
    });
    if (payload.kind !== "personal_backup") {
      errors.push("Backup: expected kind 'personal_backup'");
    }
    if (Array.isArray(payload.records) || payload.kind === "snapshot" || payload.kind === "incremental") {
      errors.push("Backup: research data cannot be restored as a personal backup");
    }
    if (payload.schema_version !== "1.0" && payload.schema_version !== "2.0") {
      errors.push("Backup: unknown schema version");
    }
    if (!validTimestamp(payload.exported_at)) {
      errors.push("Backup: exported_at must be an ISO-8601 UTC timestamp");
    }
    if (payload.schema_version === "1.0" && (payload.scholarships !== undefined || payload.profile !== undefined)) {
      errors.push("Backup: v1 backups only contain engineering tracker data");
    }
    if (payload.schema_version === "2.0" && (!isObject(payload.personal) || !isObject(payload.scholarships))) {
      errors.push("Backup: v2 backups require personal and scholarships objects");
    }
    if (payload.personal !== undefined && !isObject(payload.personal)) {
      errors.push("Backup: personal must be an object");
    }
    if (payload.profile !== undefined && !isObject(payload.profile)) {
      errors.push("Backup: profile must be an object");
    }
    if (isObject(payload.profile)) {
      var profileKeys = {
        age: 1,
        grade: 1,
        graduationYear: 1,
        state: 1,
        gpa: 1,
        gpaScale: 1,
        interests: 1
      };
      Object.keys(payload.profile).forEach(function (key) {
        if (!profileKeys[key]) errors.push("Backup: unexpected profile field '" + key + "'");
      });
      if (payload.profile.age !== undefined && (!Number.isInteger(payload.profile.age) || payload.profile.age < 10 || payload.profile.age > 30)) {
        errors.push("Backup: profile age is invalid");
      }
      if (payload.profile.grade !== undefined && (!Number.isInteger(payload.profile.grade) || payload.profile.grade < 9 || payload.profile.grade > 13)) {
        errors.push("Backup: profile grade is invalid");
      }
      if (payload.profile.graduationYear !== undefined && (!Number.isInteger(payload.profile.graduationYear) || payload.profile.graduationYear < 2000 || payload.profile.graduationYear > 2100)) {
        errors.push("Backup: profile graduationYear is invalid");
      }
      if (payload.profile.state !== undefined && (typeof payload.profile.state !== "string" || payload.profile.state.length > 40)) {
        errors.push("Backup: profile state is invalid");
      }
      if (payload.profile.gpa !== undefined && (typeof payload.profile.gpa !== "number" || payload.profile.gpa < 0 || payload.profile.gpa > 100)) {
        errors.push("Backup: profile gpa is invalid");
      }
      if (payload.profile.gpaScale !== undefined && [4, 4.33, 5, 100].indexOf(payload.profile.gpaScale) === -1) {
        errors.push("Backup: profile gpaScale is invalid");
      }
      if (payload.profile.interests !== undefined && (!Array.isArray(payload.profile.interests) || payload.profile.interests.length > 10 || payload.profile.interests.some(function (item) {
        return typeof item !== "string" || !item || item.length > 40;
      }))) {
        errors.push("Backup: profile interests are invalid");
      }
    }
    if (payload.profile !== undefined || payload.personal !== undefined || payload.scholarships !== undefined) {
      var approx = 0;
      try {
        approx = backupByteSize(payload);
      } catch (error) {
        approx = maxBytes + 1;
      }
      if (approx > maxBytes) errors.push("Backup: file is too large");
    }
    if (errors.length) {
      return { ok: false, errors: errors, engineering: {}, scholarships: {}, profile: null };
    }

    var engineering = normalizeEngineering(payload.personal || {}, { strict: true });
    var scholarships = payload.schema_version === "2.0"
      ? normalizeScholarships(payload.scholarships || {}, { strict: true })
      : { ok: true, errors: [], entries: {} };
    var combined = engineering.errors.concat(scholarships.errors);
    if (combined.length) {
      return { ok: false, errors: combined, engineering: {}, scholarships: {}, profile: null };
    }
    return {
      ok: true,
      errors: [],
      version: payload.schema_version,
      exportedAt: payload.exported_at,
      engineering: engineering.entries,
      scholarships: scholarships.entries,
      profile: normalizeProfile(payload.profile)
    };
  }

  function exportBackup(options) {
    var source = options || {};
    var payload = {
      kind: "personal_backup",
      schema_version: "2.0",
      exported_at: source.exportedAt || new Date().toISOString(),
      personal: normalizeEngineering(source.engineering || {}, { strict: true }).entries,
      scholarships: normalizeScholarships(source.scholarships || {}, { strict: true }).entries
    };
    if (source.includeProfile && source.profile) {
      var profile = normalizeProfile(source.profile);
      if (profile) payload.profile = profile;
    }
    return payload;
  }

  /* ── restore planning ──────────────────────────────────────────────────── */

  function fieldNames(module) {
    return module === "engineering"
      ? ["status", "note", "favorite", "next_action", "reminder_on"]
      : ["status", "notes", "nextAction", "reminder", "received", "currency"];
  }

  function equalEntry(module, a, b) {
    if (!a || !b) return false;
    return fieldNames(module).every(function (field) {
      return JSON.stringify(a[field] === undefined ? null : a[field]) ===
        JSON.stringify(b[field] === undefined ? null : b[field]);
    });
  }

  function timestampOf(module, entry) {
    if (!entry) return null;
    var value = module === "engineering" ? entry.updated_at : entry.updatedAt;
    return validTimestamp(value) ? Date.parse(value) : null;
  }

  // Text/date fields per module, plus the non-text values that are still the
  // visitor's own data. Used only to detect a would-be data loss.
  var PERSONAL_TEXT_FIELDS = {
    engineering: ["note", "next_action", "reminder_on"],
    scholarships: ["notes", "nextAction", "reminder"]
  };

  function hasContent(value) {
    if (typeof value === "string") return value.trim().length > 0;
    if (typeof value === "number") return value > 0;
    return value === true;
  }

  /** Fields the kept copy would lose that the discarded copy still holds. */
  function lostFields(module, kept, dropped) {
    var fields = [];
    if (!kept || !dropped) return fields;
    (PERSONAL_TEXT_FIELDS[module] || []).forEach(function (field) {
      if (hasContent(dropped[field]) && !hasContent(kept[field])) fields.push(field);
    });
    if (module === "engineering" && dropped.favorite === true && kept.favorite !== true) {
      fields.push("favorite");
    }
    if (module === "scholarships") {
      if (hasContent(dropped.received) && !hasContent(kept.received)) fields.push("received");
      if (hasContent(dropped.received) && hasContent(dropped.currency) && !hasContent(kept.currency)) {
        fields.push("currency");
      }
    }
    return fields;
  }

  /**
   * Apply one field edit to the freshest stored record.
   *
   * A second tab may have written this record (or added it) since this page
   * loaded. Overwriting the whole map with stale memory would silently discard
   * that write, so the edit is applied to the stored entry instead and the
   * caller is told the record moved. Nothing is ever deleted.
   */
  function applyEntryEdit(options) {
    var source = options || {};
    var patch = source.patch || {};
    var timestampField = source.timestampField;
    if (!timestampField) return { ok: false, stale: false, entry: null, applied: [] };
    var memory = source.memory || null;
    var stored = source.stored || null;
    var stale = JSON.stringify(stored) !== JSON.stringify(memory);
    var base = stale ? stored : memory;
    var entry = {};
    if (base && isObject(base)) {
      Object.keys(base).forEach(function (key) {
        entry[key] = base[key];
      });
    }
    if (!base && source.defaults) {
      Object.keys(source.defaults).forEach(function (key) {
        entry[key] = source.defaults[key];
      });
    }
    var applied = [];
    Object.keys(patch).forEach(function (key) {
      if (DANGEROUS_KEYS[key] === true) return;
      entry[key] = patch[key];
      applied.push(key);
    });
    entry[timestampField] = source.now || null;
    return { ok: true, stale: stale, entry: entry, applied: applied };
  }

  function planRestore(options) {
    var current = options.current || {};
    var incoming = options.incoming || {};
    var modules = options.modules && options.modules.length ? options.modules.slice() : MODULES.slice();
    var mode = options.mode === "replace" ? "replace" : "merge";
    var resolutions = options.resolutions || {};
    var states = {
      engineering: current.engineering || {},
      scholarships: current.scholarships || {},
      profile: current.profile || null
    };
    var summary = { added: 0, updated: 0, unchanged: 0, kept: 0, conflicts: 0 };
    var conflicts = [];
    var pending = [];

    modules.forEach(function (module) {
      if (module !== "engineering" && module !== "scholarships") return;
      var source = incoming[module] || {};
      if (mode === "replace") {
        states[module] = source;
        summary.updated += Object.keys(source).length;
        return;
      }
      Object.keys(source).forEach(function (id) {
        var next = source[id];
        var existing = states[module][id];
        if (!existing) {
          states[module][id] = next;
          summary.added += 1;
          return;
        }
        if (equalEntry(module, existing, next)) {
          summary.unchanged += 1;
          return;
        }
        var nextTime = timestampOf(module, next);
        var existingTime = timestampOf(module, existing);
        var reason = "unverifiable-timestamp";
        var lossy = [];
        var winner = null;
        if (nextTime !== null && existingTime !== null) {
          if (nextTime === existingTime) reason = "equal-timestamp";
          else winner = nextTime > existingTime ? "incoming" : "current";
        }
        if (winner === "incoming") {
          lossy = lostFields(module, next, existing);
          if (!lossy.length) {
            states[module][id] = next;
            summary.updated += 1;
            return;
          }
          reason = "would-erase";
        } else if (winner === "current") {
          lossy = lostFields(module, existing, next);
          if (!lossy.length) {
            summary.kept += 1;
            return;
          }
          reason = "would-ignore";
        }
        // Either freshness cannot settle this record (one timestamp is missing or
        // not a timestamp at all), or the copy that would win lacks personal data
        // the other copy still holds. Both are ambiguous, so the choice is
        // explicit rather than silently overwriting or discarding anything.
        var key = module + ":" + id;
        var choice = resolutions[key];
        if (choice === "incoming") {
          states[module][id] = next;
          summary.updated += 1;
        } else if (choice === "current") {
          summary.kept += 1;
        } else {
          conflicts.push({
            key: key,
            module: module,
            id: id,
            current: existing,
            incoming: next,
            reason: reason,
            fields: lossy
          });
          pending.push(key);
        }
      });
    });

    if (modules.indexOf("profile") !== -1 && incoming.profile) {
      if (mode === "replace") {
        states.profile = incoming.profile;
      } else if (!states.profile) {
        states.profile = incoming.profile;
        summary.added += 1;
      } else if (JSON.stringify(normalizeProfile(states.profile)) === JSON.stringify(normalizeProfile(incoming.profile))) {
        summary.unchanged += 1;
      } else {
        var profileKey = "profile:profile";
        var profileChoice = resolutions[profileKey];
        if (profileChoice === "incoming") states.profile = incoming.profile;
        else if (profileChoice === "current") summary.kept += 1;
        else {
          conflicts.push({ key: profileKey, module: "profile", id: "profile", current: states.profile, incoming: incoming.profile, reason: "profile-differs", fields: [] });
          pending.push(profileKey);
        }
      }
    }

    summary.conflicts = conflicts.length;
    return {
      ok: pending.length === 0,
      mode: mode,
      modules: modules,
      states: states,
      summary: summary,
      conflicts: conflicts,
      pending: pending
    };
  }

  /* ── combined view models ──────────────────────────────────────────────── */

  function recordMap(records) {
    var map = {};
    (Array.isArray(records) ? records : []).forEach(function (record) {
      if (record && typeof record.cycle_id === "string") map[record.cycle_id] = record;
    });
    return map;
  }

  function buildItems(input) {
    var engineering = input.engineering || {};
    var scholarships = input.scholarships || {};
    var engineeringRecords = recordMap(input.engineeringRecords);
    var scholarshipRecords = recordMap(input.scholarshipRecords);
    var items = [];

    Object.keys(engineering).forEach(function (id) {
      var entry = engineering[id];
      var record = engineeringRecords[id] || null;
      if (!isTrackedEngineering(entry)) return;
      items.push(itemFor("engineering", id, entry, record));
    });
    Object.keys(scholarships).forEach(function (id) {
      var entry = scholarships[id];
      var record = scholarshipRecords[id] || null;
      items.push(itemFor("scholarships", id, entry, record));
    });
    return items;
  }

  function isTrackedEngineering(entry) {
    return Boolean(
      entry.favorite ||
        (entry.status && entry.status !== "not_started") ||
        entry.note ||
        entry.next_action ||
        entry.reminder_on
    );
  }

  function itemFor(module, id, entry, record) {
    var isScholarship = module === "scholarships";
    var status = entry.status || (isScholarship ? "bookmarked" : "not_started");
    var group = statusGroup(module, status);
    var deadline = null;
    if (record) {
      if (isScholarship) {
        var deadlinePart = windowDeadline(record);
        deadline = deadlinePart ? deadlinePart.date : null;
      } else if (record.dates && validDate(record.dates.deadline)) {
        deadline = record.dates.deadline;
      }
    }
    return {
      key: module + ":" + id,
      module: module,
      id: id,
      title: record ? record.title : isScholarship ? "Saved scholarship (public record unavailable)" : "Saved opportunity (public record unavailable)",
      organization: record ? record.organization : "Record not available in this browser's published data",
      orphan: !record,
      status: status,
      statusLabel: statusLabel(module, status),
      statusGroup: group,
      note: isScholarship ? entry.notes || "" : entry.note || "",
      nextAction: isScholarship ? entry.nextAction || "" : entry.next_action || "",
      reminder: isScholarship ? entry.reminder || "" : entry.reminder_on || "",
      updatedAt: isScholarship ? entry.updatedAt || null : entry.updated_at || null,
      deadline: deadline,
      discoveryUrl: isScholarship ? "/resources/scholarships/" : "/resources/",
      officialUrl: record ? record.official_url || null : null,
      applicationUrl: record ? record.application_url || null : null,
      received: isScholarship && typeof entry.received === "number"
        ? { amount: entry.received, currency: entry.currency || (record && record.award ? record.award.currency || "" : "") }
        : null
    };
  }

  /** A scholarship deadline is only useful when the application is still open. */
  function windowDeadline(record) {
    var app = record.application || {};
    if (app.rolling) return null;
    var candidates = [];
    if (validDate(app.deadline)) candidates.push({ date: app.deadline, time: app.deadline_time, timezone: app.deadline_timezone });
    (app.rounds || []).forEach(function (round) {
      if (round && validDate(round.deadline)) {
        candidates.push({ date: round.deadline, time: round.deadline_time, timezone: round.deadline_timezone || app.deadline_timezone });
      }
    });
    candidates.sort(function (a, b) {
      return a.date.localeCompare(b.date);
    });
    return candidates[0] || null;
  }

  /* ── filtering, sorting, metrics ───────────────────────────────────────── */

  function todayISO(now) {
    var date = now ? new Date(now) : new Date();
    if (isNaN(date.getTime())) date = new Date();
    return date.toISOString().slice(0, 10);
  }

  function daysBetween(fromISO, toISO) {
    return Math.round((Date.parse(toISO + "T00:00:00Z") - Date.parse(fromISO + "T00:00:00Z")) / 86400000);
  }

  function filterItems(items, filters, now) {
    var options = filters || {};
    var today = todayISO(now);
    var needle = String(options.search || "").trim().toLowerCase();
    return items.filter(function (item) {
      if (options.module && options.module !== "all" && item.module !== options.module) return false;
      if (options.statusGroup && options.statusGroup !== "all" && item.statusGroup !== options.statusGroup) return false;
      if (needle) {
        var text = [item.title, item.organization, item.note, item.nextAction, item.statusLabel].join(" ").toLowerCase();
        if (text.indexOf(needle) === -1) return false;
      }
      if (options.deadline && options.deadline !== "all") {
        if (options.deadline === "none") return !item.deadline;
        if (options.deadline === "past") return Boolean(item.deadline && item.deadline < today);
        if (!item.deadline || item.deadline < today) return false;
        var days = daysBetween(today, item.deadline);
        if (options.deadline === "30" && days > 30) return false;
        if (options.deadline === "90" && days > 90) return false;
      }
      if (options.reminder && options.reminder !== "all") {
        if (options.reminder === "set" && !item.reminder) return false;
        if (options.reminder === "due" && (!item.reminder || item.reminder > today)) return false;
      }
      return true;
    });
  }

  function sortItems(items, mode) {
    var copy = items.slice();
    function byTitle(a, b) {
      return String(a.title).localeCompare(String(b.title));
    }
    if (mode === "deadline") {
      copy.sort(function (a, b) {
        var today = todayISO();
        var aFuture = a.deadline && a.deadline >= today;
        var bFuture = b.deadline && b.deadline >= today;
        if (aFuture && bFuture) return a.deadline.localeCompare(b.deadline) || byTitle(a, b);
        if (aFuture) return -1;
        if (bFuture) return 1;
        var aPast = Boolean(a.deadline);
        var bPast = Boolean(b.deadline);
        if (aPast && bPast) return b.deadline.localeCompare(a.deadline) || byTitle(a, b);
        if (aPast) return -1;
        if (bPast) return 1;
        return byTitle(a, b);
      });
      return copy;
    }
    if (mode === "updated") {
      copy.sort(function (a, b) {
        if (a.updatedAt && b.updatedAt) return String(b.updatedAt).localeCompare(String(a.updatedAt)) || byTitle(a, b);
        if (a.updatedAt) return -1;
        if (b.updatedAt) return 1;
        return byTitle(a, b);
      });
      return copy;
    }
    copy.sort(byTitle);
    return copy;
  }

  function metrics(items, now) {
    var today = todayISO(now);
    var result = {
      saved: items.length,
      upcoming: 0,
      submitted: 0,
      awards: {}
    };
    items.forEach(function (item) {
      if (item.deadline && item.deadline >= today && UPCOMING_GROUPS.indexOf(item.statusGroup) !== -1) {
        result.upcoming += 1;
      }
      if (SUBMITTED_STATUSES[item.module].indexOf(item.status) !== -1) {
        result.submitted += 1;
      }
      if (item.module === "scholarships" && item.received && item.received.amount > 0) {
        var currency = item.received.currency || "";
        result.awards[currency] = (result.awards[currency] || 0) + item.received.amount;
      }
    });
    return result;
  }

  function awardLines(awards) {
    return Object.keys(awards)
      .sort()
      .map(function (currency) {
        var amount = awards[currency];
        if (!currency) return amount.toLocaleString("en-US") + " (currency not stated)";
        try {
          return new Intl.NumberFormat("en-US", {
            style: "currency",
            currency: currency,
            maximumFractionDigits: 0
          }).format(amount);
        } catch (error) {
          return currency + " " + amount.toLocaleString("en-US");
        }
      });
  }

  function safeHttpUrl(value) {
    if (typeof value !== "string" || !/^https?:\/\/\S+$/i.test(value)) return null;
    try {
      var parsed = new URL(value);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
      return value;
    } catch (error) {
      return null;
    }
  }

  var root = typeof window !== "undefined" ? window : globalThis;

  root.TRK = {
    ENGINEERING_STORE: ENGINEERING_STORE,
    SCHOLARSHIP_STORE: SCHOLARSHIP_STORE,
    PROFILE_STORE: PROFILE_STORE,
    DATASET_CACHE: DATASET_CACHE,
    MODULES: MODULES,
    ENGINEERING_STATUSES: ENGINEERING_STATUSES,
    SCHOLARSHIP_STATUSES: SCHOLARSHIP_STATUSES,
    SUBMITTED_STATUSES: SUBMITTED_STATUSES,
    GROUP_LABELS: GROUP_LABELS,
    statusFor: statusFor,
    statusGroup: statusGroup,
    statusLabel: statusLabel,
    normalizeEngineering: normalizeEngineering,
    normalizeScholarships: normalizeScholarships,
    normalizeProfile: normalizeProfile,
    parseBackup: parseBackup,
    exportBackup: exportBackup,
    planRestore: planRestore,
    applyEntryEdit: applyEntryEdit,
    backupByteSize: backupByteSize,
    utf8ByteLength: utf8ByteLength,
    buildItems: buildItems,
    filterItems: filterItems,
    sortItems: sortItems,
    metrics: metrics,
    awardLines: awardLines,
    todayISO: todayISO,
    validDate: validDate,
    validTimestamp: validTimestamp,
    validId: validId,
    MAX_BACKUP_BYTES: MAX_BACKUP_BYTES,
    safeHttpUrl: safeHttpUrl
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = root.TRK;
  }
})();
