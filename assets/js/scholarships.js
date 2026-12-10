/**
 * Student Resources Hub — scholarships page behaviour.
 *
 * Progressive enhancement only. Without this file the page still lists every
 * published record with its requirements and sources; search, filtering,
 * eligibility comparison and the tracker are enhancements.
 *
 * Rules this file follows:
 *  - No innerHTML. Every node is built with createElement and textContent.
 *  - Outbound links go through SCHP.safeHttpUrl(), which allows absolute http(s)
 *    only. A record value can never become a javascript: URL.
 *  - The dataset embedded in the page is validated before use.
 *  - Profile and tracker data live only in this browser, under
 *    tpr.resources.v1.scholarships.*, never in tpr.resources.v1.* (the engineering
 *    tracker) and never in a URL, the DOM dataset or an export.
 *  - Stored values are validated on load; an invalid or hostile value is dropped.
 *  - A failed write is reported to the student rather than silently lost.
 */
(function () {
  "use strict";

  var SCHP = window.SCHP;
  if (!SCHP) return;

  var STORE = {
    profile: "tpr.resources.v1.scholarships.profile",
    tracker: "tpr.resources.v1.scholarships.tracker",
    prefs: "tpr.resources.v1.scholarships.prefs"
  };

  var CURRENCIES = ["USD", "EUR", "CAD", "GBP"];
  var GRADE_VALUES = [9, 10, 11, 12];
  var AGE_RANGE = [10, 30];
  var GRAD_YEAR_RANGE = [2000, 2100];
  var GPA_SCALES = [4, 4.33, 5, 100];

  var dataset = readDataset();
  var records = dataset.records || [];
  var storageWorks = true;

  var profile = validateProfile(readJson(STORE.profile)) || {};
  var tracker = validateTracker(readJson(STORE.tracker));

  var state = {
    filters: {
      search: "",
      eligibility: "all",
      deadline: "all",
      sort: "deadline",
      category: "",
      availability: "",
      award: "",
      currency: "",
      deferred: false,
      stateOpen: false,
      savedOnly: false
    }
  };

  var els = {};

  /* ── storage ───────────────────────────────────────────────────────────── */

  function readJson(key) {
    try {
      var raw = localStorage.getItem(key);
      if (!raw) return null;
      return JSON.parse(raw);
    } catch (error) {
      storageWorks = false;
      return null;
    }
  }

  function writeJson(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (error) {
      storageWorks = false;
      notify(
        "This browser blocked saving, so the change is only kept in this tab and will be lost on reload."
      );
      return false;
    }
  }

  function removeKey(key) {
    try {
      localStorage.removeItem(key);
      return true;
    } catch (error) {
      storageWorks = false;
      return false;
    }
  }

  function notify(message) {
    [els.trackerMsg, els.profileMsg].forEach(function (node) {
      if (node) node.textContent = message;
    });
  }

  /* ── stored value validation ───────────────────────────────────────────── */

  function isIntInRange(value, range) {
    return typeof value === "number" && isFinite(value) && Math.round(value) === value && value >= range[0] && value <= range[1];
  }

  function validateProfile(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    var clean = {};
    if (isIntInRange(value.age, AGE_RANGE)) clean.age = value.age;
    if (isIntInRange(value.grade, [9, 13])) clean.grade = value.grade;
    if (isIntInRange(value.graduationYear, GRAD_YEAR_RANGE)) clean.graduationYear = value.graduationYear;
    if (typeof value.state === "string" && SCHP.stateKey(value.state)) {
      clean.state = SCHP.stateKey(value.state);
    }
    if (typeof value.gpa === "number" && isFinite(value.gpa) && value.gpa >= 0 && value.gpa <= 100) {
      clean.gpa = value.gpa;
    }
    if (GPA_SCALES.indexOf(value.gpaScale) !== -1) clean.gpaScale = value.gpaScale;
    if (Array.isArray(value.interests)) {
      clean.interests = value.interests.filter(function (item) {
        return typeof item === "string" && item.length < 40;
      }).slice(0, 10);
    }
    return Object.keys(clean).length ? clean : null;
  }

  var TRACKER_FIELDS = ["status", "notes", "nextAction", "reminder", "received", "currency"];

  function validateTracker(value) {
    var clean = {};
    if (!value || typeof value !== "object" || Array.isArray(value)) return clean;
    Object.keys(value).forEach(function (id) {
      var entry = value[id];
      if (!entry || typeof entry !== "object" || Array.isArray(entry)) return;
      if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(id)) return;
      var kept = {};
      var validStatus = SCHP.TRACKING_STATUSES.some(function (status) {
        return status.id === entry.status;
      });
      if (validStatus) kept.status = entry.status;
      if (typeof entry.notes === "string") kept.notes = entry.notes.slice(0, 4000);
      if (typeof entry.nextAction === "string") kept.nextAction = entry.nextAction.slice(0, 500);
      if (typeof entry.reminder === "string" && SCHP.isDateOnly(entry.reminder)) kept.reminder = entry.reminder;
      if (typeof entry.received === "number" && isFinite(entry.received) && entry.received >= 0) {
        kept.received = entry.received;
      }
      if (typeof entry.currency === "string" && (entry.currency === "" || /^[A-Z]{3}$/.test(entry.currency))) {
        kept.currency = entry.currency;
      }
      kept.updatedAt = typeof entry.updatedAt === "string" ? entry.updatedAt : new Date().toISOString();
      if (Object.keys(kept).length > 1) clean[id] = kept;
    });
    return clean;
  }

  function hasProfile() {
    return SCHP.hasProfile(profile);
  }

  function trackerEntry(id) {
    return tracker[id] || null;
  }

  function saveTracker() {
    writeJson(STORE.tracker, tracker);
  }

  /* ── dataset ───────────────────────────────────────────────────────────── */

  function readDataset() {
    var node = document.getElementById("schp-dataset");
    if (!node) return { records: [] };
    try {
      var parsed = JSON.parse(node.textContent || "{}");
      var check = SCHP.validateDataset(parsed);
      if (!check.ok) {
        return { records: [], invalid: check.errors.slice(0, 3).join("; ") };
      }
      return parsed;
    } catch (error) {
      return { records: [], invalid: "The embedded dataset could not be parsed." };
    }
  }

  function recordById(id) {
    for (var i = 0; i < records.length; i += 1) {
      if (records[i].cycle_id === id) return records[i];
    }
    return null;
  }

  /* ── DOM helpers ───────────────────────────────────────────────────────── */

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function factList(parent, pairs) {
    var dl = el("dl", "schp-detail-facts");
    pairs.forEach(function (pair) {
      if (pair[1] === null || pair[1] === undefined || pair[1] === "") return;
      var row = el("div", "schp-detail-fact");
      row.appendChild(el("dt", null, pair[0]));
      var dd = el("dd");
      if (pair[1] instanceof Node) dd.appendChild(pair[1]);
      else dd.textContent = String(pair[1]);
      row.appendChild(dd);
      dl.appendChild(row);
    });
    parent.appendChild(dl);
    return dl;
  }

  function linkNode(url, text) {
    var href = SCHP.safeHttpUrl(url);
    if (!href) return el("span", null, text || "Not stated");
    var anchor = el("a", null, text || href);
    anchor.href = href;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    return anchor;
  }

  function selectNode(options, value, className) {
    var select = el("select", className || null);
    options.forEach(function (option) {
      var node = el("option", null, option.label);
      node.value = option.value;
      if (String(option.value) === String(value)) node.selected = true;
      select.appendChild(node);
    });
    return select;
  }

  /* ── rendering: cards ──────────────────────────────────────────────────── */

  function matchFor(record) {
    return SCHP.evaluateMatch(record, hasProfile() ? profile : null, new Date());
  }

  function chip(label, modifier) {
    return el("span", "schp-chip schp-chip--" + modifier, label);
  }

  function cardNode(record) {
    var avail = SCHP.availability(record, new Date());
    var entry = trackerEntry(record.cycle_id);
    var match = hasProfile() ? matchFor(record) : null;

    var card = el("li", "schp-card");
    card.setAttribute("data-cycle-id", record.cycle_id);

    var top = el("div", "schp-card-top");
    top.appendChild(el("p", "schp-card-org", record.organization));
    var chips = el("div", "schp-chips");
    var storedChip = chip(avail.label, record.application.availability);
    storedChip.setAttribute("data-stored-chip", "");
    chips.appendChild(storedChip);
    if (avail.expired && avail.label !== "Deadline passed") {
      chips.appendChild(chip("Deadline passed", "closed"));
    }
    if (avail.applyNow) {
      chips.appendChild(chip("Apply now · computed", "apply-now"));
    }
    if (match) {
      chips.appendChild(el("span", "schp-match schp-match--" + match.state, match.label));
    }
    top.appendChild(chips);
    card.appendChild(top);

    var title = el("h3", "schp-card-title");
    if (SCHP.safeHttpUrl(record.official_url)) {
      title.appendChild(linkNode(record.official_url, record.title));
    } else {
      title.textContent = record.title;
    }
    card.appendChild(title);
    card.appendChild(el("p", "schp-card-summary", record.summary));

    var facts = el("dl", "schp-card-facts");
    [
      ["Award", SCHP.formatAward(record.award), "schp-amount"],
      ["Deadline", avail.nextDeadline ? SCHP.formatDeadline(avail.nextDeadline) : deadlineFallback(record, avail), "schp-deadline"],
      ["Eligibility", eligibilityLine(record.eligibility), null]
    ].forEach(function (pair) {
      var row = el("div");
      row.appendChild(el("dt", null, pair[0]));
      row.appendChild(el("dd", pair[2] || null, pair[1]));
      facts.appendChild(row);
    });
    card.appendChild(facts);

    var actions = el("div", "schp-card-actions");
    actions.appendChild(bookmarkButton(record, entry));
    var details = el("button", "schp-btn schp-btn--detail", "Details");
    details.type = "button";
    details.setAttribute("data-detail", record.cycle_id);
    details.addEventListener("click", function () {
      openDetail(record, details);
    });
    actions.appendChild(details);
    card.appendChild(actions);

    if (match && (match.reasons.length || match.unresolved.length)) {
      card.appendChild(
        el("p", "schp-match-note", match.reasons.concat(match.unresolved).slice(0, 2).join(" · "))
      );
    }

    return card;
  }

  function deadlineFallback(record, avail) {
    if (avail.rolling) return "Rolling — no closing date";
    if (avail.expired) return "Deadline passed";
    if (record.application.availability === "expected") return "Not open yet";
    return "No published deadline";
  }

  function ageLine(eligibility) {
    if (eligibility.min_age !== null && eligibility.max_age !== null) {
      return eligibility.min_age === eligibility.max_age
        ? "Age " + eligibility.min_age
        : "Ages " + eligibility.min_age + "–" + eligibility.max_age;
    }
    if (eligibility.min_age !== null) return "Age " + eligibility.min_age + "+";
    if (eligibility.max_age !== null) return "Up to age " + eligibility.max_age;
    return "Not stated";
  }

  function eligibilityLine(eligibility) {
    var parts = [];
    if (eligibility.min_grade !== null || eligibility.max_grade !== null) {
      if (eligibility.min_grade === eligibility.max_grade) parts.push("Grade " + eligibility.min_grade);
      else if (eligibility.min_grade !== null && eligibility.max_grade !== null) {
        parts.push("Grades " + eligibility.min_grade + "–" + eligibility.max_grade);
      } else if (eligibility.min_grade !== null) parts.push("Grade " + eligibility.min_grade + "+");
      else parts.push("Up to grade " + eligibility.max_grade);
    }
    if (eligibility.min_age !== null && eligibility.max_age !== null) {
      parts.push(eligibility.min_age === eligibility.max_age ? "Age " + eligibility.min_age : "Ages " + eligibility.min_age + "–" + eligibility.max_age);
    } else if (eligibility.min_age !== null) parts.push("Age " + eligibility.min_age + "+");
    else if (eligibility.max_age !== null) parts.push("Up to age " + eligibility.max_age);
    return parts.length ? parts.join(" · ") : "Requirements not fully published";
  }

  function bookmarkButton(record, entry) {
    var saved = !!(entry && entry.status);
    var button = el("button", "schp-btn schp-btn--bookmark");
    button.type = "button";
    button.setAttribute("data-bookmark", record.cycle_id);
    button.setAttribute("aria-pressed", saved ? "true" : "false");
    button.setAttribute("aria-label", (saved ? "Remove bookmark for " : "Bookmark ") + record.title);
    button.appendChild(el("span", null, saved ? "★" : "☆"));
    button.appendChild(el("span", null, saved ? " Bookmarked" : " Bookmark"));
    button.addEventListener("click", function () {
      toggleBookmark(record);
    });
    return button;
  }

  function toggleBookmark(record) {
    var entry = trackerEntry(record.cycle_id);
    if (entry) {
      delete tracker[record.cycle_id];
      notify("Bookmark removed. Your notes for this record were removed too.");
    } else {
      tracker[record.cycle_id] = {
        status: "bookmarked",
        notes: "",
        nextAction: "",
        reminder: "",
        received: null,
        currency: record.award.currency || "",
        updatedAt: new Date().toISOString()
      };
      notify("Bookmarked in this browser. Nothing was sent anywhere.");
    }
    saveTracker();
    render();
  }

  /* ── rendering: list, counts, filters ──────────────────────────────────── */

  function activeFilters() {
    var filters = state.filters;
    var award = filters.award;
    var currency = filters.currency;
    var options = {
      search: filters.search,
      eligibility: filters.eligibility,
      deadline: filters.deadline,
      category: filters.category,
      availability: filters.availability,
      currency: currency,
      awardFloor: award && award !== "under2000" ? Number(award) : null,
      awardMaxBelow: award === "under2000" ? 2000 : null,
      deferredOnly: filters.deferred === true,
      stateOpen: filters.stateOpen && profile.state ? profile.state : "",
      savedIds: filters.savedOnly ? Object.keys(tracker) : null
    };
    return options;
  }

  function visibleRecords() {
    var options = activeFilters();
    var filtered = records.filter(function (record) {
      if (options.eligibility === "open_now" || options.eligibility === "compatible" ||
          options.eligibility === "verify" || options.eligibility === "future" || options.eligibility === "mismatch") {
        var viewState = options.eligibility;
        if (viewState === "open_now") {
          if (!SCHP.availability(record, new Date()).actionable) return false;
        } else if (matchFor(record).state !== viewState) {
          return false;
        }
      }
      return SCHP.matchesFilters(record, options, hasProfile() ? profile : null, new Date());
    });
    return SCHP.sortRecords(filtered, state.filters.sort, new Date());
  }

  function render() {
    if (!els.results) return;

    var list = visibleRecords();
    els.results.textContent = "";
    list.forEach(function (record) {
      els.results.appendChild(cardNode(record));
    });

    if (records.length === 0) {
      if (els.count) els.count.textContent = "0 scholarships";
      if (els.results) els.results.hidden = true;
      if (els.empty) els.empty.hidden = false;
    } else {
      if (els.count) {
        els.count.textContent = list.length + (list.length === 1 ? " scholarship" : " scholarships");
      }
      if (els.empty) els.empty.hidden = list.length !== 0;
      if (els.results) els.results.hidden = list.length === 0;
      if (!list.length && els.emptyText) {
        els.emptyText.textContent = "No scholarships match those filters.";
      }
    }

    if (els.note) els.note.textContent = noteFor(list);
    renderTracker();
    renderProfileSummary();
    syncBookmarkButtons();
  }

  function noteFor(list) {
    var options = activeFilters();
    var hiddenAmounts = list.filter(function (record) {
      return !SCHP.formatAward(record.award).match(/^\d|^\$|^Up to|^From/);
    }).length;
    var parts = [];
    if (state.filters.sort === "deadline") parts.push("Soonest published deadline first.");
    if (options.awardFloor || options.awardMaxBelow) {
      parts.push("Amount filters use only a published maximum; a minimum never stands in for one.");
    }
    if (hiddenAmounts && options.awardFloor) {
      parts.push(hiddenAmounts + " record(s) show no amount for that comparison.");
    }
    if (state.filters.stateOpen && !profile.state) {
      parts.push("Add your state in My profile to use the state filter.");
    }
    return parts.join(" ");
  }

  function syncBookmarkButtons() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-bookmark]"), function (button) {
      var saved = !!tracker[button.getAttribute("data-bookmark")];
      button.setAttribute("aria-pressed", saved ? "true" : "false");
      var label = button.querySelectorAll("span")[1];
      if (label) label.textContent = saved ? " Bookmarked" : " Bookmark";
      button.setAttribute(
        "aria-label",
        (saved ? "Remove bookmark for " : "Bookmark ") + (recordById(button.getAttribute("data-bookmark")) || {}).title
      );
    });
  }

  function resetFilters() {
    state.filters = {
      search: "",
      eligibility: "all",
      deadline: "all",
      sort: "deadline",
      category: "",
      availability: "",
      award: "",
      currency: "",
      deferred: false,
      stateOpen: false,
      savedOnly: false
    };
    ["search", "eligibility", "deadline", "sort", "category", "availability", "award", "currency"].forEach(function (name) {
      var node = document.getElementById("schp-" + name);
      if (node) node.value = state.filters[name] || (name === "eligibility" || name === "deadline" ? "all" : "");
    });
    ["myState", "savedOnly", "deferred"].forEach(function (name) {
      var node = document.getElementById("schp-" + name);
      if (node) node.checked = false;
    });
    render();
  }

  /* ── detail dialog ─────────────────────────────────────────────────────── */

  var dialogState = { opener: null };

  function section(parent, title) {
    var node = el("section", "schp-detail-section");
    node.appendChild(el("h3", null, title));
    parent.appendChild(node);
    return node;
  }

  function openDetail(record, opener) {
    if (!els.dialog || typeof els.dialog.showModal !== "function") return;
    var avail = SCHP.availability(record, new Date());
    var body = els.detailBody;
    body.textContent = "";
    els.detailOrg.textContent = record.organization + " · " + (SCHP.LABELS.category[record.category] || record.category);
    els.detailTitle.textContent = record.title;

    var summary = section(body, "Overview");
    summary.appendChild(el("p", null, record.summary));
    factList(summary, [
      ["Published availability", avail.label],
      ["Apply now", avail.applyNow ? "Yes — verified open and the deadline has not passed" : avail.note || "Not a verified open application right now"],
      ["Verification", SCHP.verificationLabel(record)],
      ["First discovered", record.verification.first_discovered || "Not recorded"],
      ["Last material change", record.verification.last_updated || "Not recorded"],
      ["Disciplines", (record.disciplines || []).map(function (value) {
        return SCHP.LABELS.discipline[value] || value;
      }).join(", ")]
    ]);

    var award = section(body, "Award");
    factList(award, [
      ["Advertised per recipient", SCHP.formatAward(record.award)],
      ["Documented lifetime maximum", SCHP.formatLifetime(record.award) || "Not documented (not calculated)"],
      ["Basis", SCHP.formatBasis(record.award)],
      ["Payment timing", SCHP.LABELS.timing[record.award.disbursement_timing] || record.award.disbursement_timing],
      ["Permitted uses", (record.award.permitted_uses || []).join(", ") || "Not stated"],
      ["Recipients", record.award.recipients !== null ? record.award.recipients : "Not stated"],
      ["Renewal conditions", record.award.renewal_requirements || "Not stated"],
      ["Disbursement restrictions", record.award.disbursement_restrictions || "Not stated"]
    ]);
    award.appendChild(
      el("p", "schp-detail-note", "Advertised amounts are not expected funding. Only an amount you record after receiving it counts as an award.")
    );

    var eligibility = section(body, "Eligibility");
    var e = record.eligibility;
    factList(eligibility, [
      ["Requirements", SCHP.LABELS.eligibilityStatus[e.status] || e.status],
      ["Age", ageLine(e) + " · " + (SCHP.LABELS.ageReference[e.age_reference] || "Reference date not stated")],
      ["Age rule", e.age_rule || null],
      ["Graduation years", (e.graduation_years || []).length ? e.graduation_years.join(", ") + " (a specific graduating class, not a recurrence)" : "Not restricted by graduation year"],
      ["GPA", e.gpa_requirement.min !== null ? e.gpa_requirement.min + " on a " + e.gpa_requirement.scale + " scale" : (e.gpa_requirement.notes || "Not stated")],
      ["Residency", (SCHP.LABELS.residency[e.residency.requirement] || e.residency.requirement) + ((e.residency.states || []).length ? " · " + e.residency.states.join(", ") : "")],
      ["Citizenship", SCHP.LABELS.citizenship[e.citizenship.requirement] || e.citizenship.requirement],
      ["Financial need", e.financial_need.required === true ? "Required" : e.financial_need.required === false ? "Not required" : "Not established"],
      ["Membership", e.membership.required === true ? "Required" : e.membership.required === false ? "Not required" : "Not established"],
      ["Nomination", e.nomination.required === true ? "Required" : e.nomination.required === false ? "Not required" : "Not established"],
      ["Coursework", (e.coursework || []).join(", ") || "Not stated"],
      ["Other published criteria", (e.other || []).join(", ") || "Not stated"],
      ["Published exceptions", (e.exceptions || []).join("; ") || "None published"],
      ["Notes", e.notes || null]
    ]);

    var match = hasProfile() ? matchFor(record) : null;
    if (match) {
      var matchNode = el("p", "schp-match schp-match--" + match.state, match.label);
      eligibility.appendChild(matchNode);
      if (match.reasons.length) eligibility.appendChild(el("p", "schp-detail-note", match.reasons.join(" · ")));
      if (match.unresolved.length) {
        eligibility.appendChild(
          el("p", "schp-detail-note", "Unresolved: " + match.unresolved.join(" · "))
        );
      }
      eligibility.appendChild(
        el("p", "schp-detail-note", "Advisory only — this comparison is not a determination of eligibility. Confirm with the programme.")
      );
    } else {
      eligibility.appendChild(el("p", "schp-detail-note", "Add a profile to compare these published requirements with your situation."));
    }

    var application = section(body, "Application");
    var app = record.application;
    var deadlineRows = avail.deadlines.map(function (part) {
      return [part.label, SCHP.formatDeadline(part) + (part.instant && part.instant.getTime() < Date.now() ? " · passed" : "")];
    });
    factList(application, [
      ["Opens", app.opens || "Not published"],
      ["Rolling", app.rolling ? "Yes" : "No"],
      ["Deadline confidence", SCHP.LABELS.confidence[app.deadline_confidence] || app.deadline_confidence]
    ].concat(deadlineRows).concat([
      ["Process", app.process || null],
      ["Required", (app.requirements.mandatory || []).join(", ") || "Not stated"],
      ["Optional", (app.requirements.optional || []).join(", ") || null],
      ["Recommendations", app.recommendations.count !== null ? app.recommendations.count + " required" : (app.recommendations.notes || "Not stated")],
      ["Transcript", app.transcript.required === true ? "Required" : app.transcript.required === false ? "Not required" : "Not established"],
      ["Portfolio", app.portfolio.required === true ? "Required" : app.portfolio.required === false ? "Not required" : "Not established"],
      ["Interview", app.interviews.required === true ? "Required" : app.interviews.required === false ? "Not required" : "Not established"],
      ["Selection criteria", (app.selection_criteria || []).join(", ") || "Not stated"],
      ["Application fee", SCHP.formatMoney(record.costs.application_fee, record.costs.currency) || "Not stated"],
      ["Other costs", SCHP.formatMoney(record.costs.other_costs, record.costs.currency) || "Not stated"],
      ["Notes", app.notes || null]
    ]));

    if ((app.essays || []).length) {
      var essays = el("div", "schp-detail-section");
      essays.appendChild(el("h4", null, "Essays"));
      var essayList = el("ul", "schp-detail-list");
      app.essays.forEach(function (essay) {
        essayList.appendChild(
          el("li", null, essay.prompt + (essay.word_limit ? " (" + essay.word_limit + " words)" : "") + (essay.required ? "" : " — optional"))
        );
      });
      essays.appendChild(essayList);
      body.appendChild(essays);
    }

    var links = section(body, "Official links and sources");
    var linkList = el("ul", "schp-detail-list");
    [
      ["Official page", record.official_url],
      ["Application page", record.application_url]
    ].forEach(function (pair) {
      if (!pair[1]) return;
      var item = el("li");
      item.appendChild(linkNode(pair[1], pair[0]));
      linkList.appendChild(item);
    });
    (record.sources || []).forEach(function (source) {
      var item = el("li");
      item.appendChild(linkNode(source, source));
      linkList.appendChild(item);
    });
    links.appendChild(linkList);

    var tracking = section(body, "My tracking");
    buildTrackingFields(tracking, record);

    dialogState.opener = opener || null;
    els.dialog.showModal();
    els.detailClose.focus();
  }

  function buildTrackingFields(parent, record) {
    var entry = trackerEntry(record.cycle_id) || {};
    var grid = el("div", "schp-track-grid");

    var status = selectNode(
      [{ value: "", label: "Not tracked" }].concat(
        SCHP.TRACKING_STATUSES.map(function (item) {
          return { value: item.id, label: item.label };
        })
      ),
      entry.status || "",
      "schp-track-status"
    );
    status.addEventListener("change", function () {
      updateEntry(record, "status", status.value);
    });
    grid.appendChild(field("Status", status));

    var nextAction = el("input", "schp-track-next");
    nextAction.type = "text";
    nextAction.maxLength = 500;
    nextAction.value = entry.nextAction || "";
    nextAction.addEventListener("change", function () {
      updateEntry(record, "nextAction", nextAction.value);
    });
    grid.appendChild(field("Next action", nextAction));

    var reminder = el("input", "schp-track-reminder");
    reminder.type = "date";
    reminder.value = entry.reminder || "";
    reminder.addEventListener("change", function () {
      updateEntry(record, "reminder", reminder.value);
    });
    grid.appendChild(field("Reminder date (shown here only)", reminder));

    var received = el("input", "schp-track-received");
    received.type = "number";
    received.min = "0";
    received.step = "1";
    received.value = typeof entry.received === "number" ? entry.received : "";
    received.addEventListener("change", function () {
      updateEntry(record, "received", received.value === "" ? null : Number(received.value));
    });
    grid.appendChild(field("Award actually received", received));

    var currency = selectNode(
      [{ value: "", label: "Currency not stated" }].concat(
        CURRENCIES.map(function (code) {
          return { value: code, label: code };
        })
      ),
      entry.currency || record.award.currency || "",
      "schp-track-currency"
    );
    currency.addEventListener("change", function () {
      updateEntry(record, "currency", currency.value);
    });
    grid.appendChild(field("Currency of the received award", currency));

    var notes = el("textarea", "schp-track-notes");
    notes.maxLength = 4000;
    notes.value = entry.notes || "";
    notes.addEventListener("change", function () {
      updateEntry(record, "notes", notes.value);
    });
    var notesField = field("Notes", notes);
    notesField.className = "schp-field schp-field--wide";
    grid.appendChild(notesField);

    parent.appendChild(grid);
    parent.appendChild(
      el("p", "schp-detail-note", "Stored in this browser only. Advertised amounts are never counted as awards received.")
    );
  }

  function field(label, control) {
    var wrap = el("div", "schp-field");
    var id = "schp-t-" + Math.random().toString(36).slice(2, 8);
    control.id = id;
    var labelNode = el("label", null, label);
    labelNode.setAttribute("for", id);
    wrap.appendChild(labelNode);
    wrap.appendChild(control);
    return wrap;
  }

  function updateEntry(record, key, value) {
    var entry = tracker[record.cycle_id] || {
      status: "",
      notes: "",
      nextAction: "",
      reminder: "",
      received: null,
      currency: record.award.currency || ""
    };
    entry[key] = value;
    entry.updatedAt = new Date().toISOString();
    if (!entry.status) entry.status = "interested";
    tracker[record.cycle_id] = entry;
    saveTracker();
    render();
  }

  /* ── tracker panel ─────────────────────────────────────────────────────── */

  function renderTracker() {
    if (!els.trackerList) return;

    var ids = Object.keys(tracker).filter(function (id) {
      var record = recordById(id);
      return record && tracker[id].status;
    });

    els.trackerList.textContent = "";
    els.trackerEmpty.hidden = ids.length !== 0;

    ids.sort(function (a, b) {
      return (tracker[b].updatedAt || "").localeCompare(tracker[a].updatedAt || "");
    });

    ids.forEach(function (id) {
      var record = recordById(id);
      var entry = tracker[id];
      var card = el("div", "schp-track-card");

      var head = el("div", "schp-track-head");
      var info = el("div");
      info.appendChild(el("h3", "schp-track-title", record.title));
      info.appendChild(el("p", "schp-track-org", record.organization + " · " + SCHP.formatAward(record.award)));
      head.appendChild(info);
      var avail = SCHP.availability(record, new Date());
      head.appendChild(chip(avail.label, record.application.availability));
      card.appendChild(head);

      var grid = el("div", "schp-track-grid");

      var status = selectNode(
        SCHP.TRACKING_STATUSES.map(function (item) {
          return { value: item.id, label: item.label };
        }),
        entry.status
      );
      status.addEventListener("change", function () {
        entry.status = status.value;
        entry.updatedAt = new Date().toISOString();
        saveTracker();
        render();
      });
      grid.appendChild(field("Status", status));

      var nextAction = el("input");
      nextAction.type = "text";
      nextAction.maxLength = 500;
      nextAction.value = entry.nextAction || "";
      nextAction.addEventListener("change", function () {
        entry.nextAction = nextAction.value;
        entry.updatedAt = new Date().toISOString();
        saveTracker();
      });
      grid.appendChild(field("Next action", nextAction));

      var reminder = el("input");
      reminder.type = "date";
      reminder.value = entry.reminder || "";
      reminder.addEventListener("change", function () {
        entry.reminder = reminder.value;
        saveTracker();
      });
      grid.appendChild(field("Reminder date", reminder));

      var received = el("input");
      received.type = "number";
      received.min = "0";
      received.step = "1";
      received.value = typeof entry.received === "number" ? entry.received : "";
      received.addEventListener("change", function () {
        entry.received = received.value === "" ? null : Number(received.value);
        saveTracker();
        renderTracker();
      });
      grid.appendChild(field("Award received", received));

      var currency = selectNode(
        [{ value: "", label: "Currency not stated" }].concat(
          CURRENCIES.map(function (code) {
            return { value: code, label: code };
          })
        ),
        entry.currency || record.award.currency || ""
      );
      currency.addEventListener("change", function () {
        entry.currency = currency.value;
        saveTracker();
        renderTracker();
      });
      grid.appendChild(field("Currency", currency));

      var notes = el("textarea");
      notes.maxLength = 4000;
      notes.value = entry.notes || "";
      notes.addEventListener("change", function () {
        entry.notes = notes.value;
        saveTracker();
      });
      var notesField = field("Notes", notes);
      notesField.className = "schp-field schp-field--wide";
      grid.appendChild(notesField);

      card.appendChild(grid);

      var actions = el("div", "schp-track-actions");
      var remove = el("button", "schp-btn", "Remove from tracker");
      remove.type = "button";
      remove.addEventListener("click", function () {
        delete tracker[id];
        saveTracker();
        notify("Removed from this browser's scholarship tracker.");
        render();
      });
      actions.appendChild(remove);
      if (entry.reminder) {
        actions.appendChild(el("p", "schp-track-note", "Reminder " + entry.reminder + " · shown here only, never emailed"));
      }
      card.appendChild(actions);

      els.trackerList.appendChild(card);
    });

    renderMetrics(ids);
  }

  function renderMetrics(ids) {
    var saved = ids.length;
    var upcoming = 0;
    var submitted = 0;
    var totals = {};

    ids.forEach(function (id) {
      var record = recordById(id);
      var entry = tracker[id];
      var avail = SCHP.availability(record, new Date());
      if (avail.nextDeadline && avail.actionable) upcoming += 1;
      if (SCHP.SUBMITTED_STATUSES.indexOf(entry.status) !== -1) submitted += 1;
      if (typeof entry.received === "number" && entry.received > 0) {
        var currency = entry.currency || record.award.currency || "";
        totals[currency] = (totals[currency] || 0) + entry.received;
      }
    });

    els.metricSaved.textContent = String(saved);
    els.metricUpcoming.textContent = String(upcoming);
    els.metricSubmitted.textContent = String(submitted);

    var currencies = Object.keys(totals);
    if (!currencies.length) {
      els.metricAwards.textContent = "—";
    } else {
      els.metricAwards.textContent = currencies
        .sort()
        .map(function (code) {
          return SCHP.formatMoney(totals[code], code || null);
        })
        .join(" · ");
    }
  }

  /* ── profile panel ─────────────────────────────────────────────────────── */

  function fillStates() {
    if (!els.state) return;
    SCHP.US_STATES.forEach(function (pair) {
      var option = el("option", null, pair[1]);
      option.value = pair[0];
      els.state.appendChild(option);
    });
  }

  function fillProfileForm() {
    if (!els.profileForm) return;
    els.age.value = profile.age !== undefined ? profile.age : "";
    els.grade.value = profile.grade !== undefined ? profile.grade : "";
    els.gradYear.value = profile.graduationYear !== undefined ? profile.graduationYear : "";
    els.state.value = profile.state || "";
    els.gpa.value = profile.gpa !== undefined ? profile.gpa : "";
    els.gpaScale.value = profile.gpaScale !== undefined ? profile.gpaScale : "";
  }

  function readProfileForm() {
    var age = els.age.value === "" ? null : Number(els.age.value);
    var grade = els.grade.value === "" ? null : Number(els.grade.value);
    var gradYear = els.gradYear.value === "" ? null : Number(els.gradYear.value);
    var gpa = els.gpa.value === "" ? null : Number(els.gpa.value);
    var scale = els.gpaScale.value === "" ? null : Number(els.gpaScale.value);
    var state = els.state.value;
    var candidate = {};

    if (age !== null) {
      if (!isIntInRange(age, AGE_RANGE)) return { error: "Age must be between 10 and 30." };
      candidate.age = age;
    }
    if (grade !== null) {
      if (GRADE_VALUES.indexOf(grade) === -1) return { error: "Choose a grade between 9 and 12." };
      candidate.grade = grade;
    }
    if (gradYear !== null) {
      if (!isIntInRange(gradYear, GRAD_YEAR_RANGE)) return { error: "Graduation year looks out of range." };
      candidate.graduationYear = gradYear;
    }
    if (state) candidate.state = SCHP.stateKey(state);
    if (gpa !== null) {
      if (!(gpa >= 0 && gpa <= 100)) return { error: "GPA must be between 0 and 100." };
      candidate.gpa = gpa;
    }
    if (scale !== null) {
      if (GPA_SCALES.indexOf(scale) === -1) return { error: "Choose one of the listed GPA scales." };
      candidate.gpaScale = scale;
    }
    return { value: candidate };
  }

  function saveProfile() {
    var result = readProfileForm();
    if (result.error) {
      notify(result.error);
      return;
    }
    profile = result.value;
    writeJson(STORE.profile, profile);
    notify(storageWorks ? "Profile saved in this browser only." : "Profile could not be saved to this browser.");
    render();
  }

  function renderProfileSummary() {
    if (!els.profileSummary) return;
    if (!hasProfile()) {
      els.profileSummary.textContent = "No profile saved. Eligibility comparisons stay unavailable until you add one.";
      return;
    }
    var parts = [];
    if (profile.age !== undefined) parts.push("age " + profile.age);
    if (profile.grade !== undefined) parts.push("grade " + profile.grade);
    if (profile.graduationYear !== undefined) parts.push("class of " + profile.graduationYear);
    if (profile.state) parts.push(profile.state);
    if (profile.gpa !== undefined) parts.push("GPA " + profile.gpa);
    els.profileSummary.textContent = "Comparing against: " + parts.join(" · ") + ". Advisory only.";
  }

  /* ── tabs ──────────────────────────────────────────────────────────────── */

  function activateTab(name, focusTab) {
    var tabs = Array.prototype.slice.call(document.querySelectorAll(".schp-tab"));
    tabs.forEach(function (tab) {
      var active = tab.getAttribute("data-tab") === name;
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.setAttribute("tabindex", active ? "0" : "-1");
      if (active && focusTab) tab.focus();
    });
    document.querySelectorAll("[data-panel]").forEach(function (panel) {
      panel.hidden = panel.getAttribute("data-panel") !== name;
    });
  }

  function setupTabs() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll(".schp-tab"));
    if (!tabs.length) return;
    var nav = tabs[0].parentNode;
    nav.setAttribute("role", "tablist");
    tabs.forEach(function (tab) {
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", "schp-panel-" + tab.getAttribute("data-tab"));
      tab.addEventListener("click", function (event) {
        event.preventDefault();
        activateTab(tab.getAttribute("data-tab"), false);
        if (history.replaceState) {
          history.replaceState(null, "", "#schp-panel-" + tab.getAttribute("data-tab"));
        }
      });
      tab.addEventListener("keydown", function (event) {
        var index = tabs.indexOf(tab);
        if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
          event.preventDefault();
          var next = (index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
          activateTab(tabs[next].getAttribute("data-tab"), true);
        }
      });
    });
    var initial = "discover";
    if (window.location.hash === "#schp-panel-tracker") initial = "tracker";
    if (window.location.hash === "#schp-panel-profile") initial = "profile";
    activateTab(initial, false);
  }

  /* ── wiring ────────────────────────────────────────────────────────────── */

  function collectControls() {
    var nodes = {
      search: document.getElementById("schp-search"),
      eligibility: document.getElementById("schp-eligibility"),
      deadline: document.getElementById("schp-deadline"),
      sort: document.getElementById("schp-sort"),
      category: document.getElementById("schp-category"),
      availability: document.getElementById("schp-availability"),
      award: document.getElementById("schp-award"),
      currency: document.getElementById("schp-currency"),
      deferred: document.getElementById("schp-deferred"),
      stateOpen: document.getElementById("schp-my-state"),
      savedOnly: document.getElementById("schp-saved-only")
    };
    Object.keys(nodes).forEach(function (key) {
      var node = nodes[key];
      if (!node) return;
      node.addEventListener("input", function () {
        state.filters[key] = node.type === "checkbox" ? node.checked : node.value;
        render();
      });
      node.addEventListener("change", function () {
        state.filters[key] = node.type === "checkbox" ? node.checked : node.value;
        render();
      });
    });
  }

  function init() {
    els = {
      results: document.getElementById("schp-results"),
      count: document.getElementById("schp-count"),
      note: document.getElementById("schp-view-note"),
      empty: document.getElementById("schp-empty"),
      emptyText: document.getElementById("schp-empty-text"),
      trackerList: document.getElementById("schp-tracker-list"),
      trackerEmpty: document.getElementById("schp-tracker-empty"),
      trackerMsg: document.getElementById("schp-tracker-msg"),
      profileMsg: document.getElementById("schp-profile-msg"),
      profileSummary: document.getElementById("schp-profile-summary"),
      profileForm: document.getElementById("schp-profile-form"),
      age: document.getElementById("schp-p-age"),
      grade: document.getElementById("schp-p-grade"),
      gradYear: document.getElementById("schp-p-gradyear"),
      state: document.getElementById("schp-p-state"),
      gpa: document.getElementById("schp-p-gpa"),
      gpaScale: document.getElementById("schp-p-gpascale"),
      metricSaved: document.getElementById("schp-metric-saved"),
      metricUpcoming: document.getElementById("schp-metric-upcoming"),
      metricSubmitted: document.getElementById("schp-metric-submitted"),
      metricAwards: document.getElementById("schp-metric-awards"),
      dialog: document.getElementById("schp-detail"),
      detailBody: document.getElementById("schp-detail-body"),
      detailTitle: document.getElementById("schp-detail-title"),
      detailOrg: document.getElementById("schp-detail-org"),
      detailClose: document.getElementById("schp-detail-close")
    };

    if (records.length === 0) {
      var emptyTitle = els.empty && els.empty.querySelector(".schp-empty-title");
      if (emptyTitle) emptyTitle.textContent = "No scholarship records have been published yet.";
      if (dataset.invalid && els.emptyText) els.emptyText.textContent = "The embedded dataset could not be read.";
    }

    fillStates();
    fillProfileForm();
    collectControls();
    setupTabs();

    var reset = document.getElementById("schp-reset");
    if (reset) reset.addEventListener("click", resetFilters);
    var emptyReset = document.getElementById("schp-empty-reset");
    if (emptyReset) emptyReset.addEventListener("click", resetFilters);

    var save = document.getElementById("schp-profile-save");
    if (save) save.addEventListener("click", saveProfile);
    var clearProfile = document.getElementById("schp-profile-clear");
    if (clearProfile) {
      clearProfile.addEventListener("click", function () {
        profile = {};
        removeKey(STORE.profile);
        fillProfileForm();
        notify("Profile cleared from this browser.");
        render();
      });
    }

    var clearTracker = document.getElementById("schp-clear-tracker");
    if (clearTracker) {
      clearTracker.addEventListener("click", function () {
        if (!window.confirm("Delete your scholarship bookmarks, notes and received-award amounts from this browser?")) return;
        tracker = {};
        removeKey(STORE.tracker);
        notify("Scholarship tracker data deleted from this browser. The engineering tracker is untouched.");
        render();
      });
    }

    if (els.detailClose) {
      els.detailClose.addEventListener("click", function () {
        els.dialog.close();
      });
    }
    if (els.dialog) {
      els.dialog.addEventListener("close", function () {
        if (dialogState.opener && document.body.contains(dialogState.opener)) dialogState.opener.focus();
        dialogState.opener = null;
      });
    }

    render();
    if (!storageWorks) {
      notify("This browser is blocking local storage, so bookmarks and notes will only last until you reload.");
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
