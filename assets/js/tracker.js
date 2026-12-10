/**
 * Student Resources Hub — unified tracker page.
 *
 * Reads the engineering tracker (tpr.resources.v1.personal) and the scholarship
 * tracker (tpr.resources.v1.scholarships.tracker) without merging them, shows a
 * combined view, writes each edit back to its own store in its own format, and
 * implements the personal backup v2 export/restore flow.
 *
 * No innerHTML, no network, no third-party code. A failed write is reported and
 * a failed multi-key restore is rolled back as far as the browser allows.
 */
(function () {
  "use strict";

  var TRK = window.TRK;
  if (!TRK) return;

  var CURRENCIES = ["USD", "EUR", "CAD", "GBP"];

  var FIELD_LABELS = {
    note: "notes",
    notes: "notes",
    next_action: "next action",
    nextAction: "next action",
    reminder_on: "reminder",
    reminder: "reminder",
    favorite: "saved flag",
    received: "recorded award",
    currency: "award currency"
  };

  var engineering = {};
  var scholarships = {};
  var profile = null;
  var engineeringRecords = [];
  var scholarshipRecords = [];
  var storageOk = true;
  var pendingImport = null;
  var currentPlan = null;
  var resolutions = {};
  var renderedConflicts = "";
  var els = {};

  /* ── storage ───────────────────────────────────────────────────────────── */

  function raw(key) {
    try {
      return localStorage.getItem(key);
    } catch (error) {
      storageOk = false;
      return null;
    }
  }

  function readJson(key) {
    var value = raw(key);
    if (!value) return null;
    try {
      return JSON.parse(value);
    } catch (error) {
      return null;
    }
  }

  function write(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (error) {
      storageOk = false;
      return false;
    }
  }

  function readStores() {
    engineering = TRK.normalizeEngineering(readJson(TRK.ENGINEERING_STORE) || {}, { strict: false }).entries;
    scholarships = TRK.normalizeScholarships(readJson(TRK.SCHOLARSHIP_STORE) || {}, { strict: false }).entries;
    profile = TRK.normalizeProfile(readJson(TRK.PROFILE_STORE));
  }

  function saveEngineering() {
    if (!write(TRK.ENGINEERING_STORE, engineering)) {
      message(els.listMessage, "This browser blocked saving, so the change is only kept in this tab.");
      return false;
    }
    return true;
  }

  function saveScholarships() {
    if (!write(TRK.SCHOLARSHIP_STORE, scholarships)) {
      message(els.listMessage, "This browser blocked saving, so the change is only kept in this tab.");
      return false;
    }
    return true;
  }

  /* ── datasets ──────────────────────────────────────────────────────────── */

  function embedded(id) {
    var node = document.getElementById(id);
    if (!node) return null;
    try {
      return JSON.parse(node.textContent || "null");
    } catch (error) {
      return null;
    }
  }

  function recordsOf(dataset) {
    return dataset && Array.isArray(dataset.records) ? dataset.records : [];
  }

  function loadDatasets() {
    var published = embedded("trk-engineering-dataset");
    var cached = readJson(TRK.DATASET_CACHE);
    // A locally merged copy is used only when it still looks like a dataset; a
    // malformed cache falls back to the copy published with this page.
    engineeringRecords = recordsOf(
      cached && cached.records && Array.isArray(cached.records) ? cached : published
    );
    scholarshipRecords = recordsOf(embedded("trk-scholarship-dataset"));
  }

  /* ── formatting ────────────────────────────────────────────────────────── */

  function message(node, text) {
    if (node) node.textContent = text;
  }

  function formatDate(iso) {
    if (!TRK.validDate(iso)) return "No published deadline";
    var date = new Date(iso + "T00:00:00Z");
    if (isNaN(date.getTime())) return iso;
    return date.toLocaleDateString("en-US", {
      year: "numeric",
      month: "short",
      day: "numeric",
      timeZone: "UTC"
    });
  }

  function formatUpdated(value) {
    if (!TRK.validTimestamp(value)) return "Not recorded";
    var date = new Date(value);
    if (isNaN(date.getTime())) return value;
    return date.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" });
  }

  function moduleLabel(module) {
    return module === "engineering" ? "Engineering" : "Scholarship";
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function field(label, control) {
    var wrap = el("div", "trk-field");
    var id = "trk-" + Math.random().toString(36).slice(2, 9);
    control.id = id;
    var labelNode = el("label", null, label);
    labelNode.setAttribute("for", id);
    wrap.appendChild(labelNode);
    wrap.appendChild(control);
    return wrap;
  }

  function link(url, text) {
    var href = TRK.safeHttpUrl(url);
    if (!href) return null;
    var anchor = el("a", null, text);
    anchor.href = href;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    return anchor;
  }

  /* ── item updates ──────────────────────────────────────────────────────── */

  function nowISO() {
    return new Date().toISOString();
  }

  function patchEngineering(id, patch) {
    return applyPatch("engineering", id, patch);
  }

  function patchScholarship(id, patch) {
    return applyPatch("scholarships", id, patch);
  }

  function readEntry(key, id) {
    var map = readJson(key);
    if (!map || typeof map !== "object") return null;
    var entry = map[id];
    return entry && typeof entry === "object" ? entry : null;
  }

  /**
   * Write one field edit without clobbering a newer write from another tab.
   *
   * The record is re-read from localStorage first. If it changed since this page
   * loaded (another tab edited or added it), the edit is applied to the stored
   * entry instead of to stale memory, and the whole map is re-read before it is
   * written back, so neither tab's other records are lost.
   */
  function applyPatch(module, id, patch) {
    var key = module === "engineering" ? TRK.ENGINEERING_STORE : TRK.SCHOLARSHIP_STORE;
    var memory = module === "engineering" ? engineering[id] : scholarships[id];
    var result = TRK.applyEntryEdit({
      stored: readEntry(key, id),
      memory: memory || null,
      patch: patch,
      defaults:
        module === "engineering"
          ? { status: "not_started", note: "", favorite: true, next_action: "", reminder_on: "", updated_at: null }
          : { status: "bookmarked", notes: "", nextAction: "", reminder: "", received: null, currency: "", updatedAt: null },
      timestampField: module === "engineering" ? "updated_at" : "updatedAt",
      now: nowISO()
    });
    if (!result.ok) {
      message(els.listMessage, "That record could not be updated.");
      return false;
    }
    var fresh =
      module === "engineering"
        ? TRK.normalizeEngineering(readJson(key) || {}, { strict: false }).entries
        : TRK.normalizeScholarships(readJson(key) || {}, { strict: false }).entries;
    fresh[id] = result.entry;
    if (module === "engineering") engineering = fresh;
    else scholarships = fresh;
    var saved = module === "engineering" ? saveEngineering() : saveScholarships();
    if (saved && result.stale) {
      message(
        els.listMessage,
        "This record was changed in another tab. Your edit was saved onto the latest version instead of overwriting it."
      );
    }
    render();
    return saved;
  }

  function patchItem(item, patch) {
    if (item.module === "engineering") patchEngineering(item.id, patch);
    else patchScholarship(item.id, patch);
  }

  /* ── rendering ─────────────────────────────────────────────────────────── */

  function filters() {
    return {
      search: els.search.value,
      module: els.module.value,
      statusGroup: els.status.value,
      deadline: els.deadline.value
    };
  }

  function render() {
    var items = TRK.buildItems({
      engineering: engineering,
      scholarships: scholarships,
      engineeringRecords: engineeringRecords,
      scholarshipRecords: scholarshipRecords
    });
    var filtered = TRK.sortItems(TRK.filterItems(items, filters()), els.sort.value);
    var totals = TRK.metrics(items);

    els.metricSaved.textContent = String(totals.saved);
    els.metricUpcoming.textContent = String(totals.upcoming);
    els.metricSubmitted.textContent = String(totals.submitted);
    els.metricAwards.textContent = TRK.awardLines(totals.awards).join(" · ") || "—";
    els.count.textContent = items.length === 0
      ? "0 saved items"
      : filtered.length + " of " + items.length + " saved item" + (items.length === 1 ? "" : "s");

    els.list.textContent = "";
    filtered.forEach(function (item) {
      els.list.appendChild(card(item));
    });

    renderEmpty(items, filtered);
  }

  function renderEmpty(items, filtered) {
    els.empty.textContent = "";
    if (items.length === 0) {
      els.empty.hidden = false;
      els.empty.appendChild(el("p", "trk-empty-title", "Nothing saved yet."));
      var copy = el("p");
      copy.appendChild(document.createTextNode("Save an opportunity on the "));
      var eng = el("a", null, "engineering opportunities hub");
      eng.href = "/resources/";
      copy.appendChild(eng);
      copy.appendChild(document.createTextNode(" or bookmark a scholarship on the "));
      var sch = el("a", null, "scholarships page");
      sch.href = "/resources/scholarships/";
      copy.appendChild(sch);
      copy.appendChild(document.createTextNode("."));
      els.empty.appendChild(copy);
      els.empty.appendChild(el("p", "trk-hint", "Everything here lives in this browser only."));
      return;
    }
    if (filtered.length === 0) {
      els.empty.hidden = false;
      els.empty.appendChild(el("p", "trk-empty-title", "No saved items match those filters."));
      els.empty.appendChild(el("p", null, "Try clearing the search or choosing a broader status."));
      return;
    }
    els.empty.hidden = true;
  }

  function card(item) {
    var node = el("article", "trk-card");
    node.setAttribute("data-key", item.key);

    var head = el("div", "trk-card-head");
    var info = el("div");
    var badges = el("div", "trk-badges");
    badges.appendChild(el("span", "trk-badge trk-badge--" + item.module, moduleLabel(item.module)));
    if (item.orphan) badges.appendChild(el("span", "trk-badge trk-badge--orphan", "Public record unavailable"));
    var title = el("h3", "trk-card-title");
    var official = link(item.officialUrl, item.title);
    if (official) title.appendChild(official);
    else title.textContent = item.title;
    info.appendChild(title);
    info.appendChild(el("p", "trk-card-org", item.organization + " · " + (item.orphan ? "record id " + item.id : item.statusLabel)));
    head.appendChild(info);
    head.appendChild(badges);
    node.appendChild(head);

    var facts = el("dl", "trk-facts");
    [
      ["Deadline", item.deadline ? formatDate(item.deadline) + (item.deadline < TRK.todayISO() ? " · passed" : "") : "No published deadline", "trk-deadline"],
      ["Last updated", formatUpdated(item.updatedAt), null],
      ["Reminder", item.reminder ? formatDate(item.reminder) : "Not set", null]
    ].forEach(function (pair) {
      var row = el("div");
      row.appendChild(el("dt", null, pair[0]));
      row.appendChild(el("dd", pair[2] || null, pair[1]));
      facts.appendChild(row);
    });
    if (item.received && item.received.amount > 0) {
      var awardRow = el("div");
      awardRow.appendChild(el("dt", null, "Award received"));
      var text;
      try {
        text = item.received.currency
          ? new Intl.NumberFormat("en-US", {
              style: "currency",
              currency: item.received.currency,
              maximumFractionDigits: 0
            }).format(item.received.amount)
          : item.received.amount.toLocaleString("en-US") + " (currency not stated)";
      } catch (error) {
        text = item.received.currency + " " + item.received.amount.toLocaleString("en-US");
      }
      awardRow.appendChild(el("dd", "trk-amount", text));
      facts.appendChild(awardRow);
    }
    node.appendChild(facts);

    var fields = el("div", "trk-fields");
    var statuses = item.module === "engineering" ? TRK.ENGINEERING_STATUSES : TRK.SCHOLARSHIP_STATUSES;
    var status = el("select");
    statuses.forEach(function (option) {
      var opt = el("option", null, option.label);
      opt.value = option.id;
      if (option.id === item.status) opt.selected = true;
      status.appendChild(opt);
    });
    status.addEventListener("change", function () {
      patchItem(item, { status: status.value });
    });
    fields.appendChild(field("Status", status));

    var nextAction = el("input");
    nextAction.type = "text";
    nextAction.maxLength = 500;
    nextAction.value = item.nextAction;
    nextAction.addEventListener("change", function () {
      patchItem(item, item.module === "engineering" ? { next_action: nextAction.value } : { nextAction: nextAction.value });
    });
    fields.appendChild(field("Next action", nextAction));

    var reminder = el("input");
    reminder.type = "date";
    reminder.value = item.reminder;
    reminder.addEventListener("change", function () {
      patchItem(item, item.module === "engineering" ? { reminder_on: reminder.value } : { reminder: reminder.value });
    });
    fields.appendChild(field("Reminder (shown here only)", reminder));

    if (item.module === "scholarships") {
      var received = el("input");
      received.type = "number";
      received.min = "0";
      received.step = "1";
      received.value = item.received && item.received.amount ? item.received.amount : "";
      received.addEventListener("change", function () {
        patchItem(item, { received: received.value === "" ? null : Number(received.value) });
      });
      fields.appendChild(field("Award actually received", received));

      var currency = el("select");
      [{ value: "", label: "Currency not stated" }]
        .concat(CURRENCIES.map(function (code) {
          return { value: code, label: code };
        }))
        .forEach(function (option) {
          var opt = el("option", null, option.label);
          opt.value = option.value;
          if (option.value === (item.received ? item.received.currency : "")) opt.selected = true;
          currency.appendChild(opt);
        });
      currency.addEventListener("change", function () {
        patchItem(item, { currency: currency.value });
      });
      fields.appendChild(field("Currency", currency));
    }

    var notes = el("textarea");
    notes.rows = 3;
    notes.maxLength = 4000;
    notes.value = item.note;
    notes.addEventListener("change", function () {
      patchItem(item, item.module === "engineering" ? { note: notes.value } : { notes: notes.value });
    });
    var notesField = field("Notes (private to this browser)", notes);
    notesField.className = "trk-field trk-field--wide";
    fields.appendChild(notesField);
    node.appendChild(fields);

    if (item.orphan) {
      node.appendChild(
        el(
          "p",
          "trk-orphan",
          "This saved record is kept even though its public entry is not available in this browser right now. Nothing has been deleted."
        )
      );
    }

    var links = el("div", "trk-links");
    var discovery = el("a", null, item.module === "engineering" ? "Open the engineering hub" : "Open the scholarships page");
    discovery.href = item.discoveryUrl;
    links.appendChild(discovery);
    var application = link(item.applicationUrl, "Application page ↗");
    if (application) links.appendChild(application);
    node.appendChild(links);

    return node;
  }

  /* ── backup export ─────────────────────────────────────────────────────── */

  function download(text, filename) {
    var blob = new Blob([text], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    window.setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1000);
  }

  function exportBackup() {
    readStores();
    var includeProfile = Boolean(els.exportProfile.checked);
    var payload;
    try {
      payload = TRK.exportBackup({
        engineering: engineering,
        scholarships: scholarships,
        profile: profile,
        includeProfile: includeProfile
      });
    } catch (error) {
      message(els.listMessage, "The backup could not be assembled.");
      return;
    }
    var text = JSON.stringify(payload, null, 2);
    var bytes = TRK.backupByteSize(payload);
    download(text, "student-resources-backup-v2.json");
    var limitMb = Math.round(TRK.MAX_BACKUP_BYTES / 1048576);
    if (bytes > TRK.MAX_BACKUP_BYTES) {
      // Never withhold the visitor's own data, but say plainly that this file is
      // beyond what the page can restore instead of implying it is a usable backup.
      message(
        els.listMessage,
        "Backup exported at " +
          (bytes / 1048576).toFixed(1) +
          " MB, which is larger than the " +
          limitMb +
          " MB this page can restore. Keep it as a manual copy; shortening very long notes would make it restorable here."
      );
      return;
    }
    message(
      els.listMessage,
      "Combined backup exported (" +
        Math.max(1, Math.round(bytes / 1024)) +
        " KB)" +
        (includeProfile ? " with your scholarship profile" : "") +
        ". It contains private notes and award amounts — keep the file somewhere secure."
    );
  }

  /* ── backup import ─────────────────────────────────────────────────────── */

  function readFile(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () {
        resolve(String(reader.result || ""));
      };
      reader.onerror = function () {
        reject(new Error("The file could not be read."));
      };
      reader.readAsText(file);
    });
  }

  function selectedModules() {
    var modules = [];
    if (els.importEngineering.checked) modules.push("engineering");
    if (els.importScholarships.checked) modules.push("scholarships");
    if (els.importProfile.checked) modules.push("profile");
    return modules;
  }

  function importMode() {
    return els.modeReplace.checked ? "replace" : "merge";
  }

  function handleFile(file) {
    if (!file) return;
    if (file.size > TRK.MAX_BACKUP_BYTES) {
      message(
        els.importMessage,
        "That backup is too large to restore (limit " + Math.round(TRK.MAX_BACKUP_BYTES / 1048576) + " MB)."
      );
      els.importPanel.hidden = true;
      return;
    }
    readFile(file)
      .then(function (text) {
        var payload;
        try {
          payload = JSON.parse(text);
        } catch (error) {
          throw new Error("That file is not valid JSON.");
        }
        var parsed = TRK.parseBackup(payload, { maxBytes: TRK.MAX_BACKUP_BYTES });
        if (!parsed.ok) {
          var research = parsed.errors.filter(function (error) {
            return /research data/i.test(error);
          })[0];
          throw new Error(research || parsed.errors[0]);
        }
        readStores();
        pendingImport = parsed;
        resolutions = {};
        renderedConflicts = "";
        els.importPanel.hidden = false;
        els.importEngineering.checked =
          parsed.version === "1.0" || Object.keys(parsed.engineering).length > 0;
        els.importScholarships.checked =
          parsed.version === "2.0" && Object.keys(parsed.scholarships).length > 0;
        els.importScholarships.disabled = parsed.version === "1.0";
        els.importProfile.disabled = !parsed.profile;
        els.importProfile.checked = false;
        els.modeMerge.checked = true;
        message(
          els.importSummary,
          "Backup version " +
            parsed.version +
            " · exported " +
            parsed.exportedAt +
            " · engineering " +
            Object.keys(parsed.engineering).length +
            " record(s) · scholarships " +
            Object.keys(parsed.scholarships).length +
            " record(s)" +
            (parsed.profile ? " · scholarship profile included" : "")
        );
        updatePlan(true);
        els.importApply.focus();
      })
      .catch(function (error) {
        pendingImport = null;
        els.importPanel.hidden = true;
        message(els.importMessage, error.message);
      })
      .then(function () {
        els.import.value = "";
      });
  }

  function updatePlan(renderConflicts) {
    if (!pendingImport) return;
    var modules = selectedModules();
    currentPlan = TRK.planRestore({
      current: { engineering: engineering, scholarships: scholarships, profile: profile },
      incoming: {
        engineering: pendingImport.engineering,
        scholarships: pendingImport.scholarships,
        profile: pendingImport.profile
      },
      modules: modules,
      mode: importMode(),
      resolutions: resolutions
    });
    var summary = currentPlan.summary;
    message(
      els.importMessage,
      modules.length === 0
        ? "Choose at least one module to restore."
        : "Preview: " +
            summary.added +
            " added · " +
            summary.updated +
            " updated · " +
            summary.kept +
            " kept · " +
            summary.unchanged +
            " unchanged · " +
            summary.conflicts +
            " conflict(s) to resolve"
    );
    els.importApply.disabled = modules.length === 0 || currentPlan.pending.length > 0;
    if (renderConflicts) renderConflictList();
  }

  function fieldList(fields) {
    return (fields || [])
      .map(function (field) {
        return FIELD_LABELS[field] || field;
      })
      .join(", ");
  }

  function conflictExplanation(conflict) {
    if (conflict.reason === "would-erase") {
      return (
        "The backup copy is newer but is missing your " +
        fieldList(conflict.fields) +
        ". Choosing it would remove that."
      );
    }
    if (conflict.reason === "would-ignore") {
      return (
        "The backup copy is older but holds " +
        fieldList(conflict.fields) +
        " that this browser does not. Keeping the browser copy would ignore the file's version."
      );
    }
    if (conflict.reason === "equal-timestamp") {
      return "Both copies say they were updated at the same moment but contain different data, so neither can be proven newer.";
    }
    if (conflict.reason === "profile-differs") {
      return "Your browser and the backup hold different scholarship profiles.";
    }
    return "Only one copy has a usable timestamp, so neither can be proven newer.";
  }

  function renderConflictList() {
    var conflicts = currentPlan ? currentPlan.conflicts : [];
    var signature = conflicts.map(function (item) { return item.key; }).join("|");
    if (signature === renderedConflicts) return;
    renderedConflicts = signature;
    els.conflicts.textContent = "";
    if (!conflicts.length) return;
    els.conflicts.appendChild(el("h4", null, "Conflicting records need a choice"));
    conflicts.forEach(function (conflict) {
      var box = el("div", "trk-conflict");
      box.appendChild(el("h4", null, moduleLabel(conflict.module === "profile" ? "scholarships" : conflict.module) + " · " + conflict.id));
      box.appendChild(el("p", null, conflictExplanation(conflict)));
      var options = el("div", "trk-conflict-options");
      [
        ["current", "Keep what is in this browser"],
        ["incoming", "Use the backup version"]
      ].forEach(function (pair) {
        var label = el("label", "trk-check");
        var radio = el("input");
        radio.type = "radio";
        radio.name = "trk-conflict-" + conflict.key.replace(/[^a-z0-9]/gi, "-");
        radio.value = pair[0];
        if (resolutions[conflict.key] === pair[0]) radio.checked = true;
        radio.addEventListener("change", function () {
          resolutions[conflict.key] = pair[0];
          updatePlan(false);
        });
        label.appendChild(radio);
        label.appendChild(document.createTextNode(" " + pair[1]));
        options.appendChild(label);
      });
      box.appendChild(options);
      els.conflicts.appendChild(box);
    });
  }

  function setImportBusy(busy) {
    els.importApply.disabled = busy;
    els.importCancel.disabled = busy;
  }

  function applyRestore() {
    if (!pendingImport) return;
    updatePlan(true);
    if (!currentPlan || currentPlan.pending.length) {
      message(els.importMessage, "Resolve each conflicting record before restoring.");
      return;
    }
    var mode = importMode();
    if (mode === "replace" && !window.confirm("Replace the selected personal modules with this backup? Existing notes and statuses in those modules will be overwritten.")) {
      return;
    }
    setImportBusy(true);

    var writes = [];
    function snapshot(key) {
      try {
        return localStorage.getItem(key);
      } catch (error) {
        return null;
      }
    }
    function restoreValue(key, value) {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    }
    function writeKey(key, value) {
      // Record the previous value only after setItem succeeds. A key whose write
      // threw was not changed, so it must not take part in rollback (its setter
      // is exactly what is failing).
      var previous = snapshot(key);
      localStorage.setItem(key, JSON.stringify(value));
      writes.push({ key: key, previous: previous });
    }

    try {
      if (currentPlan.modules.indexOf("engineering") !== -1) {
        writeKey(TRK.ENGINEERING_STORE, currentPlan.states.engineering);
      }
      if (currentPlan.modules.indexOf("scholarships") !== -1) {
        writeKey(TRK.SCHOLARSHIP_STORE, currentPlan.states.scholarships);
      }
      if (currentPlan.modules.indexOf("profile") !== -1 && pendingImport.profile) {
        writeKey(TRK.PROFILE_STORE, pendingImport.profile);
      }
    } catch (error) {
      var rollbackFailures = [];
      writes.forEach(function (entry) {
        try {
          restoreValue(entry.key, entry.previous);
        } catch (rollbackError) {
          rollbackFailures.push(entry.key);
        }
      });
      storageOk = false;
      message(
        els.importMessage,
        "The restore could not be saved." +
          (rollbackFailures.length
            ? " Rollback also failed for " + rollbackFailures.length + " key(s); some modules may now be partially restored."
            : " Previously written keys were rolled back; nothing from this backup was kept.")
      );
      readStores();
      render();
      setImportBusy(false);
      return;
    }

    readStores();
    var summary = currentPlan.summary;
    render();
    els.importPanel.hidden = true;
    pendingImport = null;
    setImportBusy(false);
    message(
      els.listMessage,
      "Personal backup restored: " +
        summary.added +
        " added, " +
        summary.updated +
        " updated, " +
        summary.kept +
        " kept. The public datasets were not changed."
    );
  }

  /* ── wiring ────────────────────────────────────────────────────────────── */

  function init() {
    els = {
      metrics: document.querySelector(".trk-metrics"),
      search: document.getElementById("trk-search"),
      module: document.getElementById("trk-module"),
      status: document.getElementById("trk-status"),
      deadline: document.getElementById("trk-deadline"),
      sort: document.getElementById("trk-sort"),
      count: document.getElementById("trk-count"),
      reset: document.getElementById("trk-reset"),
      list: document.getElementById("trk-list"),
      empty: document.getElementById("trk-empty"),
      listMessage: document.getElementById("trk-list-message"),
      metricSaved: document.getElementById("trk-metric-saved"),
      metricUpcoming: document.getElementById("trk-metric-upcoming"),
      metricSubmitted: document.getElementById("trk-metric-submitted"),
      metricAwards: document.getElementById("trk-metric-awards"),
      exportButton: document.getElementById("trk-export"),
      exportProfile: document.getElementById("trk-export-profile"),
      importInput: document.getElementById("trk-import"),
      importPanel: document.getElementById("trk-import-panel"),
      importSummary: document.getElementById("trk-import-summary"),
      importMessage: document.getElementById("trk-import-message"),
      importEngineering: document.getElementById("trk-module-engineering"),
      importScholarships: document.getElementById("trk-module-scholarships"),
      importProfile: document.getElementById("trk-module-profile"),
      modeMerge: document.querySelector('input[name="trk-mode"][value="merge"]'),
      modeReplace: document.querySelector('input[name="trk-mode"][value="replace"]'),
      conflicts: document.getElementById("trk-conflicts"),
      importApply: document.getElementById("trk-import-apply"),
      importCancel: document.getElementById("trk-import-cancel")
    };

    readStores();
    loadDatasets();

    ["search", "module", "status", "deadline", "sort"].forEach(function (key) {
      var node = els[key];
      if (!node) return;
      node.addEventListener(node.tagName === "SELECT" ? "change" : "input", render);
    });

    if (els.reset) {
      els.reset.addEventListener("click", function () {
        els.search.value = "";
        els.module.value = "all";
        els.status.value = "all";
        els.deadline.value = "all";
        els.sort.value = "deadline";
        render();
      });
    }

    if (els.exportButton) els.exportButton.addEventListener("click", exportBackup);
    if (els.importInput) {
      els.importInput.addEventListener("change", function () {
        handleFile(els.importInput.files && els.importInput.files[0]);
      });
    }
    [els.importEngineering, els.importScholarships, els.importProfile, els.modeMerge, els.modeReplace].forEach(function (node) {
      if (node) node.addEventListener("change", function () { updatePlan(true); });
    });
    if (els.importApply) els.importApply.addEventListener("click", applyRestore);
    if (els.importCancel) {
      els.importCancel.addEventListener("click", function () {
        pendingImport = null;
        currentPlan = null;
        els.importPanel.hidden = true;
        message(els.importMessage, "");
      });
    }

    render();
    if (!storageOk) {
      message(els.listMessage, "This browser is blocking local storage, so tracker changes cannot be saved.");
      return;
    }
    // Another tab may write while this page is open. Re-read rather than keep a
    // stale view that a later edit would write back over the newer data.
    window.addEventListener("storage", function (event) {
      if (!event || (event.key !== TRK.ENGINEERING_STORE && event.key !== TRK.SCHOLARSHIP_STORE)) return;
      readStores();
      render();
      message(els.listMessage, "Another tab updated the tracker, so this page now shows the latest saved data.");
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
