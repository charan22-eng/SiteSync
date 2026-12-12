# Inputs and actual event fields

Use UTF-8 for CSV and TXT. Files can contain up to 2 MB and 2,000 observations or executable schedule rows. Spreadsheet inputs can contain up to 35 columns. For XLSX, use the first sheet and replace formulas with values. Headers are case-insensitive and spaces, underscores and hyphens normalize to the same separator.

Dates use `YYYY-MM-DD`. Timestamp fields accept `YYYY-MM-DDTHH:MM[:SS]` in the project's site clock. A space in place of `T` also works. Dates and times can be separate columns in spreadsheet reports. Excel date and time cells are supported. Keep the date alone when a report has no clock time.

## Schedule baseline

```csv
Activity ID,Task Name,Discipline,Zone,Planned Start,Planned Finish,WBS Path,Level
CIV.110,Excavate north trench,Civil,North Pad,2026-12-03,2026-12-06,DEMO / Execution / Civil / North Pad,L5
```

Provide the first six fields. The legacy `WBS` header can stand in for Activity ID. With a separate Activity ID, `WBS` or `WBS Path` records the hierarchy. Known levels outside L5/L6 appear as outline context. Executable activities from legacy flat schedules with missing level can still be linked. IDs use ASCII letters, numbers, dots, underscores and dashes and are case-insensitive.

- **Primavera P6 XER** reads one project's `TASK`, `PROJWBS` and activity-code assignments. Activity ID comes from `task_code`, and `task_id` is retained as the external UID. WBS ancestry provides the path and the activity level. Activity dates come from `target_start_date` and `target_end_date`. Summary, milestone and level-of-effort rows are excluded. [Oracle XER activity mapping](https://docs.oracle.com/cd/G48897_01/English/Mapping_and_Schema/xer_import_export_data_map_project/97906.htm) · [Oracle WBS mapping](https://docs.oracle.com/en/industries/construction-engineering/primavera-p6-project/26/p6-xer-proj/projwbs-wbs-97890a.html)
- **Microsoft Project XML** uses the Task UID as `MSP-{UID}` and retains the original UID for export. It uses WBS or OutlineNumber and OutlineLevel, prefers baseline 0 dates, and falls back to the task Start and Finish. Summary, milestone and external tasks are excluded. [Microsoft task element schema](https://learn.microsoft.com/en-us/office-project/xml-data-interchange/task-elements-and-xml-structure?view=project-client-2016)
- **Native activity context** comes from P6 activity codes or Project custom-field aliases named Discipline and Location, Zone, or Area. In the upload dialog, set discipline and location defaults for exports that omit them. Unassigned discipline or location leads to review when a matching report arrives.

## Civil and MEP spreadsheets

```csv
Entry ID,Work Date,WBS Code,Activity,Zone,Completion %,Remarks,Actual Start,Actual Finish
C-001,2026-12-05,CIV.110,Excavated north trench,North Pad,65,Survey complete,2026-12-03,
```

```csv
Ticket,Date,Discipline,Package,Location,Link ID,Event,Report Time,Delay Reason,Quantity,Unit
H-01,2026-12-10,HSE,Safety walkdown,Utilities,HSE.101,finish,11:20,Permit release,5,areas
```

Civil is inferred for a Civil report. MEP rows supply their own discipline. Supported disciplines are Civil, Piping, Static Equipment, Rotating Equipment, Electrical, Instrumentation, HSE and Mechanical. A report needs a reference, observation date, activity and location. Supply a percent complete or an explicit event (`start`, `progress`, or `finish`). Progress events require a percentage. Use numeric values such as 45, text such as `45%`, or percentage-formatted Excel cells.

The optional actual fields are `Actual Start`, `Actual Finish`, `Actual Start Time` and `Actual Finish Time`. Explicit start and finish events use the observation timestamp if the corresponding actual field is absent. A start can have zero progress. A finish has 100% progress. `Quantity` with `Unit` is a cumulative activity measurement. Record elapsed work context separately as `Delay Reason` or `Notes`.

## Daily report prose and scans

Use a report-date header and one observation per line. Put discipline and location on each line or in `Discipline:` and `Location:` headers. A colon after the location makes the boundary explicit. Activity IDs can appear in parentheses.

```text
Daily report: 2026-12-10
Civil at South Yard started backfilling the south trench at 08:00 (CIV.140).
Civil at South Yard finished backfilling the south trench at 14:30 (CIV.140); delay: Permit release; quantity: 48 m
Electrical at Control Building: Installed cable trays to 70% at 11:00.
```

Use present evidence such as “started”, “finished”, or “to 70%”. Planned and uncertain statements appear in import issues. Clock times such as `08:15` and `2:30 pm` are accepted. Entry references are generated from the file and line. Printed PNG and JPEG scan uploads are recognized locally, then pass through the same parser. Scan-derived observations always go to planner review with their recognized source text.

## Supervisor diary

Keep using the structured diary if the reporting team already has that template. Separate observations with `---`. Each block includes Reference, Observed, Team, Zone, Progress or Event, and the work description. Optional fields include WBS, Started, Finished, Quantity, Unit and Delay Reason.

```text
Reference: D-041
Observed: 2026-12-09
Team: Instrumentation
Zone: Utility Block
Progress: 30
Started: 2026-12-08
Calibrated flow instruments near the utility skid.
Two instruments verified.
```

Accepted reports and row issues are saved per import. Exact file replays are detected by format and SHA-256. Report references are unique within a discipline. Changed content with a reused reference becomes an import issue.
