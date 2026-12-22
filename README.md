# Incremental Customer History

This Python loader turns daily CRM deliveries into a current customer list and a version history (SCD Type 2). SQLite stores the loaded days, their events and the history. A corrected file replaces that day's contribution, including any events the CRM withdrew.

## Setup and usage

Use Python 3.9 or newer with SQLite support. The standard library is sufficient. From the repository root on macOS or Linux, run the following commands.

```bash
python3 -m venv .venv
source .venv/bin/activate
python loader.py --data data/ --state warehouse/
```

Keep the same state directory for subsequent runs. The loader skips days already loaded. To replace a specific delivery, run

```bash
python loader.py --data data/ --state warehouse/ --day 2026-03-07
```

A missing requested file returns a nonzero exit code. For a full rebuild, choose a new, empty state directory. The loader keeps its database in `state.sqlite` and exports three files in the state directory.

| Output | Contents |
| --- | --- |
| `current.csv` | One row per live customer |
| `history.csv` | All customer versions with UTC validity intervals |
| `summary.json` | Counts across the current deliveries of all loaded days |

## Tests and performance

```bash
python -m unittest discover -v
```

The 17 tests cover timestamp parsing, partial updates, deletion and reinsertion, late events, duplicates, corrections and rollback. One test loads the 14 days in reverse order and compares the three outputs byte for byte with a single full load.

A reference run on Linux with Python 3.12.16 took **0.88 seconds** to load all 14 files (median of three runs, each with fresh state, including process startup and exports). The result was 2,333 live customers, 92 previously live customers now deleted and 26,584 history rows. To time a fresh load locally, run

```bash
state_dir=$(mktemp -d)
time python loader.py --data data/ --state "$state_dir"
cat "$state_dir/summary.json"
```

## Data quality

The 14 files contain 28,097 physical lines. Field counts below cover all 28,031 JSON objects before deduplication, including objects that failed another check. Counts can overlap. A cleaned value differs from its input after whitespace and case normalization or conversion of blank text to null.

| Field | Findings across the supplied files |
| --- | --- |
| Input line | 34 blank lines skipped, 27 broken JSON lines and 5 non-object values counted as malformed |
| `event_id` | 14 missing IDs, 413 additional copies of valid events |
| `customer_id` | 14 blank IDs, 512 IDs needed trimming or uppercasing |
| `op` | 14 invalid operations, 543 operations needed trimming or lowercasing |
| `changed_at` | 15,321 UTC strings ending in Z, 9,948 offset strings, 2,748 epoch millisecond values, 14 invalid |
| `data` | 561 absent, 3 invalid types, 534 included the untracked key `segment` |
| `name` | 1,987 cleaned and 3 explicit nulls |
| `email` | 1,993 cleaned including 10 blanks, 29 explicit nulls |
| `country` | 2,009 cleaned including 13 blanks, 32 explicit nulls |
| `plan` | 1,993 cleaned including 17 blanks, 24 explicit nulls |
| `tier` | First present in the March 9 file, supplied on 4,107 lines and cleaned on 819 |

The 28,063 nonblank lines reconcile to 32 malformed lines, 59 invalid events, 413 duplicate occurrences and 27,559 unique valid events. Of those unique events, 1,058 arrived late, 27,348 changed history and 211 made no change.

## Assumptions and decisions

- IDs must be nonblank strings. Timestamps must specify a time zone or use integer epoch milliseconds aligned to whole seconds. The loader converts all times to UTC before ordering.
- Only the five tracked attributes affect history. Missing or null `data` means an empty object. An insert replaces all attributes. An update retains omitted fields and clears fields supplied as null or blank. An update without a live version opens a new one.
- Copies of the same event ID have identical content, as guaranteed by the CRM. The earliest remaining delivery determines lateness. Two changes at the same second use string order by event ID. The loader retains zero-duration versions.
- One loader process owns each state directory. Unchanged deliveries can be skipped because corrections are requested explicitly with `--day`.

## Design questions

### 1. How does a late event change history?

The loader replays events for customers in the old or new delivery. A late plan change can affect every later update that only changed an email address. Replaying those customers in UTC and event ID order propagates the plan and removes redundant versions. The cost grows with the number of events to sort and replay for affected customers. Each run also exports the full history.

### 2. What changes at 500 million events a year?

Reading and writing full CSV snapshots would become expensive even on quiet days. SQLite also serializes writers. I would partition deliveries by day, track event membership by ID and distribute history processing by customer. Checkpoints before the earliest affected change would let workers replay only later events. Consumers could read incremental changes, with full snapshots generated separately.

### 3. What happens if a reload crashes?

One SQLite transaction covers delivery replacement, history and counts. A failure before commit rolls back those changes. A failure after commit can leave stale exports. Rerunning the loader regenerates them from SQLite. Each file is replaced atomically, but a crash between replacements can leave a mix of old and new files. For consistent publication, I would validate a versioned output directory and atomically switch a single pointer to it.

### 4. What did C00412 look like at noon UTC on March 6?

Import `history.csv` into a table named `history` with UTC timestamps stored as text. The fixed-width format sorts chronologically.

```sql
SELECT customer_id, version, name, email, country, plan, tier
FROM history
WHERE customer_id = 'C00412'
  AND valid_from <= '2026-03-06T12:00:00Z'
  AND (NULLIF(valid_to, '') IS NULL OR valid_to > '2026-03-06T12:00:00Z');
```

The supplied files return version 4, Wen Quade, country DE, plan pro and no tier. The start is inclusive and the end is exclusive. An inclusive end would match two adjacent versions at a change boundary and could also match a zero-duration version.

### 5. How would a full resend be handled and detected?

Already loaded event IDs count as duplicates and create no additional history. Retaining membership in both days keeps an event available if a later correction removes one copy. I would compare each incoming set of valid IDs with earlier deliveries and alert when nearly all IDs from an earlier day appear again. The alert would include both dates and the overlap count.

### 6. Which CRM rule would I change?

I would request a per-customer sequence number for events in the same second. Sorting IDs as strings is repeatable, but the CRM may have issued the events in a different order. For a delete and an update, that difference can decide whether the customer remains live.