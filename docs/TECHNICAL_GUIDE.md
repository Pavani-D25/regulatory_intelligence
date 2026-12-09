# RegTrack — Technical Guide

How every part of RegTrack works, at code and command level, and how to find and fix what goes wrong.
Read section 1 once; after that, go straight to the process you are working on, or to section 11
(**Troubleshooting**) when something is broken.

All commands run from the project folder with the project's Python:

| Windows (PowerShell) | Linux / macOS |
|---|---|
| `.venv\Scripts\python -m regtrack.cli <command>` | `.venv/bin/python -m regtrack.cli <command>` |

Below, `regtrack <command>` is short for that.

---

## 1. The big picture

```
 Source websites ──► 1. COLLECT (crawl) ──► data/raw/  (original files, write-once)
 (MoRTH, ARAI,          regtrack/sources/*        + documents row, stage = downloaded
  e-Gazette, India Code,
  TISI, WTO ePing, JPJ/DOE)
                                   │
                                   ▼
                       2. PROCESS (pipeline)  regtrack/pipeline/*
          downloaded → text → classified → parsed → linked → chunked → done
          (read text, OCR scans, identify, split, extract details, link, cut into clauses, search vectors)
                                   │
                                   ▼
                       PostgreSQL database "regtrack"  (regulations, requirements, clauses, ...)
                                   │
              ┌────────────────────┴───────────────────┐
              ▼                                        ▼
   3. AUTO-SYNC (scheduler)                  5. API (FastAPI, port 8000)  regtrack/api/*
   runs 1 + 2 on a timetable                          │
   regtrack/scheduler.py                              ▼
                                            6. PORTAL (React, port 4173)  dashboard/
                                                      │
   4. AI: Qwen + embeddings in LM Studio              ▼
   (used by 2 and by Ask AI; optional)       browser / ngrok link
```

**Six processes**, each a separate program:

| # | Process | Command | Port / output | Log |
|---|---|---|---|---|
| — | Database | `regtrack db start` (laptop) or Docker (`deploy/docker-compose.db.yml`) | 5432 | `data/pglog/postgres.log` |
| 1+2 | Collect + process, once | `regtrack crawl --country all` | — | console |
| 3 | Auto-sync (collect + process on a timetable) | `regtrack schedule` | — | `data/logs/scheduler.log` |
| 5 | API | `regtrack api` | 8000 | `data/logs/api.log` |
| 6 | Portal | `npx vite preview --port 4173` (in `dashboard/`) | 4173 | `data/logs/portal.log` |
| — | Public link (laptop only) | `ngrok http --url=<domain> 4173` | — | ngrok window |

`start.ps1` (Windows) / `start.sh` (Linux, macOS) do it all: start the database, run `migrate`, check OCR
(`ocr-check`), build the portal, start the API, the auto-sync and the portal.

**One rule explains most problems:** downloading (1) and processing (2) are separate. A file in `data/raw` is
only *downloaded*; the dashboard shows a regulation only after processing has taken it **past the `extract`
stage** (that stage sets its vehicle categories, and the library lists only L1/L2/M1/N1 regulations).

---

## 2. Configuration (`.env`)

Read by `regtrack/config.py` (`get_settings()`). Never commit `.env`; `.env.example` lists every setting.

| Setting | What it controls | If wrong |
|---|---|---|
| `DATABASE_URL` | the database (`postgresql+psycopg://user:pass@host:5432/regtrack`) | nothing starts; `regtrack check` fails on "database" |
| `STORAGE_DIR` | folder of the original files (`<sha[:2]>/<sha256>.<ext>`) | files saved elsewhere / not found ("the original file is not on this machine") |
| `TEXT_DIR` | page text store (default: `text` next to `STORAGE_DIR`) | text re-read, or "no page store" |
| `IMPORT_DIR` | hand-saved documents: `<IMPORT_DIR>/TH/...`, `<IMPORT_DIR>/MY/...` | hand-saved files never collected |
| `REGTRACK_COUNTRY` | the country a process works on (IN, TH, MY); the scheduler sets it per country | a command processes the wrong country's files |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | Qwen in LM Studio (OpenAI-style API) | AI work waits ("llm_pending"); Ask AI answers with clause search |
| `LLM_WORKERS` | documents sent to Qwen at once (1 for LM Studio on a laptop) | timeouts if higher than the server can serve |
| `EMBED_MODEL`, `EMBED_DIM` | search-vector model and size (`nomic-embed-text`, **768**) | search by meaning breaks; must match `vector(768)` in the database |
| `EMBED_SCOPE` | `all` or `priority` (only current, in-scope clauses get vectors) | more or fewer clauses searchable by meaning |
| `OCR_ENGINES` | OCR order, default `tesseract,qwen_vision` (add `,windows_ocr` to use Windows OCR) | scans unread if no listed engine is installed |
| `TESSERACT_CMD`, `TESSDATA_PREFIX` | Tesseract program and language data, when not on the PATH | `regtrack ocr-check` shows NONE |
| `PG_BIN`, `PG_DATA` | laptop's own PostgreSQL programs and data folder (`regtrack db start`) | `db start` fails |
| `STORAGE_BACKEND`, `S3_*` | `local` (folder) or `s3` (MinIO/S3) for the originals | files not found |
| `AUTH_REQUIRED` | sign-in required for the portal (default on) | everyone is admin if off |

`regtrack check` tests database, pgvector, LLM, structured output, embedding size and OCR in one go.

---

## 3. Process 1 — Collect (crawl)

**What it does:** asks each source for its list of documents, downloads the **new** ones, stores them
write-once, and records what it saw.

**Code**

| File | Role |
|---|---|
| `regtrack/scheduler.py` → `CRAWLERS_BY_COUNTRY` | which crawler module serves which source code, per country |
| `regtrack/sources/morth.py` | MoRTH JSON API (gazette notifications, orders, guidelines) |
| `regtrack/sources/arai.py` | ARAI AIS standards list |
| `regtrack/sources/egazette.py` | e-Gazette of India (browser, Playwright) |
| `regtrack/sources/indiacode.py` | India Code (CMVR) |
| `regtrack/sources/thailand_tisi.py` | Thailand TISI mandatory standards |
| `regtrack/sources/wto_eping.py` | WTO ePing notifications (Thailand, Malaysia) |
| `regtrack/sources/malaysia.py` | JPJ / DOE pages and files |
| `regtrack/sources/local_import.py` | hand-saved files in `IMPORT_DIR` (`TH_LOCAL`, `MY_LOCAL`) |
| `regtrack/sources/common.py` | shared: `start_run` / `finish_run` (ingestion_runs), `record_listing`, `store_document`, `mark_gone` |
| `regtrack/sources/http.py` | polite HTTP: 1–2 s between requests per site, retries with back-off on 429/5xx, User-Agent `RegTrackIndia/0.1 (research)` |
| `regtrack/storage.py` | `put_bytes` / `put_file`: sha256 name, write-once (an existing file is never overwritten) |

**Writes**

| Where | What |
|---|---|
| `data/raw/<sha[:2]>/<sha256>.<ext>` | the original file (never changed or deleted) |
| `documents` | one row per stored file, `stage = 'downloaded'` |
| `raw_ingestion_records` | every item the crawler saw (title, link, date, raw data); `gone_at` when it disappears |
| `ingestion_runs` | one row per crawl: status `success / warning / failed`, items seen, new files, error |
| `sources.last_synced_at` | when the source was last checked |

**Commands**

```
regtrack crawl                      # this process's country (REGTRACK_COUNTRY), all its sources, then processing
regtrack crawl --country all        # every country
regtrack crawl --country TH         # one country
regtrack crawl MORTH_API            # one source
regtrack crawl --country IN --no-process   # download only, no processing
regtrack check-sources              # can this machine reach every country's sources?
```

**The portal's Sync button** (Admin, `POST /portal/admin/sync`, `regtrack/api/portal.py` `run_sync`) does the
same as `crawl`, but **in a background thread inside the API process**: crawl each source
(`scheduler.run_all` / `run_source`), then one processing run (`scheduler.run_pipeline_locked`). For a country
other than the API's own, processing runs in a child process (`regtrack run --country XX`).
→ If the API window is closed or the API restarts during a Sync, the work stops. Nothing is lost: files keep
their stage and the next `regtrack run` (or the auto-sync) continues from there.

**Sources that cannot be collected automatically:** Thailand's Department of Land Transport (refuses
connections from outside Thailand) and Royal Gazette (captcha), Malaysia's e-Federal Gazette. Save such
documents by hand into `IMPORT_DIR/TH` or `IMPORT_DIR/MY`; the next crawl of `TH_LOCAL` / `MY_LOCAL` picks them up.

**See what happened**

```sql
SELECT s.code, i.started_at, i.status, i.documents_found AS seen, i.changes_found AS new, i.error_message
FROM ingestion_runs i JOIN sources s ON s.id = i.source_id
ORDER BY i.started_at DESC LIMIT 20;
```

---

## 4. Process 2 — Process (the pipeline)

**What it does:** moves every stored file through the stages below. Each file's current stage is in
`documents.stage`, so a stopped run simply continues next time (resumable). Each file and stage runs in its own
transaction: one bad file records `documents.stage_error` and the run carries on.

**Code:** `regtrack/pipeline/runner.py` → `run_pipeline()` runs the stages in order over all pending files of
the **current country** (other countries' files are left alone), then `post_run()`.

```
regtrack run                         # all stages, this process's country
regtrack run --country all           # every country
regtrack run --country TH            # one country
regtrack run --stage extract         # one stage (repeatable: --stage text --stage classify)
regtrack run --limit 50              # at most 50 files per stage (testing)
```

### The stages

| Stage (from → to) | Function | What it does | Rules / AI |
|---|---|---|---|
| **text** (downloaded → text) | `pipeline/stages.py` `stage_text` → `pipeline/text.py` `extract`, `read_pdf`, `read_docx`, `read_html` … | Reads the words: PDF via **PyMuPDF** (`page.get_text()`), Word from its XML, web pages without tags. A PDF page with < 100 characters is a **scan** → OCR (`pipeline/ocr.py`). Checks each page's language (English / Hindi / Kruti Dev legacy Hindi / Thai), fixes Thai letter codes, saves the page text to `TEXT_DIR/<sha[:2]>/<sha>.jsonl`. Fills `page_count`, `text_layer`, `scanned_pages`, `ocr_engine`, `language_mix`. | rules (+ OCR) |
| **classify + split** (text → classified) | `stages.py` `stage_classify` → `pipeline/analysis.py` `identify`, `pipeline/classify.py`, `pipeline/identity.py`, `pipeline/patterns.py`, `pipeline/split.py` | Finds the identity **in the document text** (never the website title): G.S.R./S.O. number + year (`GSR-1010(E)-2026`), AIS number/revision/amendment, TIS number, WTO symbol; draft or final; the kind of document (`doc_class`); off-topic or not. A PDF holding several notifications is **split** by page ranges. Creates the `regulations` row(s) and `document_parts` (which pages belong to which regulation). Scans wait here until OCR has read them (`ready_for_classify`). | rules only |
| **extract** (classified → parsed) | `pipeline/extract.py` `stage_extract` → `extract_document` | Fills the document type's form (`regtrack/models/data.py`, e.g. `NotificationData`: number, date, title, categories, provisions, dates requirements apply from, standards, drafts and notifications it amends). **Rules first; Qwen** (`llm_extract`) for what rules cannot read. Sets **vehicle categories and `in_scope`** → from here on the regulation can appear on the dashboard. Thailand (`pipeline/thai.py`) and Malaysia (`pipeline/malaysia.py`) have their own rule readers. If Qwen is unreachable: `extraction.llm_pending = true`, rule values kept. Every value is validated (`regtrack/validators.py`); a failed check keeps the value and writes a `quality_flags` row. | rules + AI |
| **link** (parsed → linked) | `pipeline/link.py` `stage_link` → `pipeline/mandates.py`, `pipeline/country_mandates.py` | Relations between regulations (amends, supersedes, final of a draft → `regulation_relations`); **requirements** with their dates (`compliance_requirements` + `requirement_versions`; a change closes the old version and adds a new one, never overwrites); version families (`family_key`, exactly one `is_current` per family). Notifications are replayed in date order. | rules |
| **chunk** (linked → chunked) | `pipeline/chunk.py` `stage_chunk` | Cuts the English (Thai, Malay) text into clauses at clause numbers / annex headings → `document_chunks`. Boilerplate (committee lists, gazette mastheads) kept but flagged `is_boilerplate`. Hindi is never chunked. | rules |
| **embed** (chunked → done) | `chunk.py` `embed_pending`, `advance_embedded` | Search vectors for each clause from the embedding model in LM Studio (`llm.embed`). Without LM Studio the clauses stay keyword-searchable and get vectors later. | AI (embeddings) |

`documents.stage` can also be **`failed`** (unreadable file; see `stage_error`).

### After the stages: `post_run()`

| Step | Code | What |
|---|---|---|
| resolve references | `link.resolve_refs` | links to regulations that arrived later |
| regulation fields + **Impact** | SQL function `refresh_regulation_fields(country)` (migrations 0010, 0022, 0023) | doc type, legal force, rule-based impact (`impact_level`, `impact_basis = 'rules'`) |
| chunk filters | `chunk.sync_chunk_filters` | copies scope / current / type onto the clauses (search filters) |
| quality flags | `pipeline/resolve.py` `resolve_all` | closes flags the evidence now settles |
| **AI catch-up** | `extract.enrich_pending` (≤ 200 per run) | Qwen reads documents left `llm_pending` while it was offline |
| Thai translations | `pipeline/translate.py` `translate_pending` | English titles for Thai standards without one (labelled "machine translation") |
| change events | `pipeline/events.py` `emit_events` | `regulation_changes` (with a one-line summary; Qwen if online, else a template) |
| alerts | `pipeline/alerts.py` | alert rules reacting to the changes |

**Status** (Action Required / Under Review / Impact Analysis / Tracked) is not stored: the API computes it on
every request (`regtrack/api/portal.py` `classify_row`). The full rules are in
`docs/RegTrack_Impact_and_Status.pdf`.

**See where files are**

```sql
SELECT stage, count(*) FROM documents GROUP BY stage ORDER BY 2 DESC;

-- per country
SELECT r.code AS country, d.stage, count(*) FROM documents d JOIN regions r ON r.id = d.region_id
GROUP BY 1, 2 ORDER BY 1, 3 DESC;

-- files that failed, and why
SELECT id, file_name, stage, stage_error FROM documents WHERE stage_error IS NOT NULL ORDER BY id DESC LIMIT 20;
```

---

## 5. Process 3 — Auto-sync (the scheduler)

**What it does:** runs Collect + Process on a timetable, for every country, with no one watching.

**Code:** `regtrack/scheduler.py`, timetable rules in `regtrack/schedule.py`.

- `regtrack schedule` (= `--country all`) starts `main_all()`: **one child process per country**
  (`regtrack schedule --country IN` / `TH` / `MY`), restarted if it stops (back-off up to 10 min).
- Each country process (`main()`) holds a **database lock** (`pg_try_advisory_lock(774300 + n)`), so however many
  schedulers are started, each country runs once (a second one exits with code 3).
- Jobs inside each country process (APScheduler, time zone Asia/Kolkata):

| Job | When | What |
|---|---|---|
| one per source (`_scheduled_run`) | the source's schedule (Admin › Scraping schedule; default every 6 h, India now hourly) | crawl that source + processing |
| `sync_jobs` | every 2 min | re-reads the schedules (a change in Admin applies without restart) |
| `_catch_up` | every hour | processing run (finishes files left behind, AI catch-up) |
| `_reports` | every 15 min | scheduled reports that are due (`workspace.run_due_schedules`) |
| `heartbeat` | every 5 min | writes `app_settings.scheduler_heartbeat_<CC>` (the portal's "Auto-sync running") |

- A job missed by more than **1 hour** (e.g. the laptop was asleep) is skipped until its next turn.
- Admin switch "auto_sync" off → scheduled crawls are skipped (manual Sync still works).

**Check it**

```
http://<server>:8000/health        → "auto_sync": {"IN": {"running": true, "last_heartbeat": ...}, ...}
```
```sql
SELECT key, value FROM app_settings WHERE key LIKE 'scheduler_heartbeat%';
```
Log: `data/logs/scheduler.log` (lines tagged `[IN]`, `[TH]`, `[MY]`). On Windows some lines are written as
UTF-16; search them with a tool that ignores the 0x00 bytes.

---

## 6. Process 4 — AI (Qwen and embeddings)

**Code:** `regtrack/llm.py`. Every call: `ChatOpenAI(base_url=LLM_BASE_URL, model=LLM_MODEL, api_key=LLM_API_KEY,
temperature=0).with_structured_output(Model, method="json_schema")` (`llm.structured`); vision:
`structured_with_image`; embeddings: `llm.embed`. `llm.reachable()` checks `GET /models` (cached 2 min).

| Use | Code | If offline |
|---|---|---|
| reading regulations | `extract.llm_extract`, `enrich_pending` | `llm_pending`, rule values kept, retried every run |
| quality double-check (1 in 10) | `extract.double_check` | skipped |
| change summaries | `events.summarise` | template sentence |
| Ask AI answers | `api/portal.py` `_answer` | best-matching clauses listed |
| OCR of hard scans | `ocr.qwen_ocr` | Tesseract only |
| Thai translations | `translate.translate_pending` | Thai title shown, retried |
| search vectors | `chunk.embed_pending`, `search.search` | keyword search only |

**Never fails a run:** an unreachable LLM leaves work waiting (CLAUDE.md rule 8).

```
regtrack check                      # LLM reachable, structured output, embedding size
regtrack llm-smoke --n 5 --dry-run  # Qwen on 5 documents, writes nothing
```
```sql
SELECT count(*) FILTER (WHERE (extraction->>'llm_pending')::boolean) AS waiting_for_ai,
       count(*) FILTER (WHERE extraction ? 'llm_error') AS last_try_failed
FROM regulations;
```

---

## 7. Process 5 — The API

**Code:** `regtrack/api/app.py` (FastAPI app, health, documents, files, search, sign-in) + routers:
`api/portal.py` (dashboard, library, regulation detail, Ask AI, reports, admin, Sync),
`api/workspace.py` (teams, users, chat history, report schedules), `api/ocrdemo.py` (OCR Demo).
Database names are mapped in one place: `api/sql.py` (and `pipeline/repo.py` for the pipeline).

**Sign-in** (`regtrack/auth.py`): a cookie per session; roles `viewer` (read), `editor` (change), `admin`
(Admin pages, Sync, users). Public without sign-in: `/health`, `/auth/login`. **5 failed sign-ins in 15 minutes
lock that email for the rest of the 15 minutes** (in memory: an API restart clears it).

```
regtrack api                         # http://127.0.0.1:8000 ; API docs at /docs
regtrack user add someone@company.com --name "Name" --role admin   # asks for the password
regtrack user passwd someone@company.com
regtrack user list
```

**Errors:** `401` not signed in · `403` role too low · `500` a bug → the traceback is in `data/logs/api.log`.

---

## 8. Process 6 — The portal (web pages)

**Code:** `dashboard/` (React + Vite). `src/main.jsx` (routes), `src/api.js` (every API call; adds the selected
country / year / powertrain to each request), `src/portal/PortalLayout.jsx` (menu, header, regulation panel),
`src/portal/pages/*.jsx` (one file per page: Dashboard, Regulations, AskAI, ChatHistory, Reports, Admin,
OcrDemo …), `src/portal/portal.css` (styles).

```
cd dashboard
npm install                                   # once
$env:VITE_API_URL='/api'; npm run build       # Windows  (Linux: VITE_API_URL=/api npm run build)
npx vite preview --port 4173 --strictPort --host 127.0.0.1
```
`vite.config.js` forwards `/api/*` to the API on 8000, so one address (and one ngrok tunnel) serves both.
**After a code change the portal must be rebuilt**, and browsers keep the old version until **Ctrl + F5**.

---

## 9. The database

PostgreSQL 16 + pgvector. Laptop: `regtrack db start|stop|status` (files in `PG_DATA`). Server: installed
PostgreSQL or `deploy/docker-compose.db.yml`.

**Main tables**

| Table | Holds | Written by |
|---|---|---|
| `sources` | each source, its schedule (`config.schedule`) | migrations, Admin › Scraping schedule |
| `ingestion_runs`, `raw_ingestion_records` | crawl history, items seen | Collect |
| `documents` | one row per stored file + **`stage`** | Collect, every pipeline stage |
| `regulations` | the regulations (identity, title, dates, scope, impact, `data`, `extraction`) | classify, extract, link, post_run |
| `document_parts` | which pages of which file are which regulation | classify |
| `regulation_relations` | amends / supersedes / finalises | link |
| `compliance_requirements`, `requirement_versions` | requirements and their dated versions | link |
| `document_chunks` | clauses + search vectors | chunk, embed |
| `regulation_changes`, `quality_flags` | detected changes, failed checks | post_run, every stage |
| `assistant_*` | Ask AI chats | API |
| `users`, `teams`, `app_settings`, `reports`, `report_schedules` | portal | API, scheduler |

**Migrations** (`regtrack/migrate.py`): `db/migrations/NNNN_*.sql` and `db/seeds/*.sql`, applied in number
order by `regtrack migrate`; each applied file is recorded in `schema_migrations` with its sha256. Safe to run
any time (applies only what is new). **Never edit a migration that has been applied** — the change is reported
and ignored; write a new numbered file instead.

```sql
SELECT name, applied_at FROM schema_migrations ORDER BY name DESC LIMIT 5;
```

**Copies:** `regtrack snapshot-export [--with-files]` → `data/snapshots/` ; `regtrack snapshot-import FILE --yes`
**replaces** the database. Other databases on the laptop (`regtrack_test` for the tests, old `regtrack_dev`,
`regtrack_rehearsal`, `regtrack_th_validate`) are not used by the app.

---

## 10. Folders

| Folder | Contents | Back up? |
|---|---|---|
| `data/raw/` (`STORAGE_DIR`) | original files, write-once | **yes** |
| `data/text/` (`TEXT_DIR`) | page text (rebuilt by the text stage if lost) | optional |
| `data/import/TH`, `MY` (`IMPORT_DIR`) | hand-saved documents | yes |
| `data/logs/` | `api.log`, `scheduler.log`, `portal.log` | — |
| `data/reports/` | scheduled report files | optional |
| `data/snapshots/` | database copies | — |
| `data/tmp/ocr_demo/` | OCR Demo uploads (deleted after a day) | no |
| `data/pg/` (`PG_DATA`, laptop) | the database files | via `snapshot-export` |

---

## 11. Troubleshooting

Start with these three; they answer most questions:

```
regtrack check            # database, pgvector, AI, embeddings, OCR
regtrack ocr-check        # OCR engine per country
http://<server>:8000/health   # documents, auto-sync per country, OCR per country (no sign-in)
```

### Files are in `data/raw` but the dashboard does not show them
**Cause:** downloaded but not processed past `extract` (section 1).
1. `SELECT stage, count(*) FROM documents GROUP BY stage;`
2. Many at **`downloaded`** → processing never ran or was stopped (Sync interrupted by an API restart, auto-sync
   not running). Fix: `regtrack run --country all`.
3. Many at **`text`** with `text_layer = false` → scans waiting for OCR. Fix: install Tesseract (`ocr-check`),
   then `regtrack run --country all`.
4. Rows with `stage_error` → read the error (query in section 4); `data/logs/` has the traceback.
5. All at `parsed` or later but still not listed → the regulations are not for L1/L2/M1/N1 (`in_scope = false`),
   superseded, reference documents, or hidden by a header filter (year / powertrain) — clear the filters.

### The dashboard numbers do not change
1. `/health` → `auto_sync.<CC>.running` false → start `regtrack schedule` (and keep it running).
2. Last crawls: query in section 3. All `success` with `new = 0` → the sources published nothing new.
3. Laptop asleep → jobs missed (scheduler.log shows a gap, then "Run time of job … was missed by").

### Thailand / Malaysia missing (or a new feature missing) on a server
The server runs old code or has not run `migrate`. `git pull`, `regtrack migrate`, then
`regtrack crawl --country TH` and `--country MY`, restart the API, keep `regtrack schedule` running.
`/health` without `"auto_sync"` / `"ocr"` = code older than December 2026.

### Sync button does nothing / seems stuck
Only one Sync runs at a time (it says so). Progress is in the Admin page; errors per source in
`ingestion_runs.error_message`. A Sync dies with the API process: restarting the API stops it (files keep their
stage; `regtrack run` continues).

### A source fails (`failed` / `warning` in ingestion_runs)
`TimeoutError` / `ConnectTimeout` → the government site is slow or down; it is retried on the next schedule.
`regtrack check-sources` shows whether this machine can reach each site at all (some sites block foreign IPs).

### Scanned PDFs are not readable / not searchable
`regtrack ocr-check` → `NONE` → install Tesseract with eng, tha, msa (README "OCR"). Low-quality pages get a
`low_ocr_confidence` flag. Try a page live in the portal's **Tools › OCR Demo**.

### AI is offline (Ask AI lists clauses; "waiting for AI" grows)
LM Studio or its ngrok address is down. `regtrack check` shows the LLM line; `curl <LLM_BASE_URL>/models`.
If ngrok gave a new address, update `LLM_BASE_URL` and restart the API and the auto-sync. Nothing is lost:
waiting work is done on the next run once it answers.

### Cannot sign in / "Too many failed attempts"
5 failures in 15 min lock that email for 15 min (restarting the API clears it). Reset a password:
`regtrack user passwd <email>`.

### The API does not start
`data/logs/api.log`. Usually the database is down (`regtrack db status` / `db start`, or the Docker container)
or `DATABASE_URL` is wrong. Port 8000 already used → another API is running.

### `migrate` fails
It stops at the failing file and keeps everything before it; the error names the file. Restore from the backup
(`pg_restore`) if needed. "changed after it was applied" → someone edited an applied migration: revert the edit
and add a new migration.

### Wrong Impact / Status for a regulation
Rules: `docs/RegTrack_Impact_and_Status.pdf`. Check the facts the rule used:
```sql
SELECT external_code, title, in_scope, legal_status, published_date, effective_date, nature, impact_level, impact_basis
FROM regulations WHERE external_code = 'GSR-1010(E)-2026';
```
A team member can set the Status on the regulation's panel (it wins over the rules).

---

## 12. Where to change things

| To change | Where | Then |
|---|---|---|
| a source's timetable | Admin › Scraping schedule (`PUT /portal/admin/schedule`) | applies within 2 min |
| add a source | crawler in `regtrack/sources/`, entry in `scheduler.CRAWLERS_BY_COUNTRY`, `sources` row in a **new migration** | `migrate`, restart auto-sync |
| vehicle categories in scope | `regtrack/models/enums.py` (`in_scope_categories`) | `regtrack run` |
| identity patterns (G.S.R., AIS …) | `regtrack/pipeline/patterns.py`, `identity.py` | `regtrack run` (new files) |
| technical vs administrative words | `regtrack/pipeline/classify.py` `nature_of` | — |
| Impact rule | **new migration** redefining `refresh_regulation_fields`, and `api/portal.py` `classify_row` (mirror) | `migrate`, `regtrack run` |
| Status rule | `api/portal.py` `classify_row` | restart API |
| a document type's fields | `regtrack/models/data.py` (Pydantic model) | `regtrack schemas` |
| Qwen prompts | `pipeline/extract.py` (`SYSTEM`, `llm_text`), Ask AI: `api/portal.py` `_answer` | — |
| OCR order | `OCR_ENGINES` in `.env` | restart auto-sync and API |
| database structure | a **new** file `db/migrations/NNNN_name.sql` (never edit applied ones) | `migrate` |
| a page of the portal | `dashboard/src/portal/pages/<Page>.jsx`, styles `portal.css` | `npm run build`, Ctrl + F5 |

**Before committing:** `.venv\Scripts\python -m ruff check regtrack tests` and
`.venv\Scripts\python -m pytest -q` (the database tests use the throw-away `regtrack_test` database).

---

## 13. Diagnostic queries

```sql
-- where the files are
SELECT stage, count(*) FROM documents GROUP BY stage ORDER BY 2 DESC;
-- last crawls
SELECT s.code, i.started_at, i.status, i.changes_found AS new, i.error_message
FROM ingestion_runs i JOIN sources s ON s.id = i.source_id ORDER BY i.started_at DESC LIMIT 20;
-- failed files
SELECT id, file_name, stage, stage_error FROM documents WHERE stage_error IS NOT NULL ORDER BY id DESC LIMIT 20;
-- regulations per country, listed (in scope) or not
SELECT r.code, g.in_scope, count(*) FROM regulations g JOIN regions r ON r.id = g.region_id GROUP BY 1, 2 ORDER BY 1, 2;
-- waiting for the AI
SELECT count(*) FROM regulations WHERE (extraction->>'llm_pending')::boolean;
-- open quality flags by type
SELECT rule, count(*) FROM quality_flags WHERE resolved_at IS NULL GROUP BY 1 ORDER BY 2 DESC;
-- auto-sync heartbeats
SELECT key, value FROM app_settings WHERE key LIKE 'scheduler_heartbeat%';
-- applied migrations
SELECT name, applied_at FROM schema_migrations ORDER BY name DESC LIMIT 5;
```

Run them with `psql -U regtrack -d regtrack` (laptop: `D:\pgsql\Library\bin\psql.exe`), or any database tool
connected with the `DATABASE_URL` values.
