# Problem Statement 26122 verification

SiteSync 2.0 delivers the synthetic, end-to-end prototype for Oil India Limited. The application updates a local schedule and publishes approved data for PMIS consumers.

| Requested outcome | Gap in the original project | Verified implementation |
|---|---|---|
| Intake across formats and extract actuals | CSV/XLSX and structured diary required predefined fields and date-only actuals | Prose, CSV/XLSX, structured diary and printed-image OCR yield site-local start/finish events. P6 XER and MS Project XML provide schedule activities and their native IDs. |
| Supervisor Time agent | Manual form only | Typed conversation, missing-field questions, extracted evidence preview and confirmation. The built-in parser and local Ollama integration were exercised on synthetic input. |
| Link to the correct L5/L6 node | Ranked matches could suggest a link for a two-activity report | Imported activity levels and WBS paths, asset identifier checks and multiple-activity detection. Unmatched, unknown and conflicting reports stay visible for review. |
| Update actuals with confidence and audit | Manual approval for every update | Eligible confirmed observations apply immediately to the local schedule. Tests cover the same-day start/finish, chronology, duplicates, earlier pending records, audit and cursor-based export. |
| Structured progress data for analytics | Daily snapshot and approved CSV | Approved events and a PMIS actuals CSV carry native IDs, discipline, timestamps, confidence and provenance. |
| Institutional memory | Project-specific approval history | Searchable completions with planned vs actual durations, delay frequencies and measured quantities. Archived completions stay available in a new workspace with the shared history database. |

## Synthetic matching comparison

| Matcher | Correct recommendations | Wrong recommendations | Correctly held for review | Missed labeled links |
|---|---:|---:|---:|---:|
| Exact ID plus discipline and location | 4 | 1 | 6 | 13 |
| Original SiteSync ranking | 16 | 1 | 6 | 1 |
| Revised SiteSync ranking | 16 | 0 | 7 | 1 |

The fixture contains 24 author-labeled cases, including 17 with a known link. V-019 combines foundation work with anchor-bolt installation and now stays in review. V-020 refers only to a line-24 operation, so the matcher still requests clarification. These counts measure the included fixtures. Automatic application has a higher threshold and also checks source evidence and chronology.

## Acceptance evidence

- The bundled prose report produces four valid observations, two automatically applied actuals and one import issue. CIV.140 shows an 08:00 start, a 14:30 finish, 6.5 elapsed hours, a permit delay and 48 m of reported output.
- The bundled scan extracts the two INS.420 events at 08:10 and 12:20 and queues both for review.
- Native XER and XML fixtures retain activity IDs, external UIDs and hierarchy. Summary and out-of-scope nodes cannot receive new actuals. The feed and actuals CSV were checked against a P6-linked start and finish.
- Reimporting a file, retrying a Time agent confirmation and approving concurrently produce a single set of updates. The migration test opens a v1-shaped database containing an approved report and verifies its history.
- Chromium exercises sample loading, planner decisions, historical replay, spreadsheet and prose intake, multi-turn Time agent, automatic refresh after an external import, archiving, filtered CSV, audit and a mobile viewport. The Node smoke test also drives frontend handlers against the local HTTP API.

## Deployment scope

One project runs per workspace on loopback. Synthetic fixtures cover local OCR and conversational extraction, schedule import, automatic local updates, and data exchange. Live vendor write-back requires a deployment-specific connector and authorized scheduling environment. The schedule uses site-local timestamps and calendar-day durations. Production identity, calendar-aware scheduling and field accuracy require a project-specific deployment and validation dataset.
