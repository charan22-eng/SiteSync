# Architecture and integration

```text
CSV / XLSX / structured diary       Prose or scan         Time agent
             |                           |                     |
             +-----------------> validated observation <-----+
                                          |
P6 XER / MS Project XML / baseline ------> ranked L5/L6 links
                                          |
                           eligible auto-apply or planner decision
                                          |
                              SQLite transaction with audit
                                          |
                      local schedule / actuals CSV / event feed
                                          |
                            searchable execution archive
```

## Capture and decisions

- **Workspace** uses a loopback Python HTTP service, a small browser frontend and a SQLite database for one project. The schema upgrades existing v1 databases on open. The workspace ID persists alongside its project label.
- **Extraction** produces a discipline, location, event type, observation date/time, activity description and optional reported ID, actual dates/times, delay reason and quantity. File imports retain the batch hash and source row. Prose, OCR, diaries and Time agent also retain source text. The optional conversation model uses Ollama's schema-constrained chat endpoint on loopback. Model output goes through the same normalization as field imports and requires a supervisor confirmation. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
- **Ranking** uses the reported ID, discipline, zone, terminology aliases, asset identifiers and plan dates. It flags mismatched IDs, multiple activities, weak context and close alternatives. Confidence is a 0–100 heuristic score. A planner can link an uncertain report with a decision note. Known outline levels outside L5/L6 are unavailable as link targets.
- **Automatic application** is a per-upload or per-confirmation choice. It requires an explicit actual date plus a context-consistent ID with sufficient text similarity, or a strong fuzzy score of at least 92 with a 16-point lead. Earlier potentially related pending observations and conflicting timeline evidence block application. Scan evidence always goes to review.
- **Transactions** use SQLite WAL and immediate write transactions. Each accepted scheduling decision and its audit event commit together. The audit records the actor, selected ID, reported ID, source, score, match reasons, timestamps and decision mode. The audit screen shows the latest 250 entries. Approved observations also retain their decision evidence for export.

## Timeline and analytics

The schedule replays observations dated on or before the selected snapshot date. It records the approval timestamp separately. A start and a finish can land on the same day. Approve events in observation order. Two timed observations on the same day need increasing times. A date-only progress update needs its own day when adjacent progress updates lack precise ordering.

The visible schedule checks the latest audit sequence every five seconds and redraws when applied data changes. An active editor or dialog keeps its current state until it closes.

Explicit starts and finishes are preferred. An in-progress observation can establish the first observed start when the actual start is unknown. A 100% report without a start leaves the start blank. Missing finish fields on a 100% report use the first observed completion date. Stored dates and times are site-local. Exact elapsed hours are shown when both actual timestamps are reported. Calendar-day duration is inclusive. Planned progress is linear across the baseline range and overdue flags reflect baseline finish dates.

Execution history combines current completed activities with explicitly archived activities from other projects. Its default archive is `execution-history.sqlite3` beside the workspace database. Use `--history-db` to select a shared location. Archival is idempotent by project ID and activity ID. The view and export retain actual and planned duration, finish variance, delay reasons, and the latest cumulative measured quantity. Quantity per day uses the activity's recorded calendar duration. Discipline medians use activities with a known start and finish. Delay frequencies count activities reporting each reason.

## HTTP contract

The local POST endpoints accept JSON with the header `X-SiteSync: 1`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health`, `/api/config` | Service version, supported disciplines and Time agent mode |
| GET | `/api/dashboard?as_of=YYYY-MM-DD` | Project schedule and evidence histories |
| GET | `/api/reports?status=pending` | Queue and linkable baseline activities |
| GET | `/api/imports`, `/api/audit` | Import results and decision trail |
| POST | `/api/import` | Format profile, filename, base64 content, optional team/zone defaults and `auto_apply` |
| POST | `/api/demo`, `/api/quick` | Load fixtures or queue a structured observation |
| POST | `/api/agent/preview` | Process `message` with prior `draft`, requested `field` and site-local `today` |
| POST | `/api/agent/log` | Save a confirmed `draft` and `transcript`, with optional `auto_apply` |
| POST | `/api/reports/{id}/decision` | Save a planner approval or rejection |
| GET | `/api/progress?after=0&limit=100` | Fetch approved reports by durable decision sequence |
| GET | `/api/history?team=Civil&search=permit` | Query completed activities, with an optional project ID filter |
| POST | `/api/history/archive` | Share current completed activities with future local workspaces |
| GET | `/export/schedule.csv`, `/export/approved.csv` | Schedule snapshot and approved evidence through `as_of` |
| GET | `/export/actuals.csv` | PMIS join file with external UID, activity ID and site-local actuals |
| GET | `/export/history.csv` | Completed activity data using the same query filters as history |

## Connect a downstream consumer

Poll `/api/progress` and process each event using `(project_id, event_id)` as its idempotency key. Save `next_after` after committing the batch. Use `has_more` to drain any queued pages before the next polling interval. Events include reported and linked activity IDs, discipline, work dates/times, capture evidence, and the decision score and provenance. Sequence follows application order, so an observation from a different discipline can arrive with an earlier work date.

For a materialized activity snapshot, read `/export/actuals.csv` and join on native P6 Activity ID or Project Task UID with the project identity. Blank clock values mean only a date is known. Live vendor writes require a connector that maps these values into the destination project's calendar, baseline and permissions.
