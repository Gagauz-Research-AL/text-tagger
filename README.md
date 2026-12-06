# text-tagger

## For humans

`text-tagger` is a focused human-review interface and a drop-in replacement for the Label Studio API surface used by the upstream ranker. It gives reviewers a fast way to inspect ranked sentences, edit or add tags, and approve or reject items. It runs as a small proxy with a built-in Vue UI and persists the queue in a local SQLite database.

Run the proxy and ranking service together:

```bash
docker compose up --build
```

Open <http://localhost:8080>. The first run builds the proxy image, pulls the ranker image, creates persistent volumes, and wires the two services together internally.

For local development:

```bash
BACKLOG_DB=./backlog.sqlite3 python3 server.py --host 127.0.0.1 --port 8080
```

Tests:

```bash
python3 -m unittest discover -v
node static/logic.test.js
```

---

## For LLM agents

### What this repository is

A dependency-light Python HTTP proxy and a static Vue 3 UI for reviewing sentence-level text-tagging tasks. It exposes the compatibility API subset needed by an upstream ranking service, stores tasks in a local SQLite backlog, and sends review decisions back upstream.

No frontend build step is required. `static/index.html` loads Vue and the shared UI logic directly.

### Components

| Path | Purpose |
| --- | --- |
| `server.py` | HTTP server, static file serving, upstream proxy, API implementation |
| `backlog.py` | SQLite persistence, idempotent imports, pagination, tags, status updates |
| `static/index.html` | Vue application and styling |
| `static/logic.js` | Pure edit/windowing/tag-formatting helpers |
| `static/logic.test.js` | Node test suite for `logic.js` |
| `tag_rules.json` | Configurable action-required tag types |
| `docker-compose.yml` | Proxy + ranker services, network, ports, volumes, healthchecks |
| `test_backlog.py` | Repository tests |
| `test_server.py` | HTTP/API/webhook tests |
| `test_mock_data.py` | Mock-data compatibility tests |
| `mock_data.py`, `tagger.py`, `cli.py` | Legacy/demo utilities, not used by the main UI |
| `integrate_with_ranker_server.md` | Historical integration notes |

### Persistence model

`SqliteBacklogRepository` uses schema version `2`. The database contains root
metadata plus one row per task; logical task objects keep the same shape as
before, with `data` and `predictions` stored as JSON text.

```sql
CREATE TABLE backlog_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    next_id INTEGER NOT NULL
);

CREATE TABLE tasks (
    id INTEGER PRIMARY KEY,
    source_key TEXT,
    data TEXT NOT NULL,
    predictions TEXT NOT NULL,
    status TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

The database also has a unique `source_key` index (excluding nulls) and a
`status` index. `schema_version` starts at `2`; `next_id` starts at `1` and is
the source of new task IDs.

Rules and invariants:

- IDs are proxy-assigned integers in arrival order.
- Imports are idempotent by `source_key`, derived from `file_name`, `page_nr`, and `sentence_index`.
- Duplicate source keys are skipped; existing task content and status are preserved.
- Tasks without those coordinates are accepted but cannot be deduplicated.
- Valid stored statuses: `queued`, `approved`, `skipped`.
- The UI labels “Rejected” and “Turkism” map to stored status `skipped`; Turkism is distinguished only in review logs by `status=turkism`.
- Tags are explicit metadata in `data.tags`; they are never inferred from prediction score.
- Tag offsets use `left_pos` inclusive and `right_pos` exclusive character offsets.
- Tags preserve `source_word`, the original pre-correction span, and `original`, the displayed span at review load, when applying candidates or editing text. `original` lets ranker-server detect operator edits; text-tagger does not interpret it as a tag-type conversion.
- Approval persists `corrected_text` locally; `raw_text` remains the original source. The UI and tag normalization prefer `corrected_text`, so reopened approved jobs keep corrected offsets aligned with the corrected text.
- Invalid and out-of-range tags are ignored during normalization; overlapping tags are preserved.
- New batches are appended in arrival order. Prediction score is displayed but does not reorder the backlog.
- Writes update individual task rows inside one transaction, using WAL mode, `synchronous=NORMAL`, and a process-local lock.

### Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `BACKLOG_DB` | `/app/backlog.sqlite3`; image sets `/data/backlog.sqlite3` | Backlog SQLite path |
| `PAGE_SIZE` | `5` | UI rows per page |
| `PRELOAD_PAGES` | `2` | Pages held in the client window |
| `TAG_RULES_FILE` | `tag_rules.json` next to `server.py` | Tag filtering config |
| `TAG_COLOR_CONFIG_FILE` | `tag_color_config.json` next to `server.py` | Ordered tag color and priority config |
| `RANKER_SERVER_URL` | `http://host.docker.internal:9090` | Upstream base URL; Compose sets `http://ranker-server:9090` |

`WINDOW_SIZE = PAGE_SIZE * PRELOAD_PAGES`.

`tag_rules.json` is required and is loaded at startup. It must contain both `action_required` and `drop_on_send`, each as a list of non-empty strings. The server exits if the file is missing, invalid, or either key is absent or malformed; there are no built-in fallbacks. `action_required` lists the case-insensitive tag types counted by “Tags left”. Only configured types count; all other tags, including future manually added types, are optional. An action tag fully covered by an auto-ranker tag is retained for legacy display but does not count as pending; newly dispatched ranker resolutions replace the source action group. The server exposes the action list as `action_required_tags` from `/api/ui-config`.

All stored tags are sent to the ranker on approval except types listed in `drop_on_send`. The shipped config drops `new-word`: it is stored, shown in the backlog/legend, and excluded from both `task.data.tags` and `annotation.tags` in the webhook. `new-word` marks words whose normalized lowercase form is absent from the approved-corpus dictionary; words already carrying any overlapping tag are not marked. Auto-ranker tags (`deromanised-auto-ranker`, `dehyphenised-auto-ranker`, `hyphenised-auto-ranker`), `deromanised-auto`, `proper-name-validated`, and `proper-term-validated` are informational and are not action-required, but they are still sent upstream. `deromanised-auto` is applied by ETL Stage 4 when a confirmed false-romanism bank hit replaces a word. Text-tagger does not convert tag types. It forwards each tag's current span plus its `original` displayed span, and ranker-server performs any edited-auto normalization before storing the manual corpus. Text-tagger's own backlog may still show the auto tag after approval.

`tag_color_config.json` is an ordered list of `{"tag": "...", "color": "#rrggbb"}` entries. Order is display priority: the first matching tag on a word supplies the translucent background, and the rest stack as 1px underlines in that order. Auto-ranker tags are first so a ranker correction owns the background; legacy retained source tags remain visible as underlines. `hyphenised-auto-ranker` uses `#0d9488`. `proper-name-validated` and `proper-term-validated` use softer informational colors than their source tags. `deromanised-auto` uses muted violet `#8a7fb0` and stays below action tags. `new-word` is last with muted amber-gray `#8c7a5b`, so action/manual tags own the word background. The server exposes the list as `tag_colors` from `/api/ui-config` and falls back to the built-in v2 palette when the file is missing or invalid. The Guide footer renders this list as an ordered color legend, then appends any known tag types missing from the config with their normal fallback colors.

The server binds to `127.0.0.1:8080` by default when run directly. The Docker image binds to `0.0.0.0:8080`.

### Docker Compose

`docker-compose.yml` starts both services on the `gagauz-net` bridge network:

- `text-tagger` — built from this repository, exposed on host port `8080`
- `ranker-server` — published `0.4-Alpha` image, internal port `9090`
- Named volumes: `text_tagger_data` for the backlog, `ranker_projects` for upstream project state

The ranker reaches the proxy internally at `http://text-tagger:8080`, and the proxy reaches the ranker at `http://ranker-server:9090`. Only the UI port is published to the host. The ranker image is not exposed publicly.

`docker compose up --build` preserves the named volume across image rebuilds and container recreation. Do **not** use `docker compose down -v` unless you intend to delete the backlog and ranker project state.

To reset both services and their stored data intentionally:

```bash
docker compose down -v
```

### Manual Docker run

If you build/run the image without Compose, mount a persistent volume at `/data` and keep `BACKLOG_DB=/data/backlog.sqlite3`:

```bash
docker build -t text-tagger .
docker run -d --name text-tagger-container \
  -p 8080:8080 \
  -v text-tagger-data:/data \
  -e BACKLOG_DB=/data/backlog.sqlite3 \
  text-tagger
```

Rebuilding the image and recreating the container with the same `text-tagger-data` volume preserves the backlog. Running `docker run` without the volume stores `/data` in an anonymous container volume that is not reused when the container is recreated. `RUN.bat` uses the named-volume form above.

A different Compose project name or working directory also creates a different named volume. Keep using the same directory/project name when rebuilding with Compose.

### HTTP API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Vue UI |
| `GET` | `/api/ui-config` | `page_size`, `preload_pages`, `window_size`, `tag_colors`, `action_required_tags` |
| `GET` | `/api/jobs?offset=&limit=` | Window of job summaries |
| `GET` | `/api/jobs?limit=0` | Metadata only: totals, pending position, latest ID |
| `GET` | `/api/job/<id>` | Full job text and explicit tags |
| `GET` | `/api/score/<id>` | Fresh prediction score from upstream; persisted when a prediction exists |
| `GET` | `/api/tag-types` | Unique tag types from all stored tasks |
| `GET` | `/api/tasks?project=1` | Upstream-compatible task list |
| `GET` | `/api/users/<id>` | Upstream-compatible user lookup |
| `POST` | `/api/projects/<id>/import` | Import tasks; also accepts `/tasks` |
| `POST` | `/api/job/<id>/tags` | Replace explicit tags for a job |
| `POST` | `/api/result` | Approve, persist final text/tags, send webhook |
| `POST` | `/api/unapprove` | Notify upstream and return approved job to `queued` |
| `POST` | `/api/reopen` | Return rejected job to `queued` |
| `POST` | `/api/skip` | Reject, mark Turkism, or skip a job after the upstream webhook succeeds |
| `POST` | `/api/next-batch` | Ask upstream for more sentences |
| `POST` | `/api/export` | Proxy the upstream manual-corpus export unchanged |
| `POST` | `/api/token/refresh` | Static token-refresh stub |

`/api/jobs` without parameters returns all jobs for compatibility. Explicit `limit` values are capped at `WINDOW_SIZE`. `limit=0` is the cheap polling mode used by the UI. Each job summary includes `tag_count`, ordered unique `tag_types`, and `action_tag_count`; the UI unions pending `tag_types` for the batch-wide hero type count.

### UI behavior

- The UI fetches `/api/ui-config` before loading jobs.
- Only the configured window is resident; navigation reports the full upstream page count.
- Jumping outside the loaded window replaces it. Locally edited, unapproved items are carried forward and pinned first.
- Reload opens the first pending item.
- The reload glyph in the backlog header explicitly calls `POST /api/next-batch`, then refreshes the window. It is disabled while a request or window load is in flight, and locally edited items are preserved.
- The `Export` button calls `/api/export`, which passes the ranker's export body, content type, filename, and count through unchanged. The browser download name comes from the upstream `Content-Disposition` header; text-tagger does not define the export format or name.
- The UI polls `/api/jobs?limit=0` every five seconds for new batches. When new items or totals arrive, it refreshes the resident window while preserving the active item and any unsaved edits.
- Selecting an item refreshes its displayed score through `/api/score/<id>`. The refreshed score replaces `predictions[0].score` in the local backlog, so it survives reloads; tasks without a prediction keep only the in-memory display value.
- Selecting text opens the manual tag toolbar. Available types come from `/api/tag-types` (all stored tasks); custom types are available immediately and persist after reload.
- Clicking a tag pre-fills “Retype or split” with that tag's current text and moves focus to the input. Identical spans resolve through `tag_color_config.json` priority; internal caret changes and clearing the selection only clear the box, so operator input is replaced only by an explicit tag click.
- The Segment panel lists every tag on the selected exact span as a label, ordered by `tag_color_config.json` priority. Each label dot uses that tag's configured color; the first label is the same tag used for the word background.
- `tags left` is the sum of `action_tag_count` values for resident pending jobs; per-item and document tag totals remain unchanged.
- “Tag types under review” unions `tag_types` across resident pending jobs, so it stays batch-scoped and does not change when a different sentence is opened.
- Approve, Reject, Turkism, and Skip are disabled while their request is in flight. Reject and Turkism are available for queued, reviewing, and approved items; skipped items must be reopened first.
- A failed upstream webhook leaves the local status and edits unchanged. The existing toast reports the HTTP status and upstream detail so the action can be retried.
- Approving the final resident item loads the next window automatically. If no work remains, `/api/next-batch` is requested.

### Review logging

Text-tagger writes one line for each new imported task, each status transition,
and each action failure:

```text
Importing... [status=imported; job_id=7; file='doc.pdf'; relative_path='nested'; page=0; sentence=12; text='Ana Sözü bir cümle...']
Submitting... [status=approved; job_id=7; file='doc.pdf'; relative_path='nested'; page=0; sentence=12; text='Ana Sözü bir cümle...']
Submitting... [status=rejected; job_id=7; file='doc.pdf'; relative_path='nested'; page=0; sentence=12; text='Ana Sözü bir cümle...']
Submitting... [status=turkism; job_id=7; file='doc.pdf'; relative_path='nested'; page=0; sentence=12; text='Ana Sözü bir cümle...']
Skipping... [status=skipped; job_id=7; file='doc.pdf'; relative_path='nested'; page=0; sentence=12; text='Ana Sözü bir cümle...']
Submitting... [status=failed; job_id=7; file='doc.pdf'; relative_path='nested'; page=0; sentence=12; text='Ana Sözü bir cümle...'; reason='ranker webhook failed: 500']
```

Actions are `Importing...`, `Submitting...`, `Unapproving...`, `Skipping...`,
and `Reopening...`; the corresponding status values are `imported`, `approved`,
`rejected`, `unapproved`, `skipped`, and `reopened`.
Reject is logged as `Submitting... [status=rejected]`; Skip is logged as
`Skipping... [status=skipped]`. Both persist as the internal status `skipped`
only after the upstream webhook returns 2xx; a NACK leaves the previous status
unchanged.
Action failures are logged with `status=failed` and a `reason` field, including
missing jobs, invalid approval requests, and failed upstream webhook calls.
The text preview is capped at 20 characters with `...` appended only when it is
longer. Logs use the existing container logger; no sentence tags, credentials, or
secrets are logged.

### Upstream integration

The upstream service is expected to be reachable at `RANKER_SERVER_URL` and expose:

- Task import into this proxy.
- `POST /predict` for score refresh.
- `POST /webhook` for approval/rejection updates.
- `POST /push` for fetching one configured batch of sentences.
- `POST /1/export` for the project-scoped manual corpus export; text-tagger forwards the raw response body and headers unchanged for browser download.

At startup, the proxy binds and starts serving before making one `POST /setup`
call. It does not retry setup or request a separate first batch.

Basic payloads sent upstream:

- Approval: curated final text plus all `task.data.tags` and `annotation.tags`, including `source_word`. The proxy stores that final text locally as `corrected_text` while leaving `raw_text` unchanged.
- Rejection: `status` choice `Rejected`, without tags.
- Turkism: `status` choice `Turkism` with a full-span `turkism` tag on both `task.data.tags` and `annotation.tags`; the tag covers the entire `raw_text` and carries `source_word`.
- Unapprove: `ANNOTATION_DELETED` with task coordinates so upstream can delete learned transitions.
- Score refresh: `POST /predict` with `tasks[].data.raw_text`.
- Batch request: one `POST /push` call with `{"project": "1"}`. The ranker dispatches its configured `batch_size` and returns `count`. If the ranker missed startup setup, its `/push` handler initializes the project from this ID automatically.

The proxy does not require the upstream service to understand tag metadata. Unsupported fields may be ignored upstream.

### Development guidance

- Preserve import idempotency and FIFO append order.
- Keep upstream-facing request/response shapes compatible with the existing tests.
- Do not infer tags from scores.
- Preserve `source_word` through storage, edits, candidate application, and webhooks.
- Run both test suites after changes:
  ```bash
  python3 -m unittest discover -v
  node static/logic.test.js
  ```
- There is no frontend build step; edit `static/index.html` and `static/logic.js` directly.

### Known limitations

- No authentication or authorization; intended for a trusted network.
- Fixed project ID `1`.
- Single SQLite store; not designed for multiple proxy instances sharing a backlog.
- Polling is fixed at five seconds.
- The token-refresh endpoint returns a placeholder value.
