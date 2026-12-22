# VideoForge2 database migration

The original VideoForge app and VideoForge2 both have tables named `projects` and `jobs`, with different schemas. The importer keeps a private SQLite staging database next to the studio projects. It leaves both applications' original data in place.

## What survives

| Legacy data | How VideoForge handles it |
| --- | --- |
| Projects and shots | Keeps every source row. The local reader exposes titles, aspect ratios, timestamps, ordered shot drafts, prompts, durations, approval flags and locks. |
| Story bibles, scenes, prompt guides, guide sources and artifacts | Retains the complete rows for review, including versions and source references. Flags broken references. |
| Media and video joins | Preserves metadata and paths. Keep original media directories in place. The database backup contains no external media files. |
| Jobs, events, generation jobs and trends | Keeps history outside the active queue. Staging never resumes a job or calls a provider. |
| SQLite sequence counters | Remain in the original backups. Staging uses its own identifiers. |

The importer reads every row directly from the snapshots. This avoids page limits in legacy list endpoints. It derives new IDs from the original database path, project, table and record ID. Two projects can safely share a label such as `shot_001`.

Legacy saves could replace an earlier shot if two projects shared a shot ID. A prompt may also refer to a different ID than the saved shot. The importer flags unresolved links and preserves original references. It cannot infer deleted rows, approvals or timing. Never attach a match from a different project.

## Stage a verified backup

Use Python 3.11 or newer. Keep the backup, index and staging file in a private local folder outside source control. The staging database contains full historical requests and settings. Do not serve the database as a public file, package it with exports or send it to cloud providers.

1. Use SQLite's backup API to snapshot each source, including the development outputs, cache and installed app outputs. Close the destination connections. A file copy of an active database can lose recent changes stored in the write-ahead log.
2. Save an `index.json` array next to the closed snapshots. Each entry must give the original path in `original`, absolute snapshot path in `snapshot` and row counts by table name in `counts`. Include empty tables. The importer checks integrity and counts. It rejects nonempty journals and unknown tables.
3. From the repository root, run the command below with the actual backup folder and staging path.

```powershell
py -3.11 -B backend/src/video_forge/studio_legacy.py "<backup-folder>/index.json" "<studio-folder>/projects/legacy.sqlite3"
```

The command prints totals and warning counts per source. It imports the entire index in one transaction. If a check fails, the transaction rolls back. Repeating the same import checks the snapshot digest and staged row counts. Use a fresh staging file for a changed snapshot of a previous source.

## Read and validate

Pass a `pathlib.Path` to `video_forge.studio_legacy.list_projects(db)`. Select its opaque ID, then call `load_project(db, project_id)` to read draft shots. Treat returned prompts as private, untrusted text. A missing database produces an empty list. An unknown ID raises `KeyError`. Invalid or conflicting shot payloads stay in staging and are omitted from drafts.

Review `unresolved_links` before using a draft. The total counts warnings, including malformed payloads. Multiple references can point to the same missing shot. A project with zero surviving shots can still have useful artifacts. Inspect earlier backups or original exports before making any manual repair.

Run the isolated tests from the repository root.

```powershell
$env:PYTHONPATH = 'backend/src'
py -3.11 -B -m unittest discover -s backend/tests -p test_studio_legacy.py -v
```

## Local verification

On 21 December 2026 the three backups held 7,938, 45 and 45 application rows. A full comparison verified all 8,028 staged rows, including 28 projects, 31 story bibles, six shots, 247 prompt artifacts, four media artifacts and 150 jobs. SQLite integrity and foreign key checks passed. A repeat import preserved the counts and IDs.

Of the 172 prompt artifacts referencing a shot, 153 lacked a match in the same project. All four media artifacts also lacked matching shots. These 157 warnings cover 36 distinct project and shot pairs in 26 projects. All 297 source artifact links resolved to prompt artifacts or story bibles. Only three projects had surviving shot records. The checks establish database preservation only. Media files and historical edits absent from the source still require separate review.
