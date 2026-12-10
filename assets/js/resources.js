/**
 * Student Resources Hub — client behaviour.
 *
 * Progressive enhancement only: the page is complete and readable without this
 * file. Nothing here is required to see the dataset, and no content is hidden
 * behind an observer or an animation.
 *
 * Rules this file follows (see
 * design-reference/Aerospace-Mission-Control/opportunities-data-contract.md):
 *  - No innerHTML anywhere. Everything is built with createElement/textContent.
 *  - Outbound URLs go through TPRResourcesData.safeUrl(), which allows http(s)
 *    only.
 *  - Personal data lives in its own storage key and is never written into the
 *    research dataset, the DOM dataset payload, or anything exported as data.
 *  - Research data is validated by TPRResourcesData.validateDataset() before
 *    it is used, cached, imported or restored.
 *  - Merges are timestamp-aware at record level, so an older record never
 *    overwrites a newer one.
 *  - Nothing is scheduled, pushed or emailed. Reminder dates are display only.
 */
(function () {
  'use strict';

  var STORE = {
    personal: 'tpr.resources.v1.personal',
    dataset: 'tpr.resources.v1.datasetCache',
    prefs: 'tpr.resources.v1.prefs'
  };

  var FILTER_IDS = [
    'ress-filter-search',
    'ress-filter-category',
    'ress-filter-discipline',
    'ress-filter-availability',
    'ress-filter-relevance',
    'ress-filter-format',
    'ress-filter-region',
    'ress-filter-grade',
    'ress-filter-age',
    'ress-filter-cost',
    'ress-filter-deadline',
    'ress-filter-sort'
  ];

  var VIEWS = ['overview', 'explore', 'tracker', 'watchlist'];

  var STATUSES = [
    ['not_started', 'Not started'],
    ['interested', 'Interested'],
    ['preparing', 'Preparing'],
    ['applied', 'Applied'],
    ['interview', 'Interview'],
    ['waitlisted', 'Waitlisted'],
    ['accepted', 'Accepted'],
    ['rejected', 'Rejected'],
    ['not_pursuing', 'Not pursuing'],
    ['watch_next_cycle', 'Watch next cycle'],
    ['completed', 'Completed']
  ];

  var CATEGORY_LABELS = {
    employment_internship: 'Internships',
    engineering_apprenticeship: 'Apprenticeships',
    university_research: 'University research',
    mentored_research_program: 'Mentored research programmes',
    mentored_technical_project: 'Mentored technical projects',
    educational_program: 'Camps & courses',
    competition: 'Competitions',
    community_organization: 'Organisations & clubs',
    outreach_target: 'Direct outreach'
  };

  var AVAILABILITY_LABELS = {
    open_verified: 'Verified open',
    open_reported: 'Reported open',
    expected: 'Expected to open',
    conditional: 'Conditionally open',
    rolling: 'Rolling',
    closed: 'Closed',
    unknown: 'Unconfirmed',
    watch: 'On watch',
    not_applicable: 'Not an application'
  };

  var RELEVANCE_LABELS = {
    high: 'High relevance',
    moderate: 'Moderate relevance',
    exploratory: 'Exploratory',
    low: 'Low relevance'
  };

  var DISCIPLINE_LABELS = {
    aerospace: 'Aerospace',
    rocketry_propulsion: 'Rocketry & propulsion',
    mechanical: 'Mechanical',
    robotics: 'Robotics',
    embedded_avionics: 'Embedded & avionics',
    electronics: 'Electronics',
    cad_simulation: 'CAD & simulation',
    prototyping: 'Prototyping',
    manufacturing_testing: 'Manufacturing & testing',
    lab_research: 'Lab research'
  };

  var ELIGIBILITY_STATUS_LABELS = {
    stated: 'Published requirements stated',
    conditional: 'Published requirements are conditional',
    unknown: 'Published requirements not established'
  };

  var AGE_REFERENCE_LABELS = {
    program_start: 'Measured at program start',
    application_deadline: 'Measured at application deadline',
    unknown: 'Reference date not stated'
  };

  var CITIZENSHIP_LABELS = {
    any: 'No citizenship restriction stated',
    us_citizen: 'U.S. citizen',
    us_person: 'U.S. person',
    unknown: 'Not stated'
  };

  var RESIDENCY_LABELS = {
    any: 'No residency restriction stated',
    national: 'National',
    state: 'State',
    local: 'Local',
    unknown: 'Not stated'
  };

  var COST_TYPE_LABELS = {
    free: 'Free',
    paid: 'Paid',
    stipend: 'Stipend',
    mixed: 'Mixed',
    unknown: 'Not stated'
  };

  var SELECTIVITY_LABELS = {
    open: 'Open',
    competitive: 'Competitive',
    highly_selective: 'Highly selective',
    unknown: 'Not stated'
  };

  var DEADLINE_CONFIDENCE_LABELS = {
    confirmed: 'Confirmed',
    reported: 'Reported',
    expected: 'Expected',
    unknown: 'Unknown'
  };

  var RELEVANCE_RANK = { high: 0, moderate: 1, exploratory: 2, low: 3 };

  // Internships and real research lead the default (relevance) sort without
  // hiding anything else: every category stays reachable.
  var CATEGORY_RANK = {
    employment_internship: 0,
    university_research: 0,
    engineering_apprenticeship: 1,
    mentored_research_program: 1,
    mentored_technical_project: 1,
    competition: 2,
    educational_program: 3,
    community_organization: 4,
    outreach_target: 5
  };

  var dataApi = typeof window !== 'undefined' ? window.TPRResourcesData : null;
  var root = document.getElementById('ress-tabs');
  if (!root) return;

  var state = {
    dataset: null,
    personal: {},
    prefs: { view: 'overview', mode: 'card', filters: {} },
    view: 'overview',
    storageOk: true,
    usingCachedCopy: false,
    publishedGeneratedAt: null,
    mergedGeneratedAt: null,
    openDetails: {}
  };

  var staticRemoved = false;

  // ── small DOM helpers ────────────────────────────────────────────────────

  function $(id) {
    return document.getElementById(id);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function link(raw, text, className) {
    var href = dataApi ? dataApi.safeUrl(raw) : null;
    if (!href) return el('span', className, text);
    var anchor = el('a', className, text);
    anchor.href = href;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    return anchor;
  }

  function clear(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function replaceChildren(node, children) {
    if (!node) return;
    clear(node);
    children.forEach(function (child) {
      node.appendChild(child);
    });
  }

  function setText(id, value) {
    var node = $(id);
    if (node) node.textContent = String(value);
  }

  function captureFocus() {
    var active = document.activeElement;
    if (!active || active === document.body) return null;
    var snapshot = { id: active.id || null };
    if (snapshot.id && typeof active.selectionStart === 'number') {
      snapshot.start = active.selectionStart;
      snapshot.end = active.selectionEnd;
    }
    return snapshot;
  }

  function restoreFocus(snapshot) {
    if (!snapshot || !snapshot.id) return;
    var node = document.getElementById(snapshot.id);
    if (!node || typeof node.focus !== 'function') return;
    node.focus();
    if (typeof snapshot.start === 'number' && typeof node.setSelectionRange === 'function') {
      try {
        node.setSelectionRange(snapshot.start, snapshot.end);
      } catch (error) {
        // Some input types do not support selection ranges.
      }
    }
  }

  // ── storage (all failures degrade to read-only, never to a crash) ────────

  function readStore(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      if (!raw) return fallback;
      return JSON.parse(raw);
    } catch (error) {
      state.storageOk = false;
      return fallback;
    }
  }

  function writeStore(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (error) {
      state.storageOk = false;
      return false;
    }
  }

  function removeStore(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (error) {
      state.storageOk = false;
    }
  }

  function savePersonal() {
    if (!writeStore(STORE.personal, state.personal)) {
      message('This browser is blocking local storage, so changes cannot be kept.');
    }
  }

  // ── preferences ──────────────────────────────────────────────────────────

  function normalizePrefs(raw) {
    var prefs = { view: 'overview', mode: 'card', filters: {} };
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return prefs;
    if (VIEWS.indexOf(raw.view) !== -1) prefs.view = raw.view;
    if (raw.mode === 'list' || raw.mode === 'card') prefs.mode = raw.mode;
    var filters = raw.filters && typeof raw.filters === 'object' ? raw.filters : {};
    FILTER_IDS.forEach(function (id) {
      if (typeof filters[id] === 'string') prefs.filters[id] = filters[id];
    });
    return prefs;
  }

  function capturePrefs() {
    var values = {};
    FILTER_IDS.forEach(function (id) {
      var node = $(id);
      if (node) values[id] = node.value;
    });
    return {
      view: state.view,
      mode: gridMode(),
      filters: values
    };
  }

  function savePrefs() {
    state.prefs = capturePrefs();
    writeStore(STORE.prefs, state.prefs);
  }

  function applyPrefs() {
    var filters = state.prefs.filters || {};
    FILTER_IDS.forEach(function (id) {
      var node = $(id);
      if (node && Object.prototype.hasOwnProperty.call(filters, id)) {
        node.value = filters[id];
      }
    });
    applyViewMode(state.prefs.mode === 'list' ? 'list' : 'card');
  }

  function gridMode() {
    var grid = $('ress-grid');
    return grid && grid.getAttribute('data-mode') === 'list' ? 'list' : 'card';
  }

  function applyViewMode(mode) {
    var grid = $('ress-grid');
    var toggle = $('ress-view-toggle');
    if (grid) grid.setAttribute('data-mode', mode === 'list' ? 'list' : 'card');
    if (toggle) {
      toggle.setAttribute('aria-pressed', mode === 'list' ? 'true' : 'false');
      toggle.textContent = mode === 'list' ? 'Card view' : 'List view';
    }
  }

  // ── formatting ───────────────────────────────────────────────────────────

  function daysUntil(iso) {
    if (!iso || typeof iso !== 'string') return null;
    var parts = iso.split('-');
    if (parts.length !== 3) return null;
    var target = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    if (isNaN(target.getTime())) return null;
    var now = new Date();
    var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.round((target.getTime() - today.getTime()) / 86400000);
  }

  function money(value, currency) {
    var amount = Number(value).toLocaleString('en-US');
    if (currency && currency !== 'USD') return currency + ' ' + amount;
    return '$' + amount;
  }

  function deadlineInfo(record) {
    var dates = record.dates || {};
    if (!dates.deadline) {
      return {
        text: dates.notes ? 'No fixed date' : 'Not published',
        urgent: false
      };
    }
    var days = daysUntil(dates.deadline);
    if (days === null) return { text: dates.deadline, urgent: false };
    if (days === 0) return { text: dates.deadline + ' · today', urgent: true };
    if (days > 0) {
      return {
        text: dates.deadline + ' · ' + days + ' day' + (days === 1 ? '' : 's') + ' left',
        urgent: days <= 14
      };
    }
    return { text: dates.deadline + ' · ' + Math.abs(days) + ' days ago', urgent: false };
  }

  function costText(cost) {
    if (!cost) return 'Not stated';
    var parts = [];
    if (typeof cost.stipend === 'number') parts.push(money(cost.stipend, cost.currency) + ' stipend');
    if (typeof cost.tuition_min === 'number') {
      if (typeof cost.tuition_max === 'number' && cost.tuition_max !== cost.tuition_min) {
        parts.push(
          money(cost.tuition_min, cost.currency) + '–' + money(cost.tuition_max, cost.currency)
        );
      } else {
        parts.push(money(cost.tuition_min, cost.currency));
      }
    }
    if (typeof cost.application_fee === 'number') {
      parts.push(money(cost.application_fee, cost.currency) + ' application fee');
    }
    if (parts.length) return parts.join(' · ');
    if (cost.cost_type === 'free') return 'Free';
    if (cost.cost_type === 'stipend') return 'Paid (amount not stated)';
    return 'Not stated';
  }

  function eligibilityText(eligibility) {
    if (!eligibility) return 'Not stated';
    var parts = [];
    if (typeof eligibility.grade_min === 'number') {
      if (
        typeof eligibility.grade_max === 'number' &&
        eligibility.grade_max !== eligibility.grade_min
      ) {
        parts.push('Grades ' + eligibility.grade_min + '–' + eligibility.grade_max);
      } else {
        parts.push('Grade ' + eligibility.grade_min);
      }
    }
    if (typeof eligibility.min_age === 'number') {
      if (typeof eligibility.max_age === 'number' && eligibility.max_age !== eligibility.min_age) {
        parts.push('Ages ' + eligibility.min_age + '–' + eligibility.max_age);
      } else {
        parts.push('Age ' + eligibility.min_age + '+');
      }
    }
    if (eligibility.residency && eligibility.residency.requirement === 'local') {
      parts.push('Local students');
    }
    if (!parts.length) {
      return eligibility.status === 'unknown' ? 'Not stated' : 'See the official site';
    }
    return parts.join(' · ');
  }

  function formatText(record) {
    if (record.format === 'in_person') return 'In person';
    if (record.format === 'hybrid') return 'Hybrid';
    if (record.format === 'remote') return 'Remote';
    return 'Not stated';
  }

  function locationText(location) {
    if (!location) return 'Not stated';
    var parts = [];
    if (location.city) parts.push(location.city);
    if (location.region) parts.push(location.region);
    if (location.country) parts.push(location.country);
    if (location.remote) parts.push('Remote');
    if (location.notes) parts.push(location.notes);
    return parts.length ? parts.join(', ') : 'Not stated';
  }

  function durationText(duration) {
    if (!duration) return 'Not stated';
    var parts = [];
    if (typeof duration.weeks_min === 'number' && typeof duration.weeks_max === 'number') {
      parts.push(
        duration.weeks_min === duration.weeks_max
          ? duration.weeks_min + ' week' + (duration.weeks_min === 1 ? '' : 's')
          : duration.weeks_min + '–' + duration.weeks_max + ' weeks'
      );
    } else if (typeof duration.weeks_min === 'number') {
      parts.push('At least ' + duration.weeks_min + ' week' + (duration.weeks_min === 1 ? '' : 's'));
    } else if (typeof duration.weeks_max === 'number') {
      parts.push('Up to ' + duration.weeks_max + ' week' + (duration.weeks_max === 1 ? '' : 's'));
    }
    if (duration.notes) parts.push(duration.notes);
    return parts.length ? parts.join(' · ') : 'Not stated';
  }

  function dateText(value) {
    return value || 'Not stated';
  }

  function deadlineDateText(dates) {
    if (!dates || !dates.deadline) return dates && dates.notes ? dates.notes : 'Not published';
    var confidence = DEADLINE_CONFIDENCE_LABELS[dates.deadline_confidence] || 'Unknown';
    return dates.deadline + ' (' + confidence.toLowerCase() + ')';
  }

  function ageText(eligibility) {
    if (!eligibility) return 'Not stated';
    var min = eligibility.min_age;
    var max = eligibility.max_age;
    var text;
    if (typeof min === 'number' && typeof max === 'number') {
      text = min === max ? 'Age ' + min : 'Ages ' + min + '–' + max;
    } else if (typeof min === 'number') {
      text = 'Age ' + min + '+';
    } else if (typeof max === 'number') {
      text = 'Up to age ' + max;
    } else {
      text = 'Not stated';
    }
    if (text !== 'Not stated' && eligibility.age_reference) {
      text += ' · ' + (AGE_REFERENCE_LABELS[eligibility.age_reference] || 'Reference date not stated');
    }
    return text;
  }

  function gradeText(eligibility) {
    if (!eligibility) return 'Not stated';
    var min = eligibility.grade_min;
    var max = eligibility.grade_max;
    if (typeof min === 'number' && typeof max === 'number') {
      return min === max ? 'Grade ' + min : 'Grades ' + min + '–' + max;
    }
    if (typeof min === 'number') return 'Grade ' + min + '+';
    if (typeof max === 'number') return 'Up to grade ' + max;
    return 'Not stated';
  }

  function listText(values) {
    if (!Array.isArray(values) || !values.length) return 'Not stated';
    return values.join(' · ');
  }

  function personal(cycleId) {
    var entry = state.personal[cycleId];
    return {
      status: (entry && entry.status) || 'not_started',
      note: (entry && entry.note) || '',
      favorite: Boolean(entry && entry.favorite),
      next_action: (entry && entry.next_action) || '',
      reminder_on: (entry && entry.reminder_on) || '',
      updated_at: (entry && entry.updated_at) || null
    };
  }

  function isSaved(cycleId) {
    return personal(cycleId).favorite;
  }

  function isTracked(cycleId) {
    return dataApi ? dataApi.isTrackedEntry(state.personal[cycleId]) : false;
  }

  function saveButtonState(button, cycleId) {
    var saved = isSaved(cycleId);
    button.setAttribute('aria-pressed', saved ? 'true' : 'false');
    button.textContent = saved ? 'Saved' : 'Save';
    var title = button.getAttribute('data-title') || 'this opportunity';
    button.setAttribute('aria-label', (saved ? 'Remove ' : 'Save ') + title);
  }

  function syncPersonalControls(cycleId) {
    var entry = personal(cycleId);
    var cards = document.querySelectorAll('[data-cycle-id="' + cycleId + '"]');
    Array.prototype.forEach.call(cards, function (card) {
      var save = card.querySelector('.ress-save');
      if (save) saveButtonState(save, cycleId);

      var status = card.querySelector('[data-personal-field="status"]');
      if (status) status.value = entry.status;

      var note = card.querySelector('[data-personal-field="note"]');
      if (note && document.activeElement !== note) note.value = entry.note;

      var nextAction = card.querySelector('[data-personal-field="next_action"]');
      if (nextAction && document.activeElement !== nextAction) nextAction.value = entry.next_action;

      var reminder = card.querySelector('[data-personal-field="reminder_on"]');
      if (reminder) reminder.value = entry.reminder_on;
    });
  }

  function updatePersonal(cycleId, patch, options) {
    options = options || {};
    var beforeTracked = isTracked(cycleId);
    var next = personal(cycleId);
    Object.keys(patch).forEach(function (key) {
      next[key] = patch[key];
    });
    next.updated_at = new Date().toISOString().slice(0, 10);
    state.personal[cycleId] = next;
    savePersonal();
    syncPersonalControls(cycleId);
    renderSavedCount();

    if (options.tracker === 'now') {
      renderTracker();
    } else if (options.tracker === 'auto' && beforeTracked !== isTracked(cycleId)) {
      renderTracker();
    }
  }

  // ── shared row rendering ─────────────────────────────────────────────────

  function chip(record) {
    var label = AVAILABILITY_LABELS[record.availability] || record.availability;
    return el('span', 'ress-chip ress-chip--' + record.availability, label);
  }

  function verificationLine(record) {
    var info = dataApi.verificationInfo(record);
    var line = el('p', 'ress-row-verify');
    line.appendChild(
      el('span', 'ress-relevance', RELEVANCE_LABELS[record.relevance.level] || record.relevance.level)
    );
    line.appendChild(document.createTextNode(info.text));
    return line;
  }

  /** `flags` are the compact classification labels the Overview adds. */
  function compactRow(record, flags) {
    var item = el('li', 'ress-row');
    item.setAttribute('data-cycle-id', record.cycle_id);

    var head = el('div', 'ress-row-head');
    var title = el('h4', 'ress-row-title');
    title.appendChild(link(record.official_url, record.title));
    head.appendChild(title);
    head.appendChild(chip(record));
    item.appendChild(head);

    item.appendChild(el('p', 'ress-row-org', record.organization));

    var meta = el('p', 'ress-row-meta');
    meta.appendChild(el('span', 'ress-mono', CATEGORY_LABELS[record.category] || record.category));
    var deadline = deadlineInfo(record);
    meta.appendChild(el('span', 'ress-mono' + (deadline.urgent ? ' ress-urgent' : ''), deadline.text));
    item.appendChild(meta);

    if (flags && flags.length) {
      var flagLine = el('p', 'ress-row-flags');
      flags.forEach(function (label) {
        flagLine.appendChild(el('span', 'ress-flag', label));
      });
      item.appendChild(flagLine);
    }

    item.appendChild(el('p', 'ress-row-summary', record.summary));

    if (record.dates && record.dates.notes) {
      item.appendChild(el('p', 'ress-row-note', record.dates.notes));
    }
    item.appendChild(el('p', 'ress-row-note', provenanceText(record)));
    item.appendChild(verificationLine(record));

    return item;
  }

  /** "Added" is provenance; "changed" is a material program update, not a re-check. */
  function provenanceText(record) {
    var verification = record.verification || {};
    var text = 'Added to this dataset ' + (verification.imported_at || 'unknown date');
    if (verification.material_change) {
      text += ' · changed: ' + verification.material_change;
    }
    return text;
  }

  function factRow(label, value, urgent) {
    var wrap = el('div');
    wrap.appendChild(el('dt', null, label));
    wrap.appendChild(el('dd', urgent ? 'ress-urgent' : null, value));
    return wrap;
  }

  function card(record, scope) {
    scope = scope || 'explore';
    var item = el('li', 'ress-card');
    item.setAttribute('data-cycle-id', record.cycle_id);

    var head = el('div', 'ress-card-head');
    var title = el('h3', 'ress-card-title');
    title.appendChild(link(record.official_url, record.title));
    head.appendChild(title);
    head.appendChild(chip(record));
    item.appendChild(head);

    item.appendChild(el('p', 'ress-card-org', record.organization));

    var summary = el('p', 'ress-card-summary', record.summary);
    item.appendChild(summary);

    var facts = el('dl', 'ress-card-facts');
    var deadline = deadlineInfo(record);
    facts.appendChild(factRow('Deadline', deadline.text, deadline.urgent));
    facts.appendChild(factRow('Cost', costText(record.cost)));
    facts.appendChild(factRow('Eligibility', eligibilityText(record.eligibility)));
    facts.appendChild(factRow('Format', formatText(record)));
    if (record.dates && record.dates.notes) {
      facts.appendChild(factRow('Timing', record.dates.notes, false));
    }
    facts.appendChild(factRow('Dataset', provenanceText(record)));
    item.appendChild(facts);

    item.appendChild(verificationLine(record));

    var actions = el('div', 'ress-card-actions');

    var saveButton = el('button', 'ress-save', isSaved(record.cycle_id) ? 'Saved' : 'Save');
    saveButton.type = 'button';
    saveButton.id = 'save-' + scope + '-' + record.cycle_id;
    saveButton.setAttribute('data-title', record.title);
    saveButtonState(saveButton, record.cycle_id);
    saveButton.addEventListener('click', function () {
      updatePersonal(record.cycle_id, { favorite: !isSaved(record.cycle_id) }, { tracker: 'now' });
    });
    actions.appendChild(saveButton);

    var detailKey = scope + ':' + record.cycle_id;
    var detail = el('div', 'ress-detail');
    detail.id = 'detail-' + scope + '-' + record.cycle_id;
    detail.hidden = !state.openDetails[detailKey];

    var expandButton = el('button', 'ress-expand', 'Details & application');
    expandButton.type = 'button';
    expandButton.id = 'expand-' + scope + '-' + record.cycle_id;
    expandButton.setAttribute('aria-expanded', state.openDetails[detailKey] ? 'true' : 'false');
    expandButton.setAttribute('aria-controls', detail.id);
    expandButton.addEventListener('click', function () {
      var open = detail.hidden;
      detail.hidden = !open;
      state.openDetails[detailKey] = open;
      expandButton.setAttribute('aria-expanded', open ? 'true' : 'false');
      expandButton.textContent = open ? 'Hide details' : 'Details & application';
    });
    actions.appendChild(expandButton);
    item.appendChild(actions);

    detail.appendChild(detailContent(record, scope));
    item.appendChild(detail);

    return item;
  }

  function detailSection(title) {
    var section = el('section', 'ress-detail-section');
    section.appendChild(el('h4', null, title));
    var facts = el('dl', 'ress-detail-facts');
    section.appendChild(facts);
    section._facts = facts;
    return section;
  }

  function appendFact(section, label, value) {
    if (!section || !section._facts) return;
    var wrap = el('div', 'ress-detail-fact');
    wrap.appendChild(el('dt', null, label));
    var dd = el('dd');
    if (value instanceof Node) {
      dd.appendChild(value);
    } else {
      dd.textContent = value === null || value === undefined || value === '' ? 'Not stated' : String(value);
    }
    wrap.appendChild(dd);
    section._facts.appendChild(wrap);
  }

  function listNode(values) {
    var list = el('ul', 'ress-detail-list');
    values.forEach(function (value) {
      list.appendChild(el('li', null, value));
    });
    return list;
  }

  function appendListFact(section, label, values) {
    appendFact(
      section,
      label,
      Array.isArray(values) && values.length ? listNode(values) : 'Not stated'
    );
  }

  function appendLinkFact(section, label, url, text) {
    var href = dataApi.safeUrl(url);
    appendFact(section, label, href ? link(href, text || href) : 'Not stated');
  }

  function appendSourcesFact(section, label, sources) {
    if (!Array.isArray(sources) || !sources.length) {
      appendFact(section, label, 'No supporting sources recorded');
      return;
    }
    var list = el('ul', 'ress-detail-list');
    sources.forEach(function (source, index) {
      var item = el('li');
      var href = dataApi.safeUrl(source);
      if (href) {
        item.appendChild(link(href, source));
      } else {
        item.textContent = 'Invalid source URL';
      }
      list.appendChild(item);
    });
    appendFact(section, label, list);
  }

  function detailContent(record, scope) {
    var wrap = el('div', 'ress-detail-content');

    if (record.category === 'outreach_target' || record.availability === 'not_applicable') {
      wrap.appendChild(
        el(
          'p',
          'ress-detail-flag',
          'Direct outreach target — this is an organisation to contact, not an application programme.'
        )
      );
    }
    if (record.availability === 'closed') {
      wrap.appendChild(
        el('p', 'ress-detail-flag', 'Closed — kept in this dataset for the next application cycle.')
      );
    }

    var program = detailSection('Program');
    appendFact(program, 'Organization', record.organization);
    appendFact(program, 'Description', record.summary);
    appendLinkFact(program, 'Official website', record.official_url, record.official_url || 'Official website');
    if (record.application_url) {
      appendLinkFact(program, 'Application', record.application_url, 'Open the application page');
    } else {
      appendFact(program, 'Application', 'No separate application link published');
    }
    wrap.appendChild(program);

    var technical = detailSection('Technical experience');
    appendFact(
      technical,
      'Disciplines',
      (record.disciplines || [])
        .map(function (discipline) {
          return DISCIPLINE_LABELS[discipline] || discipline;
        })
        .join(' · ') || 'Not stated'
    );
    appendListFact(technical, 'Responsibilities', record.responsibilities);
    appendListFact(technical, 'Deliverables', record.deliverables);
    appendFact(
      technical,
      'Relevance',
      (RELEVANCE_LABELS[record.relevance.level] || record.relevance.level) +
        ' — ' +
        record.relevance.rationale
    );
    wrap.appendChild(technical);

    var eligibility = detailSection('Eligibility');
    appendFact(
      eligibility,
      'Published requirements',
      ELIGIBILITY_STATUS_LABELS[record.eligibility.status] || record.eligibility.status
    );
    appendFact(eligibility, 'Age', ageText(record.eligibility));
    appendFact(
      eligibility,
      'Age reference',
      AGE_REFERENCE_LABELS[record.eligibility.age_reference] || 'Reference date not stated'
    );
    appendFact(eligibility, 'Grades', gradeText(record.eligibility));
    appendListFact(
      eligibility,
      'Academic prerequisites',
      record.academic_prerequisites.required
    );
    appendListFact(
      eligibility,
      'Recommended preparation',
      record.academic_prerequisites.recommended
    );
    if (record.academic_prerequisites.notes) {
      appendFact(eligibility, 'Prerequisite notes', record.academic_prerequisites.notes);
    }
    appendFact(
      eligibility,
      'Citizenship',
      CITIZENSHIP_LABELS[record.eligibility.citizenship.requirement] +
        (record.eligibility.citizenship.notes
          ? ' · ' + record.eligibility.citizenship.notes
          : '')
    );
    var work = record.eligibility.work_authorization;
    appendFact(
      eligibility,
      'Work authorization',
      (work.required === true
        ? 'Required'
        : work.required === false
          ? 'Not required'
          : 'Not established') + (work.notes ? ' · ' + work.notes : '')
    );
    var residency = record.eligibility.residency;
    appendFact(
      eligibility,
      'Residency',
      (RESIDENCY_LABELS[residency.requirement] || 'Not stated') +
        (residency.states && residency.states.length
          ? ' · ' + residency.states.join(', ')
          : '') +
        (residency.notes ? ' · ' + residency.notes : '')
    );
    if (record.eligibility.notes) {
      appendFact(eligibility, 'Unresolved conditions', record.eligibility.notes);
    }
    wrap.appendChild(eligibility);

    var logistics = detailSection('Logistics');
    appendFact(logistics, 'Location', locationText(record.location));
    appendFact(logistics, 'Format', formatText(record));
    appendFact(
      logistics,
      'Residential',
      record.residential.available === true
        ? 'Available' + (record.residential.notes ? ' · ' + record.residential.notes : '')
        : record.residential.available === false
          ? 'Not available' + (record.residential.notes ? ' · ' + record.residential.notes : '')
          : 'Not stated' + (record.residential.notes ? ' · ' + record.residential.notes : '')
    );
    appendFact(logistics, 'Applications open', dateText(record.dates.opens));
    appendFact(logistics, 'Deadline', deadlineDateText(record.dates));
    appendFact(logistics, 'Program starts', dateText(record.dates.program_start));
    appendFact(logistics, 'Program ends', dateText(record.dates.program_end));
    appendFact(logistics, 'Rolling', record.dates.rolling ? 'Yes' : 'No');
    if (record.dates.notes) appendFact(logistics, 'Timing notes', record.dates.notes);
    appendFact(logistics, 'Duration', durationText(record.duration));
    wrap.appendChild(logistics);

    var cost = detailSection('Cost and selectivity');
    appendFact(cost, 'Cost type', COST_TYPE_LABELS[record.cost.cost_type] || record.cost.cost_type);
    if (typeof record.cost.tuition_min === 'number' || typeof record.cost.tuition_max === 'number') {
      var tuition;
      if (typeof record.cost.tuition_min === 'number' && typeof record.cost.tuition_max === 'number') {
        tuition =
          record.cost.tuition_min === record.cost.tuition_max
            ? money(record.cost.tuition_min, record.cost.currency)
            : money(record.cost.tuition_min, record.cost.currency) +
              '–' +
              money(record.cost.tuition_max, record.cost.currency);
      } else if (typeof record.cost.tuition_min === 'number') {
        tuition = 'From ' + money(record.cost.tuition_min, record.cost.currency);
      } else {
        tuition = 'Up to ' + money(record.cost.tuition_max, record.cost.currency);
      }
      appendFact(cost, 'Tuition', tuition);
    } else {
      appendFact(cost, 'Tuition', 'Not stated');
    }
    appendFact(
      cost,
      'Application fee',
      typeof record.cost.application_fee === 'number'
        ? money(record.cost.application_fee, record.cost.currency)
        : 'Not stated'
    );
    appendFact(
      cost,
      'Additional costs',
      typeof record.cost.additional_costs === 'number'
        ? money(record.cost.additional_costs, record.cost.currency)
        : 'Not stated'
    );
    appendFact(
      cost,
      'Compensation',
      typeof record.cost.stipend === 'number'
        ? money(record.cost.stipend, record.cost.currency)
        : 'Not stated'
    );
    appendFact(cost, 'Financial assistance', record.cost.financial_aid || 'Not stated');
    if (record.cost.notes) appendFact(cost, 'Cost notes', record.cost.notes);
    appendFact(
      cost,
      'Selectivity',
      (SELECTIVITY_LABELS[record.selectivity.level] || record.selectivity.level) +
        (record.selectivity.evidence ? ' — ' + record.selectivity.evidence : '')
    );
    wrap.appendChild(cost);

    var provenance = detailSection('Research provenance');
    var info = dataApi.verificationInfo(record);
    // The status row stays label-only; the date is stated once, in the row below.
    appendFact(provenance, 'Verification', info.label);
    appendFact(provenance, 'Last verified', record.verification.last_verified || 'Not re-checked');
    appendFact(provenance, 'Last material update', record.verification.last_updated || 'Not recorded');
    appendFact(
      provenance,
      'Material change',
      record.verification.material_change || 'No material change recorded'
    );
    appendFact(provenance, 'Added to dataset', record.verification.imported_at || 'Unknown');
    appendSourcesFact(provenance, 'Supporting sources', record.sources);
    wrap.appendChild(provenance);

    var application = detailSection('My application');
    if (record.category === 'outreach_target' || record.availability === 'not_applicable') {
      appendFact(
        application,
        'Tracker note',
        'Use this space for contact notes and next steps; this is not an application.'
      );
    }
    application.appendChild(detailControls(record, scope));
    wrap.appendChild(application);

    return wrap;
  }

  function detailControls(record, scope) {
    var wrap = document.createDocumentFragment();
    var entry = personal(record.cycle_id);
    var prefix = scope + '-' + record.cycle_id;

    var statusId = 'status-' + prefix;
    var statusLabel = el('label', null, 'Status');
    statusLabel.setAttribute('for', statusId);
    var select = document.createElement('select');
    select.id = statusId;
    select.setAttribute('data-personal-field', 'status');
    STATUSES.forEach(function (pair) {
      var option = el('option', null, pair[1]);
      option.value = pair[0];
      if (pair[0] === entry.status) option.selected = true;
      select.appendChild(option);
    });
    select.addEventListener('change', function () {
      updatePersonal(record.cycle_id, { status: select.value }, { tracker: 'now' });
    });

    var noteId = 'note-' + prefix;
    var noteLabel = el('label', null, 'Notes');
    noteLabel.setAttribute('for', noteId);
    var note = el('textarea');
    note.id = noteId;
    note.setAttribute('data-personal-field', 'note');
    note.placeholder = 'Questions, mentor contacts, what to fix before applying…';
    note.value = entry.note;
    note.addEventListener('input', function () {
      updatePersonal(record.cycle_id, { note: note.value }, { tracker: 'later' });
    });
    note.addEventListener('change', function () {
      renderTracker();
    });

    var actionId = 'next-' + prefix;
    var actionLabel = el('label', null, 'Next action');
    actionLabel.setAttribute('for', actionId);
    var nextAction = el('input');
    nextAction.type = 'text';
    nextAction.id = actionId;
    nextAction.setAttribute('data-personal-field', 'next_action');
    nextAction.placeholder = 'Email the coordinator';
    nextAction.value = entry.next_action;
    nextAction.addEventListener('input', function () {
      updatePersonal(record.cycle_id, { next_action: nextAction.value }, { tracker: 'later' });
    });
    nextAction.addEventListener('change', function () {
      renderTracker();
    });

    var reminderId = 'reminder-' + prefix;
    var reminderLabel = el('label', null, 'Reminder date (shown here only)');
    reminderLabel.setAttribute('for', reminderId);
    var reminder = el('input');
    reminder.type = 'date';
    reminder.id = reminderId;
    reminder.setAttribute('data-personal-field', 'reminder_on');
    reminder.value = entry.reminder_on;
    reminder.addEventListener('change', function () {
      updatePersonal(record.cycle_id, { reminder_on: reminder.value }, { tracker: 'now' });
    });

    wrap.appendChild(statusLabel);
    wrap.appendChild(select);
    wrap.appendChild(noteLabel);
    wrap.appendChild(note);
    wrap.appendChild(actionLabel);
    wrap.appendChild(nextAction);
    wrap.appendChild(reminderLabel);
    wrap.appendChild(reminder);
    return wrap;
  }

  // ── filtering and sorting ────────────────────────────────────────────────

  function filters() {
    var values = {};
    FILTER_IDS.forEach(function (id) {
      var node = $(id);
      values[id] = node ? node.value : '';
    });
    return {
      q: (values['ress-filter-search'] || '').trim().toLowerCase(),
      category: values['ress-filter-category'] || '',
      discipline: values['ress-filter-discipline'] || '',
      availability: values['ress-filter-availability'] || '',
      relevance: values['ress-filter-relevance'] || '',
      format: values['ress-filter-format'] || '',
      region: values['ress-filter-region'] || '',
      grade: values['ress-filter-grade'] || '',
      age: values['ress-filter-age'] || '',
      cost: values['ress-filter-cost'] || '',
      deadline: values['ress-filter-deadline'] || '',
      sort: values['ress-filter-sort'] || 'relevance'
    };
  }

  function haystack(record) {
    return [
      record.title,
      record.organization,
      record.summary,
      record.cycle,
      record.location && record.location.city,
      record.location && record.location.region,
      CATEGORY_LABELS[record.category],
      (record.tags || []).join(' ')
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
  }

  function matchesCost(record, wanted) {
    var cost = record.cost || {};
    if (wanted === 'free') {
      return cost.cost_type === 'free' || cost.tuition_min === 0;
    }
    if (wanted === 'stipend') {
      return typeof cost.stipend === 'number' || cost.cost_type === 'stipend';
    }
    if (wanted === 'paid') {
      return typeof cost.tuition_min === 'number' && cost.tuition_min > 0;
    }
    if (wanted === 'unknown') {
      return cost.cost_type === 'unknown' || !cost.cost_type;
    }
    return true;
  }

  function matchesDeadline(record, wanted) {
    var iso = record.dates && record.dates.deadline;
    if (!wanted) return true;
    if (wanted === 'dated') return Boolean(iso);
    if (wanted === 'none') return !iso;
    // A closed record can keep a stale future date in the data; it is not an
    // opportunity you can still apply to.
    if (record.availability === 'closed') return false;
    var days = daysUntil(iso);
    if (days === null) return false;
    return days >= 0 && days <= Number(wanted);
  }

  function matchesGrade(record, wanted) {
    if (!wanted) return true;
    var grade = Number(wanted);
    var eligibility = record.eligibility || {};
    var min = eligibility.grade_min;
    var max = eligibility.grade_max;
    if (typeof min !== 'number' && typeof max !== 'number') return true;
    var low = typeof min === 'number' ? min : 0;
    var high = typeof max === 'number' ? max : 13;
    return grade >= low && grade <= high;
  }

  // Records with no published age limit stay visible: an unknown requirement is
  // not a failed requirement.
  function matchesAge(record, wanted) {
    if (!wanted) return true;
    var age = Number(wanted);
    var eligibility = record.eligibility || {};
    var min = eligibility.min_age;
    var max = eligibility.max_age;
    if (typeof min !== 'number' && typeof max !== 'number') return true;
    var low = typeof min === 'number' ? min : 0;
    var high = typeof max === 'number' ? max : 99;
    return age >= low && age <= high;
  }

  // "Remote" means the program can be done remotely, either because its format
  // says so or because its location is flagged remote.
  function matchesFormat(record, wanted) {
    if (!wanted) return true;
    if (wanted === 'remote') {
      return record.format === 'remote' || Boolean(record.location && record.location.remote);
    }
    return record.format === wanted;
  }

  function matches(record, wanted) {
    if (wanted.q && haystack(record).indexOf(wanted.q) === -1) return false;
    if (wanted.category && record.category !== wanted.category) return false;
    if (wanted.discipline && (record.disciplines || []).indexOf(wanted.discipline) === -1) return false;
    if (wanted.availability && record.availability !== wanted.availability) return false;
    if (wanted.relevance && record.relevance.level !== wanted.relevance) return false;
    if (wanted.region && (!record.location || record.location.region !== wanted.region)) return false;
    if (!matchesFormat(record, wanted.format)) return false;
    if (!matchesGrade(record, wanted.grade)) return false;
    if (!matchesAge(record, wanted.age)) return false;
    if (!matchesCost(record, wanted.cost)) return false;
    if (!matchesDeadline(record, wanted.deadline)) return false;
    return true;
  }

  function costSortValue(record) {
    var cost = record.cost || {};
    if (cost.cost_type === 'free') return 0;
    if (typeof cost.stipend === 'number') return -cost.stipend;
    if (typeof cost.tuition_min === 'number') return cost.tuition_min;
    return Number.POSITIVE_INFINITY;
  }

  function sorter(sort) {
    if (sort === 'deadline') {
      return function (a, b) {
        var da = a.dates && a.dates.deadline;
        var db = b.dates && b.dates.deadline;
        if (da && db) return da < db ? -1 : da > db ? 1 : 0;
        if (da) return -1;
        if (db) return 1;
        return a.title.localeCompare(b.title);
      };
    }
    if (sort === 'cost') {
      return function (a, b) {
        var ca = costSortValue(a);
        var cb = costSortValue(b);
        if (ca !== cb) return ca - cb;
        return a.title.localeCompare(b.title);
      };
    }
    if (sort === 'recent') {
      return function (a, b) {
        var ia = a.verification.imported_at || '';
        var ib = b.verification.imported_at || '';
        if (ia !== ib) return ia < ib ? 1 : -1;
        return a.title.localeCompare(b.title);
      };
    }
    if (sort === 'updated') {
      return function (a, b) {
        var ua = a.verification.last_updated || '';
        var ub = b.verification.last_updated || '';
        if (ua !== ub) return ua < ub ? 1 : -1;
        return a.title.localeCompare(b.title);
      };
    }
    if (sort === 'name') {
      return function (a, b) {
        return a.title.localeCompare(b.title);
      };
    }
    return function (a, b) {
      var ra = RELEVANCE_RANK[a.relevance.level] === undefined ? 9 : RELEVANCE_RANK[a.relevance.level];
      var rb = RELEVANCE_RANK[b.relevance.level] === undefined ? 9 : RELEVANCE_RANK[b.relevance.level];
      if (ra !== rb) return ra - rb;
      var ca = CATEGORY_RANK[a.category] === undefined ? 9 : CATEGORY_RANK[a.category];
      var cb = CATEGORY_RANK[b.category] === undefined ? 9 : CATEGORY_RANK[b.category];
      if (ca !== cb) return ca - cb;
      return a.title.localeCompare(b.title);
    };
  }

  // ── rendering ────────────────────────────────────────────────────────────

  function favoriteCount() {
    return Object.keys(state.personal).filter(function (id) {
      return personal(id).favorite;
    }).length;
  }

  function trackedCount() {
    return Object.keys(state.personal).filter(function (id) {
      return dataApi ? dataApi.isTrackedEntry(state.personal[id]) : false;
    }).length;
  }

  function activeApplicationCount() {
    return Object.keys(state.personal).filter(function (id) {
      var status = personal(id).status;
      return status !== 'not_started' && status !== 'not_pursuing' && status !== 'completed';
    }).length;
  }

  function renderSavedCount() {
    setText('ress-saved-count', favoriteCount());
    setText('ress-metric-tracked', trackedCount());
    setText('ress-metric-active', activeApplicationCount());
  }

  function categoryCount(records, category) {
    return records.filter(function (record) {
      return record.category === category;
    }).length;
  }

  function updateCategoryOptions() {
    var select = $('ress-filter-category');
    if (!select || !state.dataset) return;
    Array.prototype.forEach.call(select.options, function (option) {
      if (!option.value) return;
      var label = CATEGORY_LABELS[option.value] || option.value;
      option.textContent = label + ' (' + categoryCount(state.dataset.records, option.value) + ')';
    });
  }

  function updateRegionOptions() {
    var select = $('ress-filter-region');
    if (!select || !state.dataset) return;
    var current = select.value;
    var regions = state.dataset.records
      .map(function (record) {
        return record.location && record.location.region;
      })
      .filter(Boolean)
      .filter(function (region, index, all) {
        return all.indexOf(region) === index;
      })
      .sort();

    clear(select);
    var any = el('option', null, 'Anywhere');
    any.value = '';
    select.appendChild(any);
    regions.forEach(function (region) {
      var option = el('option', null, region);
      option.value = region;
      select.appendChild(option);
    });
    select.value = regions.indexOf(current) !== -1 ? current : '';
  }

  function renderCategorySummary() {
    var node = $('ress-category-summary');
    if (!node || !state.dataset) return;
    var records = state.dataset.records;
    var parts = Object.keys(CATEGORY_LABELS)
      .map(function (category) {
        var count = categoryCount(records, category);
        return count ? CATEGORY_LABELS[category] + ' ' + count : null;
      })
      .filter(Boolean);
    node.textContent = parts.length ? parts.join(' · ') : 'No categories in the current dataset.';
  }

  function renderExplore() {
    var grid = $('ress-grid');
    var empty = $('ress-grid-empty');
    var staticNode = $('ress-static');
    var count = $('ress-count');
    if (!grid || !state.dataset) return;

    var focus = captureFocus();
    var wanted = filters();
    var records = state.dataset.records.filter(function (record) {
      return matches(record, wanted);
    });
    records.sort(sorter(wanted.sort));

    replaceChildren(
      grid,
      records.map(function (record) {
        return card(record, 'explore');
      })
    );

    grid.hidden = false;
    if (empty) empty.hidden = records.length !== 0;
    if (count) {
      count.textContent =
        records.length + ' of ' + state.dataset.records.length + ' opportunities';
    }

    // The server-rendered list stays as the guaranteed fallback until this
    // point; only a successful interactive render replaces it.
    if (!staticRemoved && staticNode) {
      staticNode.parentNode.removeChild(staticNode);
      staticRemoved = true;
    }
    restoreFocus(focus);
  }

  function renderListInto(id, records, builder) {
    var node = $(id);
    if (!node) return;
    replaceChildren(
      node,
      records.map(function (record) {
        return builder(record);
      })
    );
  }

  function setEmpty(id, isEmpty) {
    var node = $(id);
    if (node) node.hidden = !isEmpty;
  }

  // ── overview selection ────────────────────────────────────────────────────

  // The Overview shows one card per opportunity. These windows are measured
  // back from this dataset revision's own generated_at date rather than the
  // clock, so the server-rendered fallback and this script agree, and an older
  // revision simply empties out instead of calling old records new.
  var RECENT_WINDOW_DAYS = 30;

  function datePart(value) {
    var text = String(value || '');
    return text.length >= 10 ? text.slice(0, 10) : text;
  }

  function isoDaysBefore(value, days) {
    var match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ''));
    if (!match) return '';
    var stamp = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
    var shifted = new Date(stamp - days * 86400000);
    if (isNaN(shifted.getTime())) return '';
    var pad = function (number) {
      return (number < 10 ? '0' : '') + number;
    };
    return (
      shifted.getUTCFullYear() +
      '-' +
      pad(shifted.getUTCMonth() + 1) +
      '-' +
      pad(shifted.getUTCDate())
    );
  }

  function withinWindow(value, cutoff) {
    var part = datePart(value);
    return Boolean(part && cutoff && part >= cutoff);
  }

  // Codepoint order on lowercased titles, matching the server-side sort, so both
  // views break ties the same way.
  function byTitle(a, b) {
    var ta = String(a.title || '').toLowerCase();
    var tb = String(b.title || '').toLowerCase();
    if (ta === tb) return 0;
    return ta < tb ? -1 : 1;
  }

  // Array.prototype.sort is stable, so sorting by title first and by the
  // timestamp second gives a deterministic date-descending order.
  function byRecentStamp(key) {
    return function (a, b) {
      var ia = (a.verification && a.verification[key]) || '';
      var ib = (b.verification && b.verification[key]) || '';
      if (ia === ib) return 0;
      return ia < ib ? 1 : -1;
    };
  }

  function indexById(records) {
    var index = {};
    records.forEach(function (record) {
      index[record.cycle_id] = true;
    });
    return index;
  }

  function overviewPlan(records) {
    var cutoff = isoDaysBefore(state.dataset.generated_at, RECENT_WINDOW_DAYS);
    var claimed = {};

    var take = function (candidates, limit) {
      var taken = [];
      candidates.forEach(function (record) {
        if (taken.length >= limit || claimed[record.cycle_id]) return;
        claimed[record.cycle_id] = true;
        taken.push(record);
      });
      return taken;
    };

    // Priority 1: only deadlines still ahead; a closed record keeps its past
    // date but belongs under Watchlist instead.
    var dated = records
      .filter(function (record) {
        if (record.availability === 'closed') return false;
        if (!record.dates || !record.dates.deadline) return false;
        var days = daysUntil(record.dates.deadline);
        return days !== null && days >= 0;
      })
      .sort(function (a, b) {
        if (a.dates.deadline !== b.dates.deadline) {
          return a.dates.deadline < b.dates.deadline ? -1 : 1;
        }
        return byTitle(a, b);
      });
    var deadlines = take(dated, 5);

    // Priority 2: high-relevance picks that are still open this cycle.
    var picks = take(
      records
        .filter(function (record) {
          return record.relevance.level === 'high' && record.availability !== 'closed';
        })
        .sort(byTitle),
      4
    );

    // Provenance windows, relative to the snapshot date.
    var changedAll = records
      .filter(function (record) {
        var verification = record.verification || {};
        return (
          Boolean(verification.material_change) &&
          withinWindow(verification.last_updated, cutoff)
        );
      })
      .sort(byTitle)
      .sort(byRecentStamp('last_updated'));

    var addedAll = records
      .filter(function (record) {
        return withinWindow(record.verification && record.verification.imported_at, cutoff);
      })
      .sort(byTitle)
      .sort(byRecentStamp('imported_at'));

    // Priority 3: material updates, then priority 4: recently added.
    var changed = take(changedAll, 4);
    var added = take(addedAll, 4);

    return {
      deadlines: deadlines,
      picks: picks,
      changed: changed,
      added: added,
      addedIds: indexById(addedAll),
      changedIds: indexById(changedAll)
    };
  }

  function overviewFlags(record, section, plan) {
    var labels = [];
    if (section !== 'added' && plan.addedIds[record.cycle_id]) labels.push('Recently added');
    if (section !== 'changed' && plan.changedIds[record.cycle_id]) {
      labels.push('Materially updated');
    }
    return labels;
  }

  function renderOverview() {
    if (!state.dataset) return;
    var records = state.dataset.records;

    setText(
      'ress-metric-opportunities',
      records.filter(function (record) {
        return record.category !== 'outreach_target';
      }).length
    );
    setText(
      'ress-metric-open',
      records.filter(function (record) {
        return record.availability === 'open_verified' || record.availability === 'open_reported';
      }).length
    );
    setText(
      'ress-metric-upcoming',
      records.filter(function (record) {
        return ['expected', 'watch', 'unknown', 'conditional', 'rolling'].indexOf(
          record.availability
        ) !== -1;
      }).length
    );
    setText(
      'ress-metric-high',
      records.filter(function (record) {
        return record.relevance.level === 'high' && record.availability !== 'closed';
      }).length
    );
    renderSavedCount();

    // One card per opportunity: the sections claim records in priority order and
    // anything a card also matches becomes a compact label on that card.
    var plan = overviewPlan(records);

    renderListInto('ress-overview-deadlines', plan.deadlines, function (record) {
      return compactRow(record, overviewFlags(record, 'deadlines', plan));
    });
    renderListInto('ress-overview-picks', plan.picks, function (record) {
      return compactRow(record, overviewFlags(record, 'picks', plan));
    });
    renderListInto('ress-overview-added', plan.added, function (record) {
      return compactRow(record, overviewFlags(record, 'added', plan));
    });
    renderListInto('ress-overview-changed', plan.changed, function (record) {
      return compactRow(record, overviewFlags(record, 'changed', plan));
    });

    setText('ress-metric-deadlines', plan.deadlines.length);
    setText('ress-metric-picks', plan.picks.length);
    setText('ress-metric-added', plan.added.length);
    setText('ress-metric-changed', plan.changed.length);
    setEmpty('ress-overview-deadlines-empty', plan.deadlines.length === 0);
    setEmpty('ress-overview-picks-empty', plan.picks.length === 0);
    setEmpty('ress-overview-added-empty', plan.added.length === 0);
    setEmpty('ress-overview-changed-empty', plan.changed.length === 0);
  }

  function renderWatchlist() {
    if (!state.dataset) return;
    var records = state.dataset.records;

    var expected = records
      .filter(function (record) {
        return record.availability === 'expected' || record.availability === 'watch';
      })
      .sort(byTitle);
    var closed = records
      .filter(function (record) {
        return record.availability === 'closed';
      })
      .sort(byTitle);

    // Same claim rule as the server template: availability subsections claim a
    // record first, and a claimed direct-outreach organisation keeps its
    // classification as a compact label instead of appearing a second time.
    var outreachAll = indexById(
      records.filter(function (record) {
        return record.category === 'outreach_target';
      })
    );
    var claimed = indexById(expected.concat(closed));

    var availabilityRow = function (record) {
      return compactRow(record, outreachAll[record.cycle_id] ? ['Direct outreach'] : []);
    };

    var outreach = records
      .filter(function (record) {
        return record.category === 'outreach_target' && !claimed[record.cycle_id];
      })
      .sort(byTitle);

    renderListInto('ress-watchlist-expected', expected, availabilityRow);
    renderListInto('ress-watchlist-closed', closed, availabilityRow);
    renderListInto('ress-watchlist-outreach', outreach, compactRow);
    setEmpty('ress-watchlist-expected-empty', expected.length === 0);
    setEmpty('ress-watchlist-closed-empty', closed.length === 0);
    setEmpty('ress-watchlist-outreach-empty', outreach.length === 0);
  }

  function renderTracker() {
    var body = $('ress-tracker-body');
    if (!body || !state.dataset) return;

    var focus = captureFocus();
    var tracked = state.dataset.records.filter(function (record) {
      return isTracked(record.cycle_id);
    });

    if (!tracked.length) {
      var empty = el('p', 'ress-empty');
      empty.id = 'ress-tracker-empty';
      empty.textContent =
        'Nothing tracked yet. Save an opportunity or set a status and it will appear here with notes, a next action and a reminder date.';
      replaceChildren(body, [empty]);
      restoreFocus(focus);
      return;
    }

    var counts = {};
    tracked.forEach(function (record) {
      var status = personal(record.cycle_id).status;
      counts[status] = (counts[status] || 0) + 1;
    });

    var summary = el('ul', 'ress-metrics');
    summary.id = 'ress-tracker-counts';
    STATUSES.forEach(function (pair) {
      if (!counts[pair[0]]) return;
      var item = el('li');
      item.appendChild(el('b', null, String(counts[pair[0]])));
      item.appendChild(el('span', null, pair[1]));
      summary.appendChild(item);
    });

    var heading = el('h3', null, 'Tracked opportunities');

    replaceChildren(body, [summary, heading]);

    var list = el('ul', 'ress-list');
    tracked
      .slice()
      .sort(function (a, b) {
        return a.title.localeCompare(b.title);
      })
      .forEach(function (record) {
        list.appendChild(card(record, 'tracker'));
      });
    body.appendChild(list);
    restoreFocus(focus);
  }

  function announceFreshness(summary, failed) {
    var node = $('ress-freshness');
    if (!node || !state.dataset) return;
    var published = state.publishedGeneratedAt
      ? String(state.publishedGeneratedAt).slice(0, 10)
      : null;
    var merged = state.dataset.generated_at
      ? String(state.dataset.generated_at).slice(0, 10)
      : null;
    var records = state.dataset.records.length;
    var text;

    if (failed) {
      text =
        'Offline or refresh failed — showing the saved copy generated ' +
        (merged || 'unknown') +
        (published && published !== merged ? ' (published ' + published + ')' : '') +
        ' · ' +
        records +
        ' records.';
    } else if (published && merged && published !== merged) {
      text =
        'Published dataset generated ' +
        published +
        ' · local merged view generated ' +
        merged +
        ' · ' +
        records +
        ' records.';
    } else if (published) {
      // The dataset meta line above the tabs already states the published date
      // and record count, so only speak up when there is something extra to say.
      if (!(summary && summary.conflicts && summary.conflicts.length)) {
        node.textContent = '';
        return;
      }
      text = 'Published dataset generated ' + published + ' · ' + records + ' records.';
    } else {
      text = 'Local dataset generated ' + (merged || 'unknown') + ' · ' + records + ' records.';
    }

    if (summary && summary.conflicts && summary.conflicts.length) {
      text +=
        ' Kept ' +
        summary.conflicts.length +
        ' existing record' +
        (summary.conflicts.length === 1 ? '' : 's') +
        ' because the incoming copy was not newer.';
    }
    node.textContent = text;
  }

  function render() {
    if (!state.dataset) return;
    updateCategoryOptions();
    updateRegionOptions();
    renderExplore();
    renderOverview();
    renderWatchlist();
    renderTracker();
    renderSavedCount();
    renderCategorySummary();
    announceFreshness();
  }

  function message(text) {
    var node = $('ress-message');
    if (node) node.textContent = text;
  }

  // ── dataset loading ──────────────────────────────────────────────────────

  function embeddedDataset() {
    var node = $('ress-dataset');
    if (!node) return null;
    try {
      var parsed = JSON.parse(node.textContent);
      var result = dataApi.validateDataset(parsed, { requireSnapshot: true });
      return result.ok ? parsed : null;
    } catch (error) {
      return null;
    }
  }

  function loadDataset() {
    var embedded = embeddedDataset();
    var cachedRaw = readStore(STORE.dataset, null);
    var cachedResult = cachedRaw ? dataApi.validateDataset(cachedRaw, { requireSnapshot: true }) : null;
    var cached = cachedResult && cachedResult.ok ? cachedRaw : null;

    if (!embedded && !cached) return null;
    if (!cached) {
      state.publishedGeneratedAt = embedded.generated_at;
      state.mergedGeneratedAt = embedded.generated_at;
      state.usingCachedCopy = false;
      return embedded;
    }
    if (!embedded) {
      state.publishedGeneratedAt = null;
      state.mergedGeneratedAt = cached.generated_at;
      state.usingCachedCopy = true;
      return cached;
    }

    state.publishedGeneratedAt = embedded.generated_at;
    try {
      var merged = dataApi.mergeDatasets(embedded, cached, { mode: 'load' });
      state.mergedGeneratedAt = merged.dataset.generated_at;
      state.usingCachedCopy =
        merged.summary.added.length > 0 ||
        merged.summary.updated.length > 0 ||
        merged.summary.reverified.length > 0 ||
        merged.summary.conflicts.length > 0;
      return merged.dataset;
    } catch (error) {
      state.mergedGeneratedAt = embedded.generated_at;
      state.usingCachedCopy = false;
      return embedded;
    }
  }

  function refreshFromNetwork() {
    if (typeof window.fetch !== 'function') {
      announceFreshness(null, false);
      return;
    }

    window
      .fetch('/resources/opportunities.json', { cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) throw new Error('HTTP ' + response.status);
        return response.json();
      })
      .then(function (payload) {
        var check = dataApi.validateDataset(payload, { requireSnapshot: true });
        if (!check.ok) {
          throw new Error('published dataset is not valid: ' + check.errors[0]);
        }

        var merged = dataApi.mergeDatasets(state.dataset, payload, { mode: 'refresh' });
        var mergedCheck = dataApi.validateDataset(merged.dataset, { requireSnapshot: true });
        if (!mergedCheck.ok) {
          throw new Error('merged dataset is not valid: ' + mergedCheck.errors[0]);
        }

        state.dataset = merged.dataset;
        state.publishedGeneratedAt = payload.generated_at;
        state.mergedGeneratedAt = merged.dataset.generated_at;
        state.usingCachedCopy =
          merged.summary.added.length > 0 ||
          merged.summary.updated.length > 0 ||
          merged.summary.reverified.length > 0 ||
          merged.summary.conflicts.length > 0;
        writeStore(STORE.dataset, merged.dataset);
        render();
        announceFreshness(merged.summary, false);
      })
      .catch(function (error) {
        announceFreshness(null, true);
        if (error && error.message) message(error.message);
      });
  }

  // ── tabs ─────────────────────────────────────────────────────────────────

  function setupTabs() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('.ress-tab'));
    var views = {};
    Array.prototype.slice.call(document.querySelectorAll('.ress-view')).forEach(function (view) {
      views[view.getAttribute('data-view')] = view;
    });
    if (!tabs.length || !Object.keys(views).length) return;

    root.setAttribute('role', 'tablist');

    tabs.forEach(function (tab) {
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-controls', 'ress-' + tab.getAttribute('data-view'));
    });

    function select(name, moveFocus) {
      if (!views[name]) name = 'overview';
      tabs.forEach(function (tab) {
        var active = tab.getAttribute('data-view') === name;
        tab.setAttribute('aria-selected', active ? 'true' : 'false');
        tab.setAttribute('tabindex', active ? '0' : '-1');
        if (active) {
          tab.setAttribute('aria-current', 'page');
          if (moveFocus) tab.focus();
        } else {
          tab.removeAttribute('aria-current');
        }
      });
      Object.keys(views).forEach(function (key) {
        views[key].hidden = key !== name;
        views[key].setAttribute('role', 'tabpanel');
        views[key].setAttribute('tabindex', '0');
      });
      state.view = name;
      savePrefs();
      if (name === 'tracker') renderTracker();
    }

    tabs.forEach(function (tab, index) {
      tab.addEventListener('click', function (event) {
        event.preventDefault();
        var name = tab.getAttribute('data-view');
        select(name, false);
        if (window.history && window.history.replaceState) {
          window.history.replaceState(null, '', '#' + name);
        }
      });
      tab.addEventListener('keydown', function (event) {
        var next = null;
        if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
        if (event.key === 'ArrowLeft') next = (index - 1 + tabs.length) % tabs.length;
        if (event.key === 'Home') next = 0;
        if (event.key === 'End') next = tabs.length - 1;
        if (next === null) return;
        event.preventDefault();
        select(tabs[next].getAttribute('data-view'), true);
      });
    });

    var requested = (window.location.hash || '').replace('#', '');
    var initial = views[requested] ? requested : state.prefs.view;
    select(views[initial] ? initial : 'overview', false);
  }

  // ── imports and exports ──────────────────────────────────────────────────

  function readFile(input) {
    return new Promise(function (resolve, reject) {
      var file = input.files && input.files[0];
      if (!file) {
        reject(new Error('No file chosen.'));
        return;
      }
      var reader = new FileReader();
      reader.onload = function () {
        try {
          resolve(JSON.parse(String(reader.result)));
        } catch (error) {
          reject(new Error('That file is not valid JSON.'));
        }
      };
      reader.onerror = function () {
        reject(new Error('The file could not be read.'));
      };
      reader.readAsText(file);
    });
  }

  function download(text, filename) {
    var blob = new Blob([text], { type: 'application/json' });
    var url = URL.createObjectURL(blob);
    var anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    window.setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1000);
  }

  function importPersonalBackup(input) {
    readFile(input)
      .then(function (data) {
        var result = dataApi.validatePersonalBackup(data);
        if (!result.ok) {
          throw new Error(result.errors[0]);
        }
        var count = Object.keys(result.personal).length;
        if (!window.confirm('Replace your saved items and notes with this backup (' + count + ' entries)?')) {
          throw new Error('Restore cancelled.');
        }
        state.personal = result.personal;
        savePersonal();
        render();
        message('Tracker restored (' + count + ' entries). The research dataset was not changed.');
      })
      .catch(function (error) {
        message(error.message);
      })
      .then(function () {
        input.value = '';
      });
  }

  function importDataset(input) {
    readFile(input)
      .then(function (payload) {
        var check = dataApi.validateDataset(payload, { requireSnapshot: false });
        if (!check.ok) {
          throw new Error('That file is not valid opportunity data: ' + check.errors[0]);
        }
        if (payload.kind === 'incremental' && payload.generated_at < state.dataset.generated_at) {
          throw new Error(
            'That incremental update is stale: generated_at is older than the current local dataset.'
          );
        }
        var before = state.dataset.records.length;
        var merged = dataApi.mergeDatasets(state.dataset, payload, { mode: 'import' });
        var mergedCheck = dataApi.validateDataset(merged.dataset, { requireSnapshot: true });
        if (!mergedCheck.ok) {
          throw new Error('The merged dataset would be invalid: ' + mergedCheck.errors[0]);
        }
        state.dataset = merged.dataset;
        state.mergedGeneratedAt = merged.dataset.generated_at;
        state.usingCachedCopy =
          merged.summary.added.length > 0 ||
          merged.summary.updated.length > 0 ||
          merged.summary.reverified.length > 0 ||
          merged.summary.conflicts.length > 0;
        writeStore(STORE.dataset, merged.dataset);
        render();
        var added = state.dataset.records.length - before;
        message(
          'Imported opportunity data: ' +
            added +
            ' new record' +
            (added === 1 ? '' : 's') +
            ', ' +
            merged.summary.updated.length +
            ' updated, ' +
            merged.summary.preserved.length +
            ' preserved. Your saved items, notes and statuses were not touched.'
        );
      })
      .catch(function (error) {
        message(error.message);
      })
      .then(function () {
        input.value = '';
      });
  }

  function setupImportExport() {
    var exportButton = $('ress-export-personal');
    if (exportButton) {
      exportButton.addEventListener('click', function () {
        var payload = {
          schema_version: '1.0',
          kind: 'personal_backup',
          exported_at: new Date().toISOString(),
          personal: state.personal
        };
        download(JSON.stringify(payload, null, 2), 'student-resources-tracker.json');
        message('Tracker exported. Keep this file private — it contains your own notes.');
      });
    }

    var personalInput = $('ress-import-personal');
    if (personalInput) {
      personalInput.addEventListener('change', function () {
        importPersonalBackup(personalInput);
      });
    }

    var datasetInput = $('ress-import-dataset');
    if (datasetInput) {
      datasetInput.addEventListener('change', function () {
        importDataset(datasetInput);
      });
    }

    var reset = $('ress-reset-dataset');
    if (reset) {
      reset.addEventListener('click', function () {
        removeStore(STORE.dataset);
        var embedded = embeddedDataset();
        if (embedded) {
          state.dataset = embedded;
          state.publishedGeneratedAt = embedded.generated_at;
          state.mergedGeneratedAt = embedded.generated_at;
          state.usingCachedCopy = false;
          render();
          message('Restored the dataset published with this page.');
          refreshFromNetwork();
        } else {
          message('Could not read the published dataset. Reload the page.');
        }
      });
    }

    var clearPersonal = $('ress-clear-personal');
    if (clearPersonal) {
      clearPersonal.addEventListener('click', function () {
        if (!window.confirm('Delete every saved item, note and status stored in this browser?')) return;
        state.personal = {};
        removeStore(STORE.personal);
        render();
        message('Tracker data deleted from this browser. The research dataset was not changed.');
      });
    }
  }

  function setupFilters() {
    var seen = false;
    FILTER_IDS.forEach(function (id) {
      var node = $(id);
      if (!node) return;
      seen = true;
      var event = node.tagName === 'SELECT' ? 'change' : 'input';
      node.addEventListener(event, function () {
        renderExplore();
        savePrefs();
      });
    });
    if (!seen) return;

    var clearButton = $('ress-clear-filters');
    if (clearButton) {
      clearButton.addEventListener('click', function () {
        FILTER_IDS.forEach(function (id) {
          var node = $(id);
          if (!node) return;
          node.value = id === 'ress-filter-sort' ? 'relevance' : '';
        });
        renderExplore();
        savePrefs();
      });
    }

    var toggle = $('ress-view-toggle');
    if (toggle) {
      toggle.addEventListener('click', function () {
        var next = gridMode() === 'list' ? 'card' : 'list';
        applyViewMode(next);
        savePrefs();
      });
    }
  }

  // ── boot ─────────────────────────────────────────────────────────────────

  function boot() {
    if (!dataApi) {
      message('The opportunity data rules could not be loaded, so the static list below is shown.');
      return;
    }

    var storedPersonal = readStore(STORE.personal, {});
    var personalCheck = dataApi.validatePersonalStore(storedPersonal);
    if (personalCheck.ok) {
      state.personal = personalCheck.personal;
    } else {
      state.personal = {};
      if (storedPersonal && typeof storedPersonal === 'object' && Object.keys(storedPersonal).length) {
        message('The saved tracker data in this browser was unreadable, so it was not loaded. The research dataset was not changed.');
      }
    }
    state.prefs = normalizePrefs(readStore(STORE.prefs, null));

    var dataset = loadDataset();
    if (!dataset) {
      message('The opportunity dataset could not be read, so the static list below is shown.');
      return;
    }

    state.dataset = dataset;

    // Apply saved filters and view mode before the tab setup writes the current
    // state back to storage; otherwise defaults would overwrite the saved prefs.
    setupFilters();
    applyPrefs();
    setupTabs();
    setupImportExport();
    render();

    refreshFromNetwork();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
