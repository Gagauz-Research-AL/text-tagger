<template>
  <div class="panel app-panel">
    <div class="site">
      <header class="topbar">
        <a class="brand" href="#overview" aria-label="text-tagger overview">
          <svg viewBox="0 0 28 28" fill="none" stroke="currentColor" stroke-width="1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M15.7 3.2h9.1v9.1L12.7 24.4a1.9 1.9 0 0 1-2.7 0l-6.4-6.4a1.9 1.9 0 0 1 0-2.7L15.7 3.2Z"/>
            <circle cx="20.2" cy="7.8" r="1.6"/>
          </svg>
          <span class="brand-words"><b>TEXT</b><span>TAGGER</span></span>
        </a>
        <nav class="nav" aria-label="Sections">
          <a href="#overview" class="active">Overview</a>
          <a href="#editor">Editor</a>
          <a href="#segments">Segments</a>
          <a href="#guide">Guide</a>
        </nav>
      </header>

      <main>
        <section class="hero" id="overview">
          <nav class="rail" aria-label="Table of contents">
            <a href="#overview" class="active" aria-label="01 Overview"><span class="rail-num" aria-hidden="true">01</span><span class="rail-label" aria-hidden="true">Overview</span></a>
            <i aria-hidden="true"></i>
            <a href="#editor" aria-label="02 Workspace"><span class="rail-num" aria-hidden="true">02</span><span class="rail-label" aria-hidden="true">Workspace</span></a>
            <i aria-hidden="true"></i>
            <a href="#guide" aria-label="03 Guide"><span class="rail-num" aria-hidden="true">03</span><span class="rail-label" aria-hidden="true">Guide</span></a>
          </nav>
          <div class="hero-inner">
            <div class="hero-copy">
              <p class="eyebrow">
                <svg class="glyph" aria-hidden="true"><use href="#mark-editorial"/></svg>
                Text refinement studio
              </p>
              <div class="hero-stage">
                <div class="hero-visual" aria-hidden="true">
                  <svg class="glyph" aria-hidden="true"><use href="#mark-editorial"/></svg>
                  <span class="orbit orbit-a"></span>
                  <span class="orbit orbit-b"></span>
                  <div class="tagi">
                    <span class="hole"></span>
                    <span class="tag-id">TXT / 001</span>
                  </div>
                </div>
                <div class="hero-stat hero-stat-left">
                  <span class="big-num">{{ pad(tagsLeft) }}</span>
                  <span class="big-label">Tags left</span>
                </div>
                <h1><span class="strong">Every</span> word,<br><span class="fade">carefully</span><br><span class="strong">considered.</span></h1>
                <div class="hero-stat hero-stat-right">
                  <span class="big-num">{{ pad(typeCount) }}</span>
                  <span class="big-label">Tag types under review</span>
                </div>
              </div>
              <div class="hero-actions">
                <p class="lede">Review each underlined segment, compare suggestions, or retype it yourself. Nothing leaves this session until you approve it.</p>
                <button class="pill pill-dark cta" :disabled="!job" @click="startReview">Start review <span class="arrow">&rarr;</span></button>
              </div>
            </div>
          </div>
        </section>

        <section class="workspace" id="editor">
          <div class="workspace-label"><span>02 &mdash; Workspace</span><span>Human review / v1.0</span></div>

          <section class="backlog" aria-labelledby="backlog-title">
            <div class="backlog-head">
              <h2 class="label" id="backlog-title">201 &mdash; Backlog</h2>
              <div class="backlog-controls">
                <span class="backlog-summary">{{pad(pendingCount)}} items <span class="sep">&middot;</span> {{pad(tagsLeft)}} tags left</span>
                <button type="button" class="backlog-export"
                        :disabled="exporting"
                        :aria-busy="exporting ? 'true' : 'false'"
                        :title="exporting ? 'Exporting manual corpus…' : 'Export manual corpus'"
                        @click="requestExport">
                  {{ exporting ? "Exporting…" : "Export" }}
                </button>
                <button type="button" class="backlog-reload"
                        :class="{ spinning: requestingBatch }"
                        :disabled="nextBatchButton.disabled"
                        :aria-label="nextBatchButton.label"
                        :title="nextBatchButton.label"
                        :aria-busy="requestingBatch ? 'true' : 'false'"
                        @click="fetchNextBatch">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-reload"/></svg>
                </button>
              </div>
            </div>
            <ul class="backlog-list">
              <li v-for="item in pagedQueue" :key="item.id"
                  class="backlog-item"
                  :class="[item.status, { active: item.id === activeId }]">
                <span class="backlog-num">{{pad(item.ordinal)}}</span>
                <button class="backlog-open" @click="openItem(item)">
                  {{ itemJob(item).text }}
                </button>
                <span class="backlog-figures">
                  <span class="backlog-score">{{ formatScore(item.score) }}</span>
                  <span class="backlog-meta">{{pad(tagCount(item))}} tags</span>
                </span>
                <span class="backlog-status">
                  <i></i>{{ statusLabel(item.status) }}
                </span>
                <div class="backlog-actions">
                  <button v-if="item.status === 'approved'" class="queue-action unapprove-action" :disabled="item.submitting" @click="unapproveItem(item)">Unapprove</button>
                  <button v-else-if="item.status === 'skipped'" class="queue-action" :disabled="item.submitting" @click="reopenItem(item)">Reopen</button>
                  <button v-else class="queue-action skip-action" :disabled="item.submitting" @click="skipItem(item)">Skip</button>
                </div>
              </li>
            </ul>
            <div class="backlog-foot" v-if="totalPages > 1">
              <span class="backlog-range">{{ pad(pageStart + 1) }}&ndash;{{ pad(rangeEnd) }} / {{ pad(total) }}</span>
              <div class="backlog-pager" aria-label="Backlog pagination">
                <button type="button" :disabled="page === 0 || windowLoading" @click="goToPage(page - 1)" aria-label="Previous backlog page">Prev</button>
                <span class="backlog-page" aria-live="polite">{{ pad(page + 1) }} / {{ pad(pageCount) }}</span>
                <form class="backlog-jump" novalidate @submit.prevent="jumpToPage">
                  <input v-model="jumpPage" type="number" min="1" :max="pageCount"
                         inputmode="numeric" aria-label="Jump to backlog page" placeholder="Page">
                  <button type="submit" :disabled="windowLoading">Go</button>
                </form>
                <button type="button" :disabled="page >= pageCount - 1 || windowLoading" @click="goToPage(page + 1)" aria-label="Next backlog page">Next</button>
              </div>
            </div>
          </section>

          <div class="workspace-grid">
            <section class="editor-card" aria-label="Draft text">
              <div class="card-topline">
                <span>202 &mdash; Draft</span>
                <span class="doc-meta">{{ pad(wordCount) }} words <span class="sep">&middot;</span> {{ pad(docTagsLeft) }} tags</span>
                <span class="doc-extra">Click a tag to inspect</span>
              </div>
              <div class="editor-scroll">
                <div id="text-display" :contenteditable="canEdit ? 'true' : 'false'" spellcheck="false"
                     @input="onTextInput" @click="onTagClick"
                     @mouseup="onEditorSelectionEnd" @keyup="onEditorSelectionEnd"
                     @keydown.enter="onEnter" @keydown="handleKeydown"></div>
              </div>
              <div class="tag-selection" v-if="selectionRange">
                <span class="tag-selection-label">Tag selection</span>
                <span class="tag-selection-quote">{{ selectionRange.text }}</span>
                <select v-model="newTagType" aria-label="Tag type">
                  <option value="">Select tag…</option>
                  <option v-for="type in knownTagTypes" :key="type" :value="type">{{ type }}</option>
                  <option value="__custom__">Custom…</option>
                </select>
                <input v-if="newTagType === '__custom__'" v-model="customTagType"
                       placeholder="Custom tag type" @keydown.enter.prevent="applySelectionTag">
                <button type="button" class="pill small pill-dark" @click="applySelectionTag">Tag</button>
                <button type="button" class="tag-selection-clear" @click="clearSelection">Cancel</button>
              </div>
              <div class="card-foot">
                <span>Click a tag, then type to replace it &mdash; other edits behave as before.</span>
                <span class="keys"><kbd>&#8984;</kbd><kbd>Z</kbd> undo <kbd>&#8984;</kbd><kbd>Y</kbd> redo</span>
              </div>
            </section>

            <div class="aside-stack">
              <aside id="segments" aria-label="Segment details">
              <div class="panel-head">
                <span class="label">203 &mdash; Segment</span>
                <span class="panel-index" v-if="sel !== null">{{ pad(sel + 1) }} / {{ pad(docTagsLeft) }}</span>
                <span class="panel-index" v-else>None</span>
              </div>

              <template v-if="sel !== null && current">
                <div class="segment-hero">
                  <div class="tag-badges" v-if="currentTags.length">
                    <span v-for="t in currentTags" :key="t.index" class="type-badge" :class="'kind-' + kindOf(t.type)">
                      <i :style="'background:' + colorOf(t.type)"></i>{{ t.type }}
                    </span>
                  </div>
                  <p class="segment-word">{{ current.text }}</p>
                  <p class="segment-original" v-if="current.original !== current.text">was <span>{{ current.original }}</span></p>
                  <p class="segment-original">{{ current.candidates.length ? current.candidates.length + " suggested replacements" : "No suggested replacements" }}</p>
                </div>

                <div class="aside-block" v-if="current.candidates.length">
                  <h2 class="aside-label">Candidates</h2>
                  <ul class="candidates">
                    <li v-for="(c, i) in current.candidates" :key="i"
                        :class="{ current: i === cand }"
                        @click="applySpecificCandidate(i)">
                      <span class="cand-index">{{ pad(i + 1) }}</span>
                      <span>{{ c }}</span>
                      <span class="cand-arrow">&#8599;</span>
                    </li>
                  </ul>
                </div>

                <div v-if="cand !== null && current.candidates.length" class="preview-card">
                  <div class="preview-row">
                     <span class="preview-label">Original</span>
                     <span class="preview-text original">{{ current.original }}</span>
                  </div>
                  <div class="preview-row">
                    <span class="preview-label">Proposed</span>
                    <span class="preview-text proposed">{{ current.candidates[cand] }}</span>
                  </div>
                </div>

                <div class="controls" v-if="current.candidates.length">
                  <button class="pill pill-dark apply-btn" @click="applyCandidate">Apply <span class="arrow">&rarr;</span></button>
                </div>
                <p v-else class="muted small">No candidates for this span &mdash; fix it by hand below.</p>

                <div class="aside-block">
                  <h2 class="aside-label">Retype or split</h2>
                  <form class="form-row" @submit.prevent="retype">
                    <input ref="retypeInput" type="text" v-model="retypeText" :placeholder="'Replace \u201c' + current.text + '\u201d \u2014 add a space to split'">
                    <button class="pill small" type="submit">Replace</button>
                  </form>
                </div>

                <div class="aside-block">
                  <button class="drop-btn" @click="dropUnderline">&#8627; Drop false positive</button>
                </div>
              </template>

              <div v-else class="empty-state">
                <p>Nothing<b>selected.</b></p>
                <p class="muted">Choose an underlined span in the draft to inspect it, compare candidates, or retype the phrase.</p>
                <button class="pill pill-dark" :disabled="!job" @click="startReview">Select first tag <span class="arrow">&rarr;</span></button>
              </div>

              <p class="hint">Approve saves the final text to the server and moves to the next item.</p>
              </aside>
              <div class="review-actions">
                <button class="pill pill-dark" :disabled="!canApprove" @click="approve">
                  <span v-if="!queue.length">Loading</span>
                  <span v-else-if="!activeItem && allDone">Done</span>
                  <span v-else-if="activeItem && activeItem.status === 'approved'">Re-approve</span>
                  <span v-else>Approve</span>
                  <svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 8 8 2M3 2h5v5"/></svg>
                </button>
                <button class="pill pill-reject" :disabled="!canReject" @click="reject">
                  <span v-if="activeItem && activeItem.status === 'skipped'">Rejected</span>
                  <span v-else>Reject</span>
                  <svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 2l6 6M8 2 2 8"/></svg>
                </button>
                <button class="pill pill-turkism" :disabled="!canTurkism" @click="turkism">Turkism</button>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
  </div>

  <footer class="panel footer-panel" id="guide">
    <div class="foot-top">
      <div>
        <span class="label">03 &mdash; Guide</span>
        <h2 class="foot-title">Useful<br><span class="fade">metadata</span></h2>
      </div>
      <div class="foot-block">
        <div class="foot-block-head">
          <span class="label">Keys</span>
          <a href="#overview" class="circle-btn" aria-label="Back to top">&uarr;</a>
        </div>
        <ul class="foot-list">
          <li><span>Undo</span><span class="keys"><kbd>&#8984;</kbd><kbd>Z</kbd></span></li>
          <li><span>Redo</span><span class="keys"><kbd>&#8984;</kbd><kbd>Y</kbd></span></li>
          <li><span>Step out</span><span><kbd>Enter</kbd></span></li>
        </ul>
      </div>
      <div class="foot-block">
        <div class="foot-block-head">
          <span class="label">Session</span>
          <span class="panel-index">Local</span>
        </div>
        <ul class="foot-list">
          <li><span>Tags left</span><span>{{ pad(tagsLeft) }}</span></li>
          <li><span>Types</span><span>{{ pad(typeCount) }}</span></li>
          <li><span>Mode</span><span>Manual review</span></li>
        </ul>
      </div>
    </div>
    <div class="foot-legend" v-if="legendEntries.length">
      <div class="foot-block-head">
        <span class="label">Legend</span>
        <span class="panel-index">{{ pad(legendEntries.length) }} tags</span>
      </div>
      <ul class="legend-list" aria-label="Tag color legend">
        <li v-for="entry in legendEntries" :key="entry.tag">
          <i aria-hidden="true" :style="'background:' + (entry.color || colorOf(entry.tag))"></i>
          <span>{{ entry.tag }}</span>
        </li>
      </ul>
    </div>
    <div class="foot-bottom">
      <span>&copy; 2026 text-tagger</span>
      <svg class="glyph" aria-hidden="true"><use href="#mark-editorial"/></svg>
      <span>Human review, always</span>
      <button type="button" class="signout" @click="logout">Sign out</button>
    </div>
  </footer>

  <div v-if="floatingCandidate" ref="floatingCandidate"
       class="floating-candidate" :class="'place-' + floatingCandidate.placement"
       :style="{ left: floatingCandidate.left + 'px', top: floatingCandidate.top + 'px' }"
       role="dialog" aria-label="First replacement candidate">
    <span class="floating-candidate-label">First candidate
      <b>{{ pad(1) }} / {{ pad(floatingCandidate.total) }}</b>
    </span>
    <button type="button" class="floating-candidate-value"
            @click="applyFloatingCandidate">{{ floatingCandidate.text }}</button>
    <button type="button" class="floating-candidate-close"
            @click="closeFloatingCandidate" aria-label="Close candidate">&times;</button>
  </div>

  <div v-if="toast" class="toast">{{ toast }}</div>

  <div v-if="sessionExpired" class="session-modal" role="alertdialog" aria-modal="true" aria-label="Session expired">
    <div class="session-card">
      <h2>Session expired</h2>
      <p>Your 12-hour session has ended. Open the login page in a new tab, sign in, then return here and retry.</p>
      <button type="button" class="btn primary" @click="openLoginTab">Open login tab</button>
      <button type="button" class="btn" @click="sessionExpired = false">Cancel</button>
    </div>
  </div>
</template>

<script>
import { createApp } from "vue";
import {
  makeJob, piecesOf, displayProjection, tagColorFor, tagLegendEntries,
  hexToRgba, replaceSegment, drop, approve, tagsForTransport,
  applyDiffToUnderlines, spanAtCaret, spanTags, tagPrefill,
  normalizeSelectionRange, addTagType, makeQueueItem, canRejectStatus,
  mergeWindowJobs, downloadNameFromDisposition, pageFromInput,
  pendingTagCount, tagTypesFromUnderlines, pendingTypeCount,
  actionTagCount, pendingActionTagCount, nextBatchButtonState,
  formatProbability, floatingCandidatePosition,
} from "./logic.js";

const typePrefix = (t) => t.startsWith("weird spelling") ? "spelling"
  : (t.startsWith("grammatical") || t.startsWith("phrasing")) ? "grammatical" : "other";

const normalizeText = (el) => {
  let t;
  try { t = el.innerText; } catch (e) { t = undefined; }
  if (typeof t !== "string") t = el.textContent || "";
  return t.replace(/\r\n?/g, "\n");
};

export default {
  data: () => ({
    queue: [],
    activeId: null,
    job: null, sel: null, cand: 0, retypeText: "", toast: "", sessionExpired: false,
    page: 0, pageSize: 5,
    preloadPages: 10, windowSize: 50, jumpPage: "",
    total: 0, totalPages: 1,
    firstPendingOffset: null, firstPendingPage: null, latestId: 0,
    windowStartPage: 0, windowStartOffset: 0, windowLoading: false,
    requestingBatch: false, exporting: false, polling: false, pollTimer: null, pollInterval: 5000,
    selectionHandler: null, visibilityHandler: null,
    selectionRange: null, newTagType: "", customTagType: "",
    knownTagTypes: [], tagColors: [], actionRequiredTags: [],
    floatingOpen: false,
    floatingPosition: { left: 0, top: 0, placement: "below" },
    floatingScrollHandler: null, floatingResizeHandler: null,
    history: [], future: [],
  }),
  computed: {
    activeItem() {
      return this.queue.find(i => i.id === this.activeId);
    },
    pageCount() {
      return Math.max(1, this.totalPages);
    },
    pageStart() {
      return this.page * this.pageSize;
    },
    rangeEnd() {
      return Math.min(this.pageStart + this.pageSize, this.total);
    },
    carriedItems() {
      return this.queue.filter(i =>
        i.carried && i.status !== "approved" && i.status !== "skipped");
    },
    windowItems() {
      return this.queue.filter(i => !i.carried);
    },
    pagedQueue() {
      const start = Math.max(0, this.page - this.windowStartPage) * this.pageSize;
      return [...this.carriedItems, ...this.windowItems.slice(start, start + this.pageSize)];
    },
    current() {
      const u = this.sel === null ? null : this.job && this.job.underlines[this.sel];
      if (!u || !this.job) return null;
      return {
        text: this.job.text.slice(u.left_pos, u.right_pos),
        candidates: u.candidates,
        type: u.type,
        original: u.original
      };
    },
    currentTags() {
      return spanTags(this.job, this.sel, this.tagColors);
    },
    floatingCandidate() {
      if (!this.floatingOpen || this.sel === null || !this.current) return null;
      if (!this.current.candidates.length) return null;
      return {
        text: this.current.candidates[0],
        total: this.current.candidates.length,
        left: this.floatingPosition.left,
        top: this.floatingPosition.top,
        placement: this.floatingPosition.placement,
      };
    },
    tagsLeft() {
      return pendingActionTagCount(this.queue);
    },
    docTagsLeft() {
      return this.job ? this.job.underlines.length : 0;
    },
    typeCount() {
      return pendingTypeCount(this.queue);
    },
    legendEntries() {
      return tagLegendEntries(this.tagColors, this.knownTagTypes);
    },
    wordCount() {
      if (!this.job) return 0;
      const t = this.job.text.trim();
      return t ? t.split(/\s+/).length : 0;
    },
    pendingCount() {
      return this.queue.filter(i => i.status === "queued" || i.status === "reviewing").length;
    },
    allDone() {
      return this.queue.length > 0 && this.queue.every(i => i.status === "approved" || i.status === "skipped");
    },
    nextBatchButton() {
      return nextBatchButtonState(this.requestingBatch, this.windowLoading);
    },
    canEdit() {
      return !!this.job;
    },
    canApprove() {
      return !!this.activeItem && !!this.job && !this.activeItem.submitting;
    },
    canReject() {
      return !!this.activeItem && !!this.job
        && !this.activeItem.submitting
        && canRejectStatus(this.activeItem.status);
    },
    canTurkism() {
      return !!this.activeItem && !!this.job
        && !this.activeItem.submitting
        && canRejectStatus(this.activeItem.status);
    }
  },
  methods: {
    pad(n) { return String(Number(n) || 0).padStart(2, "0"); },
    kindOf(t) { return typePrefix(t); },
    displayEl() { return document.getElementById("text-display"); },
    itemJob(item) {
      const job = (item.id === this.activeId) ? this.job : item.job;
      return job || { text: item.text || "", underlines: [] };
    },
    tagCount(item) {
      const count = Number(item.tag_count);
      return Number.isFinite(count) && count > 0 ? count : 0;
    },
    statusLabel(s) {
      const map = { queued: "Queued", reviewing: "In review", approved: "Approved", skipped: "Skipped" };
      return map[s] || s;
    },
    formatScore(score) {
      return formatProbability(score);
    },
    colorOf(type) {
      const wanted = String(type || "").toLowerCase();
      const entry = (this.tagColors || []).find(
        (c) => c && typeof c.tag === "string" && c.tag.toLowerCase() === wanted
      );
      const color = entry && entry.color;
      if (/^#[0-9a-fA-F]{6}$/.test(String(color || ""))) return color;
      const kind = typePrefix(type);
      if (kind === "spelling") return "#b17370";
      if (kind === "grammatical") return "#9b7b4d";
      return "#54779b";
    },
    renderDisplay() {
      const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      const display = this.displayEl();
      if (!display) return;
      if (!this.job) {
        display.innerHTML = "";
        return;
      }
      let html = "";
      const spanStyles = [];
      displayProjection(this.job, this.tagColors).forEach((piece) => {
        if (piece.span === null) {
          html += esc(piece.text);
          return;
        }
        const bgType = piece.background ? piece.background.type : "";
        const cls = ["tag", "seg-" + typePrefix(bgType)];
        if (piece.span === this.sel) cls.push("selected");
        const bg = hexToRgba(this.colorOf(bgType), 0.18);
        const lines = (piece.underlines || []).map((u, i) =>
          "inset 0 -" + (i + 1) + "px 0 0 " + this.colorOf(u.type)
        );
        spanStyles.push({ bg, lines });
        html += '<span class="' + cls.join(" ") + '" data-i="' + piece.span + '">' +
                esc(piece.text) + "</span>";
      });
      display.innerHTML = html;
      display.querySelectorAll("span.tag").forEach((el, index) => {
        const style = spanStyles[index];
        if (!style) return;
        if (style.bg) el.style.setProperty("--tag-bg", style.bg);
        if (style.lines.length) {
          el.style.setProperty("--tag-lines", style.lines.join(", "));
        }
      });
    },
    styleSelected() {
      this.displayEl().querySelectorAll(".tag").forEach((n) =>
        n.classList.toggle("selected", +n.dataset.i === this.sel));
    },
    caretOffset() {
      const display = this.displayEl();
      const s = typeof window.getSelection === "function" ? window.getSelection() : null;
      if (!s || !s.rangeCount) return null;
      const range = s.getRangeAt(0);
      const c = range.startContainer;
      if (!display.contains(c)) return null;
      if (c === display) {
        let off = 0;
        for (let i = 0; i < range.startOffset && i < display.childNodes.length; i++) {
          off += display.childNodes[i].textContent.length;
        }
        return off;
      }
      let pos = 0;
      const walker = document.createTreeWalker(display, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        if (node === c) return pos + range.startOffset;
        pos += node.textContent.length;
      }
      return pos;
    },
    selectionOffsets() {
      const display = this.displayEl();
      const s = typeof window.getSelection === "function" ? window.getSelection() : null;
      if (!s || !s.rangeCount || !this.job) return null;
      const range = s.getRangeAt(0);
      if (range.collapsed) return null;
      if (!display.contains(range.startContainer) || !display.contains(range.endContainer)) return null;

      const offsetOf = (container, offset) => {
        if (container === display) {
          let off = 0;
          for (let i = 0; i < offset && i < display.childNodes.length; i++) {
            off += display.childNodes[i].textContent.length;
          }
          return off;
        }
        let pos = 0;
        const walker = document.createTreeWalker(display, NodeFilter.SHOW_TEXT);
        let node;
        while ((node = walker.nextNode())) {
          if (node === container) return pos + offset;
          pos += node.textContent.length;
        }
        return pos;
      };

      const left = offsetOf(range.startContainer, range.startOffset);
      const right = offsetOf(range.endContainer, range.endOffset);
      if (right <= left) return null;
      return { left, right, text: this.job.text.slice(left, right) };
    },
    onEditorSelectionEnd() {
      if (document.activeElement !== this.displayEl()) return;
      this.selectionRange = this.selectionOffsets();
    },
    clearSelection() {
      this.selectionRange = null;
      this.newTagType = "";
      this.customTagType = "";
    },
    spanAtCaret(off) {
      if (off === null || !this.job) return null;
      return spanAtCaret(this.job, off, this.tagColors);
    },
    syncSelectionWithCaret() {
      const idx = this.spanAtCaret(this.caretOffset());
      if (idx === null) {
        this.sel = null;
        this.cand = 0;
        this.retypeText = "";
        this.styleSelected();
      } else if (idx !== this.sel) {
        this.select(idx);
      }
    },
    onSelectionChange() {
      if (document.activeElement === this.displayEl()) {
        this.syncSelectionWithCaret();
        const range = this.selectionOffsets();
        if (range) this.selectionRange = range;
      }
    },
    updateJobFromDOM() {
      const newText = normalizeText(this.displayEl());
      if (!this.job || newText === this.job.text) return;
      const caret = this.caretOffset();
      this.pushHistory(caret);
      const oldList = this.job.underlines.slice();
      const kept = applyDiffToUnderlines(this.job.text, newText, this.job.underlines);
      this.job = { text: newText, underlines: kept };
      this.selectionRange = null;
      this.syncActiveTagCount();
      this.refreshTags(oldList);
      this.setCaretOffset(caret);
      this.syncSelectionWithCaret();
    },
    handleKeydown(ev) {
      const mod = ev.ctrlKey || ev.metaKey;
      if (mod) {
        const k = ev.key.toLowerCase();
        if (k === "z") { ev.preventDefault(); if (ev.shiftKey) this.redo(); else this.undo(); }
        else if (k === "y") { ev.preventDefault(); this.redo(); }
      }
    },
    markDirty() {
      const item = this.activeItem;
      if (item) item.dirty = true;
    },
    pushHistory(caret) {
      this.markDirty();
      this.history.push({
        text: this.job.text,
        underlines: this.job.underlines.map((u) => ({ ...u })),
        caret,
      });
      if (this.history.length > 200) this.history.shift();
      this.future = [];
    },
    undo() {
      if (!this.history.length) return;
      this.markDirty();
      this.future.push({
        text: this.job.text,
        underlines: this.job.underlines.map((u) => ({ ...u })),
        caret: this.caretOffset(),
      });
      const s = this.history.pop();
      this.job = { text: s.text, underlines: s.underlines };
      this.selectionRange = null;
      this.syncActiveTagCount();
      this.renderDisplay();
      this.setCaretOffset(s.caret);
      this.syncSelectionWithCaret();
    },
    redo() {
      if (!this.future.length) return;
      this.markDirty();
      this.history.push({
        text: this.job.text,
        underlines: this.job.underlines.map((u) => ({ ...u })),
        caret: this.caretOffset(),
      });
      const s = this.future.pop();
      this.job = { text: s.text, underlines: s.underlines };
      this.selectionRange = null;
      this.syncActiveTagCount();
      this.renderDisplay();
      this.setCaretOffset(s.caret);
      this.syncSelectionWithCaret();
    },
    setCaretOffset(off) {
      if (off === null || off === undefined) return;
      const display = this.displayEl();
      const sel = window.getSelection();
      if (!sel) return;
      off = Math.max(0, Math.min(off, normalizeText(display).length));
      display.focus();
      const walker = document.createTreeWalker(display, NodeFilter.SHOW_TEXT);
      let pos = 0, node;
      while ((node = walker.nextNode())) {
        if (pos + node.textContent.length >= off) {
          const r = document.createRange();
          r.setStart(node, off - pos);
          r.collapse(true);
          sel.removeAllRanges();
          sel.addRange(r);
          return;
        }
        pos += node.textContent.length;
      }
    },
    onTagClick(ev) {
      const t = ev.target.closest(".tag");
      if (t) {
        this.select(+t.dataset.i, { prefill: true });
        this.showFloatingCandidate(t);
      } else {
        this.closeFloatingCandidate();
        this.syncSelectionWithCaret();
      }
    },
    selectedTagElement() {
      const display = this.displayEl();
      return display ? display.querySelector(".tag.selected") : null;
    },
    showFloatingCandidate(anchorEl) {
      if (!this.current || !this.current.candidates.length) {
        this.closeFloatingCandidate();
        return;
      }
      this.floatingOpen = true;
      this.$nextTick(() => this.positionFloatingCandidate(anchorEl));
    },
    positionFloatingCandidate(anchorEl) {
      if (!this.floatingOpen || !this.current || !this.current.candidates.length) return;
      const anchor = anchorEl || this.selectedTagElement();
      if (!anchor || typeof anchor.getBoundingClientRect !== "function") {
        this.closeFloatingCandidate();
        return;
      }
      const rect = anchor.getBoundingClientRect();
      const viewport = {
        width: window.innerWidth || 0,
        height: window.innerHeight || 0,
      };
      if (rect.bottom < 0 || rect.top > viewport.height
          || rect.right < 0 || rect.left > viewport.width) {
        this.closeFloatingCandidate();
        return;
      }
      const popover = this.$refs.floatingCandidate;
      const size = popover
        ? { width: popover.offsetWidth, height: popover.offsetHeight }
        : { width: 230, height: 88 };
      this.floatingPosition = floatingCandidatePosition(rect, size, viewport);
    },
    closeFloatingCandidate() {
      this.floatingOpen = false;
    },
    applyFloatingCandidate() {
      if (!this.current || !this.current.candidates.length) return;
      this.applySpecificCandidate(0);
      this.closeFloatingCandidate();
    },
    onEnter(ev) {
      if (ev.isComposing) return;
      ev.preventDefault();
      const display = this.displayEl();
      const sel = window.getSelection();
      if (!sel || !sel.rangeCount) return;
      const range = sel.getRangeAt(0);
      if (!display.contains(range.startContainer)) return;
      const off = this.caretOffset();
      if (off === null) return;
      range.deleteContents();
      const line = document.createTextNode("\n");
      range.insertNode(line);
      range.setStart(line, 1);
      range.collapse(true);
      sel.removeAllRanges();
      sel.addRange(range);
      this.updateJobFromDOM();
      this.renderDisplay();
      this.setCaretOffset(off + 1);
      this.syncSelectionWithCaret();
    },
    select(i, options = {}) {
      this.closeFloatingCandidate();
      this.sel = i;
      this.cand = 0;
      this.retypeText = "";
      if (options.prefill) {
        const prefill = tagPrefill(this.job, i, this.tagColors);
        if (prefill) {
          this.sel = prefill.index;
          this.retypeText = prefill.text;
          this.focusRetypeInput();
        } else {
          this.sel = null;
        }
      }
      this.styleSelected();
    },
    focusRetypeInput() {
      this.$nextTick(() => {
        const input = this.$refs.retypeInput;
        if (!input || typeof input.focus !== "function") return;
        input.focus();
        if (typeof input.setSelectionRange === "function") {
          const end = String(input.value || "").length;
          input.setSelectionRange(end, end);
        }
      });
    },
    onTextInput(ev) {
      this.updateJobFromDOM();
    },
    refreshTags(oldList) {
      const selected = this.sel !== null ? oldList[this.sel] : null;
      if (selected) {
        const idx = this.job.underlines.indexOf(selected);
        this.sel = idx === -1 ? null : idx;
      }
      this.renderDisplay();
    },
    cycle(step) {
      const c = this.current && this.current.candidates.length;
      if (c) this.cand = (this.cand + step) % c;
    },
    applyCandidate() {
      if (this.sel === null) return;
      this.closeFloatingCandidate();
      const u = this.job.underlines[this.sel];
      if (u.candidates.length) {
        this.pushHistory(this.caretOffset());
        replaceSegment(this.job, this.sel, u.candidates[this.cand]);
        this.renderDisplay();
      }
    },
    applySpecificCandidate(i) {
      this.cand = i;
      this.applyCandidate();
    },
    retype() {
      if (this.sel !== null && this.retypeText.trim()) {
        this.closeFloatingCandidate();
        this.pushHistory(this.caretOffset());
        replaceSegment(this.job, this.sel, this.retypeText);
        this.retypeText = "";
        this.renderDisplay();
      }
    },
    dropUnderline() {
      this.closeFloatingCandidate();
      if (this.sel !== null) {
        this.pushHistory(this.caretOffset());
        drop(this.job, this.sel);
        this.sel = null;
        this.syncActiveTagCount();
        this.persistTags();
        this.renderDisplay();
      }
    },
    applyJobCounts(item, job) {
      const underlines = job && Array.isArray(job.underlines) ? job.underlines : [];
      item.tag_count = underlines.length;
      item.tag_types = tagTypesFromUnderlines(underlines);
      item.action_tag_count = actionTagCount(underlines, this.actionRequiredTags);
    },
    syncActiveTagCount() {
      const item = this.activeItem;
      if (item && this.job) {
        this.applyJobCounts(item, this.job);
        item.dirty = true;
      }
    },
    async persistTags() {
      const item = this.activeItem;
      if (!item || !this.job) return;
      const tags = tagsForTransport(this.job);
      try {
        const res = await this.apiFetch("/api/job/" + encodeURIComponent(item.id) + "/tags", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ tags }),
        });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();
        if (typeof data.tag_count === "number") item.tag_count = data.tag_count;
        if (Array.isArray(data.tag_types)) item.tag_types = data.tag_types.slice();
        if (typeof data.action_tag_count === "number") {
          item.action_tag_count = data.action_tag_count;
        }
      } catch (e) {
        this.toast = "failed to save tags: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      }
    },
    async applySelectionTag() {
      if (!this.job) return;
      const range = normalizeSelectionRange(
        this.selectionRange ? this.selectionRange.left : null,
        this.selectionRange ? this.selectionRange.right : null,
        this.job.text
      );
      if (!range) {
        this.selectionRange = null;
        this.toast = "selection lost — select text again";
        setTimeout(() => (this.toast = ""), 3000);
        return;
      }
      const type = String(
        this.newTagType === "__custom__" ? this.customTagType : this.newTagType
      ).trim();
      if (!type) {
        this.toast = "choose or enter a tag type";
        setTimeout(() => (this.toast = ""), 3000);
        return;
      }

      const text = this.job.text;
      const left = range.left;
      const right = range.right;

      this.pushHistory(left);
      const tag = {
        left_pos: left,
        right_pos: right,
        type,
        candidates: [],
        original: text.slice(left, right),
        source_word: text.slice(left, right),
      };
      this.job.underlines.push(tag);
      this.job.underlines.sort((a, b) =>
        a.left_pos - b.left_pos ||
        a.right_pos - b.right_pos ||
        String(a.type).localeCompare(String(b.type))
      );
      this.knownTagTypes = addTagType(this.knownTagTypes, type);
      this.sel = this.job.underlines.indexOf(tag);
      this.cand = 0;
      this.retypeText = "";
      this.selectionRange = null;
      this.newTagType = "";
      this.customTagType = "";
      this.syncActiveTagCount();
      this.persistTags();
      this.renderDisplay();
      this.styleSelected();
    },
    startReview() {
      if (!this.job) return;
      if (this.job.underlines.length && this.sel === null) this.select(0);
      this.displayEl().focus();
      const editor = document.getElementById("editor");
      if (editor) editor.scrollIntoView({ behavior: "smooth", block: "start" });
    },
    saveActive() {
      if (!this.activeId) return;
      const item = this.activeItem;
      if (!item) return;
      item.job = this.job;
      item.history = this.history.map(h => ({ ...h, underlines: h.underlines.map(u => ({ ...u })) }));
      item.future = this.future.map(f => ({ ...f, underlines: f.underlines.map(u => ({ ...u })) }));
      item.sel = this.sel;
      item.cand = this.cand;
      item.retypeText = this.retypeText;
    },
    clearEditor() {
      this.closeFloatingCandidate();
      this.activeId = null;
      this.job = null;
      this.sel = null;
      this.cand = 0;
      this.retypeText = "";
      this.selectionRange = null;
      this.newTagType = "";
      this.customTagType = "";
      this.history = [];
      this.future = [];
      this.renderDisplay();
    },
    applyPaginationMeta(data) {
      this.total = Number(data.total) || 0;
      this.totalPages = Math.max(1, Number(data.total_pages) || 1);
      this.firstPendingOffset = data.first_pending_offset ?? null;
      this.firstPendingPage = data.first_pending_page ?? null;
      this.latestId = data.latest_id ?? 0;
    },
    async loadWindow(targetPage, options = {}) {
      if (this.windowLoading) return;
      this.windowLoading = true;
      this.saveActive();

      const lastPage = Math.max(0, this.totalPages - 1);
      const page = Math.max(0, Math.min(Number(targetPage) || 0, lastPage));
      const offset = page * this.pageSize;

      try {
        const res = await this.apiFetch(
          "/api/jobs?offset=" + offset + "&limit=" + this.windowSize,
          { cache: "no-store", mutation: false }
        );
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();

        this.applyPaginationMeta(data);
        this.windowStartPage = page;
        this.windowStartOffset = Number(data.offset) || offset;
        this.page = page;
        this.queue = mergeWindowJobs(this.queue, data.jobs || [], this.windowStartOffset);

        if (this.activeId && !this.queue.some(item => item.id === this.activeId)) {
          this.clearEditor();
        }

        if (options.openFirst) {
          const first = this.queue.find(item => item.status === "queued");
          if (first) await this.loadItem(first);
        }

        this.$nextTick(() => this.renderDisplay());
      } catch (e) {
        console.error("failed to load window", e);
        this.toast = "failed to load backlog: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      } finally {
        this.windowLoading = false;
      }
    },
    async loadInitial() {
      const res = await this.apiFetch("/api/jobs?limit=0", { cache: "no-store", mutation: false });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      this.applyPaginationMeta(data);
      const page = Number.isInteger(data.first_pending_page) ? data.first_pending_page : 0;
      await this.loadWindow(page, { openFirst: true });
    },
    async refreshResidentWindow() {
      if (this.windowLoading) return;
      this.windowLoading = true;
      this.saveActive();

      const activeId = this.activeId;
      const activeItem = this.activeItem;
      const activeState = activeItem ? {
        job: activeItem.job,
        history: activeItem.history,
        future: activeItem.future,
        sel: activeItem.sel,
        cand: activeItem.cand,
        retypeText: activeItem.retypeText,
      } : null;
      const page = this.page;
      const offset = this.windowStartOffset;

      try {
        const res = await this.apiFetch(
          "/api/jobs?offset=" + offset + "&limit=" + this.windowSize,
          { cache: "no-store", mutation: false }
        );
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();

        this.applyPaginationMeta(data);
        this.windowStartOffset = Number(data.offset) || offset;
        this.windowStartPage = Math.floor(this.windowStartOffset / this.pageSize);
        this.page = Math.max(0, Math.min(page, this.totalPages - 1));
        this.queue = mergeWindowJobs(this.queue, data.jobs || [], this.windowStartOffset);

        const active = this.queue.find(item => item.id === activeId);
        if (!active) {
          this.clearEditor();
        } else {
          if (activeState && !active.carried) {
            active.job = activeState.job;
            active.history = activeState.history;
            active.future = activeState.future;
            active.sel = activeState.sel;
            active.cand = activeState.cand;
            active.retypeText = activeState.retypeText;
          }
          if (active.status === "queued") active.status = "reviewing";
        }

        this.$nextTick(() => this.renderDisplay());
      } catch (e) {
        console.warn("failed to refresh window", e);
      } finally {
        this.windowLoading = false;
      }
    },
    async loadTagTypes() {
      try {
        const res = await this.apiFetch("/api/tag-types", { cache: "no-store", mutation: false });
        if (!res.ok) return;
        const data = await res.json();
        this.knownTagTypes = Array.isArray(data.tag_types) ? data.tag_types : [];
      } catch (e) {
        console.warn("failed to load tag types", e);
      }
    },
    async refreshScore(item) {
      try {
        const res = await this.apiFetch("/api/score/" + encodeURIComponent(item.id), { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        if (this.activeId !== item.id) return;
        if (typeof data.score === "number" && Number.isFinite(data.score)) {
          item.score = data.score;
        }
      } catch (e) {
        console.warn("score refresh failed", e);
      }
    },
    async loadItem(item) {
      this.closeFloatingCandidate();
      this.saveActive();
      this.selectionRange = null;
      this.newTagType = "";
      this.customTagType = "";

      const previous = this.activeItem;
      if (previous && previous.status === "reviewing") {
        previous.status = "queued";
      }

      this.activeId = item.id;
      this.refreshScore(item);
      if (!item.carried && item.ordinal) {
        this.page = Math.floor((item.ordinal - 1) / this.pageSize);
      }

      if (item.status === "queued") {
        item.status = "reviewing";
      }

      if (!item.job) {
        this.job = null;
        this.sel = null;
        this.history = [];
        this.future = [];
        this.cand = 0;
        this.retypeText = "";
        try {
          const res = await this.apiFetch("/api/job/" + encodeURIComponent(item.id), { mutation: false });
          if (!res.ok) throw new Error("HTTP " + res.status);
          const data = await res.json();
          if (this.activeId !== item.id) return;
          item.job = makeJob(data);
        } catch (e) {
          if (this.activeId === item.id) {
            item.status = "queued";
            this.toast = "failed to load item: " + e;
            setTimeout(() => (this.toast = ""), 5000);
          }
          return;
        }
      }

      if (this.activeId !== item.id) return;

      this.job = { ...item.job, underlines: item.job.underlines.map(u => ({ ...u })) };
      this.applyJobCounts(item, this.job);
      this.history = item.history ? item.history.map(h => ({ ...h, underlines: h.underlines.map(u => ({ ...u })) })) : [];
      this.future = item.future ? item.future.map(f => ({ ...f, underlines: f.underlines.map(u => ({ ...u })) })) : [];
      this.sel = item.sel;
      this.cand = item.cand || 0;
      this.retypeText = item.retypeText || "";

      this.$nextTick(() => {
        this.renderDisplay();
        this.styleSelected();
        if (this.sel !== null) {
          this.setCaretOffset(this.job.underlines[this.sel].left_pos);
        }
      });
    },
    async jumpToPage() {
      const target = pageFromInput(this.jumpPage, this.pageCount);
      this.jumpPage = "";
      if (target === null) return;
      await this.goToPage(target);
    },
    async goToPage(n) {
      if (this.windowLoading) return;
      const target = Math.max(0, Math.min(n, this.pageCount - 1));
      const loadedEnd = this.windowStartPage + Math.max(1, Math.ceil(this.windowItems.length / this.pageSize));
      if (target >= this.windowStartPage && target < loadedEnd) {
        this.page = target;
        this.$nextTick(() => this.renderDisplay());
        return;
      }
      await this.loadWindow(target);
    },
    openItem(item) {
      if (item.id === this.activeId) return;
      this.loadItem(item);
    },
    async skipItem(item, action = "skip") {
      if (!item || item.submitting) return;
      if (action !== "reject" && action !== "turkism" && item.status === "approved") return;
      const id = item.id;
      item.submitting = true;

      try {
        const res = await this.apiFetch("/api/skip", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id, action }),
        });
        if (!res.ok) {
          let detail = "";
          try {
            const data = await res.json();
            if (data && data.detail !== undefined) {
              detail = ": " + (typeof data.detail === "string"
                ? data.detail
                : JSON.stringify(data.detail));
            }
          } catch (parseError) {
            detail = "";
          }
          throw new Error("HTTP " + res.status + detail);
        }
        item.status = "skipped";
        item.dirty = false;
      } catch (e) {
        const failure = action === "reject"
          ? "reject"
          : action === "turkism" ? "mark Turkism" : "skip";
        this.toast = "failed to " + failure + ": " + e;
        setTimeout(() => (this.toast = ""), 5000);
        return;
      } finally {
        item.submitting = false;
      }

      if (action === "turkism") {
        this.toast = "marked Turkism · " + id;
        setTimeout(() => (this.toast = ""), 3000);
      }

      if (this.activeId === id) {
        await this.advance();
      }
    },
    async reopenItem(item) {
      if (item.status !== "skipped" || item.submitting) return;
      try {
        const res = await this.apiFetch("/api/reopen", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: item.id }),
        });
        if (!res.ok) throw new Error("HTTP " + res.status);
        item.status = "queued";
        await this.loadItem(item);
      } catch (e) {
        this.toast = "failed to reopen: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      }
    },
    async unapproveItem(item) {
      if (item.status !== "approved" || item.submitting) return;
      try {
        const res = await this.apiFetch("/api/unapprove", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: item.id }),
        });
        if (!res.ok) throw new Error("HTTP " + res.status);
        item.status = "queued";
        item.dirty = false;
        this.loadTagTypes();
        this.loadItem(item);
        this.toast = "unapproved · " + item.id;
        setTimeout(() => (this.toast = ""), 3000);
      } catch (e) {
        this.toast = "failed to unapprove: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      }
    },
    schedulePoll() {
      clearTimeout(this.pollTimer);
      this.pollTimer = setTimeout(() => this.pollMetadata(), this.pollInterval);
    },
    async pollMetadata() {
      if (this.polling || this.windowLoading || this.requestingBatch) {
        this.schedulePoll();
        return;
      }
      if (document.hidden) {
        this.schedulePoll();
        return;
      }

      this.polling = true;
      try {
        const res = await this.apiFetch("/api/jobs?limit=0", { cache: "no-store", mutation: false });
        if (!res.ok) return;
        const data = await res.json();
        const changed = Number(data.total) !== this.total
          || (data.latest_id ?? 0) !== this.latestId;
        this.applyPaginationMeta(data);
        if (!changed) return;

        if (this.activeItem) {
          await this.refreshResidentWindow();
          this.toast = "new items available";
          setTimeout(() => (this.toast = ""), 3000);
        } else if (this.firstPendingPage !== null) {
          await this.loadInitial();
        }
      } catch (e) {
        console.warn("metadata poll failed", e);
      } finally {
        this.polling = false;
        this.schedulePoll();
      }
    },
    async requestExport() {
      if (this.exporting) return;
      this.exporting = true;
      try {
        const res = await this.apiFetch("/api/export", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
        if (!res.ok) {
          let data = {};
          try {
            data = await res.json();
          } catch (parseError) {
            data = {};
          }
          const detail = data && data.detail && data.detail.message
            ? data.detail.message
            : (data && data.error) || ("HTTP " + res.status);
          throw new Error(detail);
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        const filename = downloadNameFromDisposition(
          res.headers.get("Content-Disposition") || "",
        );
        if (filename) anchor.download = filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        URL.revokeObjectURL(url);
        this.toast = "exported " + Number(res.headers.get("X-Export-Count") || 0) + " records";
        setTimeout(() => (this.toast = ""), 3000);
      } catch (e) {
        this.toast = "export failed: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      } finally {
        this.exporting = false;
      }
    },
    async fetchNextBatch() {
      await this.requestNextBatch({ force: true });
    },
    async requestNextBatch(options = {}) {
      const force = options && options.force === true;
      if (this.requestingBatch || this.windowLoading) return;
      this.requestingBatch = true;
      const previousId = this.activeId;
      try {
        this.saveActive();
        if (!force) {
          this.toast = "checking for new sentences…";
          await this.loadInitial();
          if (this.activeItem) {
            this.toast = "loaded new sentences";
            setTimeout(() => (this.toast = ""), 3000);
            return;
          }
        }

        this.toast = "requesting next batch…";
        const res = await this.apiFetch("/api/next-batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();

        await this.loadInitial();
        if (previousId !== null && previousId !== undefined
            && this.queue.some(item => item.id === previousId)) {
          const previous = this.queue.find(item => item.id === previousId);
          if (previous && previous.id !== this.activeId) await this.loadItem(previous);
        }

        if (data.pushed > 0 && this.activeItem) {
          this.toast = "loaded " + data.pushed + " new sentences";
          setTimeout(() => (this.toast = ""), 3000);
          return;
        }

        if (!this.activeItem) this.clearEditor();
        this.toast = data.message || "no more sentences available";
        setTimeout(() => (this.toast = ""), 5000);
      } catch (e) {
        this.toast = "failed to fetch next batch: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      } finally {
        this.requestingBatch = false;
      }
    },
    async advance() {
      const currentIdx = this.queue.findIndex(i => i.id === this.activeId);
      let nextItem = null;
      if (currentIdx !== -1) {
        for (let i = 1; i <= this.queue.length; i++) {
          const candidate = this.queue[(currentIdx + i) % this.queue.length];
          if (candidate.status === "queued") {
            nextItem = candidate;
            break;
          }
        }
      } else {
        nextItem = this.queue.find(i => i.status === "queued");
      }

      if (nextItem) {
        await this.loadItem(nextItem);
        return;
      }

      const nextWindowPage = this.windowStartPage
        + Math.max(1, Math.ceil(this.windowItems.length / this.pageSize));
      if (nextWindowPage < this.totalPages) {
        await this.loadWindow(nextWindowPage);
        const queued = this.queue.find(i => i.status === "queued");
        if (queued) {
          await this.loadItem(queued);
          return;
        }
      }

      await this.requestNextBatch();
    },
    async approve() {
      if (!this.canApprove) return;
      const item = this.activeItem;
      const finalText = approve(this.job);
      const tags = tagsForTransport(this.job);
      item.tag_count = tags.length;
      item.tag_types = tagTypesFromUnderlines(tags);
      item.action_tag_count = actionTagCount(tags, this.actionRequiredTags);
      item.submitting = true;
      this.saveActive();
      try {
        const res = await this.apiFetch("/api/result", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: item.id, text: finalText, tags }),
        });
        if (!res.ok) throw new Error("HTTP " + res.status);
        item.status = "approved";
        item.text = finalText;
        item.dirty = false;
        item.submitting = false;
        this.loadTagTypes();
        this.toast = "approved · " + item.id;
        setTimeout(() => (this.toast = ""), 3000);
        this.advance();
      } catch (e) {
        item.submitting = false;
        this.toast = "failed to save: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      }
    },
    async reject() {
      if (!this.canReject) return;
      await this.skipItem(this.activeItem, "reject");
    },
    async turkism() {
      if (!this.canTurkism) return;
      await this.skipItem(this.activeItem, "turkism");
    },
    async logout() {
      try {
        await this.apiFetch("/api/auth/logout", { method: "POST", mutation: false });
      } finally {
        window.location.assign("/login");
      }
    },
    async apiFetch(url, options = {}) {
      const { mutation = true, ...fetchOptions } = options;
      const res = await fetch(url, { credentials: "same-origin", ...fetchOptions });
      if (res.status === 401) {
        if (mutation) {
          this.sessionExpired = true;
        } else {
          window.location.href = "/login?expired=1";
        }
        throw new Error("session expired");
      }
      return res;
    },
    openLoginTab() {
      window.open("/login?expired=1", "_blank", "noopener");
    },
  },
    async mounted() {
      window.__tt = this;
      this.selectionHandler = this.onSelectionChange.bind(this);
      this.visibilityHandler = () => {
        if (!document.hidden) this.pollMetadata();
      };
      this.floatingScrollHandler = () => {
        if (this.floatingOpen) this.positionFloatingCandidate();
      };
      this.floatingResizeHandler = () => {
        if (this.floatingOpen) this.positionFloatingCandidate();
      };
      document.addEventListener("selectionchange", this.selectionHandler);
      document.addEventListener("visibilitychange", this.visibilityHandler);
      window.addEventListener("scroll", this.floatingScrollHandler, true);
      window.addEventListener("resize", this.floatingResizeHandler);
      try {
        const res = await this.apiFetch("/api/ui-config", { cache: "no-store", mutation: false });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const config = await res.json();
        if (Number.isInteger(config.page_size) && config.page_size > 0) {
          this.pageSize = config.page_size;
        }
        if (Number.isInteger(config.preload_pages) && config.preload_pages > 0) {
          this.preloadPages = config.preload_pages;
        }
        if (Number.isInteger(config.window_size) && config.window_size > 0) {
          this.windowSize = config.window_size;
        }
        if (Array.isArray(config.tag_colors)) {
          this.tagColors = config.tag_colors;
        }
        if (Array.isArray(config.action_required_tags)) {
          this.actionRequiredTags = config.action_required_tags;
        }
        await this.loadTagTypes();
        await this.loadInitial();
      } catch (e) {
        console.error("failed to load pagination config", e);
        this.toast = "failed to load backlog: " + e;
        setTimeout(() => (this.toast = ""), 5000);
      }
      this.schedulePoll();
      this.$nextTick(() => this.renderDisplay());
    },
    unmounted() {
      clearTimeout(this.pollTimer);
      if (this.selectionHandler) {
        document.removeEventListener("selectionchange", this.selectionHandler);
      }
      if (this.visibilityHandler) {
        document.removeEventListener("visibilitychange", this.visibilityHandler);
      }
      if (this.floatingScrollHandler) {
        window.removeEventListener("scroll", this.floatingScrollHandler, true);
      }
      if (this.floatingResizeHandler) {
        window.removeEventListener("resize", this.floatingResizeHandler);
      }
    },
};
</script>

<style>
  @font-face {
    font-family: "Inter";
    src: url("/static/fonts/inter.woff2") format("woff2");
    font-weight: 300 600;
    font-style: normal;
    font-display: swap;
  }
  @font-face {
    font-family: "Inter Tight";
    src: url("/static/fonts/inter-tight.woff2") format("woff2");
    font-weight: 300 700;
    font-style: normal;
    font-display: swap;
  }

  :root {
    --page: #ffffff;
    --panel-a: #cad4df;
    --panel-b: #c7d1dc;
    --panel-c: #d9e1e9;
    --panel-d: #dde5ed;
    --ink: #212121;
    --ink-soft: #4d555d;
    --muted: #8b9299;
    --faded: #a9bac9;
    --line: rgba(33, 33, 33, 0.12);
    --line-strong: rgba(33, 33, 33, 0.2);
    --white-line: rgba(255, 255, 255, 0.62);
    --warn: #9b7b4d;
    --bad: #b17370;
    --accent: #54779b;
    --radius-xl: 44px;
    --radius-lg: 28px;
    --radius-md: 17px;
    --pill: 999px;
    --display: "Inter Tight", "Inter", "Helvetica Neue", Arial, sans-serif;
    --sans: "Inter", "Helvetica Neue", Arial, sans-serif;
  }

  * { box-sizing: border-box; }
  .svg-sprite { position: absolute; width: 0; height: 0; overflow: hidden; }
  html { scroll-behavior: smooth; }
  body {
    margin: 0;
    min-height: 100vh;
    background:
      radial-gradient(1200px 780px at 6% 0%, #ffffff 0%, rgba(255, 255, 255, 0) 62%),
      radial-gradient(1000px 800px at 100% 100%, #f4f7fa 0%, rgba(244, 247, 250, 0) 58%),
      var(--page);
    color: var(--ink);
    font: 400 14px/1.55 var(--sans);
    letter-spacing: -0.01em;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }
  ::selection { background: var(--ink); color: #ffffff; }

  .panel {
    position: relative;
    width: min(1800px, calc(100% - 40px));
    margin: 20px auto;
    border-radius: var(--radius-xl);
    overflow: hidden;
    isolation: isolate;
    background:
      radial-gradient(58% 44% at 6% -6%, rgba(255, 255, 255, 0.96) 0%, rgba(255, 255, 255, 0) 62%),
      radial-gradient(40% 36% at 96% 8%, rgba(255, 255, 255, 0.72) 0%, rgba(255, 255, 255, 0) 66%),
      radial-gradient(70% 46% at 56% 112%, rgba(255, 255, 255, 0.58) 0%, rgba(255, 255, 255, 0) 68%),
      linear-gradient(150deg, var(--panel-a) 0%, var(--panel-b) 30%, var(--panel-c) 54%, var(--panel-a) 78%, var(--panel-d) 100%);
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.82),
      0 40px 90px -52px rgba(38, 54, 72, 0.38);
  }
  .panel::before {
    content: "";
    position: absolute;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    background:
      radial-gradient(34% 26% at 31% 38%, rgba(255, 255, 255, 0.34), rgba(255, 255, 255, 0) 72%),
      radial-gradient(26% 18% at 74% 66%, rgba(255, 255, 255, 0.26), rgba(255, 255, 255, 0) 72%);
  }
  .site { position: relative; z-index: 1; }

  .topbar {
    display: grid;
    grid-template-columns: 1fr auto 1fr;
    align-items: center;
    gap: 24px;
    padding: 26px 46px 22px;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 12px;
    width: max-content;
    color: var(--ink);
    text-decoration: none;
  }
  .brand svg { width: 28px; height: 28px; flex: none; }
  .brand-words { display: flex; flex-direction: column; line-height: 1; }
  .brand-words b {
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.24em;
  }
  .brand-words span {
    margin-top: 4px;
    font-size: 7.5px;
    font-weight: 500;
    letter-spacing: 0.34em;
    color: var(--ink-soft);
  }
  .brand sup {
    position: relative;
    top: -0.7em;
    margin-left: 2px;
    font-size: 6.5px;
    letter-spacing: 0;
    color: var(--muted);
  }
  .nav { display: flex; align-items: center; gap: 34px; }
  .nav a {
    position: relative;
    padding: 6px 0;
    color: rgba(33, 33, 33, 0.58);
    font-size: 11px;
    line-height: 1;
    text-decoration: none;
    transition: color 0.2s ease;
  }
  .nav a::after {
    content: "";
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 1px;
    background: currentColor;
    transform: scaleX(0);
    transform-origin: left;
    transition: transform 0.25s ease;
  }
  .nav a:hover, .nav a.active { color: var(--ink); }
  .nav a:hover::after, .nav a.active::after { transform: scaleX(1); }
  .review-meta {
    display: flex;
    align-items: center;
    gap: 8px;
    color: rgba(33, 33, 33, 0.54);
    font-size: 9.5px;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    white-space: nowrap;
  }
  .status-dot {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--ink);
    opacity: 0.7;
  }

  button {
    font-family: var(--sans);
    color: var(--ink);
  }
  button:focus-visible, a:focus-visible, input:focus-visible {
    outline: 1.5px solid var(--ink);
    outline-offset: 3px;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 9px;
    padding: 12px 19px;
    border: 1px solid var(--line-strong);
    border-radius: var(--pill);
    background: transparent;
    color: var(--ink);
    font-size: 11px;
    font-weight: 500;
    line-height: 1;
    letter-spacing: 0.01em;
    white-space: nowrap;
    cursor: pointer;
    transition: background 0.2s ease, border-color 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease, color 0.2s ease;
  }
  .pill:hover { background: rgba(255, 255, 255, 0.42); border-color: var(--ink); }
  .pill:disabled { opacity: 0.38; cursor: not-allowed; transform: none; box-shadow: none; }
  .pill-dark {
    background: var(--ink);
    border-color: var(--ink);
    color: #ffffff;
    padding: 12px 21px;
  }
  .pill-dark:hover {
    background: #050505;
    border-color: #050505;
    transform: translateY(-1px);
    box-shadow: 0 12px 26px -14px rgba(0, 0, 0, 0.65);
  }
  .pill-reject {
    background: rgba(255, 255, 255, 0.22);
    border-color: rgba(33, 33, 33, 0.24);
    color: var(--ink-soft);
    padding: 12px 21px;
  }
  .pill-reject:hover {
    background: rgba(255, 255, 255, 0.48);
    border-color: var(--bad);
    color: var(--bad);
    transform: translateY(-1px);
  }
  .pill-turkism {
    background: rgba(155, 123, 77, 0.12);
    border-color: rgba(155, 123, 77, 0.38);
    color: var(--warn);
    padding: 12px 21px;
  }
  .pill-turkism:hover {
    background: rgba(155, 123, 77, 0.2);
    border-color: var(--warn);
    color: var(--warn);
    transform: translateY(-1px);
  }
  .pill.small { padding: 10px 15px; font-size: 10px; }
  .arrow { font-size: 13px; line-height: 0.8; }

  .hero { position: relative; padding: 34px 46px 0; }
  .hero-inner { position: relative; }
  .hero-copy {
    position: relative;
    z-index: 2;
    max-width: 1120px;
    margin: 0 auto;
    padding-top: 12px;
    text-align: center;
  }
  .rail {
    position: absolute;
    left: 46px;
    top: 50%;
    z-index: 3;
    transform: translateY(-50%);
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
    color: rgba(33, 33, 33, 0.52);
    font-size: 8.5px;
    letter-spacing: 0.08em;
  }
  .rail a {
    display: flex;
    align-items: center;
    gap: 9px;
    color: inherit;
    line-height: 1;
    text-decoration: none;
    transition: color 0.2s ease;
  }
  .rail a:hover, .rail a.active { color: var(--ink); }
  .rail .rail-num { width: 14px; flex: none; }
  .rail .rail-label {
    color: inherit;
    font-size: 7.5px;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    white-space: nowrap;
    opacity: 0.72;
    transition: opacity 0.2s ease;
  }
  .rail a:hover .rail-label, .rail a.active .rail-label { opacity: 1; }
  .rail i { display: block; margin-left: 6px; width: 1px; height: 24px; background: rgba(33, 33, 33, 0.16); }
  .eyebrow {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 9px;
    margin: 0 0 22px;
    color: rgba(33, 33, 33, 0.52);
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 0.19em;
    text-transform: uppercase;
  }
  .glyph { width: 14px; height: 14px; flex: none; }
  .hero-stage {
    position: relative;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    column-gap: clamp(16px, 2vw, 28px);
    align-items: end;
  }
  h1 {
    position: relative;
    z-index: 2;
    grid-column: 2;
    margin: 0 auto;
    max-width: 780px;
    color: var(--ink);
    font-family: var(--display);
    font-size: clamp(54px, 6.6vw, 106px);
    font-weight: 300;
    line-height: 0.94;
    letter-spacing: -0.055em;
  }
  h1 .strong { font-weight: 500; }
  h1 .fade { color: var(--faded); }
  .hero-actions {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 17px;
    margin-top: 24px;
  }
  .lede {
    max-width: 430px;
    margin: 0;
    color: rgba(33, 33, 33, 0.6);
    font-size: 11.5px;
    line-height: 1.65;
    letter-spacing: -0.005em;
  }
  .cta { position: relative; top: -1px; }

  .hero-visual {
    position: absolute;
    left: 50%;
    top: 50%;
    transform: translate(-50%, -50%);
    width: min(40%, 440px);
    height: 340px;
    margin: 0;
    z-index: 0;
    opacity: 0.45;
    pointer-events: none;
  }
  .hero-visual > .glyph {
    position: absolute;
    top: 8px;
    right: 4px;
    width: 25px;
    height: 25px;
    color: var(--ink);
    z-index: 4;
  }
  .orbit {
    position: absolute;
    left: 50%;
    top: 50%;
    border-radius: 50%;
    pointer-events: none;
  }
  .orbit-a {
    width: 96%;
    height: 46%;
    border: 1px solid var(--white-line);
    transform: translate(-50%, -50%) rotate(-23deg);
  }
  .orbit-b {
    width: 77%;
    height: 34%;
    border: 1px solid rgba(33, 33, 33, 0.12);
    transform: translate(-50%, -50%) rotate(18deg);
  }
  .tagi {
    position: absolute;
    left: 50%;
    top: 49%;
    z-index: 2;
    display: flex;
    align-items: center;
    gap: 15px;
    width: min(78%, 300px);
    height: 162px;
    padding-left: 17%;
    border-radius: 46px;
    transform: translate(-50%, -50%) rotate(-16deg);
    background:
      radial-gradient(90% 130% at 20% -22%, rgba(255, 255, 255, 1) 0%, rgba(255, 255, 255, 0) 50%),
      radial-gradient(80% 110% at 78% 118%, rgba(103, 126, 150, 0.32) 0%, rgba(255, 255, 255, 0) 62%),
      linear-gradient(124deg, #ffffff 0%, #eaf0f6 17%, #b8c9da 35%, #fbfdfe 48%, #d2dde8 58%, #93a9be 74%, #e9f0f6 88%, #ffffff 100%);
    box-shadow:
      inset 0 2px 3px rgba(255, 255, 255, 0.95),
      inset 0 -2px 2px rgba(255, 255, 255, 0.55),
      inset 0 -28px 40px rgba(85, 108, 132, 0.26),
      inset 0 0 0 1px rgba(255, 255, 255, 0.44),
      0 2px 3px rgba(72, 92, 112, 0.16),
      0 48px 72px -32px rgba(31, 50, 70, 0.5);
  }
  .tagi::before {
    content: "";
    position: absolute;
    inset: 0;
    border-radius: inherit;
    background:
      linear-gradient(113deg, transparent 0 27%, rgba(255, 255, 255, 0.52) 39%, rgba(255, 255, 255, 0.08) 48%, transparent 56%),
      linear-gradient(296deg, transparent 52%, rgba(255, 255, 255, 0.32) 68%, transparent 81%);
    mix-blend-mode: screen;
    opacity: 0.85;
    pointer-events: none;
  }
  .tagi::after {
    content: "";
    position: absolute;
    left: 17%;
    right: 16%;
    bottom: 20%;
    height: 1px;
    background: rgba(33, 33, 33, 0.12);
  }
  .tagi .hole {
    position: relative;
    z-index: 2;
    width: 38px;
    height: 38px;
    flex: none;
    border-radius: 50%;
    background: radial-gradient(circle at 36% 30%, #adbecf 0%, #d9e2eb 62%, #eef3f8 100%);
    box-shadow:
      inset 0 7px 12px rgba(36, 54, 72, 0.38),
      inset 0 -2px 3px rgba(255, 255, 255, 0.6),
      0 1px 0 rgba(255, 255, 255, 0.9),
      0 0 0 1px rgba(112, 134, 156, 0.16);
  }
  .tagi .tag-id {
    position: relative;
    z-index: 2;
    color: rgba(33, 33, 33, 0.34);
    font-size: 7px;
    font-weight: 500;
    letter-spacing: 0.28em;
    white-space: nowrap;
  }

  .hero-stat {
    position: relative;
    z-index: 2;
    display: flex;
    flex-direction: column-reverse;
    gap: 8px;
  }
  .hero-stat-left {
    grid-column: 1;
    justify-self: start;
    align-items: flex-start;
    text-align: left;
  }
  .hero-stat-right {
    grid-column: 3;
    justify-self: end;
    align-items: flex-end;
    text-align: right;
  }
  @media (min-width: 901px) {
    .hero-stat-left { margin-left: clamp(0px, 715px - 50vw, 90px); }
  }
  .big-num {
    color: var(--ink);
    font-family: var(--display);
    font-size: clamp(116px, 12.4vw, 196px);
    font-weight: 400;
    line-height: 0.76;
    letter-spacing: -0.06em;
    font-variant-numeric: tabular-nums;
  }
  .big-label {
    color: rgba(33, 33, 33, 0.54);
    font-size: 9px;
    font-weight: 500;
    line-height: 1.4;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    white-space: nowrap;
  }

  .workspace { padding: 8px 22px 22px; }
  .workspace-label {
    display: flex;
    justify-content: space-between;
    gap: 20px;
    padding: 0 24px 13px;
    color: rgba(33, 33, 33, 0.45);
    font-size: 8.5px;
    font-weight: 500;
    letter-spacing: 0.16em;
    text-transform: uppercase;
  }
  .backlog {
    margin: 0 0 16px;
    border: 1px solid rgba(255, 255, 255, 0.58);
    border-radius: var(--radius-lg);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.34), rgba(255, 255, 255, 0.14));
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.7);
    backdrop-filter: blur(22px) saturate(1.04);
    -webkit-backdrop-filter: blur(22px) saturate(1.04);
    overflow: hidden;
  }
  .backlog-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    padding: 14px 24px;
    border-bottom: 1px solid rgba(33, 33, 33, 0.1);
  }
  .backlog-summary {
    color: rgba(33, 33, 33, 0.48);
    font-size: 8.5px;
    font-weight: 500;
    letter-spacing: 0.12em;
    font-variant-numeric: tabular-nums;
  }
  .backlog-summary .sep { opacity: 0.4; margin: 0 4px; }
  .backlog-controls {
    display: flex;
    align-items: center;
    gap: 14px;
    margin-left: auto;
  }
  .backlog-reload {
    width: 28px;
    height: 28px;
    display: grid;
    place-items: center;
    padding: 0;
    border: 1px solid transparent;
    border-radius: 50%;
    background: transparent;
    color: var(--ink);
    cursor: pointer;
    transition: color 0.15s ease, background 0.15s ease, border-color 0.15s ease;
  }
  .backlog-reload svg { width: 14px; height: 14px; }
  .backlog-reload:hover {
    color: var(--ink);
    background: rgba(255, 255, 255, 0.42);
    border-color: var(--line-strong);
  }
  .backlog-reload:disabled { opacity: 0.38; cursor: not-allowed; }
  .backlog-reload.spinning svg { animation: reload-spin 0.9s linear infinite; }
  .backlog-export {
    padding: 5px 10px;
    border: 1px solid var(--line-strong);
    border-radius: var(--pill);
    background: transparent;
    color: var(--ink);
    font-size: 8px;
    font-weight: 500;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    cursor: pointer;
    transition: color 0.15s ease, background 0.15s ease, border-color 0.15s ease;
  }
  .backlog-export:hover {
    background: rgba(255, 255, 255, 0.42);
  }
  .backlog-export:disabled { opacity: 0.38; cursor: not-allowed; }
  @keyframes reload-spin { to { transform: rotate(360deg); } }
  .backlog-list { list-style: none; margin: 0; padding: 0; }
  .backlog-item {
    display: grid;
    grid-template-columns: 32px minmax(0, 1fr) 118px 94px 64px;
    gap: 14px;
    align-items: center;
    padding: 12px 24px;
    border-top: 1px solid rgba(33, 33, 33, 0.08);
    transition: background 0.15s ease;
  }
  .backlog-item:first-child { border-top: 0; }
  .backlog-item.active { background: rgba(255, 255, 255, 0.26); }
  .backlog-num {
    width: 26px; height: 26px;
    display: grid; place-items: center;
    border-radius: 50%;
    font-size: 8.5px; font-weight: 600;
    color: rgba(33, 33, 33, 0.48);
    transition: all 0.15s ease;
  }
  .backlog-item.active .backlog-num { background: var(--ink); color: #fff; }
  .backlog-open {
    background: transparent; border: 0; padding: 0;
    text-align: left; color: var(--ink);
    font: 400 12.5px/1.4 var(--sans);
    cursor: pointer; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap;
    transition: opacity 0.15s ease;
  }
  .backlog-open:hover { opacity: 0.7; }
  .backlog-item.approved .backlog-open { color: var(--muted); }
  .backlog-item.approved .backlog-open:hover { opacity: 1; color: var(--ink); }
  .backlog-figures {
    display: flex;
    align-items: baseline;
    gap: 10px;
    white-space: nowrap;
  }
  .backlog-score {
    color: var(--accent);
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 0.04em;
    font-variant-numeric: tabular-nums;
  }
  .backlog-meta {
    color: rgba(33, 33, 33, 0.45);
    font-size: 8.5px; font-weight: 500;
    letter-spacing: 0.11em; text-transform: uppercase;
    font-variant-numeric: tabular-nums;
  }
  .backlog-status {
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 8.5px; font-weight: 600;
    letter-spacing: 0.12em; text-transform: uppercase;
    color: rgba(33, 33, 33, 0.5);
  }
  .backlog-status i {
    width: 5px; height: 5px; border-radius: 50%;
    background: var(--muted);
  }
  .backlog-item.reviewing .backlog-status i { background: var(--accent); }
  .backlog-item.approved .backlog-status i { background: var(--ink); }
  .backlog-item.skipped .backlog-status i { background: var(--warn); }
  .backlog-actions { display: flex; gap: 10px; justify-content: end; }
  .queue-action {
    background: transparent; border: 0; padding: 0;
    color: rgba(33, 33, 33, 0.54);
    font: 500 8.5px/1 var(--sans);
    text-transform: uppercase; letter-spacing: 0.1em;
    cursor: pointer; transition: color 0.15s ease;
    text-decoration: none;
  }
  .queue-action:hover { color: var(--ink); }
  .queue-action:disabled { opacity: 0.38; cursor: not-allowed; }
  .queue-action.skip-action:hover { color: var(--bad); }
  .queue-action.unapprove-action:hover { color: var(--warn); }
  .backlog-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: 12px 24px;
    border-top: 1px solid rgba(33, 33, 33, 0.08);
    color: rgba(33, 33, 33, 0.45);
    font-size: 8.5px;
    font-weight: 500;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    font-variant-numeric: tabular-nums;
  }
  .backlog-pager {
    display: flex;
    align-items: center;
    gap: 14px;
  }
  .backlog-pager button {
    padding: 0;
    border: 0;
    background: transparent;
    color: rgba(33, 33, 33, 0.54);
    font: inherit;
    letter-spacing: inherit;
    text-transform: inherit;
    cursor: pointer;
    transition: color 0.15s ease, opacity 0.15s ease;
  }
  .backlog-pager button:disabled { opacity: 0.28; cursor: default; }
  .backlog-pager button:not(:disabled):hover { color: var(--ink); }
  .backlog-page { color: var(--ink); }
  .backlog-jump {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .backlog-jump input {
    width: 46px;
    padding: 2px 2px 1px;
    border: 0;
    border-bottom: 1px solid var(--line-strong);
    border-radius: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    letter-spacing: inherit;
    text-align: center;
    -moz-appearance: textfield;
  }
  .backlog-jump input::-webkit-outer-spin-button,
  .backlog-jump input::-webkit-inner-spin-button {
    -webkit-appearance: none;
    margin: 0;
  }
  .backlog-jump input::placeholder { color: rgba(33, 33, 33, 0.32); }
  .workspace-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 396px;
    grid-template-rows: clamp(520px, 68vh, 760px);
    gap: 16px;
    align-items: stretch;
  }


  .editor-card {
    display: flex;
    flex-direction: column;
    height: clamp(520px, 68vh, 760px);
    overflow: hidden;
    border: 1px solid rgba(255, 255, 255, 0.74);
    border-radius: var(--radius-lg);
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.7), rgba(255, 255, 255, 0.46));
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.92),
      0 32px 70px -44px rgba(35, 52, 70, 0.52);
    backdrop-filter: blur(22px) saturate(1.08);
    -webkit-backdrop-filter: blur(22px) saturate(1.08);
  }
  .card-topline {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 18px;
    padding: 16px 26px;
    border-bottom: 1px solid rgba(33, 33, 33, 0.08);
    color: rgba(33, 33, 33, 0.48);
    font-size: 8.5px;
    font-weight: 500;
    letter-spacing: 0.15em;
    text-transform: uppercase;
  }
  .doc-meta { color: rgba(33, 33, 33, 0.68); }
  .doc-meta .sep { padding: 0 5px; opacity: 0.4; }
  .doc-extra { color: rgba(33, 33, 33, 0.38); }
  .editor-scroll { flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; scrollbar-color: rgba(33, 33, 33, 0.22) transparent; }
  .editor-scroll::-webkit-scrollbar { width: 6px; }
  .editor-scroll::-webkit-scrollbar-thumb { background: rgba(33, 33, 33, 0.18); border-radius: 99px; }
  #text-display {
    min-height: 100%;
    padding: 38px 48px 52px;
    color: var(--ink);
    font-family: var(--sans);
    font-size: clamp(21px, 1.72vw, 27px);
    font-weight: 400;
    line-height: 1.95;
    letter-spacing: -0.026em;
    white-space: pre-wrap;
    overflow-wrap: break-word;
    outline: none;
    caret-color: var(--ink);
  }
  #text-display span.tag {
    padding-bottom: 2px;
    border-bottom: 0;
    border-radius: 3px;
    background: var(--tag-bg, transparent);
    box-shadow: var(--tag-lines, none);
    cursor: pointer;
    transition: background 0.15s ease, color 0.15s ease, filter 0.15s ease, box-shadow 0.15s ease;
  }
  #text-display span.tag:hover {
    filter: brightness(0.97) saturate(1.05);
  }
  .seg-grammatical { --tag-fallback: var(--warn); }
  .seg-spelling { --tag-fallback: var(--bad); }
  .seg-other { --tag-fallback: var(--accent); }
  #text-display span.tag.selected {
    padding: 1px 7px 3px;
    border-bottom-color: transparent;
    border-radius: 8px;
    background: var(--ink);
    color: #ffffff;
    caret-color: #ffffff;
    box-shadow: 0 7px 18px -10px rgba(0, 0, 0, 0.55);
  }
  .card-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    padding: 13px 26px;
    border-top: 1px solid rgba(33, 33, 33, 0.08);
    color: rgba(33, 33, 33, 0.42);
    font-size: 9px;
    letter-spacing: 0.01em;
  }
  .tag-selection {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    padding: 10px 20px;
    border-top: 1px solid rgba(33, 33, 33, 0.08);
    background: rgba(255, 255, 255, 0.2);
  }
  .tag-selection-label {
    color: rgba(33, 33, 33, 0.45);
    font-size: 8px;
    font-weight: 600;
    letter-spacing: 0.12em;
    text-transform: uppercase;
  }
  .tag-selection-quote {
    max-width: 28%;
    overflow: hidden;
    color: var(--ink);
    font-size: 10px;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tag-selection input,
  .tag-selection select {
    flex: 1 1 130px;
    min-width: 110px;
    padding: 3px 2px;
    border: 0;
    border-bottom: 1px solid var(--line-strong);
    border-radius: 0;
    background: transparent;
    color: var(--ink);
    font: 400 11px/1.4 var(--sans);
  }
  .tag-selection .pill { padding: 8px 13px; font-size: 9px; }
  .tag-selection-clear {
    padding: 0;
    border: 0;
    background: transparent;
    color: rgba(33, 33, 33, 0.45);
    font: 500 8.5px/1 var(--sans);
    letter-spacing: 0.1em;
    text-transform: uppercase;
    cursor: pointer;
  }
  .tag-selection-clear:hover { color: var(--ink); }
  .keys { display: flex; align-items: center; gap: 4px; white-space: nowrap; color: rgba(33, 33, 33, 0.46); }
  kbd {
    display: inline-grid;
    place-items: center;
    min-width: 18px;
    height: 18px;
    padding: 0 4px;
    border: 1px solid rgba(33, 33, 33, 0.16);
    border-radius: 5px;
    background: rgba(255, 255, 255, 0.3);
    color: rgba(33, 33, 33, 0.62);
    font: 500 8.5px/1 var(--sans);
  }

  .aside-stack {
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-height: 0;
  }
  .aside-stack > aside { flex: 1 1 auto; }
  .review-actions {
    display: flex;
    align-items: center;
    justify-content: flex-start;
    gap: 16px;
    padding: 0 2px;
  }
  .review-actions .pill { padding: 12px 22px; }

  aside {
    display: flex;
    flex-direction: column;
    gap: 18px;
    min-height: 0;
    padding: 22px 24px 24px;
    overflow-y: auto;
    border: 1px solid rgba(255, 255, 255, 0.58);
    border-radius: var(--radius-lg);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.4), rgba(255, 255, 255, 0.16));
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.7),
      0 32px 70px -48px rgba(35, 52, 70, 0.46);
    backdrop-filter: blur(22px) saturate(1.04);
    -webkit-backdrop-filter: blur(22px) saturate(1.04);
    scrollbar-width: thin;
    scrollbar-color: rgba(33, 33, 33, 0.22) transparent;
  }
  aside::-webkit-scrollbar { width: 5px; }
  aside::-webkit-scrollbar-thumb { background: rgba(33, 33, 33, 0.16); border-radius: 99px; }
  .panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    padding-bottom: 13px;
    border-bottom: 1px solid rgba(33, 33, 33, 0.1);
  }
  .label, .aside-label {
    margin: 0;
    color: rgba(33, 33, 33, 0.5);
    font-size: 8.5px;
    font-weight: 600;
    letter-spacing: 0.17em;
    text-transform: uppercase;
  }
  .panel-index {
    color: rgba(33, 33, 33, 0.5);
    font-size: 8.5px;
    font-weight: 500;
    letter-spacing: 0.12em;
    font-variant-numeric: tabular-nums;
  }
  .segment-hero { display: grid; gap: 11px; }
  .tag-badges { display: flex; flex-wrap: wrap; gap: 6px; }
  .type-badge {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    width: max-content;
    max-width: 100%;
    padding: 5px 10px;
    border: 1px solid rgba(255, 255, 255, 0.58);
    border-radius: var(--pill);
    background: rgba(255, 255, 255, 0.26);
    color: rgba(33, 33, 33, 0.62);
    font-size: 8px;
    font-weight: 500;
    letter-spacing: 0.1em;
    text-transform: uppercase;
  }
  .type-badge i { width: 5px; height: 5px; flex: none; border-radius: 50%; background: var(--ink); }
  .kind-grammatical i { background: var(--warn); }
  .kind-spelling i { background: var(--bad); }
  .kind-other i { background: var(--accent); }
  .segment-word {
    margin: 1px 0 0;
    color: var(--ink);
    font-family: var(--display);
    font-size: clamp(32px, 2.75vw, 44px);
    font-weight: 400;
    line-height: 1.03;
    letter-spacing: -0.05em;
    overflow-wrap: anywhere;
  }
  .segment-original {
    margin: 0;
    color: var(--muted);
    font-size: 10px;
    line-height: 1.5;
    letter-spacing: 0.01em;
  }
  .segment-original span { color: rgba(33, 33, 33, 0.55); text-decoration: line-through; text-decoration-color: rgba(33, 33, 33, 0.25); }

  .aside-block { display: grid; gap: 10px; padding-top: 2px; }
  .candidates { list-style: none; display: grid; gap: 3px; margin: 0; padding: 0; }
  .candidates li {
    display: grid;
    grid-template-columns: 21px minmax(0, 1fr) 16px;
    align-items: center;
    gap: 8px;
    padding: 11px 12px;
    border-radius: 11px;
    color: var(--ink);
    font-size: 13.5px;
    line-height: 1.35;
    letter-spacing: -0.02em;
    cursor: pointer;
    transition: background 0.18s ease, color 0.18s ease;
    overflow-wrap: anywhere;
  }
  .candidates li:hover { background: rgba(255, 255, 255, 0.44); }
  .candidates li.current { background: var(--ink); color: #ffffff; }
  .cand-index { color: var(--muted); font-size: 8.5px; letter-spacing: 0.06em; font-variant-numeric: tabular-nums; }
  .candidates li.current .cand-index { color: rgba(255, 255, 255, 0.52); }
  .cand-arrow { justify-self: end; color: currentColor; font-size: 12px; opacity: 0; transform: translate(-2px, 2px); transition: opacity 0.18s ease, transform 0.18s ease; }
  .candidates li:hover .cand-arrow, .candidates li.current .cand-arrow { opacity: 0.8; transform: translate(0, 0); }

  .preview-card {
    display: grid;
    gap: 9px;
    padding: 13px 15px;
    border: 1px solid rgba(255, 255, 255, 0.55);
    border-radius: 14px;
    background: rgba(255, 255, 255, 0.28);
  }
  .preview-row { display: grid; grid-template-columns: 58px minmax(0, 1fr); gap: 10px; align-items: baseline; }
  .preview-label {
    color: rgba(33, 33, 33, 0.45);
    font-size: 8px;
    font-weight: 500;
    letter-spacing: 0.11em;
    text-transform: uppercase;
  }
  .preview-text { color: var(--ink); font-size: 12.5px; line-height: 1.45; overflow-wrap: anywhere; }
  .preview-text.original { color: var(--muted); text-decoration: line-through; text-decoration-color: rgba(33, 33, 33, 0.24); }
  .preview-text.proposed { font-weight: 500; }

  .floating-candidate {
    position: fixed;
    z-index: 30;
    display: grid;
    grid-template-columns: minmax(0, 1fr) 24px;
    gap: 6px 10px;
    width: min(236px, calc(100vw - 16px));
    padding: 10px 12px 12px;
    border: 1px solid rgba(255, 255, 255, 0.68);
    border-radius: 16px;
    background: rgba(239, 244, 249, 0.96);
    box-shadow: 0 24px 54px -24px rgba(0, 0, 0, 0.55), 0 1px 0 rgba(255, 255, 255, 0.7) inset;
    backdrop-filter: blur(18px);
    animation: floating-candidate-in 0.14s ease-out;
  }
  .floating-candidate::after {
    content: "";
    position: absolute;
    left: 50%;
    width: 10px;
    height: 10px;
    border-right: 1px solid rgba(255, 255, 255, 0.68);
    border-bottom: 1px solid rgba(255, 255, 255, 0.68);
    background: rgba(239, 244, 249, 0.96);
    transform: translateX(-50%) rotate(45deg);
  }
  .floating-candidate.place-below::after { top: -6px; transform: translateX(-50%) rotate(225deg); }
  .floating-candidate.place-above::after { bottom: -6px; }
  .floating-candidate-label {
    grid-column: 1 / -1;
    color: rgba(33, 33, 33, 0.48);
    font-size: 7.5px;
    font-weight: 600;
    letter-spacing: 0.12em;
    text-transform: uppercase;
  }
  .floating-candidate-label b {
    margin-left: 5px;
    color: rgba(33, 33, 33, 0.72);
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }
  .floating-candidate-value {
    min-width: 0;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: 500 15px/1.35 var(--sans);
    letter-spacing: -0.02em;
    text-align: left;
    overflow-wrap: anywhere;
    cursor: pointer;
  }
  .floating-candidate-value:hover { text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 3px; }
  .floating-candidate-value:focus-visible { outline: 2px solid var(--ink); outline-offset: 3px; border-radius: 4px; }
  .floating-candidate-close {
    align-self: start;
    justify-self: end;
    width: 20px;
    height: 20px;
    padding: 0;
    border: 0;
    border-radius: 50%;
    background: transparent;
    color: rgba(33, 33, 33, 0.42);
    font: 400 16px/1 var(--sans);
    cursor: pointer;
  }
  .floating-candidate-close:hover { color: var(--ink); background: rgba(255, 255, 255, 0.5); }
  @keyframes floating-candidate-in {
    from { opacity: 0; transform: translateY(3px) scale(0.98); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }

  .controls { display: flex; align-items: center; gap: 7px; }
  .circle-btn {
    display: inline-grid;
    place-items: center;
    width: 37px;
    height: 37px;
    padding: 0;
    border: 1px solid rgba(33, 33, 33, 0.19);
    border-radius: 50%;
    background: transparent;
    color: var(--ink);
    font-size: 13px;
    line-height: 1;
    text-decoration: none;
    cursor: pointer;
    transition: background 0.2s ease, border-color 0.2s ease, transform 0.2s ease;
  }
  .circle-btn:hover { border-color: var(--ink); background: rgba(255, 255, 255, 0.5); transform: translateY(-1px); }
  .apply-btn { margin-left: auto; padding: 12px 20px; }

  .form-row { display: flex; align-items: center; gap: 8px; }
  input[type="text"] {
    flex: 1;
    min-width: 0;
    padding: 9px 1px;
    border: 0;
    border-bottom: 1px solid rgba(33, 33, 33, 0.2);
    border-radius: 0;
    background: transparent;
    color: var(--ink);
    font: 400 12.5px/1.4 var(--sans);
    letter-spacing: -0.01em;
    transition: border-color 0.2s ease;
  }
  input[type="text"]:focus { border-color: var(--ink); outline: none; }
  ::placeholder { color: rgba(33, 33, 33, 0.4); opacity: 1; }
  .drop-btn {
    width: max-content;
    padding: 0 0 2px;
    border: 0;
    border-bottom: 1px solid rgba(33, 33, 33, 0.22);
    border-radius: 0;
    background: transparent;
    color: rgba(33, 33, 33, 0.54);
    font-size: 10px;
    line-height: 1.4;
    cursor: pointer;
    transition: color 0.2s ease, border-color 0.2s ease;
  }
  .drop-btn:hover { color: var(--bad); border-color: var(--bad); }

  .empty-state { display: grid; gap: 16px; padding: 10px 0 4px; }
  .empty-state p { margin: 0; }
  .empty-state > p:first-child {
    color: var(--faded);
    font-family: var(--display);
    font-size: clamp(34px, 2.8vw, 44px);
    font-weight: 300;
    line-height: 1;
    letter-spacing: -0.05em;
  }
  .empty-state > p:first-child b { display: block; color: var(--ink); font-weight: 400; }
  .muted { color: var(--muted); font-size: 11px; line-height: 1.6; }
  .muted.small { font-size: 10.5px; }
  .empty-state .pill { justify-self: start; margin-top: 2px; }
  .hint {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    margin-top: auto;
    padding-top: 15px;
    border-top: 1px solid rgba(33, 33, 33, 0.1);
    color: rgba(33, 33, 33, 0.42);
    font-size: 9px;
    line-height: 1.55;
  }
  .hint::before {
    content: "";
    flex: none;
    width: 5px;
    height: 5px;
    margin-top: 4px;
    border-radius: 50%;
    background: var(--ink);
    opacity: 0.42;
  }

  .footer-panel {
    padding: 40px 46px 20px;
    background:
      radial-gradient(52% 46% at 92% -8%, rgba(255, 255, 255, 0.78) 0%, rgba(255, 255, 255, 0) 66%),
      radial-gradient(46% 40% at 4% 108%, rgba(255, 255, 255, 0.34) 0%, rgba(255, 255, 255, 0) 66%),
      linear-gradient(158deg, #d2dbe5 0%, var(--panel-a) 44%, #c5d0dc 100%);
  }
  .footer-panel .site, .footer-panel > * { position: relative; z-index: 1; }
  .foot-top {
    display: grid;
    grid-template-columns: minmax(0, 1.25fr) minmax(180px, 0.75fr) minmax(180px, 0.75fr);
    gap: 44px;
    align-items: start;
    padding-bottom: 28px;
  }
  .foot-title {
    margin: 15px 0 0;
    max-width: 480px;
    color: var(--ink);
    font-family: var(--display);
    font-size: clamp(38px, 4.5vw, 72px);
    font-weight: 300;
    line-height: 0.98;
    letter-spacing: -0.05em;
  }
  .foot-title .fade { color: var(--faded); }
  .foot-block { display: grid; gap: 0; }
  .foot-block-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; min-height: 37px; }
  .foot-legend {
    padding: 20px 0 22px;
    border-top: 1px solid rgba(33, 33, 33, 0.12);
  }
  .legend-list {
    display: flex;
    flex-wrap: wrap;
    gap: 9px 10px;
    list-style: none;
    margin: 13px 0 0;
    padding: 0;
  }
  .legend-list li {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 5px 9px;
    border: 1px solid rgba(33, 33, 33, 0.1);
    border-radius: var(--pill);
    background: rgba(255, 255, 255, 0.22);
    color: rgba(33, 33, 33, 0.62);
    font-size: 8.5px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }
  .legend-list i {
    width: 6px;
    height: 6px;
    flex: none;
    border-radius: 50%;
    background: var(--ink);
  }
  .foot-list { display: grid; gap: 0; list-style: none; margin: 13px 0 0; padding: 0; }
  .foot-list li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: 10px 0;
    border-top: 1px solid rgba(33, 33, 33, 0.11);
    color: rgba(33, 33, 33, 0.58);
    font-size: 11px;
    line-height: 1.5;
  }
  .foot-list li span:last-child { color: var(--ink); text-align: right; }
  .foot-list .keys { color: var(--ink); }
  .foot-bottom {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    margin-top: 0;
    padding-top: 15px;
    border-top: 1px solid rgba(33, 33, 33, 0.12);
    color: rgba(33, 33, 33, 0.45);
    font-size: 8px;
    font-weight: 500;
    letter-spacing: 0.1em;
    text-transform: uppercase;
  }
  .foot-bottom .glyph { width: 15px; height: 15px; color: var(--ink); }
  .foot-bottom .signout { margin-left: auto; border: 0; padding: 0; background: none; color: var(--ink-soft); font: inherit; text-decoration: underline; cursor: pointer; }

  .toast {
    position: fixed;
    left: 50%;
    bottom: 28px;
    z-index: 60;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 11px 18px;
    border-radius: var(--pill);
    background: var(--ink);
    color: #ffffff;
    font-size: 10.5px;
    letter-spacing: 0.02em;
    box-shadow: 0 20px 44px -20px rgba(0, 0, 0, 0.55);
    transform: translateX(-50%);
  }
  .toast::before { content: ""; width: 5px; height: 5px; border-radius: 50%; background: #ffffff; opacity: 0.75; }

  @media (max-width: 1200px) {
    .hero-copy { max-width: 980px; }
    .hero-visual {
      width: min(40%, 440px);
      height: 300px;
      opacity: 0.34;
    }
    .workspace-grid { grid-template-columns: 1fr; grid-template-rows: auto; }
    .editor-card { height: clamp(480px, 62vh, 680px); }
    aside { height: auto; max-height: none; overflow: visible; }
    .foot-top { grid-template-columns: 1fr 1fr; gap: 34px; }
    .foot-top > div:first-child { grid-column: 1 / -1; }
    .foot-title { max-width: 620px; }
  }

  @media (max-width: 900px) {
    .nav { display: none; }
    .topbar { grid-template-columns: 1fr auto; padding: 22px 30px; }
    .hero { padding: 30px 30px 0; }
    .rail { left: 30px; }
    .hero-visual { top: 38%; width: min(54%, 380px); height: 280px; opacity: 0.26; }
    .hero-stage { display: flex; flex-wrap: wrap; justify-content: center; align-items: baseline; }
    .hero-stage h1 { order: 1; flex: 0 0 100%; max-width: none; }
    .hero-stat {
      order: 2;
      flex-direction: row;
      align-items: baseline;
      gap: 8px;
      margin-top: 18px;
    }
    .hero-stat-left {
      justify-self: auto;
      align-items: baseline;
      text-align: left;
      margin-right: 16px;
      padding-right: 16px;
      border-right: 1px solid rgba(33, 33, 33, 0.16);
    }
    .hero-stat-right { justify-self: auto; align-items: baseline; text-align: left; }
    .big-num { font-size: clamp(42px, 6vw, 54px); line-height: 0.82; }
    .hero-stat .big-label { max-width: none; white-space: nowrap; }
    .workspace { padding: 6px 14px 14px; }
    .workspace-label { padding: 0 16px 11px; }
    .footer-panel { padding: 32px 30px 18px; }
    .backlog-head { padding: 13px 18px; }
    .backlog-foot { padding: 11px 18px; }
    .backlog-item {
      grid-template-columns: 28px minmax(0, 1fr) 88px;
      padding: 12px 18px;
    }
    .backlog-figures { grid-column: 2; grid-row: 2; padding-top: 4px; }
    .backlog-status { grid-column: 3; grid-row: 1; }
    .backlog-actions { grid-column: 3; grid-row: 2; padding-top: 4px; }
  }

  @media (max-width: 680px) {
    body { font-size: 13px; }
    .panel { width: calc(100% - 16px); margin: 8px auto; border-radius: 28px; }
    .topbar { padding: 17px 18px; gap: 12px; }
    .brand { gap: 9px; }
    .brand svg { width: 23px; height: 23px; }
    .brand-words b { font-size: 10px; }
    .brand-words span { font-size: 6.5px; }
    .review-meta { font-size: 8px; letter-spacing: 0.1em; }
    .review-actions .pill { padding: 10px 16px; }
    .pill { padding: 10px 14px; font-size: 10px; }
    .pill-dark { padding: 10px 15px; }
    .hero { padding: 26px 18px 0; }
    .rail { display: none; }
    .hero-visual { display: none; }
    .eyebrow { margin-bottom: 15px; font-size: 8px; }
    h1 { font-size: clamp(44px, 13vw, 66px); }
    .hero-actions { gap: 18px; margin-top: 22px; }
    .lede { max-width: 100%; font-size: 11px; }
    .hero-stat { margin-top: 16px; gap: 6px; }
    .hero-stat-left { margin-right: 12px; padding-right: 12px; }
    .big-num { font-size: clamp(32px, 8.4vw, 42px); }
    .big-label { font-size: 7.5px; letter-spacing: 0.09em; }
    .workspace { padding: 2px 8px 8px; }
    .workspace-label { padding: 0 10px 9px; font-size: 7.5px; }
    .workspace-grid { gap: 9px; }
    .editor-card { height: auto; min-height: 430px; border-radius: 22px; }
    .editor-scroll { overflow: visible; }
    .card-topline { padding: 12px 17px; font-size: 7.5px; gap: 10px; }
    .doc-extra { display: none; }
    #text-display { min-height: 320px; padding: 24px 19px 34px; font-size: 19px; line-height: 1.9; }
    .card-foot { padding: 11px 17px; font-size: 8px; flex-wrap: wrap; gap: 6px; }
    .card-foot .keys { display: none; }
    aside { padding: 18px; border-radius: 22px; }
    .segment-word { font-size: 32px; }
    .candidates li { font-size: 13px; }
    .aside-block .pill { padding: 9px 13px; }
    .footer-panel { padding: 27px 18px 16px; }
    .foot-top { grid-template-columns: 1fr; gap: 22px; padding-bottom: 20px; }
    .foot-top > div:first-child { grid-column: auto; }
    .foot-title { font-size: clamp(36px, 10.5vw, 50px); }
    .foot-legend { padding: 16px 0 18px; }
    .legend-list { gap: 8px; margin-top: 10px; }
    .legend-list li { font-size: 8px; padding: 4px 8px; }
    .foot-list { margin-top: 8px; }
    .foot-block-head { min-height: auto; }
    .foot-bottom { flex-wrap: wrap; gap: 8px 16px; font-size: 7px; }
    .foot-bottom .glyph { display: none; }
    .backlog-head { padding: 12px 16px; }
    .backlog-controls { gap: 9px; }
    .backlog-foot { padding: 11px 16px; gap: 10px; }
    .backlog-pager { gap: 10px; }
    .backlog-summary { font-size: 7.5px; letter-spacing: 0.08em; }
    .backlog-item {
      grid-template-columns: minmax(0, 1fr) 88px;
      padding: 12px 16px;
    }
    .backlog-num { display: none; }
    .backlog-open { font-size: 12px; }
    .backlog-figures { grid-column: 1; grid-row: 2; padding-top: 4px; gap: 8px; }
    .backlog-meta { font-size: 8px; }
    .backlog-status { grid-column: 2; grid-row: 1; }
    .backlog-actions { grid-column: 2; grid-row: 2; padding-top: 4px; }
  }

  @media (max-width: 360px) {
    .big-num { font-size: 27px; }
    .big-label { font-size: 6.6px; letter-spacing: 0.06em; }
    .hero-stat { gap: 5px; }
    .hero-stat-left { margin-right: 9px; padding-right: 9px; }
  }

  @media (prefers-reduced-motion: reduce) {
    html { scroll-behavior: auto; }
    *, *::before, *::after { transition-duration: 0.01ms !important; animation-duration: 0.01ms !important; }
    .backlog-reload.spinning svg { animation: none; }
  }
.session-modal { position: fixed; inset: 0; z-index: 1000; display: grid; place-items: center; background: rgba(16, 24, 32, 0.55); padding: 1rem; }
.session-card { width: min(440px, 100%); background: #fff; color: #212121; border-radius: 14px; padding: 1.5rem; box-shadow: 0 24px 70px rgba(0,0,0,.28); }
.session-card h2 { margin: 0 0 .5rem; font-size: 1.25rem; }
.session-card p { margin: 0 0 1.25rem; line-height: 1.45; color: #4d555d; }
.session-card .btn { margin-right: .5rem; }
</style>
