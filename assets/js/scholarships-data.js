/**
 * Student Resources Hub — scholarships: shared rules and labels.
 *
 * Pure functions only. No DOM, no storage, no network, no records: the canonical
 * dataset lives in content/scholarships.json and reaches this file through the
 * page's embedded JSON payload, so this module can be unit-tested in Node and
 * cannot smuggle demonstration data into production.
 *
 * Rules the module owns (and the page must not re-implement):
 *  - deadline instants, including IANA time zones and date-only deadlines;
 *  - availability vs. actionability vs. computed "Apply now";
 *  - the advisory eligibility comparison, which never returns a verdict;
 *  - filtering, sorting and award formatting.
 *
 * "Availability" is a published fact about the programme. "Actionable" and
 * "Apply now" are computed from availability, the deadline and the visitor's
 * clock. Eligibility is a comparison with an optional browser-local profile and
 * is always advisory.
 */
(function () {
  "use strict";

  var OPEN_AVAILABILITY = ["open_verified", "open_reported", "conditional", "rolling"];

  var LABELS = {
    category: {
      academic_merit: "Academic merit",
      aerospace_aviation: "Aerospace & aviation",
      stem_engineering: "STEM & engineering",
      robotics_research: "Robotics research",
      innovation_entrepreneurship: "Innovation",
      leadership: "Leadership",
      community_service: "Community service",
      essay_based: "Essay-based",
      local_community: "Local community",
      educational_grant: "Educational grant",
      need_based_aid: "Need-based aid",
      college_tuition: "College tuition",
      deferred_funding: "Deferred college funding",
      summer_research_funding: "Summer research funding",
      program_financial_aid: "Programme financial aid",
      technical_training: "Technical training",
      other_monetary_award: "Other award"
    },
    discipline: {
      aerospace: "Aerospace",
      aviation: "Aviation",
      rocketry_propulsion: "Rocketry & propulsion",
      mechanical: "Mechanical",
      robotics: "Robotics",
      embedded_avionics: "Embedded & avionics",
      electronics: "Electronics",
      cad_simulation: "CAD & simulation",
      prototyping: "Prototyping",
      manufacturing_testing: "Manufacturing & testing",
      lab_research: "Lab research",
      computer_science: "Computer science",
      mathematics: "Mathematics",
      physics: "Physics",
      chemistry: "Chemistry",
      biology: "Biology",
      environmental_science: "Environmental science",
      general_stem: "General STEM",
      any_field: "Any field"
    },
    availability: {
      open_verified: "Verified open",
      open_reported: "Reported open",
      expected: "Expected to open",
      conditional: "Conditionally open",
      rolling: "Rolling",
      closed: "Closed",
      unknown: "Unconfirmed",
      watch: "Watch next cycle"
    },
    basis: {
      one_time: "One-time award",
      renewable: "Renewable",
      unknown: "Renewal not stated"
    },
    timing: {
      immediate: "Paid after selection",
      deferred: "Deferred until college",
      reimbursement: "Reimbursement",
      mixed: "Mixed timing",
      unknown: "Timing not stated"
    },
    verification: {
      verified: "Verified",
      reported: "Reported",
      unverified: "Unverified",
      stale: "Stale"
    },
    eligibilityStatus: {
      stated: "Requirements published",
      conditional: "Conditional requirements",
      unknown: "Requirements not fully published"
    },
    ageReference: {
      program_start: "At programme start",
      application_deadline: "At the application deadline",
      enrollment: "At college enrollment",
      unknown: "Reference date not stated"
    },
    citizenship: {
      any: "Any citizenship",
      us_citizen: "U.S. citizen",
      us_person: "U.S. person",
      permanent_resident: "Permanent resident",
      visa_holder: "Visa holder",
      unknown: "Citizenship not stated"
    },
    residency: {
      any: "No geographic restriction stated",
      national: "National",
      state: "State-specific",
      local: "Local area",
      unknown: "Geography not stated"
    },
    confidence: {
      confirmed: "Confirmed by the programme",
      reported: "Reported by a third party",
      expected: "Expected, not confirmed",
      unknown: "Date not confirmed"
    },
    match: {
      compatible: "Published criteria appear compatible",
      mismatch: "A published restriction does not match",
      verify: "Eligibility needs verification",
      future: "Potential future-cycle eligibility",
      no_profile: "Add a profile to compare"
    }
  };

  var TRACKING_STATUSES = [
    { id: "bookmarked", label: "Bookmarked" },
    { id: "interested", label: "Interested" },
    { id: "preparing", label: "Preparing" },
    { id: "applied", label: "Applied" },
    { id: "interview", label: "Interview" },
    { id: "finalist", label: "Finalist" },
    { id: "awarded", label: "Awarded" },
    { id: "not_selected", label: "Not selected" },
    { id: "not_pursuing", label: "Not pursuing" },
    { id: "watch_next_cycle", label: "Watch next cycle" }
  ];

  var SUBMITTED_STATUSES = ["applied", "interview", "finalist", "awarded", "not_selected"];

  var US_STATES = [
    ["AL", "Alabama"], ["AK", "Alaska"], ["AZ", "Arizona"], ["AR", "Arkansas"],
    ["CA", "California"], ["CO", "Colorado"], ["CT", "Connecticut"], ["DE", "Delaware"],
    ["DC", "District of Columbia"], ["FL", "Florida"], ["GA", "Georgia"], ["HI", "Hawaii"],
    ["ID", "Idaho"], ["IL", "Illinois"], ["IN", "Indiana"], ["IA", "Iowa"],
    ["KS", "Kansas"], ["KY", "Kentucky"], ["LA", "Louisiana"], ["ME", "Maine"],
    ["MD", "Maryland"], ["MA", "Massachusetts"], ["MI", "Michigan"], ["MN", "Minnesota"],
    ["MS", "Mississippi"], ["MO", "Missouri"], ["MT", "Montana"], ["NE", "Nebraska"],
    ["NV", "Nevada"], ["NH", "New Hampshire"], ["NJ", "New Jersey"], ["NM", "New Mexico"],
    ["NY", "New York"], ["NC", "North Carolina"], ["ND", "North Dakota"], ["OH", "Ohio"],
    ["OK", "Oklahoma"], ["OR", "Oregon"], ["PA", "Pennsylvania"], ["RI", "Rhode Island"],
    ["SC", "South Carolina"], ["SD", "South Dakota"], ["TN", "Tennessee"], ["TX", "Texas"],
    ["UT", "Utah"], ["VT", "Vermont"], ["VA", "Virginia"], ["WA", "Washington"],
    ["WV", "West Virginia"], ["WI", "Wisconsin"], ["WY", "Wyoming"]
  ];

  var STATE_BY_CODE = {};
  var STATE_BY_NAME = {};
  US_STATES.forEach(function (pair) {
    STATE_BY_CODE[pair[0]] = pair[1];
    STATE_BY_NAME[pair[1].toLowerCase()] = pair[0];
  });

  function stateKey(value) {
    if (typeof value !== "string") return "";
    var trimmed = value.trim();
    if (!trimmed) return "";
    var upper = trimmed.toUpperCase();
    if (STATE_BY_CODE[upper]) return upper;
    var byName = STATE_BY_NAME[trimmed.toLowerCase()];
    return byName || upper;
  }

  /* ── time ──────────────────────────────────────────────────────────────── */

  function toDate(value) {
    if (value instanceof Date) return isNaN(value.getTime()) ? new Date() : value;
    if (typeof value === "string") {
      var parsed = new Date(value);
      if (!isNaN(parsed.getTime())) return parsed;
    }
    return new Date();
  }

  function isDateOnly(value) {
    return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
  }

  /** Offset of `timeZone` from UTC at `date`, in milliseconds. */
  function zoneOffsetMs(date, timeZone) {
    try {
      var format = new Intl.DateTimeFormat("en-US", {
        timeZone: timeZone,
        hour12: false,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
      });
      var parts = {};
      format.formatToParts(date).forEach(function (part) {
        parts[part.type] = part.value;
      });
      var hour = parts.hour === "24" ? "00" : parts.hour;
      var asUTC = Date.UTC(
        Number(parts.year),
        Number(parts.month) - 1,
        Number(parts.day),
        Number(hour),
        Number(parts.minute),
        Number(parts.second)
      );
      return asUTC - date.getTime();
    } catch (error) {
      return null;
    }
  }

  /**
   * The instant a published deadline closes, or null when it cannot be computed.
   *
   *  - date + time + IANA zone  → that exact instant;
   *  - date only                → the end of that calendar day in the published
   *                               zone (or UTC when none is published). The UI
   *                               never displays an invented cutoff time; the
   *                               end-of-day rule only keeps a date-only deadline
   *                               from expiring at 00:00.
   *  - time without a valid zone → null (never guess an offset).
   */
  function deadlineInstant(part) {
    if (!part || !isDateOnly(part.date)) return null;
    var year = Number(part.date.slice(0, 4));
    var month = Number(part.date.slice(5, 7));
    var day = Number(part.date.slice(8, 10));
    var time = typeof part.time === "string" && /^\d{2}:\d{2}$/.test(part.time) ? part.time : null;
    var timezone = typeof part.timezone === "string" && part.timezone ? part.timezone : null;

    if (time) {
      if (!timezone) return null;
      var hours = Number(time.slice(0, 2));
      var minutes = Number(time.slice(3, 5));
      var guess = Date.UTC(year, month - 1, day, hours, minutes);
      var offset = zoneOffsetMs(new Date(guess), timezone);
      if (offset === null) return null;
      // One correction pass handles the daylight-saving edge without a library.
      var corrected = guess - offset;
      var secondOffset = zoneOffsetMs(new Date(corrected), timezone);
      if (secondOffset !== null) corrected = guess - secondOffset;
      return new Date(corrected);
    }

    var endOfDay = Date.UTC(year, month - 1, day, 23, 59, 59, 999);
    if (!timezone) return new Date(endOfDay);
    var endOffset = zoneOffsetMs(new Date(endOfDay), timezone);
    if (endOffset === null) return new Date(endOfDay);
    return new Date(endOfDay - endOffset);
  }

  /** Start of a published opening date, in its own zone. */
  function opensInstant(part) {
    if (!part || !isDateOnly(part.opens)) return null;
    return deadlineInstant({ date: part.opens, time: "00:00", timezone: part.timezone || null });
  }

  /** Every published deadline, including each application round, soonest first. */
  function deadlines(record) {
    var app = (record && record.application) || {};
    var list = [];
    if (isDateOnly(app.deadline)) {
      list.push({
        date: app.deadline,
        time: app.deadline_time || null,
        timezone: app.deadline_timezone || null,
        opens: isDateOnly(app.opens) ? app.opens : null,
        confidence: app.deadline_confidence || "unknown",
        label: "Final deadline",
        scope: "main"
      });
    }
    (Array.isArray(app.rounds) ? app.rounds : []).forEach(function (round, index) {
      if (!round || !isDateOnly(round.deadline)) return;
      list.push({
        date: round.deadline,
        time: round.deadline_time || null,
        timezone: round.deadline_timezone || app.deadline_timezone || null,
        opens: isDateOnly(round.opens) ? round.opens : null,
        confidence: app.deadline_confidence || "unknown",
        label: round.name || "Round " + (index + 1),
        scope: "round"
      });
    });
    list.forEach(function (part) {
      part.instant = deadlineInstant(part);
      part.opensInstant = opensInstant(part);
    });
    list.sort(function (a, b) {
      if (a.instant && b.instant) return a.instant - b.instant;
      if (a.instant) return -1;
      if (b.instant) return 1;
      return a.date.localeCompare(b.date);
    });
    return list;
  }

  function nextDeadline(record, now) {
    var reference = toDate(now);
    var list = deadlines(record);
    for (var i = 0; i < list.length; i += 1) {
      if (list[i].instant && list[i].instant.getTime() >= reference.getTime()) return list[i];
    }
    return null;
  }

  function daysUntil(instant, now) {
    if (!instant) return null;
    return Math.ceil((instant.getTime() - toDate(now).getTime()) / 86400000);
  }

  function formatDate(iso) {
    if (!isDateOnly(iso)) return "";
    var date = new Date(iso + "T00:00:00Z");
    if (isNaN(date.getTime())) return iso;
    return date.toLocaleDateString("en-US", {
      year: "numeric",
      month: "short",
      day: "numeric",
      timeZone: "UTC"
    });
  }

  function formatTime(time, timezone) {
    if (!time) return "";
    var parts = time.split(":");
    var hours = Number(parts[0]);
    var minutes = parts[1];
    var suffix = hours >= 12 ? "PM" : "AM";
    var display = hours % 12 === 0 ? 12 : hours % 12;
    var zone = "";
    if (timezone) {
      try {
        var name = new Intl.DateTimeFormat("en-US", {
          timeZone: timezone,
          timeZoneName: "short"
        })
          .formatToParts(new Date())
          .filter(function (part) {
            return part.type === "timeZoneName";
          })[0];
        zone = name ? " " + name.value : "";
      } catch (error) {
        zone = " " + timezone;
      }
    }
    return display + ":" + minutes + " " + suffix + zone;
  }

  /**
   * Display text for a deadline. A date-only deadline is shown as a date and the
   * UI says no cutoff time was published; no time is ever invented.
   */
  function formatDeadline(part) {
    if (!part || !isDateOnly(part.date)) return "No published deadline";
    var text = formatDate(part.date);
    if (part.time) return text + " at " + formatTime(part.time, part.timezone);
    return text + " (date only; no cutoff time published)";
  }

  /* ── availability and actionability ────────────────────────────────────── */

  function isOpen(record) {
    var stored = (record && record.application && record.application.availability) || "unknown";
    return OPEN_AVAILABILITY.indexOf(stored) !== -1;
  }

  /**
   * One consistent rule, used by filters, view counts, cards and the detail view.
   *
   * actionable  an application exists AND it has not closed;
   * applyNow    an application is verified open (or genuinely rolling) AND it has
   *             not closed. A reported-open record is never labelled "apply now";
   * expired   every published deadline has passed.
   *
   * An open record with no published deadline is NOT treated as unlimited: it is
   * reported as unconfirmed so the student checks the official page.
   */
  function availability(record, now) {
    var app = (record && record.application) || {};
    var reference = toDate(now);
    var stored = app.availability || "unknown";
    var rolling = app.rolling === true || stored === "rolling";
    var list = deadlines(record);
    var next = nextDeadline(record, now);
    var open = OPEN_AVAILABILITY.indexOf(stored) !== -1;
    var expired = !rolling && list.length > 0 && !next;
    var actionable = false;
    var applyNow = false;
    var label = LABELS.availability[stored] || stored;
    var note = null;

    // A published deadline is not the same as an open application window: a round
    // whose `opens` date is still in the future must not make the record actionable.
    var openWindow = list.some(function (part) {
      if (!part.instant || part.instant.getTime() < reference.getTime()) return false;
      return !part.opensInstant || part.opensInstant.getTime() <= reference.getTime();
    });
    var notYetOpen = !rolling && !openWindow && list.some(function (part) {
      return part.instant && part.instant.getTime() >= reference.getTime() &&
        part.opensInstant && part.opensInstant.getTime() > reference.getTime();
    });

    if (rolling && open) {
      actionable = true;
      applyNow = stored === "rolling";
      label = "Rolling applications";
    } else if (open && openWindow) {
      actionable = true;
      applyNow = stored === "open_verified";
    } else if (open && notYetOpen) {
      var opening = list.filter(function (part) {
        return part.opensInstant && part.opensInstant.getTime() > reference.getTime() &&
          part.instant && part.instant.getTime() >= reference.getTime();
      })[0];
      label = "Opens " + formatDate(opening.opens);
      note = "The published application window has not opened yet.";
    } else if (open) {
      if (next) {
        actionable = true;
        applyNow = stored === "open_verified";
      } else if (list.length) {
        actionable = false;
        label = "Deadline passed";
        note = "The published deadline has passed; the record is kept for the next cycle.";
      } else {
        actionable = false;
        label = stored === "conditional" ? "Conditionally open" : LABELS.availability[stored] || stored;
        note = "No deadline is published, so this page cannot confirm the application is still open. Check the official page.";
      }
    } else if (stored === "expected") {
      note = "The programme has announced this cycle but the application is not open yet.";
    }

    return {
      stored: stored,
      open: open || rolling,
      rolling: rolling,
      expired: expired,
      actionable: actionable,
      applyNow: applyNow,
      nextDeadline: next,
      deadlines: list,
      label: label,
      note: note
    };
  }

  /* ── eligibility: advisory comparison, never a verdict ─────────────────── */

  function num(value) {
    return typeof value === "number" && isFinite(value) ? value : null;
  }

  function hasProfile(profile) {
    if (!profile) return false;
    return (
      num(profile.age) !== null ||
      num(profile.grade) !== null ||
      num(profile.graduationYear) !== null ||
      (typeof profile.state === "string" && profile.state.trim() !== "") ||
      num(profile.gpa) !== null ||
      (Array.isArray(profile.interests) && profile.interests.length > 0)
    );
  }

  /**
   * Compare published requirements with the optional local profile.
   *
   * States: no_profile | mismatch | future | verify | compatible.
   *
   * Conservative rules:
   *  - a published exception or alternative pathway turns a would-be mismatch into
   *    "needs verification", because it may apply and cannot be evaluated here;
   *  - a local-area residency rule is never resolved from a state alone;
   *  - a conditional eligibility statement is never "compatible";
   *  - a specific graduation-year list means that graduating class, not a promise
   *    that the award recurs;
   *  - age is compared with the published reference date: a student sitting exactly
   *    on a maximum age is uncertain, because age only increases;
   *  - missing profile values are unresolved, never treated as matching.
   */
  function evaluateMatch(record, profile, now) {
    var eligibility = (record && record.eligibility) || {};
    if (!hasProfile(profile)) {
      return { state: "no_profile", label: LABELS.match.no_profile, reasons: [], unresolved: [] };
    }

    var mismatch = [];
    var future = [];
    var unresolved = [];
    var age = num(profile.age);
    var grade = num(profile.grade);
    var graduationYear = num(profile.graduationYear);
    var reference = eligibility.age_reference || "unknown";

    var minAge = num(eligibility.min_age);
    var maxAge = num(eligibility.max_age);
    if (minAge !== null || maxAge !== null) {
      if (age === null) {
        unresolved.push("Age requirement");
      } else {
        if (minAge !== null && age < minAge) {
          future.push("Minimum age is " + minAge + " (" + (LABELS.ageReference[reference] || "reference date not stated").toLowerCase() + ")");
        }

        /*
         * Age only increases, so a minimum already met stays met. A maximum can
         * still be crossed by the published reference date, and a programme start
         * or enrollment date is not in the dataset — so a future age reference is
         * never treated as established from a current age alone.
         */
        var uncertainAge = false;
        if (maxAge !== null) {
          if (age > maxAge) {
            mismatch.push("Maximum age is " + maxAge);
          } else if (age === maxAge) {
            uncertainAge = true;
          } else if (reference === "application_deadline") {
            var upcoming = nextDeadline(record, now);
            var daysAhead = upcoming ? Math.ceil((upcoming.instant.getTime() - toDate(now).getTime()) / 86400000) : null;
            if (daysAhead === null) {
              uncertainAge = true;
            } else if (daysAhead > 365 && age >= maxAge - 1) {
              uncertainAge = true;
            }
          } else {
            // program_start, enrollment or an unstated reference date.
            uncertainAge = true;
          }
        } else if (reference !== "application_deadline" && reference !== "unknown") {
          uncertainAge = false;
        }

        if (uncertainAge) {
          unresolved.push(
            "Age at " + (LABELS.ageReference[reference] || "the reference date").toLowerCase() +
              " cannot be confirmed from a current age"
          );
        }
      }
    }

    var minGrade = num(eligibility.min_grade);
    var maxGrade = num(eligibility.max_grade);
    if (minGrade !== null || maxGrade !== null) {
      if (grade === null) {
        unresolved.push("Grade requirement");
      } else {
        if (minGrade !== null && grade < minGrade) future.push("Opens to grade " + minGrade + " and above");
        if (maxGrade !== null && grade > maxGrade) mismatch.push("Closes after grade " + maxGrade);
      }
    }

    var years = Array.isArray(eligibility.graduation_years) ? eligibility.graduation_years : [];
    if (years.length) {
      if (graduationYear === null) {
        unresolved.push("Graduation year requirement");
      } else if (years.indexOf(graduationYear) === -1) {
        mismatch.push(
          "Eligible graduation years are " + years.join(", ") + " (a specific graduating class, not a recurrence)"
        );
      }
    }

    var residency = eligibility.residency || {};
    var requirement = residency.requirement || "unknown";
    var states = Array.isArray(residency.states) ? residency.states : [];
    var profileState = stateKey(profile.state);
    if (requirement === "state") {
      if (!states.length) {
        unresolved.push("State restriction is published without naming the states");
      } else if (!profileState) {
        unresolved.push("State of residence");
      } else if (states.map(stateKey).indexOf(profileState) === -1) {
        mismatch.push("Limited to " + states.join(", "));
      }
    } else if (requirement === "local") {
      // A local service area cannot be confirmed from a state alone.
      unresolved.push("Local-area residency: verify the service area with the programme");
    } else if (requirement === "unknown") {
      unresolved.push("Geographic eligibility is not stated");
    }

    var gpaRule = eligibility.gpa_requirement || {};
    var gpa = num(profile.gpa);
    var scale = num(profile.gpaScale);
    if (num(gpaRule.min) !== null) {
      if (gpa !== null && scale !== null && num(gpaRule.scale) !== null && scale === gpaRule.scale) {
        if (gpa < gpaRule.min) mismatch.push("Minimum GPA is " + gpaRule.min + " on a " + gpaRule.scale + " scale");
      } else {
        unresolved.push("GPA requirement");
      }
    }

    if (eligibility.status === "unknown") unresolved.push("Eligibility requirements are not fully published");
    if (eligibility.citizenship && eligibility.citizenship.requirement !== "any") {
      unresolved.push("Citizenship requirement");
    }
    if (eligibility.financial_need && eligibility.financial_need.required !== false) {
      unresolved.push("Financial need");
    }
    if (eligibility.membership && eligibility.membership.required !== false) {
      unresolved.push("Membership requirement");
    }
    if (eligibility.nomination && eligibility.nomination.required !== false) {
      unresolved.push("Nomination requirement");
    }
    (Array.isArray(eligibility.coursework) ? eligibility.coursework : []).forEach(function () {
      unresolved.push("Coursework requirement");
    });
    (Array.isArray(eligibility.other) ? eligibility.other : []).forEach(function (item) {
      unresolved.push(item);
    });

    /*
     * A published exception or alternative pathway may override a general rule.
     * It cannot be evaluated locally, so it always downgrades a would-be mismatch
     * to "needs verification" — in neither direction is it silently ignored.
     */
    var exceptions = Array.isArray(eligibility.exceptions) ? eligibility.exceptions : [];
    if (exceptions.length && mismatch.length) {
      unresolved.push(
        "Published exceptions may apply (" + exceptions.join("; ") + ") — verify with the programme"
      );
      mismatch = [];
    }

    unresolved = unresolved.filter(function (item, index, list) {
      return list.indexOf(item) === index;
    });

    var state;
    if (mismatch.length) state = "mismatch";
    else if (future.length) state = "future";
    else if (unresolved.length) state = "verify";
    else state = "compatible";

    // Conditional requirements are never presented as a confirmed match.
    if (state === "compatible" && eligibility.status === "conditional") {
      state = "verify";
      unresolved.push("Published requirements are conditional, not confirmed");
    }

    return {
      state: state,
      label: LABELS.match[state],
      reasons: state === "mismatch" ? mismatch : future,
      unresolved: unresolved,
      eligibleNow: state === "compatible" || state === "verify",
      deadlines: deadlines(record),
      nextDeadline: nextDeadline(record, now)
    };
  }

  /* ── money ─────────────────────────────────────────────────────────────── */

  function isMoney(value) {
    return typeof value === "number" && isFinite(value) && value >= 0;
  }

  function formatMoney(value, currency) {
    if (!isMoney(value)) return null;
    if (!currency) return value.toLocaleString("en-US") + " (currency not stated)";
    try {
      return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: currency,
        maximumFractionDigits: 0
      }).format(value);
    } catch (error) {
      return currency + " " + value.toLocaleString("en-US");
    }
  }

  /** Advertised per-recipient range. Never turns an unknown amount into zero. */
  function formatAward(award) {
    if (!award) return "Amount not stated";
    var low = isMoney(award.min_per_recipient) ? award.min_per_recipient : null;
    var high = isMoney(award.max_per_recipient) ? award.max_per_recipient : null;
    if (low === null && high === null) return "Amount not stated";
    if (low !== null && high !== null) {
      if (low === high) return formatMoney(low, award.currency);
      return formatMoney(low, award.currency) + " – " + formatMoney(high, award.currency);
    }
    if (high !== null) return "Up to " + formatMoney(high, award.currency);
    return "From " + formatMoney(low, award.currency);
  }

  /** Documented lifetime maximum only; never calculated from years × amount. */
  function formatLifetime(award) {
    if (!award || !isMoney(award.max_lifetime_amount)) return null;
    return formatMoney(award.max_lifetime_amount, award.currency);
  }

  function formatBasis(award) {
    if (!award) return LABELS.basis.unknown;
    var basis = LABELS.basis[award.basis] || award.basis;
    if (award.basis === "renewable" && award.renewal_years != null) {
      basis += " · up to " + award.renewal_years + (award.renewal_years === 1 ? " year" : " years");
    }
    return basis;
  }

  /* ── filtering and sorting ─────────────────────────────────────────────── */

  function textIncludes(haystack, needle) {
    return String(haystack || "").toLowerCase().indexOf(needle) !== -1;
  }

  function searchText(record) {
    return [
      record.title,
      record.organization,
      record.summary,
      LABELS.category[record.category] || record.category,
      (record.tags || []).join(" "),
      (record.disciplines || [])
        .map(function (value) {
          return LABELS.discipline[value] || value;
        })
        .join(" ")
    ].join(" ");
  }

  /**
   * `filters.eligibility` is one of:
   *   all | open_now | compatible | verify | future | mismatch
   * `filters.deadline` is one of:
   *   all | 30 | 90 | rolling | dated | none | passed
   */
  function matchesFilters(record, filters, profile, now) {
    var options = filters || {};
    var needle = String(options.search || "").trim().toLowerCase();
    if (needle && !textIncludes(searchText(record), needle)) return false;

    if (options.category && record.category !== options.category) return false;
    if (options.discipline && (record.disciplines || []).indexOf(options.discipline) === -1) return false;
    if (options.availability && record.application.availability !== options.availability) return false;

    var state = availability(record, now);

    if (options.eligibility && options.eligibility !== "all") {
      if (options.eligibility === "open_now") {
        if (!state.actionable) return false;
      } else {
        var match = evaluateMatch(record, profile, now);
        if (match.state !== options.eligibility) return false;
      }
    }

    if (options.deadline && options.deadline !== "all") {
      if (options.deadline === "rolling") {
        if (!state.rolling) return false;
      } else if (options.deadline === "none") {
        if (record.application.deadline || state.rolling) return false;
      } else if (options.deadline === "passed") {
        if (!state.expired) return false;
      } else if (options.deadline === "dated") {
        if (!state.deadlines.length) return false;
      } else {
        if (!state.actionable || !state.nextDeadline) return false;
        var days = daysUntil(state.nextDeadline.instant, now);
        if (days === null || days > Number(options.deadline)) return false;
      }
    }

    if (options.awardFloor) {
      var floor = Number(options.awardFloor);
      var highest = num(record.award.max_per_recipient);
      // Only a published maximum can satisfy a "at least" filter. A minimum-only
      // award is not promoted to its minimum.
      if (highest === null || highest < floor) return false;
    }

    if (options.awardMaxBelow) {
      var ceiling = Number(options.awardMaxBelow);
      var publishedMax = num(record.award.max_per_recipient);
      // A known minimum must never stand in for an unknown maximum here.
      if (publishedMax === null || publishedMax >= ceiling) return false;
    }

    if (options.currency && record.award.currency !== options.currency) return false;

    if (options.deferredOnly) {
      var timing = record.award.disbursement_timing;
      var restrictions = record.award.disbursement_restrictions || "";
      var documentedDeferred = timing === "mixed" && /defer|held|released at enrollment|savings account/i.test(restrictions);
      // A mixed schedule is not assumed to be deferred funding: only a documented
      // deferred component qualifies.
      if (timing !== "deferred" && !documentedDeferred) return false;
    }

    // A confirmed geographic filter only passes programmes that explicitly accept
    // the student's state. An unstated restriction never silently satisfies it.
    if (options.stateOpen) {
      var residency = record.eligibility.residency || {};
      var wanted = stateKey(options.stateOpen);
      if (residency.requirement === "state") {
        if (!wanted || (residency.states || []).map(stateKey).indexOf(wanted) === -1) return false;
      } else if (residency.requirement === "local" || residency.requirement === "unknown") {
        return false;
      }
    }

    if (options.savedIds && options.savedIds.length) {
      if (options.savedIds.indexOf(record.cycle_id) === -1) return false;
    }

    return true;
  }

  function compareNames(a, b) {
    return String(a.title).localeCompare(String(b.title));
  }

  function sortRecords(records, mode, now) {
    var copy = records.slice();
    if (mode === "deadline") {
      copy.sort(function (a, b) {
        var da = availability(a, now).nextDeadline;
        var db = availability(b, now).nextDeadline;
        if (da && db) return da.date.localeCompare(db.date) || compareNames(a, b);
        if (da) return -1;
        if (db) return 1;
        return compareNames(a, b);
      });
      return copy;
    }
    if (mode === "award_max" || mode === "award_min") {
      var key = mode === "award_min" ? "min_per_recipient" : "max_per_recipient";
      copy.sort(function (a, b) {
        var av = num(a.award[key]);
        var bv = num(b.award[key]);
        if (av === null && bv === null) return compareNames(a, b);
        if (av === null) return 1;
        if (bv === null) return -1;
        return bv - av || compareNames(a, b);
      });
      return copy;
    }
    if (mode === "discovered" || mode === "verified") {
      var field = mode === "discovered" ? "first_discovered" : "last_verified";
      copy.sort(function (a, b) {
        var av = a.verification[field];
        var bv = b.verification[field];
        if (!av && !bv) return compareNames(a, b);
        if (!av) return 1;
        if (!bv) return -1;
        return String(bv).localeCompare(String(av)) || compareNames(a, b);
      });
      return copy;
    }
    copy.sort(compareNames);
    return copy;
  }

  /* ── labels and links ──────────────────────────────────────────────────── */

  function verificationLabel(record) {
    var verification = record.verification || {};
    var status = verification.status;
    if (status === "verified") {
      return "Verified " + (verification.last_verified || "") + " · source re-checked";
    }
    if (status === "reported") {
      return "Reported " + (verification.last_verified || verification.last_updated || "") + " · independent verification pending";
    }
    if (status === "stale") {
      return "Stale · last verified " + (verification.last_verified || "unknown") + " · needs re-checking";
    }
    return "Unverified · no source reviewed for this record";
  }

  function freshnessLabel(record) {
    var verification = record.verification || {};
    var parts = [];
    parts.push(verification.first_discovered ? "First found " + verification.first_discovered : "First found: not recorded");
    if (verification.last_updated) parts.push("Last material change " + verification.last_updated);
    return parts.join(" · ");
  }

  /** Only absolute http(s) links become anchors; anything else stays text. */
  function safeHttpUrl(value) {
    if (typeof value !== "string") return null;
    if (!/^https?:\/\/\S+$/i.test(value)) return null;
    try {
      var parsed = new URL(value);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
      return value;
    } catch (error) {
      return null;
    }
  }

  function validateDataset(dataset) {
    var errors = [];
    if (!dataset || typeof dataset !== "object" || Array.isArray(dataset)) {
      return { ok: false, errors: ["Dataset is not an object"] };
    }
    if (dataset.schema_version !== "1.0") errors.push("Unsupported schema version");
    if (!Array.isArray(dataset.records)) {
      errors.push("records is not an array");
      return { ok: false, errors: errors };
    }
    dataset.records.forEach(function (record, index) {
      if (!record || typeof record !== "object") {
        errors.push("Record " + index + " is not an object");
        return;
      }
      ["scholarship_id", "cycle_id", "title", "organization", "category", "award", "eligibility", "application", "verification"].forEach(function (key) {
        if (record[key] === undefined || record[key] === null) errors.push("Record " + index + " is missing " + key);
      });
      if (!Array.isArray(record.disciplines) || !record.disciplines.length) {
        errors.push("Record " + index + " has no disciplines");
      }
    });
    return { ok: errors.length === 0, errors: errors };
  }

  var root = typeof window !== "undefined" ? window : globalThis;

  root.SCHP = {
    OPEN_AVAILABILITY: OPEN_AVAILABILITY,
    SUBMITTED_STATUSES: SUBMITTED_STATUSES,
    US_STATES: US_STATES,
    LABELS: LABELS,
    TRACKING_STATUSES: TRACKING_STATUSES,
    stateKey: stateKey,
    toDate: toDate,
    isDateOnly: isDateOnly,
    deadlineInstant: deadlineInstant,
    deadlines: deadlines,
    nextDeadline: nextDeadline,
    daysUntil: daysUntil,
    formatDate: formatDate,
    formatTime: formatTime,
    formatDeadline: formatDeadline,
    isOpen: isOpen,
    availability: availability,
    evaluateMatch: evaluateMatch,
    hasProfile: hasProfile,
    formatMoney: formatMoney,
    formatAward: formatAward,
    formatLifetime: formatLifetime,
    formatBasis: formatBasis,
    searchText: searchText,
    matchesFilters: matchesFilters,
    sortRecords: sortRecords,
    verificationLabel: verificationLabel,
    freshnessLabel: freshnessLabel,
    safeHttpUrl: safeHttpUrl,
    validateDataset: validateDataset
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = root.SCHP;
  }
})();
