// Node test for frontend/src/logic.js — expectations recorded from observed
// behaviour of the pure logic (probe run), snapshotted into assertions.
import {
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
} from "./logic.js";
import { readFileSync } from "node:fs";

let failures = 0;
function check(name, actual, expected) {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e) {
    failures++;
    console.error(`FAIL ${name}\n  got:      ${a}\n  expected: ${e}`);
  } else {
    console.log(`ok   ${name}`);
  }
}

const raw = {
  text: "the cat sitted on the mat while the dog barked at the mailman",
  underlines: [
    { limit: { left_pos: 8, right_pos: 14 }, type: "grammatical error", candidates: ["sat", "was sitting"] },
    { limit: { left_pos: 18, right_pos: 21 }, type: "possible false positive" },
    { limit: { left_pos: 22, right_pos: 25 }, type: "weird spelling", candidates: ["matte", "doormat"] },
    { limit: { left_pos: 40, right_pos: 46 }, type: "weird spelling", candidates: ["bakked", "borked"] },
    { limit: { left_pos: 54, right_pos: 61 }, type: "phrasing", candidates: ["mail man", "postman"] },
  ],
};

function freshBase() {
  return makeJob(raw);
}

// --- makeJob -------------------------------------------------------------
const job = makeJob(raw);
check("makeJob normalizes underlines", job.underlines[1], {
  left_pos: 18, right_pos: 21, type: "possible false positive", candidates: [], original: "the", source_word: "the",
});
check("makeJob captures original span text", job.underlines[0].original, "sitted");
check("makeJob captures source word", job.underlines[0].source_word, "sitted");
check("piecesOf covers full text", piecesOf(job).reduce((s, p) => s + p.text, ""), raw.text);

// --- replaceSegment keeps the corrected word tagged -----------------------
const rj = freshBase();
replaceSegment(rj, 2, "doormat");
check("grow: corrected word stays tagged", [rj.underlines[2].left_pos, rj.underlines[2].right_pos], [22, 29]);
check("grow: later tags shift", [rj.underlines[3].left_pos, rj.underlines[4].right_pos], [44, 65]);
check("grow: text updated", rj.text, "the cat sitted on the doormat while the dog barked at the mailman");

replaceSegment(rj, 2, "barked");
check("equal retype: span follows the new word", [rj.underlines[2].left_pos, rj.underlines[2].right_pos], [22, 28]);
check("equal retype: later tags shift", rj.underlines[3].left_pos, 43);

replaceSegment(rj, 2, "mail man");
check("split: retyped span keeps its tag", rj.underlines.length, 5);
check("split: span covers replacement", [rj.underlines[2].left_pos, rj.underlines[2].right_pos], [22, 30]);
check("split: text updated", rj.text, "the cat sitted on the mail man while the dog barked at the mailman");
check("replacement preserves captured original", rj.underlines[2].original, "mat");
check("replacement preserves source word", rj.underlines[2].source_word, "mat");

drop(rj, 1);
check("drop keeps text, removes tag", [rj.text, rj.underlines.length],
  ["the cat sitted on the mail man while the dog barked at the mailman", 4]);
check("piecesOf consistent after ops", piecesOf(rj).reduce((s, p) => s + p.text, ""), rj.text);
check("approve returns final text", approve(rj), "the cat sitted on the mail man while the dog barked at the mailman");

const edge = makeJob({ text: "abc", underlines: [] });
check("empty underlines allowed", piecesOf(edge), [{ text: "abc", span: null }]);

// --- applyDiffToUnderlines (live-typing semantics) -------------------------
let kept = applyDiffToUnderlines(raw.text,
  "the cat sat on the mat while the dog barked at the mailman", freshBase().underlines);
check("word altered in span -> tag dropped", kept.map((u) => [u.left_pos, u.right_pos]),
  [[15, 18], [19, 22], [37, 43], [51, 58]]);

kept = applyDiffToUnderlines(raw.text,
  "the cat sitted on the mat while the barked at the mailman", freshBase().underlines);
check("neighbour plain word deleted -> all tags survive", kept.map((u) => [u.left_pos, u.right_pos]),
  [[8, 14], [18, 21], [22, 25], [36, 42], [50, 57]]);
check("right-side span shifted after deletion", kept[3].left_pos, 36);

kept = applyDiffToUnderlines(raw.text,
  "the cat sittedx on the mat while the dog barked at the mailman", freshBase().underlines);
check("letter appended to underlined word -> tag dropped", kept.length, 4);

kept = applyDiffToUnderlines(raw.text,
  "the cat xsitted on the mat while the dog barked at the mailman", freshBase().underlines);
check("letters glued to span start -> tag dropped", kept.length, 4);

kept = applyDiffToUnderlines(raw.text,
  "the cat sitte on the mat while the dog barked at the mailman", freshBase().underlines);
check("letter deleted from underlined word -> tag dropped", kept.length, 4);

kept = applyDiffToUnderlines(raw.text,
  "the cat x sitted on the mat while the dog barked at the mailman", freshBase().underlines);
check("word typed before span -> kept and shifted", [kept.length, kept[0].left_pos, kept[0].right_pos], [5, 10, 16]);

kept = applyDiffToUnderlines(raw.text,
  "the cat sitted  on the mat while the dog barked at the mailman", freshBase().underlines);
check("separator typed at span edge -> tag survives", kept.length, 5);

const job5 = makeJob({ text: "abc", underlines: [{ limit: { left_pos: 1, right_pos: 2 }, type: "x" }] });
kept = applyDiffToUnderlines(job5.text, job5.text, job5.underlines);
check("identical text keeps tags", kept.length, 1);

const job6 = makeJob({
  text: "one two three",
  underlines: [
    { limit: { left_pos: 0, right_pos: 3 }, type: "a" },
    { limit: { left_pos: 4, right_pos: 7 }, type: "b" },
  ],
});
kept = applyDiffToUnderlines(job6.text, "oneX twoOhOhOh three", job6.underlines);
check("untouched span kept+shifted, altered one dropped", kept.length, 1);

// --- overlapping tags: display projection and priority -------------------
const colorConfig = [
  { tag: "a", color: "#111111" },
  { tag: "b", color: "#222222" },
  { tag: "c", color: "#333333" },
];
const priorityConfig = [
  { tag: "high", color: "#010101" },
  { tag: "low", color: "#020202" },
];

const overlapJob = makeJob({
  text: "one two",
  underlines: [
    { left_pos: 0, right_pos: 3, type: "b" },
    { left_pos: 0, right_pos: 3, type: "a" },
    { left_pos: 4, right_pos: 7, type: "c" },
  ],
});
const projection = displayProjection(overlapJob, colorConfig);
check("projection keeps text slices unique", projection.map((p) => p.text).join(""), overlapJob.text);
check("projection picks config priority for identical span", projection[0].background.type, "a");
check("projection stacks remaining identical tags", projection[0].underlines.map((u) => u.type), ["b"]);
check("projection uses configured colors",
  [projection[0].background.color, projection[0].underlines[0].color], ["#111111", "#222222"]);
check("projection keeps full underline list", overlapJob.underlines.length, 3);
check("piecesOf remains overlap-safe", piecesOf(overlapJob).map((p) => p.text).join(""), overlapJob.text);
check("piecesOf selects a covering span", piecesOf(overlapJob)[0].span, 0);

const rankerPriorityConfig = [
  { tag: "deromanised-auto-ranker", color: "#e83e8c" },
  { tag: "romanism", color: "#dc3545" },
  { tag: "hyphenised", color: "#f0ad4e" },
];
const rankerJob = makeJob({
  text: "Ședința",
  underlines: [
    { left_pos: 0, right_pos: 7, type: "romanism" },
    { left_pos: 0, right_pos: 7, type: "deromanised-auto-ranker" },
    { left_pos: 0, right_pos: 7, type: "hyphenised" },
  ],
});
const rankerProjection = displayProjection(rankerJob, rankerPriorityConfig);
check("ranker auto tag owns the background",
  rankerProjection[0].background.type, "deromanised-auto-ranker");
check("source tags remain as ordered underlines",
  rankerProjection[0].underlines.map((u) => u.type), ["romanism", "hyphenised"]);
check("spanTags returns all same-span tags in priority order",
  spanTags(rankerJob, 0, rankerPriorityConfig).map((t) => t.type),
  ["deromanised-auto-ranker", "romanism", "hyphenised"]);
check("spanTags ignores different spans",
  spanTags(makeJob({
    text: "one two",
    underlines: [
      { left_pos: 0, right_pos: 3, type: "a" },
      { left_pos: 4, right_pos: 7, type: "b" },
    ],
  }), 0, []).map((t) => t.type), ["a"]);

const partialOverlap = makeJob({
  text: "abcdef",
  underlines: [
    { left_pos: 0, right_pos: 4, type: "low" },
    { left_pos: 2, right_pos: 6, type: "high" },
  ],
});
const partialProjection = displayProjection(partialOverlap, priorityConfig);
check("partial overlap background switches by priority",
  [partialProjection[0].background.type, partialProjection[1].background.type, partialProjection[2].background.type],
  ["low", "high", "high"]);
check("partial overlap underlines lower-priority tag",
  partialProjection[1].underlines.map((u) => u.type), ["low"]);

const nestedOverlap = makeJob({
  text: "abcdef",
  underlines: [
    { left_pos: 0, right_pos: 2, type: "high" },
    { left_pos: 0, right_pos: 4, type: "low" },
  ],
});
const nestedProjection = displayProjection(nestedOverlap, priorityConfig);
check("non-identical overlap prefers the longest span",
  [nestedProjection[0].background.type, nestedProjection[1].background.type], ["low", "low"]);
check("non-identical overlap keeps shorter tag as underline",
  nestedProjection[0].underlines.map((u) => u.type), ["high"]);
check("spanAtCaret still prefers config priority over longest",
  spanAtCaret(nestedOverlap, 1, priorityConfig),
  nestedOverlap.underlines.findIndex((u) => u.type === "high"));

check("tagColorFor matches case-insensitively", tagColorFor("A", colorConfig), "#111111");
check("hexToRgba converts configured color", hexToRgba("#112233", 0.18), "rgba(17, 34, 51, 0.18)");

const legendConfig = [
  { tag: "High", color: "#111111" },
  { tag: "low", color: "#222222" },
  { tag: "HIGH", color: "#333333" },
  { tag: "", color: "#444444" },
  { tag: "bad-color", color: "red" },
  null,
];
check("legend entries preserve configured order and ignore malformed entries",
  tagLegendEntries(legendConfig, []),
  [{ tag: "High", color: "#111111" }, { tag: "low", color: "#222222" }]);
check("legend entries append custom known tags with fallback color",
  tagLegendEntries([{ tag: "high", color: "#111111" }], ["High", "", "custom", "custom"]),
  [{ tag: "high", color: "#111111" }, { tag: "custom", color: null }]);
check("legend entries handle empty inputs", tagLegendEntries(null, null), []);
const actualTagColors = JSON.parse(readFileSync(new URL("../../tag_color_config.json", import.meta.url), "utf8"));
check("legend includes configured new-word last",
  tagLegendEntries(actualTagColors, []).slice(-1),
  [{ tag: "new-word", color: "#8c7a5b" }]);

// --- identical-span edits ------------------------------------------------
const identicalJob = makeJob({
  text: "abc def",
  underlines: [
    { left_pos: 0, right_pos: 3, type: "a" },
    { left_pos: 0, right_pos: 3, type: "b" },
    { left_pos: 4, right_pos: 7, type: "c" },
  ],
});
let identicalKept = applyDiffToUnderlines("abc def", "def", identicalJob.underlines);
check("touching identical span drops whole group", identicalKept.map((u) => u.type), ["c"]);
check("untouched tag shifts after identical group dropped",
  [identicalKept[0].left_pos, identicalKept[0].right_pos], [0, 3]);

const identicalShiftJob = makeJob({
  text: "abc def",
  underlines: [
    { left_pos: 0, right_pos: 3, type: "a" },
    { left_pos: 0, right_pos: 3, type: "b" },
    { left_pos: 4, right_pos: 7, type: "c" },
  ],
});
const identicalShifted = applyDiffToUnderlines("abc def", "X abc def", identicalShiftJob.underlines);
check("untouched identical spans shift together",
  identicalShifted.map((u) => [u.left_pos, u.right_pos]), [[2, 5], [2, 5], [6, 9]]);

const fanJob = makeJob({
  text: "abc def",
  underlines: [
    { left_pos: 0, right_pos: 3, type: "a" },
    { left_pos: 0, right_pos: 3, type: "b" },
    { left_pos: 4, right_pos: 7, type: "c" },
  ],
});
replaceSegment(fanJob, 0, "longer");
check("replaceSegment fans out identical spans",
  fanJob.underlines.slice(0, 2).map((u) => [u.left_pos, u.right_pos]), [[0, 6], [0, 6]]);
check("replaceSegment shifts tags after old right",
  [fanJob.underlines[2].left_pos, fanJob.underlines[2].right_pos], [7, 10]);
check("replaceSegment updates text", fanJob.text, "longer def");

const caretJob = makeJob({
  text: "abcdef",
  underlines: [
    { left_pos: 0, right_pos: 6, type: "low" },
    { left_pos: 0, right_pos: 6, type: "high" },
  ],
});
check("spanAtCaret chooses configured priority", spanAtCaret(caretJob, 2, priorityConfig),
  caretJob.underlines.findIndex((u) => u.type === "high"));

const longestJob = makeJob({
  text: "abcdef",
  underlines: [
    { left_pos: 0, right_pos: 3, type: "short" },
    { left_pos: 0, right_pos: 6, type: "long" },
  ],
});
check("spanAtCaret falls back to longest span", spanAtCaret(longestJob, 2, []),
  longestJob.underlines.findIndex((u) => u.type === "long"));
check("spanAtCaret returns null outside tags", spanAtCaret(caretJob, 99, priorityConfig), null);

// --- replacement-box prefill ---------------------------------------------
check("tag prefill uses the selected tag text", tagPrefill(overlapJob, 2, colorConfig),
  { index: 2, text: "two" });
check("tag prefill resolves identical spans by config priority",
  tagPrefill(overlapJob, 0, colorConfig), { index: 1, text: "one" });
check("tag prefill falls back to the first identical span without config",
  tagPrefill(overlapJob, 0, []), { index: 0, text: "one" });
check("tag prefill clears when no tag is selected", tagPrefill(overlapJob, null, colorConfig), null);
check("tag prefill ignores an invalid tag index", tagPrefill(overlapJob, 3, colorConfig), null);
check("tag prefill handles a missing job", tagPrefill(null, 0, colorConfig), null);

// --- selection range normalization ---------------------------------------
check("selection range trims surrounding whitespace",
  normalizeSelectionRange(3, 8, "one two "), { left: 4, right: 7, text: "two" });
check("selection range clamps offsets",
  normalizeSelectionRange(-5, 99, "abcdef"), { left: 0, right: 6, text: "abcdef" });
check("selection range rejects collapsed selections",
  normalizeSelectionRange(2, 2, "abcdef"), null);
check("selection range rejects whitespace-only selections",
  normalizeSelectionRange(3, 5, "     "), null);
check("selection range rejects reversed or invalid offsets",
  [normalizeSelectionRange(5, 2, "abcdef"), normalizeSelectionRange(null, 2, "abc")],
  [null, null]);
check("selection range rejects missing text",
  normalizeSelectionRange(0, 2, null), null);

// --- tag type list -------------------------------------------------------
check("addTagType trims and adds", addTagType([], "  spelling  "), ["spelling"]);
check("addTagType preserves first casing and sorts case-insensitively",
  addTagType(["Beta", "alpha"], "beta"), ["alpha", "Beta"]);
check("addTagType inserts a new type in sorted order",
  addTagType(["b", "A"], "c"), ["A", "b", "c"]);
check("addTagType ignores empty values", addTagType(["a"], "   "), ["a"]);
check("addTagType handles missing input", addTagType(null, "a"), ["a"]);
check("addTagType returns a copy", addTagType(["a"], ""), ["a"]);

// --- undo mechanism: snapshot before edit, pop on Ctrl+Z ------------------
// This is exactly what index.html does on every edit and every Ctrl+Z.
// Restoring the snapshot reinstates the deleted letter AND the tag — that
// is the fix for "Ctrl+Z does not bring the panel back".
const ui = freshBase();
const snap = { text: ui.text, underlines: ui.underlines.map((u) => ({ ...u })) };
ui.text = "the cat sitte on the mat while the dog barked at the mailman";
ui.underlines = applyDiffToUnderlines(snap.text, ui.text, snap.underlines);
check("live: deletion from underlined word drops its tag", ui.underlines.length, 4);
check("live: letter is gone", ui.text.slice(8, 13), "sitte");

ui.text = snap.text;
ui.underlines = snap.underlines;
check("undo: letter reinstated", ui.text.slice(8, 14), "sitted");
check("undo: tag count restored", ui.underlines.length, 5);
check("undo: span bounds restored", [ui.underlines[0].left_pos, ui.underlines[0].right_pos], [8, 14]);
check("undo: tag covers reinstated letter", ui.text.slice(ui.underlines[0].left_pos, ui.underlines[0].right_pos), "sitted");

// Same mechanism after applying a candidate:
const ok = freshBase();
const snap2 = { text: ok.text, underlines: ok.underlines.map((u) => ({ ...u })) };
replaceSegment(ok, 2, "doormat");
check("live: candidate applied", ok.text.slice(22, 29), "doormat");
check("live: candidate keeps tag", [ok.underlines[2].left_pos, ok.underlines[2].right_pos], [22, 29]);

ok.text = snap2.text;
ok.underlines = snap2.underlines;
check("undo after candidate reinstates original word", ok.text.slice(22, 25), "mat");
check("undo after candidate restores span", [ok.underlines[2].left_pos, ok.underlines[2].right_pos], [22, 25]);

// --- window merge --------------------------------------------------------
const dirty = makeQueueItem({ id: 1, text: "old one", status: "queued", score: 0.1, tag_count: 2, tag_types: ["old-type"], action_tag_count: 1 }, 1);
dirty.dirty = true;
dirty.job = { text: "edited one", underlines: [] };
dirty.history = [{ text: "old one", underlines: [], caret: 0 }];
const approvedDirty = makeQueueItem({ id: 2, text: "approved", status: "approved" }, 2);
approvedDirty.dirty = true;
const untouched = makeQueueItem({ id: 3, text: "untouched", status: "queued" }, 3);

const merged = mergeWindowJobs(
  [dirty, approvedDirty, untouched],
  [
    { id: 1, text: "server one", status: "queued", score: 0.5, tag_count: 3, tag_types: ["server-type"], action_tag_count: 2 },
    { id: 4, text: "four", status: "skipped", score: null, tag_count: 0, tag_types: ["skipped-type"], action_tag_count: 0 },
  ],
  10
);
check("window merge keeps only dirty pending items", merged.map((item) => item.id), [1, 4]);
check("window merge marks carried item", merged[0].carried, true);
check("window merge preserves dirty job state", [merged[0].job.text, merged[0].history.length], ["edited one", 1]);
check("window merge preserves carried action count", merged[0].action_tag_count, 1);
check("window merge preserves carried tag types", merged[0].tag_types, ["old-type"]);
check("window merge preserves carried ordinal", merged[0].ordinal, 1);
check("window merge deduplicates incoming carried item", merged[1].id, 4);
check("window merge assigns global ordinal", merged[1].ordinal, 12);
check("window merge stores summary metadata", [merged[1].score, merged[1].tag_count, merged[1].tag_types, merged[1].action_tag_count], [null, 0, ["skipped-type"], 0]);

const freshMerge = mergeWindowJobs([untouched], [{ id: 5, text: "five", status: "queued" }], 0);
check("window merge drops clean old items", freshMerge.map((item) => item.id), [5]);
check("window merge fresh item is not carried", freshMerge[0].carried, false);
check("window merge fresh item defaults", [freshMerge[0].dirty, freshMerge[0].ordinal, freshMerge[0].tag_count, freshMerge[0].tag_types, freshMerge[0].action_tag_count, freshMerge[0].submitting], [false, 1, 0, [], 0, false]);

// --- reject eligibility -------------------------------------------------
check("reject allows queued items", canRejectStatus("queued"), true);
check("reject allows reviewing items", canRejectStatus("reviewing"), true);
check("reject allows approved items", canRejectStatus("approved"), true);
check("reject blocks skipped items", canRejectStatus("skipped"), false);

// --- probability ---------------------------------------------------------
check("probability formats real ranker score", formatProbability(0.03896828860423509), "4%");
check("probability rounds to nearest percent", formatProbability(0.756), "76%");
check("probability clamps above 100%", formatProbability(1.5), "100%");
check("probability clamps below 0%", formatProbability(-0.1), "0%");
check("probability handles missing scores", formatProbability(null), "—");
check("probability handles non-finite scores", formatProbability(NaN), "—");

// --- tags left -----------------------------------------------------------
const tagItems = [
  { status: "queued", tag_count: 2, carried: false },
  { status: "reviewing", tag_count: 1, carried: true },
  { status: "queued", tag_count: 0, carried: false },
  { status: "approved", tag_count: 9, carried: false },
  { status: "skipped", tag_count: 7, carried: true },
  { status: "queued", tag_count: null, carried: false },
];
check("tags left sums pending resident jobs", pendingTagCount(tagItems), 3);
check("tags left handles no items", pendingTagCount([]), 0);

const typeUnderlines = [
  { type: "romanism" },
  { type: "hyphenised" },
  { type: "romanism" },
  { type: "" },
  null,
];
check("tag types from underlines dedupe and ignore empty",
  tagTypesFromUnderlines(typeUnderlines),
  ["romanism", "hyphenised"]);

const typeItems = [
  { status: "queued", tag_types: ["romanism", "hyphenised"] },
  { status: "reviewing", tag_types: ["hyphenised", "proper-term"] },
  { status: "queued", tag_types: [" c "] },
  { status: "queued", tag_types: null },
  { status: "approved", tag_types: ["approved-type"] },
  { status: "skipped", tag_types: ["skipped-type"] },
];
check("pending type count unions pending resident jobs", pendingTypeCount(typeItems), 4);
check("pending type count handles no items", pendingTypeCount([]), 0);

const actionUnderlines = [
  { type: "Hyphenised" },
  { type: "romanism" },
  { type: "proper-term" },
];
check("action tag count filters configured types", actionTagCount(
  actionUnderlines, ["hyphenised", "romanism"]
), 2);
check("action tag count handles no configured types", actionTagCount(
  actionUnderlines, []
), 0);
check("action tag count ignores tags covered by auto ranker", actionTagCount([
  { left_pos: 0, right_pos: 15, type: "hyphenised" },
  { left_pos: 0, right_pos: 15, type: "dehyphenised-auto-ranker" },
  { left_pos: 0, right_pos: 15, type: "romanism" },
  { left_pos: 16, right_pos: 20, type: "romanism" },
], ["hyphenised", "romanism"]), 1);

check("action tag count ignores tags covered by hyphenised auto ranker", actionTagCount([
  { left_pos: 0, right_pos: 10, type: "hyphenised" },
  { left_pos: 0, right_pos: 10, type: "hyphenised-auto-ranker" },
], ["hyphenised"]), 0);

// --- transport preserves tag types and original spans --------------------
function autoJob(text, type, sourceWord) {
  return makeJob({
    text,
    underlines: [{
      left_pos: 0,
      right_pos: text.length,
      type,
      candidates: ["suggested"],
      source_word: sourceWord,
    }],
  });
}

let autoEdit = autoJob("foo-bar", "hyphenised-auto-ranker", "foo-bar");
replaceSegment(autoEdit, 0, "foo-baz");
check("edited auto tag stays auto in transport", tagsForTransport(autoEdit), [{
  left_pos: 0,
  right_pos: 7,
  type: "hyphenised-auto-ranker",
  candidates: ["suggested"],
  source_word: "foo-bar",
  original: "foo-bar",
}]);

const reloadedAuto = makeJob({
  text: "foo-baz",
  underlines: [{
    left_pos: 0,
    right_pos: 7,
    type: "hyphenised-auto-ranker",
    candidates: ["suggested"],
    source_word: "foo-bar",
    original: "foo-bar",
  }],
});
check("makeJob preserves transported original span", reloadedAuto.underlines[0].original, "foo-bar");

const uneditedAuto = autoJob("foo-bar", "hyphenised-auto-ranker", "foo-bar");
check("unedited auto tag stays auto in transport",
  tagsForTransport(uneditedAuto).map((tag) => tag.type),
  ["hyphenised-auto-ranker"]);

const combinedAuto = makeJob({
  text: "Şedin-ţa",
  underlines: [
    {
      left_pos: 0, right_pos: 8, type: "deromanised-auto-ranker",
      candidates: [], source_word: "Ședin-ța",
    },
    {
      left_pos: 0, right_pos: 8, type: "dehyphenised-auto-ranker",
      candidates: [], source_word: "Ședin-ța",
    },
  ],
});
replaceSegment(combinedAuto, 0, "Sedinta");
check("combined auto tag types are transported unchanged",
  tagsForTransport(combinedAuto).map((tag) => tag.type),
  ["deromanised-auto-ranker", "dehyphenised-auto-ranker"]);

const actionItems = [
  { status: "queued", tag_count: 4, action_tag_count: 2 },
  { status: "reviewing", tag_count: 3, action_tag_count: 1 },
  { status: "approved", tag_count: 9, action_tag_count: 7 },
  { status: "skipped", tag_count: 8, action_tag_count: 6 },
  { status: "queued", tag_count: 2, action_tag_count: null },
];
check("action tags left sums pending resident jobs", pendingActionTagCount(actionItems), 3);
check("action tags left handles no items", pendingActionTagCount([]), 0);

const queueWithActionCount = makeQueueItem({
  id: 10, text: "text", status: "queued", tag_count: 5, tag_types: ["romanism"], action_tag_count: 2,
}, 1);
check("queue item stores action tag count", queueWithActionCount.action_tag_count, 2);
check("queue item stores tag types", queueWithActionCount.tag_types, ["romanism"]);
check("queue item defaults missing action tag count", makeQueueItem({ id: 11 }, 2).action_tag_count, 0);
check("queue item defaults missing tag types", makeQueueItem({ id: 11 }, 2).tag_types, []);

// --- fetch next batch button --------------------------------------------
check("fetch button enabled when idle", nextBatchButtonState(false, false),
  { disabled: false, label: "Fetch next batch" });
check("fetch button disabled while fetching", nextBatchButtonState(true, false),
  { disabled: true, label: "Fetching…" });
check("fetch button disabled while loading window", nextBatchButtonState(false, true),
  { disabled: true, label: "Fetch next batch" });
check("fetch button disabled while both busy", nextBatchButtonState(true, true),
  { disabled: true, label: "Fetching…" });

// --- export download filename -------------------------------------------
check("download name reads quoted attachment filename",
  downloadNameFromDisposition('attachment; filename="manual_tagged_corpus.jsonl"'),
  "manual_tagged_corpus.jsonl");
check("download name accepts future extensions",
  downloadNameFromDisposition('attachment; filename="future_export.ndjson"'),
  "future_export.ndjson");
check("download name accepts utf-8 encoded filename",
  downloadNameFromDisposition("attachment; filename*=UTF-8''future%20export.ndjson"),
  "future export.ndjson");
check("download name is empty without filename",
  downloadNameFromDisposition("attachment"), "");

// --- jump-to-page --------------------------------------------------------
check("jump page converts display page to index", pageFromInput("11", 20), 10);
check("jump page clamps above total", pageFromInput("999", 20), 19);
check("jump page clamps below one", pageFromInput("0", 20), 0);
check("jump page truncates decimals", pageFromInput("2.9", 20), 1);
check("jump page rejects empty input", pageFromInput("", 20), null);
check("jump page rejects non-numeric input", pageFromInput("abc", 20), null);

// --- floating first candidate placement ----------------------------------
check("floating candidate centers below the clicked word",
  floatingCandidatePosition(
    { left: 200, top: 100, width: 60, height: 20 },
    { width: 220, height: 60 },
    { width: 1000, height: 800 },
  ),
  { left: 120, top: 130, placement: "below" });
check("floating candidate clamps inside the right viewport edge",
  floatingCandidatePosition(
    { left: 930, top: 100, width: 60, height: 20 },
    { width: 220, height: 60 },
    { width: 1000, height: 800 },
  ),
  { left: 772, top: 130, placement: "below" });
check("floating candidate flips above when it would overflow below",
  floatingCandidatePosition(
    { left: 200, top: 740, width: 60, height: 20 },
    { width: 220, height: 60 },
    { width: 1000, height: 800 },
  ),
  { left: 120, top: 670, placement: "above" });
check("floating candidate clamps when neither side fits",
  floatingCandidatePosition(
    { left: 500, top: 300, width: 40, height: 20 },
    { width: 220, height: 700 },
    { width: 1000, height: 760 },
  ),
  { left: 410, top: 52, placement: "below" });
check("floating candidate honors gap and margin options",
  floatingCandidatePosition(
    { left: 0, top: 0, width: 10, height: 10 },
    { width: 100, height: 40 },
    { width: 320, height: 200 },
    { gap: 4, margin: 12 },
  ),
  { left: 12, top: 14, placement: "below" });

if (failures) {
  console.error(`\n${failures} failure(s)`);
  process.exit(1);
}
console.log("\nall logic.js tests passed");
