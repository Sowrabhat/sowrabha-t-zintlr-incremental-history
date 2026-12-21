# Incremental Customer History

## Background
Our CRM system does not give us its database. Instead, every night it exports a **change file** for the day:
one line per change (a customer was created, edited or deleted). The analytics team needs two tables from it:
- **current**: every customer as they are now, and
- **history**: every version a customer has ever had, with the time range it was valid
  (a "slowly changing dimension, type 2").

The export is not perfect. Changes arrive **late** (a change from Monday can show up in Wednesday's file),
some are **sent twice**, times are written with **different time zones**, a file can be **re-delivered** with
corrections, and new attributes appear over time. The tables must still be exactly right, and the loader runs
every day, so it must be **incremental**: each run adds what is new to what was loaded before.

You get 14 days of change files in [`data/`](data/): `changes_2026-03-01.jsonl` … `changes_2026-03-14.jsonl`,
about **2,400 customers** and **28,000 lines**.

## The data
Each line is one JSON event:
```json
{"event_id": "evt_3f9a0c12be", "customer_id": "C00412", "op": "update",
 "changed_at": "2026-03-04T15:52:31+05:30", "data": {"plan": "pro", "email": "mira.sato7@example.com"}}
```

| field | meaning |
|---|---|
| `event_id` | unique id of the change |
| `customer_id` | the customer |
| `op` | `insert`, `update` or `delete` |
| `changed_at` | when the change happened in the CRM |
| `data` | the customer's attributes (see the rules for what each `op` carries) |

**Known facts from the CRM team** (everything else, you'll have to work out from the data):
- The attributes we track are `name`, `email`, `country`, `plan` and `tier`. Ignore any other key inside `data`.
- Newer exports can carry attributes that older exports did not have. Before an attribute is known, its value is `null`.
- `changed_at` is written in one of these forms: `2026-03-04T10:22:31Z`, `2026-03-04T15:52:31+05:30`
  (any `+HH:MM` / `-HH:MM` offset), or a JSON **integer** with epoch **milliseconds** (`1772619751000`).
  Times have whole seconds.
- The file of day `D` holds the changes exported on day `D`. Most of them happened on day `D` (in UTC), but some
  are delivered **late**, up to 3 days after they happened.
- When the CRM re-sends an event, the copy is **identical** (same `event_id`, same content), in the same file or in a later one.
- An `update` carries **only the fields that changed**.
- Lines inside a file are only roughly in time order.
- The files may contain broken lines.

---

## What to build
A command-line Python program `loader.py` that keeps a small "warehouse" in a **state folder** that it owns
(store whatever you like inside it: SQLite, Parquet, JSON, CSV …) and, **after every run**, writes three output
files into that folder.

```bash
python loader.py --data data/ --state warehouse/                     # load every day file not loaded yet
python loader.py --data data/ --state warehouse/ --day 2026-03-07    # (re)load just that day's file
```

### Rules
**1. Reading a line**
- A blank line is ignored (not counted).
- A line that is not a JSON object is **malformed**: skipped and counted.
- A JSON object is an **invalid** event (skipped and counted) when: `event_id` is missing or empty; `customer_id`
  is missing or empty; `op` is not `insert` / `update` / `delete`; `changed_at` is missing or not in one of the forms
  above; or `data` is present but not an object (a missing or `null` `data` counts as `{}`).
- Before checking: `event_id` is trimmed; `customer_id` is trimmed and upper-cased; `op` is trimmed and lower-cased.
- A valid event whose `event_id` was already seen in a loaded file (the same file or another one) is a
  **duplicate**: it is counted and used only once.

**2. Cleaning the values** (always before anything is compared)

| attribute | cleaned value |
|---|---|
| all | trimmed, runs of whitespace collapsed into one space; an empty result is `null` |
| `email` | lower case |
| `country` | upper case |
| `plan`, `tier` | lower case |
| `name` | letter case kept as it is |

**3. Building the history.** History is defined on the set of **all valid, unique events of all loaded days**,
taken in order of `changed_at` **in UTC**; events with the same `changed_at` are ordered by `event_id`
(plain string order). Go through them one by one, per customer. A customer is **live** when it has an open version.

| event | customer is live | customer is not live (never seen, or deleted) |
|---|---|---|
| `insert` | **full replacement**: the new row is the event's attributes, an attribute missing from `data` becomes `null` | opens a new version with the event's attributes (missing ones `null`) |
| `update` | the new row is the current row with the event's attributes applied: a **missing key = unchanged**, an explicit `null` (or a value that cleans to `null`) = set to `null` | **upsert**: opens a new version with the event's attributes, the others `null` |
| `delete` | closes the open version; the customer is no longer live | nothing happens |

- When an `insert` / `update` for a live customer gives a row **equal to the current row** (after cleaning), nothing
  happens: **no new version**. Otherwise the open version is closed and a new one is opened.
- A version opened by an event has `valid_from` = that event's `changed_at`. It is closed by the next event that
  changes the customer: `valid_to` = that event's `changed_at`. An open version has no `valid_to`.
- A `delete` followed later by an `insert` gives a new version, even if the values are the same as before.
- A version can have `valid_from` equal to `valid_to` (two changes at the same second). Keep it.
- The `data` of a `delete` is ignored.

**4. Incremental loading**
- Without `--day`: load every file in `--data` named `changes_YYYY-MM-DD.jsonl` whose day is **not loaded yet**
  (other files are ignored). The day of a file comes from its name. Running again with nothing new must change nothing.
- With `--day YYYY-MM-DD`: (re)load that day's file. If the day was loaded before, this is a **corrected
  re-delivery**: all events that came from the old version of that file are **replaced** by the events of the new
  file (events that are also in other loaded files stay, of course). If the file does not exist, exit with a non-zero code.
- Days can arrive in any order (a missing day may be delivered after later days), and a late event can belong
  to the middle of a customer's history. **The result after any sequence of runs must be the same as loading
  the same final set of files in one run into an empty state folder.**

### Required interface (must match exactly)
We check every submission **automatically**, by running your loader many times on fresh state folders.
`loader.py` must sit at the **root** of your repo and run as shown above. It must create the state folder if it
does not exist, exit with code `0` on success, and after **every** run write these three files into the state folder:

**`<state>/current.csv`**: one row per **live** customer, sorted by `customer_id`, exactly these columns:
```
customer_id,name,email,country,plan,tier,updated_at
C00412,Mira Sato,mira.sato7@example.com,IN,pro,gold,2026-03-12T08:14:02Z
```
`updated_at` = `valid_from` of the customer's open version.

**`<state>/history.csv`**: one row per version, sorted by `customer_id`, then `version`, exactly these columns:
```
customer_id,version,name,email,country,plan,tier,valid_from,valid_to,is_current
C00412,1,Mira Sato,mira.sato@example.com,IN,free,,2026-03-01T09:00:00Z,2026-03-04T10:22:31Z,false
C00412,2,Mira Sato,mira.sato7@example.com,IN,pro,,2026-03-04T10:22:31Z,2026-03-12T08:14:02Z,false
C00412,3,Mira Sato,mira.sato7@example.com,IN,pro,gold,2026-03-12T08:14:02Z,,true
```
- `version` counts 1, 2, 3 … per customer, in time order.
- `is_current` is `true` for an open version, otherwise `false`.
- All times in UTC as `YYYY-MM-DDTHH:MM:SSZ`. A `null` is an empty cell.

**`<state>/summary.json`**: exactly these keys, describing **all loaded days together** (not only the last run):
```json
{
  "days_loaded": ["2026-03-01", "2026-03-02"],
  "lines_read": 0,
  "malformed_lines": 0,
  "invalid_events": 0,
  "duplicate_events": 0,
  "valid_events": 0,
  "late_events": 0,
  "events_applied": 0,
  "events_no_change": 0,
  "customers_live": 0,
  "customers_deleted": 0,
  "history_rows": 0
}
```
- `days_loaded`: sorted.
- `lines_read`: non-blank lines in the loaded day files (for a re-delivered day: its current file).
  `lines_read = malformed_lines + invalid_events + duplicate_events + valid_events`.
- `valid_events`: unique valid events (each `event_id` once).
- `late_events`: unique valid events whose `changed_at` date **in UTC** is before the day of the earliest loaded
  file they appear in.
- `events_applied`: unique valid events that opened or closed a version. `events_no_change`: the others.
  `events_applied + events_no_change = valid_events`.
- `customers_live`: rows in `current.csv`. `customers_deleted`: customers that have history but are not live.
  `history_rows`: rows in `history.csv`.

### Requirements
1. **Follow the rules above exactly.** Where the data surprises you and the rules don't say what to do,
   decide, and write the decision in your README.
2. **Incremental and safe to re-run**: a run with nothing new changes nothing; re-delivering a day replaces it.
3. **Fast enough**: loading all 14 days into an empty state folder must take **under 60 seconds** on a normal laptop.
4. **Keep the logic in small, testable functions** and **write tests**, at least for: timestamp parsing, partial
   updates and nulls, "no real change", delete and re-insert, a late event, and "one day per run = all at once".
5. **Look at the data first.** Put a short **data-quality table** in your README: what you found per field and how many lines it affected.
6. **Print a short summary** at the end of a run.
7. Python 3.9+. The standard library is enough (`sqlite3`, `json`, `csv`); pandas or DuckDB are allowed if you prefer.

---

## In your README, answer briefly
1. A late event belongs to the middle of a customer's history. Did you **replay** (rebuild) or **patch** the history
   in place? Why, and what does your choice cost as the data grows?
2. The CRM grows to **500 million events** a year. What breaks first in your design, and what would you change?
3. The process dies halfway through re-loading a day. What state is your warehouse in? How would you make a
   day reload **atomic**?
4. A downstream analyst asks: "what did customer `C00412` look like on 2026-03-06 at 12:00 UTC?" Write the query
   (SQL or pandas) on `history.csv`, and say what goes wrong with `valid_from <= t <= valid_to`.
5. The CRM accidentally re-sends the **whole file of an old day** inside today's file. What does your loader do
   with it, and how would you **detect** it and alert someone?
6. Which rule in this task would you push back on with the CRM team, and why?

## How to submit

### 1. Follow the required interface exactly
Every submission is first checked **automatically**, then reviewed by a person.
Follow the **"Required interface"** section above exactly. If a file name, command or
output format is different, the automatic check fails even if your logic is correct.
`loader.py` must be at the **root** of your repo.

Test your own work properly before submitting. Writing your own tests is part of the job.

### 2. Git and GitHub (mandatory)
- Create a **public** GitHub repo for this task, named **`<your-full-name>-zintlr-incremental-history`**
  (lowercase, words joined with `-`), e.g. `riya-sharma-zintlr-incremental-history`.
- Commit as you go. We **read your commit history**: small commits with clear messages are better than one big "final" commit.
- Do the work on a **feature branch** and open a **Pull Request** into `main`. Write a proper PR description:
  what you did, how to run it and what you would improve with more time. **Do not merge it yourself.**
- **To submit:** email your recruiter the **link to your GitHub repo** and the **link to your Pull Request**.
  Don't send a zip; we'll review the code directly on GitHub.
- **Don't push anything after the deadline.** We review the last commit made before the deadline.

### 3. AI coding tools are allowed (and encouraged)
Use Claude, Cursor, Copilot, ChatGPT or anything else you like.
But **you must understand every line you submit.** In the follow-up call we'll ask you to explain and change your code live.

Add a short `AI_USAGE.md` to your repo:
- Which tools you used and for what
- One thing the AI got **wrong** or you had to correct, and how you noticed

### 4. README
Your repo needs a `README.md` with:
- How to install and run it (exact commands)
- How to run your tests
- Any assumptions or decisions you made, and why

### 5. Ask questions
If something is unclear, email your recruiter. Asking a good question is a plus, not a minus.
If you can't get an answer in time, **write down your assumption** in your README and move on.

### 6. Follow-up call (~20 min)
If shortlisted, you'll walk us through your solution, and we'll ask you to make a small change live.

## What we look for (in order)
1. **It works** and handles the bad cases, not just the happy path
2. **You understand it**: you can explain why, not just what
3. **Clean, readable code** with sensible structure and names
4. **Tests** for the important parts
5. **Clear communication**: README, PR description, commit messages

You do **not** need to finish everything to be shortlisted. A smaller, solid and well-explained
solution beats a big, half-working one. If you run out of time, list what's left in the PR description.

## Extra rules for this task
- **Don't commit your state folder or the output files**, only the code. We'll run your loader ourselves.
- Keep the `data/` folder in your repo as you received it.

**Suggested time:** ~2 days.
