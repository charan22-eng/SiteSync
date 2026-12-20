# SiteSync 2.1

SiteSync connects daily field evidence to L5/L6 activities for Oil India Limited Problem Statement **26122**. It captures actual starts, finishes and progress, applies eligible updates to a local project schedule, and keeps a searchable record of completed activities for future projects.

[Try the public demo](https://sitesync-field-to-p6.speckledeagle16.chatgpt.site/workspace) · [Explore the P6 pilot](docs/P6_PILOT.md) · [Check the integration tests](tests/test_p6_pilot.py)

## A planner’s walkthrough

A supervisor reports that a crew finished a task. The planner needs to know which scheduled activity changed, what time the crew finished and where the evidence came from.

| What arrives | What the planner sees in the local sample |
| --- | --- |
| A diary entry with clear start and finish times | Two decisions linked to the original report for `CIV.140`. |
| A cable tray observation with a missing level | A review item that requires a planner to identify the correct activity. |
| A spreadsheet reporting 120% completion | An import issue that keeps the invalid value out of the schedule. |

The [local demonstration](#demonstrate-the-field-to-schedule-workflow) uses sample reports. The hosted demo uses public NYC Parks data and a detached Primavera file. It does not write to a live enterprise schedule.

## Run on Windows

Open the **SiteSync** folder and double-click [Start_SiteSync.cmd](Start_SiteSync.cmd), or run the following with Python 3.10 or newer installed.

```powershell
py -3 run.py --open
```

Open the [SiteSync homepage](http://127.0.0.1:8765/) or go directly to the [local workspace](http://127.0.0.1:8765/workspace). Select **Load sample project** in a fresh workspace. The app saves work in `data/sitesync.db`. Press **Ctrl+C** in the terminal to stop it. Use `--port 8877` to choose another port or `--db data/another-project.db --project "Another project"` to open a separate workspace. Use `python` in place of `py -3` when that is how Python is installed.

CSV, TXT, P6 XER, Project XML and built-in text capture use the Python standard library. Enable Excel or local scan recognition as needed.

```powershell
py -3 -m pip install -r requirements-xlsx.txt
py -3 -m pip install -r requirements-ocr.txt
```

For conversational extraction with a local language model, start Ollama and select a model installed on the machine. The example below was verified with the synthetic P6 fixture.

```powershell
py -3 run.py --ollama-model qwen3.5:4b --open
```

## Demonstrate the field-to-schedule workflow

1. Select **Load sample project** to load 12 baseline activities and 13 reports from Civil and MEP spreadsheets and a supervisor diary. The Civil import records an intentionally invalid 120% row.
2. Open **Import file**, choose **Daily report prose (TXT)** and upload [daily_report.txt](samples/daily_report.txt). Leave automatic application selected. Four observations are captured. The start and finish apply to `CIV.140`, two observations go to review, and one planned-work line appears in import issues.
3. In **Schedule**, find `CIV.140`. The actual dates show **08:00** and **14:30** on December 10, 2026. Its source history shows two decisions with confidence scores. The **PMIS actuals CSV** gives one row per activity with its current actuals. The **Approved updates CSV** gives the individual observations.
4. In **Review queue**, inspect the cable tray observation with a missing level and the unmatched storage-rack observation. Select a target and record a reason if you can verify the link. The original report remains visible beside the decision. To try a manual timeline, approve **C-001** and then **C-002** against `CIV.110`. Set the schedule's **As-of date** to December 6, 2026 to replay its 65% state.
5. Open **Time agent** and enter `Started testing temperature instruments at 08:10 (INS.420).` Answer **Instrumentation**, **Utility Block**, and **2026-12-11** as prompted. Confirm the extracted date and time to save the observation. Try the bundled scan in a separate workspace or review its two events independently.
6. Open **Execution history**, search for **Permit release**, and check the south trench's **6.5 hours** elapsed and **48 m/day**. Select **Archive this project’s completed activities**. Workspaces in the same directory can query the shared archive when they open.

## Website design

SiteSync's product site adapts the industrial photography, large headline typography and staged product walkthrough of the JB ENERGIES reference. [Awwwards feature](https://www.awwwards.com/sites/jb-energies)

The workspace borrows its material palette from a pipe rack. Copper marks reports awaiting review, cobalt marks approved work, violet marks the plan, and red marks risk. A fixed bottom dock holds all seven views. On phones, Views opens the four secondary destinations. The original pipe-rack illustration draws on the industrial use of 3D artwork in [Zajno’s Dribbble concept](https://dribbble.com/shots/27522234-Industrial-Manufacturing-Website-Design). On the schedule, select a discipline in the plan-versus-actual chart to filter the activity tracker. Search also matches activity IDs, locations and WBS paths. The review queue places source evidence beside match decisions. P6 handoff links its working file, batch preview and read-back. Workspace motion respects the device's reduced-motion setting. [Workspace](http://127.0.0.1:8765/workspace) · [Review queue](http://127.0.0.1:8765/workspace#review) · [P6 handoff](http://127.0.0.1:8765/workspace#p6)

The built-in ImageGen tool created both illustrative photographs. [Viaduct image](static/viaduct.webp) · [Field supervisor image](static/site-supervisor.webp)

<details>
<summary>Image prompts</summary>

The built-in ImageGen tool created the workspace [pipe rack](static/pipe-rack.webp) with this prompt.

> Wide 3:2 landscape product photograph of a precision architectural scale model of an industrial pipe rack on a thin ivory rectangular plinth, three-quarter isometric perspective. Fabricated steel portal frames in rich cobalt blue, parallel satin copper pipes and flanged cream elbows, a small violet pressure vessel, ladders, bolt heads and cast shadows. Long low horizontal assembly, elevated on short legs, fully visible centered with small generous margins. The seamless studio floor and backdrop are the same very pale lavender #e4dff6. High craft, museum object, soft directional shadows, tactile enamel paint and copper reflections, strong silhouette. No words, typography, logos, UI or labels.

> Create a wide landscape editorial photograph for SiteSync, an infrastructure project controls website. Photorealistic high oblique aerial view of an active viaduct under construction across a broad river floodplain. The unfinished concrete deck leads from the lower-right foreground toward the middle distance, with repeating piers, scaffolding, and two work cranes. Strong architectural geometry. Compose detail and focal points in the right two thirds, with the left opening onto pale overcast sky and the calm river. Architectural magazine photography, soft warm morning overcast, muted olive, cool slate, off-white concrete and restrained rust-orange construction accents, realistic perspective and texture, premium and grounded. Wide crop, keep the work visible when the image is cropped to a roughly 2.3:1 desktop banner or a right-biased mobile portrait. No writing, marks, logos, overlay, borders, glare, or collage.

> Create a landscape editorial photograph for SiteSync, an infrastructure project controls website. Documentary photograph at an active civil infrastructure worksite with a site supervisor in appropriate safety equipment, seen from the back at mid-distance, reviewing a handheld tablet by an unfinished concrete deck and repeating steel formwork, with a colleague further away. Subject on the right half, strong diagonal receding structure, authentic scale and conditions. Soft overcast natural light, quiet olive and slate surroundings, muted orange high-visibility garment, tactile concrete, realistic editorial photography. Keep subject and hands natural, no readable words or logos, no interface overlays, no borders. Landscape composition suitable for a natural 4:3 crop.

</details>

Headlines use Archivo Narrow, body copy uses Public Sans, and the wordmark uses Space Grotesk. All three fonts are served locally. [Archivo Narrow license](static/archivo-narrow-OFL.txt) · [Public Sans license](static/public-sans-OFL.txt) · [Space Grotesk license](static/space-grotesk-OFL.txt)

## Run the P6 public-data pilot

From the SiteSync folder, fetch the latest published NYC Parks records and run the approvals and XER export in a fresh pilot workspace.

```powershell
py -3 -m scripts.public_pilot
```

The command prints the output directory. It contains the public source snapshot, the three input files, the pilot database, the verified XER, the evidence ZIP and the verification record. In **P6 handoff**, check published batches, download an evidence pack, or verify a returned XER against a batch. Use **Field controls** for asset stages and reported blockers. The **Execution history** comparison filters by discipline, work condition and unit. [Pilot plan and acceptance checks](docs/P6_PILOT.md)

For native imports, use the [Primavera XER fixture](samples/primavera_sample.xer) or [Microsoft Project XML fixture](samples/ms_project_sample.xml) in a fresh workspace. For the optional scan adapter, use the [synthetic scanned diary](samples/scanned_diary.png). With the P6 fixture loaded and Ollama enabled, enter `At Utility Block, our piping crew kicked off erection of cooling line 24 spools at 8:15 this morning (2026-12-10). Track it under PIP-101.`

## Prototype boundary

SiteSync applies actuals to its local schedule and exposes an incremental JSON feed and keyed CSV for a downstream PMIS. The P6 file handoff previews and publishes planner-approved changes to a detached XER and verifies read-back. A live Primavera or Microsoft Project connection requires an authorized target and deployment-specific integration. The public pilot uses real agency-published project status and supplements it with synthetic workflow tests for exceptions. The scan adapter supports printed PNG and JPEG diaries.

See the [problem-statement verification](docs/VERIFICATION.md), [input formats](docs/FORMATS.md) and [architecture and integration contract](docs/ARCHITECTURE.md).

## How often does SiteSync recommend the right activity?

[Inspect the labels and variants](scripts/evaluation_slices.py) · [Review every missed link](samples/evaluation_results.json)

The original 24 reports remain unchanged. Eight controlled variations of each of 12 activities add 96 synthetic cases. Each case asks whether to recommend an activity or hold the report for a planner.

| Scenario | Correct links / expected | Correct holds / expected |
| --- | ---: | ---: |
| Original reports | 16 / 17 | 7 / 7 |
| English paraphrase with ID | 12 / 12 | — |
| Same paraphrase without ID | 12 / 12 | — |
| Mixed case, spacing and punctuation | 12 / 12 | — |
| Hindi or mixed-language note without ID | 8 / 12 | — |
| Same note with ID | 12 / 12 | — |
| Unknown ID, conflicting zone or unrelated work | — | 36 / 36 |
| **Total** | **72 / 77** | **43 / 43** |

The matcher made zero wrong recommendations. Five linkable reports went to review, giving **93.5% recall** and **100% precision** on this set. A small Hindi field glossary and Devanagari digit normalization raised matches without an ID from 3 to 8 of 12. These examples informed the glossary, so this is a regression result on known cases. The glossary does not interpret negation or completion. Reports with Devanagari text require human confirmation even when the ID matches. For a multilingual pilot, capture the activity ID at the source and keep planner review available.

These paired examples share a schedule and are correlated. They test recommendation behavior on text. They cannot establish field accuracy, handwriting recognition or whether an update should be applied automatically. Metrics with no eligible cases appear as null in JSON.

### Can a correct link still produce an incorrect date?

Yes. In a second [synthetic schedule](scripts/field_notes.py), eight reports named the right activity and supplied a finish date while the wording said "not completed". All eight previously qualified for automatic application. The new check keeps the activity suggestion for the planner and withholds all eight dates. It checks both activity text and remarks. Devanagari text also requires confirmation. This conservative rule can hold valid updates and cannot interpret every construction phrase.

| New notes | Correct suggestions | Wrong suggestions | No suggestion | Automatic dates |
| --- | ---: | ---: | ---: | ---: |
| Hindi without ID | 4 | 0 | 4 | 0 |
| Hindi with ID | 8 | 0 | 0 | 0 |
| Mixed language | 8 | 0 | 0 | 0 |
| Ambiguous or conflicting asset | 0 | 0 | 8 | 0 |
| Contradictory finish, English | 8 | 0 | 0 | 0 |
| Contradictory finish, Hindi and English | 8 | 0 | 0 | 0 |

Run `python -m scripts.field_notes` and compare with [the recorded results](samples/field_notes.json). These 48 authored examples use eight new tasks. They are separate from the earlier 120 cases and have no independent field reviewer. The [import regression test](tests/test_field_notes.py) checks the persisted schedule as well as the review queue.

## Re-run the checks

```powershell
py -3 -m unittest discover -s tests -v
py -3 -m scripts.evaluate
py -3 -m scripts.evaluation_slices
node --test tests/ui_smoke.cjs
```

The Excel and OCR tests use their optional adapters when installed. The rendered desktop and mobile walkthrough uses Playwright.

```powershell
py -3 -m pip install playwright
py -3 -m playwright install chromium
py -3 scripts/browser_smoke.py
```

## Public sample demo

[Open the hosted SiteSync demo](https://sitesync-field-to-p6.speckledeagle16.chatgpt.site/workspace). Load the NYC Parks samples, approve four observations, publish the detached XER and upload it for read-back. The browser runs the SiteSync Python code with a tab-local SQLite workspace. Refreshing the tab preserves its state within the browser's session storage limit.

The four demonstration inputs in `samples/parks-pilot` come from the public pilot described in [P6 pilot](docs/P6_PILOT.md). Build from the project root with `py -3 -m scripts.build_public_demo`. The public artifact uses `public-demo/dist`. Run `py -3 -m scripts.hosted_demo_smoke https://sitesync-field-to-p6.speckledeagle16.chatgpt.site` to check the hosted workflow in isolated visitors' browsers.

## Verify a P6 handoff offline

From the repository root, check a newly exported evidence ZIP before importing the schedule into a working copy.

```sh
python -m sitesync.verify batch.zip
python -m sitesync.verify batch.zip --sha256 EXPECTED_ZIP_HASH
```

The command reads the ZIP without extracting files. It checks project identity, activity IDs, published field values, report references and SHA-256 hashes for the XER, reports and attached photos. Success returns JSON with the batch ID, counts and ZIP hash. A failed check exits with code 1. Both compressed and expanded sizes are capped at 128 MiB. Re-export older packs that lack the report digest.

Internal hashes detect accidental changes. To check the sender's exact file, obtain the ZIP hash through a separate trusted channel. After importing, still run the P6 readback comparison to catch changes made during import.
