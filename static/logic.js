// Pure edit logic for the text-tagger UI — a JS mirror of tagger.py.
// No DOM access: unit-testable with node.

function makeJob(raw) {
  const text = raw.text;
  const underlines = (raw.underlines || []).map((u) => {
    const left = u.limit ? u.limit.left_pos : u.left_pos;
    const right = u.limit ? u.limit.right_pos : u.right_pos;
    return {
      left_pos: left,
      right_pos: right,
      type: u.type || "",
      candidates: u.candidates ? u.candidates.slice() : [],
      original: typeof u.original === "string"
        ? u.original
        : text.slice(left, right),
      source_word: typeof u.source_word === "string" && u.source_word
        ? u.source_word
        : text.slice(left, right),
    };
  });
  underlines.sort((a, b) => a.left_pos - b.left_pos);
  return { text, underlines };
}

const AUTO_RANKER_TAG_TYPES = new Set([
  "deromanised-auto-ranker",
  "dehyphenised-auto-ranker",
  "hyphenised-auto-ranker",
]);

function tagColorFor(type, tagColors) {
  const list = Array.isArray(tagColors) ? tagColors : [];
  const wanted = String(type || "").toLowerCase();
  for (const entry of list) {
    if (entry && typeof entry.tag === "string" && entry.tag.toLowerCase() === wanted) {
      return typeof entry.color === "string" ? entry.color : null;
    }
  }
  return null;
}

function tagLegendEntries(tagColors, knownTagTypes) {
  const entries = [];
  const seen = new Set();
  const add = (tag, color) => {
    if (typeof tag !== "string") return;
    const label = tag.trim();
    if (!label) return;
    const key = label.toLowerCase();
    if (seen.has(key)) return;
    if (color !== null && !/^#[0-9a-fA-F]{6}$/.test(String(color || ""))) return;
    seen.add(key);
    entries.push({ tag: label, color });
  };

  (Array.isArray(tagColors) ? tagColors : []).forEach((entry) => {
    if (!entry || typeof entry !== "object") return;
    add(entry.tag, entry.color);
  });
  (Array.isArray(knownTagTypes) ? knownTagTypes : []).forEach((tag) => add(tag, null));
  return entries;
}

function tagPriorityInfo(tag, index, tagColors) {
  const list = Array.isArray(tagColors) ? tagColors : [];
  const wanted = String(tag.type || "").toLowerCase();
  let priority = -1;
  for (let i = 0; i < list.length; i++) {
    const entry = list[i];
    if (entry && typeof entry.tag === "string" && entry.tag.toLowerCase() === wanted) {
      priority = i;
      break;
    }
  }
  return {
    index,
    left: tag.left_pos,
    right: tag.right_pos,
    type: tag.type || "",
    color: tagColorFor(tag.type, tagColors),
    configured: priority !== -1,
    priority,
    length: tag.right_pos - tag.left_pos,
  };
}

// Config order is priority; unconfigured tags fall back to longest-first.
function compareTagPriority(a, b) {
  if (a.configured && b.configured) {
    if (a.priority !== b.priority) return a.priority - b.priority;
  } else if (a.configured !== b.configured) {
    return a.configured ? -1 : 1;
  }
  if (a.length !== b.length) return b.length - a.length;
  return a.index - b.index;
}

// Identical spans fall back to config order (equal length). Non-identical
// overlaps use longest-first so the widest tag owns the word background.
function compareTagDisplay(a, b) {
  if (a.length !== b.length) return b.length - a.length;
  return compareTagPriority(a, b);
}

// Split the text at every tag boundary so overlapping tags can be drawn
// without duplicating text. Each piece names its highest-priority covering
// tag (the word background); the rest are stacked visual underlines.
function displayProjection(job, tagColors) {
  const text = job && typeof job.text === "string" ? job.text : "";
  const all = job && Array.isArray(job.underlines) ? job.underlines : [];
  const tagged = all
    .map((tag, index) => ({ tag, index }))
    .filter(({ tag }) =>
      tag &&
      Number.isFinite(tag.left_pos) &&
      Number.isFinite(tag.right_pos) &&
      tag.left_pos >= 0 &&
      tag.right_pos > tag.left_pos &&
      tag.right_pos <= text.length
    );

  if (!tagged.length) {
    return text ? [{ text, span: null, tags: [], background: null, underlines: [] }] : [];
  }

  const points = new Set([0, text.length]);
  tagged.forEach(({ tag }) => {
    points.add(tag.left_pos);
    points.add(tag.right_pos);
  });
  const bounds = [...points].sort((a, b) => a - b);
  const pieces = [];

  for (let i = 0; i < bounds.length - 1; i++) {
    const left = bounds[i];
    const right = bounds[i + 1];
    if (right <= left) continue;

    const covering = [];
    tagged.forEach(({ tag, index }) => {
      if (tag.left_pos <= left && tag.right_pos >= right) {
        covering.push(tagPriorityInfo(tag, index, tagColors));
      }
    });
    covering.sort(compareTagDisplay);

    const piece = {
      text: text.slice(left, right),
      span: null,
      tags: [],
      background: null,
      underlines: [],
    };
    if (covering.length) {
      const bg = covering[0];
      const rest = covering.slice(1).sort(compareTagPriority);
      piece.span = bg.index;
      piece.background = { index: bg.index, type: bg.type, color: bg.color };
      piece.tags = [bg, ...rest].map((tag, i) => ({
        index: tag.index,
        type: tag.type,
        color: tag.color,
        role: i === 0 ? "background" : "underline",
      }));
      piece.underlines = rest.map((tag) => ({
        index: tag.index,
        type: tag.type,
        color: tag.color,
      }));
    }
    pieces.push(piece);
  }
  return pieces;
}

function piecesOf(job, tagColors) {
  return displayProjection(job, tagColors).map(({ text, span }) => ({ text, span }));
}

function hexToRgba(hex, alpha) {
  const match = /^#([0-9a-f]{6})$/i.exec(String(hex || ""));
  if (!match) return null;
  const value = parseInt(match[1], 16);
  const r = (value >> 16) & 255;
  const g = (value >> 8) & 255;
  const b = value & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function replaceSegment(job, idx, newText) {
  const u = job.underlines[idx];
  if (!u) return;
  const left = u.left_pos;
  const oldRight = u.right_pos;
  const delta = newText.length - (oldRight - left);
  job.text = job.text.slice(0, left) + newText + job.text.slice(oldRight);
  job.underlines.forEach((other) => {
    if (other.left_pos === left && other.right_pos === oldRight) {
      other.left_pos = left;
      other.right_pos = left + newText.length;
    } else if (other.left_pos >= oldRight) {
      other.left_pos += delta;
      other.right_pos += delta;
    }
  });
}

function drop(job, idx) {
  job.underlines.splice(idx, 1);
}

function isSeparator(ch) {
  return /\s/.test(ch) || ".,;:!?()\"'-—–".includes(ch);
}

// Map a text edit onto the underline list.
//
// - Spans fully left of the change are untouched.
// - Spans fully right shift by the length delta.
// - If the edit's word overlapped a span, the tag is dropped — a touched
//   word is assumed fixed.
// - Exception for pure insertions at a span edge: they survive (shifted)
//   only when separated (a new neighbouring word was typed); letters glued
//   onto the word drop the tag.
//
// Undo does NOT flow through this function: the UI keeps its own snapshot
// history (index.html), so restoring a deleted letter re-joins text and
// underlines atomically from the snapshot instead of re-deriving them here.
function applyDiffToUnderlines(oldText, newText, underlines) {
  if (oldText === newText) return underlines.slice();
  const min = Math.min(oldText.length, newText.length);
  let a = 0;
  while (a < min && oldText[a] === newText[a]) a++;
  let b = 0;
  while (b < min - a && oldText[oldText.length - 1 - b] === newText[newText.length - 1 - b]) b++;
  const changeEnd = oldText.length - b;
  const delta = newText.length - oldText.length;
  const inserted = a === changeEnd ? newText.slice(a, a + delta) : null;

  const bounds = underlines.map((u) => ({ left: u.left_pos, right: u.right_pos }));
  const decisions = new Map();

  // Identical spans share a decision, so touching one drops the whole group.
  underlines.forEach((u, i) => {
    const { left, right } = bounds[i];
    const key = left + ":" + right;
    if (decisions.has(key)) return;

    let keep;
    if (inserted !== null) {
      if (a === right) {
        keep = isSeparator(inserted[0]);
      } else if (a === left && !isSeparator(inserted[inserted.length - 1])) {
        keep = false;
      }
    }
    if (keep === undefined) {
      if (right <= a) keep = true;
      else if (left >= changeEnd) keep = true;
      else keep = false;
    }
    decisions.set(key, keep);
  });

  const kept = [];
  underlines.forEach((u, i) => {
    const { left, right } = bounds[i];
    if (!decisions.get(left + ":" + right)) return;
    if (left >= changeEnd) {
      u.left_pos = left + delta;
      u.right_pos = right + delta;
    }
    kept.push(u);
  });
  return kept;
}

function spanAtCaret(jobOrUnderlines, off, tagColors) {
  if (off === null || off === undefined) return null;
  const underlines = Array.isArray(jobOrUnderlines)
    ? jobOrUnderlines
    : (jobOrUnderlines && jobOrUnderlines.underlines) || [];
  const candidates = [];
  underlines.forEach((u, index) => {
    if (u && off >= u.left_pos && off <= u.right_pos + 1) {
      candidates.push(tagPriorityInfo(u, index, tagColors));
    }
  });
  if (!candidates.length) return null;
  candidates.sort(compareTagPriority);
  return candidates[0].index;
}

function primaryTagIndex(jobOrUnderlines, index, tagColors) {
  const underlines = Array.isArray(jobOrUnderlines)
    ? jobOrUnderlines
    : (jobOrUnderlines && jobOrUnderlines.underlines) || [];
  const idx = index;
  if (typeof idx !== "number" || !Number.isInteger(idx) || idx < 0 || idx >= underlines.length) {
    return null;
  }
  const target = underlines[idx];
  if (!target ||
      !Number.isFinite(target.left_pos) ||
      !Number.isFinite(target.right_pos)) {
    return null;
  }

  let best = null;
  underlines.forEach((u, i) => {
    if (!u ||
        !Number.isFinite(u.left_pos) ||
        !Number.isFinite(u.right_pos) ||
        u.left_pos !== target.left_pos ||
        u.right_pos !== target.right_pos) {
      return;
    }
    const info = tagPriorityInfo(u, i, tagColors);
    if (!best || compareTagPriority(info, best) < 0) best = info;
  });
  return best ? best.index : null;
}

function spanTags(jobOrUnderlines, index, tagColors) {
  const underlines = Array.isArray(jobOrUnderlines)
    ? jobOrUnderlines
    : (jobOrUnderlines && jobOrUnderlines.underlines) || [];
  if (
    typeof index !== "number" ||
    !Number.isInteger(index) ||
    index < 0 ||
    index >= underlines.length
  ) {
    return [];
  }
  const target = underlines[index];
  if (
    !target ||
    !Number.isFinite(target.left_pos) ||
    !Number.isFinite(target.right_pos) ||
    target.left_pos < 0 ||
    target.right_pos <= target.left_pos
  ) {
    return [];
  }
  const tags = [];
  underlines.forEach((tag, tagIndex) => {
    if (
      !tag ||
      !Number.isFinite(tag.left_pos) ||
      !Number.isFinite(tag.right_pos) ||
      tag.left_pos !== target.left_pos ||
      tag.right_pos !== target.right_pos
    ) {
      return;
    }
    tags.push(tagPriorityInfo(tag, tagIndex, tagColors));
  });
  tags.sort(compareTagPriority);
  return tags;
}

function tagPrefill(job, index, tagColors) {
  if (!job || typeof job.text !== "string" || !Array.isArray(job.underlines)) return null;
  const idx = primaryTagIndex(job.underlines, index, tagColors);
  if (idx === null) return null;
  const tag = job.underlines[idx];
  const left = Math.max(0, Math.trunc(tag.left_pos));
  const right = Math.min(job.text.length, Math.trunc(tag.right_pos));
  if (right <= left) return null;
  return { index: idx, text: job.text.slice(left, right) };
}

function normalizeSelectionRange(left, right, text) {
  if (left === null || left === undefined || right === null || right === undefined) return null;
  const source = typeof text === "string" ? text : "";
  const start = Number(left);
  const end = Number(right);
  if (!Number.isFinite(start) || !Number.isFinite(end)) return null;
  let lo = Math.max(0, Math.min(Math.trunc(start), source.length));
  let hi = Math.max(lo, Math.min(Math.trunc(end), source.length));
  while (lo < hi && /\s/.test(source[lo])) lo++;
  while (hi > lo && /\s/.test(source[hi - 1])) hi--;
  if (hi <= lo) return null;
  return { left: lo, right: hi, text: source.slice(lo, hi) };
}

function addTagType(types, value) {
  const next = Array.isArray(types) ? types.slice() : [];
  const type = String(value || "").trim();
  if (!type) return next;
  const lower = type.toLowerCase();
  if (!next.some((item) => String(item).toLowerCase() === lower)) {
    next.push(type);
  }
  next.sort((a, b) => String(a).toLowerCase().localeCompare(String(b).toLowerCase()));
  return next;
}

function approve(job) {
  return job.text;
}

function tagsForTransport(job) {
  const text = job && typeof job.text === "string" ? job.text : "";
  return (job && Array.isArray(job.underlines) ? job.underlines : []).map((tag) => {
    const left = tag.left_pos;
    const right = tag.right_pos;
    return {
      left_pos: left,
      right_pos: right,
      type: String(tag.type || ""),
      candidates: Array.isArray(tag.candidates) ? tag.candidates.slice() : [],
      source_word: tag.source_word,
      original: typeof tag.original === "string"
        ? tag.original
        : text.slice(left, right),
    };
  });
}

function makeQueueItem(raw, ordinal) {
  return {
    id: raw.id,
    text: raw.text || "",
    job: null,
    status: raw.status || "queued",
    history: [],
    future: [],
    sel: null,
    cand: 0,
    retypeText: "",
    score: typeof raw.score === "number" ? raw.score : null,
    tag_count: typeof raw.tag_count === "number" ? raw.tag_count : 0,
    tag_types: Array.isArray(raw.tag_types) ? raw.tag_types.slice() : [],
    action_tag_count: typeof raw.action_tag_count === "number" ? raw.action_tag_count : 0,
    ordinal,
    dirty: false,
    carried: false,
    submitting: false,
  };
}

function canRejectStatus(status) {
  return status !== "skipped";
}

function formatProbability(score) {
  if (typeof score !== "number" || !Number.isFinite(score)) return "—";
  const percent = Math.max(0, Math.min(100, Math.round(score * 100)));
  return percent + "%";
}

function pendingTagCount(items) {
  return (items || []).reduce((sum, item) => {
    if (item.status === "approved" || item.status === "skipped") return sum;
    const count = Number(item.tag_count);
    return sum + (Number.isFinite(count) && count > 0 ? count : 0);
  }, 0);
}

function tagTypesFromUnderlines(underlines) {
  const types = new Set();
  (underlines || []).forEach((underline) => {
    const type = String(underline && underline.type || "").trim();
    if (type) types.add(type);
  });
  return Array.from(types);
}

function pendingTypeCount(items) {
  const types = new Set();
  (items || []).forEach((item) => {
    if (!item || item.status === "approved" || item.status === "skipped") return;
    const itemTypes = Array.isArray(item.tag_types) ? item.tag_types : [];
    itemTypes.forEach((type) => {
      const value = String(type || "").trim();
      if (value) types.add(value);
    });
  });
  return types.size;
}

function tagBounds(tag) {
  if (!tag) return null;
  const left = tag.left_pos;
  const right = tag.right_pos;
  if (!Number.isFinite(left) || !Number.isFinite(right)) return null;
  if (left < 0 || right <= left) return null;
  return [left, right];
}

function coveredByAutoRanker(tag, autoSpans) {
  const bounds = tagBounds(tag);
  if (!bounds) return false;
  const [left, right] = bounds;
  return autoSpans.some(([autoLeft, autoRight]) =>
    autoLeft <= left && autoRight >= right);
}

function actionTagCount(underlines, actionTags) {
  const wanted = new Set(
    (actionTags || [])
      .map((tag) => String(tag).trim().toLowerCase())
      .filter(Boolean)
  );
  if (!wanted.size) return 0;
  const tags = underlines || [];
  const autoSpans = [];
  tags.forEach((tag) => {
    const type = String(tag && tag.type || "").trim().toLowerCase();
    if (!AUTO_RANKER_TAG_TYPES.has(type)) return;
    const bounds = tagBounds(tag);
    if (bounds) autoSpans.push(bounds);
  });
  return tags.reduce((sum, underline) => {
    const type = String(underline && underline.type || "").trim().toLowerCase();
    if (!wanted.has(type)) return sum;
    return sum + (coveredByAutoRanker(underline, autoSpans) ? 0 : 1);
  }, 0);
}

function pendingActionTagCount(items) {
  return (items || []).reduce((sum, item) => {
    if (item.status === "approved" || item.status === "skipped") return sum;
    const count = Number(item.action_tag_count);
    return sum + (Number.isFinite(count) && count > 0 ? count : 0);
  }, 0);
}

function nextBatchButtonState(requestingBatch, windowLoading) {
  return {
    disabled: Boolean(requestingBatch || windowLoading),
    label: requestingBatch ? "Fetching…" : "Fetch next batch",
  };
}

function pageFromInput(value, totalPages) {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  const n = Number(raw);
  if (!Number.isFinite(n)) return null;
  const page = Math.trunc(n);
  if (page < 1) return 0;
  return Math.min(page - 1, Math.max(0, totalPages - 1));
}

function downloadNameFromDisposition(disposition) {
  if (typeof disposition !== "string") return "";
  const match = /filename\*?=(?:UTF-8'')?["']?([^"';]+)/i.exec(disposition);
  if (!match) return "";
  const value = match[1].trim();
  try {
    return decodeURIComponent(value);
  } catch (error) {
    return value;
  }
}

function mergeWindowJobs(existing, incoming, offset) {
  const carried = [];
  const seen = new Set();
  existing.forEach((item) => {
    if (!item.dirty || item.status === "approved" || item.status === "skipped") return;
    if (seen.has(item.id)) return;
    seen.add(item.id);
    carried.push({ ...item, carried: true });
  });

  const fresh = [];
  (incoming || []).forEach((raw, index) => {
    if (seen.has(raw.id)) return;
    seen.add(raw.id);
    fresh.push(makeQueueItem(raw, offset + index + 1));
  });
  return [...carried, ...fresh];
}

function floatingCandidatePosition(anchorRect, candidateSize, viewportSize, options = {}) {
  const anchor = anchorRect || {};
  const candidate = candidateSize || {};
  const viewport = viewportSize || {};
  const gap = Number.isFinite(options.gap) ? options.gap : 10;
  const margin = Number.isFinite(options.margin) ? options.margin : 8;
  const anchorLeft = Number(anchor.left) || 0;
  const anchorTop = Number(anchor.top) || 0;
  const anchorWidth = Math.max(0, Number(anchor.width) || 0);
  const anchorHeight = Math.max(0, Number(anchor.height) || 0);
  const candidateWidth = Math.max(0, Number(candidate.width) || 0);
  const candidateHeight = Math.max(0, Number(candidate.height) || 0);
  const viewportWidth = Math.max(0, Number(viewport.width) || 0);
  const viewportHeight = Math.max(0, Number(viewport.height) || 0);

  const maxLeft = Math.max(margin, viewportWidth - candidateWidth - margin);
  const left = Math.min(
    Math.max(margin, anchorLeft + anchorWidth / 2 - candidateWidth / 2),
    maxLeft,
  );

  let top = anchorTop + anchorHeight + gap;
  let placement = "below";
  if (top + candidateHeight > viewportHeight - margin) {
    const above = anchorTop - gap - candidateHeight;
    if (above >= margin) {
      top = above;
      placement = "above";
    } else {
      top = Math.max(margin, viewportHeight - candidateHeight - margin);
    }
  }

  return {
    left: Math.round(left),
    top: Math.round(top),
    placement,
  };
}

if (typeof module !== "undefined") {
  module.exports = {
    makeJob,
    piecesOf,
    displayProjection,
    tagColorFor,
    tagLegendEntries,
    hexToRgba,
    replaceSegment,
    drop,
    approve,
    tagsForTransport,
    applyDiffToUnderlines,
    spanAtCaret,
    spanTags,
    tagPrefill,
    normalizeSelectionRange,
    addTagType,
    makeQueueItem,
    canRejectStatus,
    mergeWindowJobs,
    downloadNameFromDisposition,
    pageFromInput,
    pendingTagCount,
    tagTypesFromUnderlines,
    pendingTypeCount,
    actionTagCount,
    pendingActionTagCount,
    nextBatchButtonState,
    formatProbability,
    floatingCandidatePosition,
  };
}
