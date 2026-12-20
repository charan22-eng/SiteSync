# SiteSync P6 pilot

## Plan and acceptance criteria

| Order | Deliverable | Acceptance check |
|---|---|---|
| 1 | Versioned P6 working copy and planner handoff | Preview before and after values and their evidence. Approve a batch against a specific revision and cut-off. Write an isolated XER copy and compare read-back values by project and activity ID. Reject stale previews and surface conflicting actuals. |
| 2 | Public-data trial and planner exceptions | Fetch official public progress with retrieval and source dates. Reformat observations into three supported inputs. Approve via the same queue used by field reports. Exercise late evidence, corrections, ambiguity, and schedule changes in isolated tests. |
| 3 | Field capture and measured completion | Save field updates offline and retry with the same reference. Offer multilingual conversational capture. Record per-asset completion steps against approved evidence with configurable weights. |
| 4 | Delivery and planning history | Give recurring blockers an owner and due date, retain evidence, and compare completed work with a comparable sample count and range. |

The public trial uses the NYC Parks Capital Project Tracker. Its records describe project-level construction phases. The XER grouping and activity IDs are a pilot model, and the CSV, prose and diary inputs are reformats of the same public feed. They carry the source's precision. The test targets an isolated file copy and uses a separate XER read-back. A live agency or Oracle deployment requires its own authorized P6 environment. [NYC Parks data](https://data.cityofnewyork.us/Recreation/Capital-Project-Tracker/4hcv-tc5r) · [Oracle XER activity fields](https://docs.oracle.com/cd/G48897_01/English/Mapping_and_Schema/xer_import_export_data_map_project/97906.htm)

## Results from the public trial

Fetched on December 12, 2026. The selected tracker rows reported a December 10 update. A separately fetched [Socrates Sculpture Park advisory](https://socratessculpturepark.org/about-us/seawall-reconstruction/) stated a planned start. The prose import recorded it as a plan-only issue and kept it out of the actuals. The source timestamps, selected fields and retrieval hashes are in the trial directory.

| Pilot activity | Published construction start | Physical progress in pilot | Published actual finish |
|---|---|---|---|
| NYC-5165 · Van Cortlandt Park Greenhouse Reconstruction | 2023-01-01 | 76.36% | — |
| NYC-7001 · Socrates Sculpture Park Seawall Reconstruction | 2026-09-01 | 10.25% | — |
| NYC-1004 · Riverside Park South West 69th Street Transfer Bridge Reconstruction | 2025-01-01 | 100% | 2026-07-01 |

The browser test imports all three formats, approves four reports, publishes a batch, downloads the XER and re-uploads it for field-by-field comparison. The programmatic trial also checks the file through an independent CSV reader and MPXJ's strict Primavera XER reader. Both checks compare the public-source dates and percentages for the three eligible activities. Browser validation includes offline reload, queued photo evidence, reconnect sync, and staged completion credit. [MPXJ XER verification options](https://www.mpxj.org/howto-read-xer/)

## Workflow in SiteSync

1. Import an XER baseline with **Import file**. Submit field reports and review the candidate activity and original evidence. Use the late observation option and a note to insert an earlier event that passes full timeline replay. Use **Correct approved observation** to record a replacement with a reason.
2. Open **P6 handoff** and choose the reporting cut-off. Upload a fresh working XER if a planner revised the schedule. Reconfirm renamed or moved activities with the same ID before publishing. If an activity was split or replaced, import the new activity and record a correction with the verified destination. Actuals already applied to a wrong destination require a separate P6 planner correction.
3. Review the activity fields and references. Publishing records the planner, source revision and exact values in one transaction. Verify the returned file by uploading it under the batch. **Download evidence pack** includes the working XER, manifest, reports and attached photos.
4. Use **Field controls** to configure ordered completion stages and planned asset count. Credit each stage once per asset using an approved report that belongs to that activity. Assign owners and due dates to reported blockers. Search **Execution history** for comparable work and check the sample counts before using a range.

The file adapter supports single-project XER data, actual dates, activity status and physical percent complete. It holds incompatible completion types, P6-managed steps, inferred dates, conflicting established actuals and unresolved mappings. The published file carries through the source calendars, baseline dates and dependency data. This pilot compares the exported activity values. P6 recalculation, resource assignments, cost and unit calculations, and a production import need an authorized P6 test environment and the project's calendar, approval and import policies.

The browser retains the reporting shell after its first successful load. Quick logs and photos up to 1 MB can queue on that device and sync to the same workspace with their original reference. A confirmed Time agent draft can also queue for review. Hindi and Assamese extraction use a configured local Ollama model. Browser dictation depends on the browser's speech service and microphone permissions. Named reviewer labels are for this loopback pilot. A contractor-facing deployment requires authenticated users, project or contractor permissions and controlled evidence storage.

## Reproduce

```powershell
py -3 -m scripts.public_pilot
py -3 -m scripts.pilot_browser_smoke data/<printed-pilot-directory>
py -3 -m unittest discover -s tests -v
node --test tests/ui_smoke.cjs
```

For independent MPXJ verification, install `mpxj` and `jpype1` into a dedicated Python environment with Java available, then add `--mpxj` to the public pilot command. Set `SITESYNC_JVM` to the installed `jvm.dll` if JPype needs an explicit JVM path on Windows. The normal application and its file comparison do not require Java.

## Compare manual and assisted review with a planner

This optional exercise uses 24 synthetic reports. No field measurements have been collected by the script. From the repository root, prepare a new local session for each consenting reviewer.

```sh
python -m scripts.review_pilot prepare data/session01
python -m scripts.review_pilot prepare data/session02 --reverse
```

1. Give the reviewer [the baseline](../samples/baseline.csv) and one sheet at a time. Each sheet has 12 reports. Only the assisted sheet includes suggestions. Keep the answer key separate.
2. Ask for a final activity ID or `REVIEW` in each decision cell. Leave all references intact. Time each sheet from opening to the last decision and save as UTF-8 CSV. Record interruptions separately.
3. Start the second reviewer with the assisted sheet. The reversed session swaps the two case sets between modes. Use a fresh reviewer for each session to avoid recall.
4. Run `python -m scripts.review_pilot score data/session01`. Compare the time per report alongside wrong links, correct holds and unnecessary reviews. Stop and inspect incorrect assignments before considering automation.
5. Ask which suggestion was hardest to trust and what evidence would have changed the decision. Keep notes and timings local. Report anonymized aggregates only with permission. Include reviewer count, order and case mix. This exercise measures a synthetic review task, not project delivery time.
