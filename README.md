# Incremental Customer History

The loader saves deliveries in SQLite and rebuilds the timeline of each affected customer. It exports the open versions to `current.csv`, all versions to `history.csv` and cumulative counts to `summary.json`. The CSVs are disposable views of the database.

## Run and test

Use Python 3.9+ with SQLite support. There are no packages to install. From the repository root, run

```bash
python loader.py --data data/ --state warehouse/
python loader.py --data data/ --state warehouse/ --day 2026-03-07
python -m unittest discover -v
```

The first command imports unseen calendar days. Use the second to replace a delivery, including a correction that removes rows. It fails if the file is missing. Keep the state folder between runs. Use a new empty folder for a clean rebuild.

The supplied 14 files took **0.90 s** to load into empty state on Linux with Python 3.12.16. They produced 27,559 distinct valid events, 26,584 versions, 2,333 live customers and 92 previously live customers now deleted. The integration test loads all files in reverse order one day at a time, then reloads 7 March and compares all three outputs byte for byte with a fresh load.

## Data quality

Counts are physical lines across the original 14 files, before deduplication. Field checks include all 28,031 JSON objects. Counts in different rows can overlap. A normalized value differs from the source after whitespace and case rules, including empty strings converted to null.

| Field | Observations and treatment |
| --- | --- |
| Line | 28,097 total, 34 blank ignored, 32 malformed skipped |
| `event_id` | 14 missing or empty, 413 extra valid occurrences discarded after validation |
| `customer_id` | 14 blank, 512 needed trimming or uppercasing |
| `op` | 14 invalid, 543 valid values needed trimming or lowercasing |
| `changed_at` | 15,321 Z timestamps, 9,948 offsets, 2,748 epoch milliseconds, 14 invalid |
| `data` | 561 absent treated as empty, 3 non-objects rejected, 534 with extra keys ignored |
| `name` | 1,987 normalized, 3 explicit nulls |
| `email` | 1,993 normalized including 10 blank, 29 explicit nulls |
| `country` | 2,009 normalized including 13 blank, 32 explicit nulls |
| `plan` | 1,993 normalized including 17 blank, 24 explicit nulls |
| `tier` | 819 normalized, 4,107 present in total. Earlier missing values stay null until set. |

Across all days, 28,063 nonblank lines reconcile to 32 malformed + 59 invalid + 413 duplicates + 27,559 unique valid events. Of those, 1,058 arrived late, 27,348 changed history and 211 did nothing.

## Design and decisions

- Identifiers must be nonblank strings. Times must include an offset or be integer milliseconds aligned to whole seconds. Impossible dates, out-of-range instants and booleans are invalid. Input is UTF-8 JSON Lines. A tracked non-null attribute is treated as text. Only supplied keys participate in a patch.
- Each delivery stores one copy per event ID. The CRM guarantees identical copies. The earliest surviving delivery determines lateness, even if the days were loaded backwards. Raw day totals retain the count of within-file repeats. A fully empty delivery is still a loaded day.
- The ordered event stream uses UTC then event ID. A replacement starts with empty attributes. A patch inherits from the live version. A delete ends it. A later update can open a new one. A close and open by the same event counts as one applied event. Only customers with at least one version can count as deleted.

### Why replay a late change?

A late change to the plan can affect ten later email-only patches or make another plan change redundant. Replaying just the old and new customers of a corrected delivery also renumbers versions and removes stale rows. Each affected customer costs a read and sort of their events, then a linear replay. Every run still scans the full history to produce the required files. Unchanged exports keep their original modification times.

### What changes at 500 million events a year?

Full CSV exports and local disk I/O become expensive even on quiet days. SQLite also has one writer. Partition the immutable input by delivery day and index membership by event ID. Distribute replay by customer, checkpoint the state before the earliest affected instant and rebuild only the affected suffix. Use transactional partitioned tables with incremental downstream reads. Keep a separate snapshot job for consumers that need complete files.

### What happens on a crash?

Assume one loader process per state folder. The day replacement, counts and history share one SQLite transaction. A failure before commit rolls it back. After commit, a run can regenerate the files even with no new input. Each file is staged and replaced atomically on the same filesystem. A crash between replacements can leave a mixture of snapshots. For readers needing a consistent set, write every export into a versioned directory and atomically switch a single pointer after validation.

### What did C00412 look like at noon UTC on 6 March?

Import `history.csv` as table `history` with timestamp columns as text. All timestamps have the same UTC format, so lexical comparison works.

```sql
SELECT customer_id, version, name, email, country, plan, tier
FROM history
WHERE customer_id = 'C00412'
  AND valid_from <= '2026-03-06T12:00:00Z'
  AND (NULLIF(valid_to, '') IS NULL OR valid_to > '2026-03-06T12:00:00Z');
```

The supplied files return version 4, Wen Quade, DE, pro, with no tier. The interval is half-open. An inclusive end would double-count adjacent versions at the boundary and could include a zero-duration version.

### What if a whole old file arrives again?

Previously seen IDs add to duplicate counts and retain their delivery membership. They create no extra versions. If the original day is later withdrawn, the other copy survives. Track the fraction of valid IDs seen on prior days, compare the overlap with each earlier day and alert on near-complete overlap. Include the two dates, overlap and unexpected volume in the alert.

### What would I ask the CRM team to change?

Request a per-customer sequence number for changes in the same second. Lexical event IDs give repeatable results, but a delete and update in the opposite order can change whether a customer is live. A source sequence would capture that business order.
