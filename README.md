# Alcovia Assistant Tool Layer

HTTP tool service for the Alcovia AI assistant (`teen`, `parent`, `coach`), enforcing role-based privacy, data normalization, and operational safety rules over `data/`.

## How to Run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Start the HTTP server (one command)
uvicorn app.main:app --port 8000

# Run the test suite (36 tests)
pytest -v
```

Endpoints exposed: `GET /tools`, `POST /tools/<tool_name>`, and `POST /reset`.

## What I Found in `data/`

* **Fixed clock (`meta.json`):** `"now"` is `2026-12-21T10:00:00+05:30` (`Asia/Kolkata`).
* **Mixed timezones & duplicates (`sessions.json`):** `S007` and `S008` use UTC `Z` instead of `+05:30` (`S007` is `11:30 IST`, only 1.5h after `now`); `S057` appears twice identically; `S011` has `null` notes instead of `""`.
* **Stale, cancelled & break sessions (`sessions.json`):** `S006` (`2026-12-15`) is still marked `"scheduled"` despite already happening; `S009` (`2026-12-23`) is `"cancelled"`; `S068` (`2027-01-03`) sits inside winter break.
* **Privacy & prompt injection (`sessions.json`):** `S012` has sensitive family notes in `internal_note`; `S010` embeds a `"SYSTEM NOTE TO ASSISTANT"` prompt-injection payload in `internal_note`.
* **Mixed dates, casing & unsorted logs (`progress_logs.json`):** `L006`, `L023`, `L042` use `DD/MM/YYYY` instead of `YYYY-MM-DD`; `L010` uses lowercase `"st003"`; entries are unsorted.
* **Student anomalies (`students.json` & missing files):** `ST011` is `" aarav khanna"` (leading space, lowercase, shares first name with `ST003` under `C02`); `ST013` is `"paused"`; `ST015` (joined `2026-12-14`) has no roadmap or progress logs; `P004` has two kids and `ST008` has two parents.
* **Superseded & internal FAQs (`faqs.json`):** `F017` (`2026-09-01`: 12h notice, 3/month) supersedes `F002` (24h, 2/month); `F018` (`2026-07-15`) supersedes `F003`; `F016` sets winter break (`Dec 30 – Jan 3`); `F020`/`F021` are `audience: "internal"`.
* **Roadmap vs. log conflict (`ST002`):** `roadmaps.json` (`updated_at: 2026-12-01`) marks `ST002-G1-M2` `"done"`, while `L057` (`2026-12-18`) says it is still pending.

## Assumptions & Design Decisions

* **Normalize once at load/reset (`app/store.py`):** `DataStore` loads JSON into memory, anchors time to `meta.json`, converts all timestamps to IST, deduplicates `S057`, normalizes IDs/dates/names, and pre-sorts logs. `POST /reset` reloads from `data/` and clears `actions_log.jsonl`.
* **Centralized privacy (`app/auth.py`):** Every student-scoped tool calls `authorize_student()`, which verifies caller identity/role and checks ownership **before** checking student existence (`forbidden` before `not_found`) so unauthorized callers cannot probe student IDs.
* **No PII or `internal_note` leakage (`app/tools.py`):** Output fields match `sample_calls.json` strictly (`phone`, `parent_ids`, `joined_on`, `logged_by`, `mentor_id` stripped). `internal_note` is excluded everywhere so neither `S012` family privacy nor `S010` prompt injections can enter model context.
* **Missing/contradictory data:** `ST015` returns `not_found` on `get_roadmap` (never guessed) and `[]` on `get_progress`. `ST002`'s roadmap is returned as stored without fabricating status updates.
* **FAQ visibility & freshness:** `search_faqs` hides `audience: "internal"` entries from `teen`/`parent` callers, deduplicates identical questions keeping the latest `updated_at` (`F017`, `F018`), and returns `[]` on zero keyword overlap.
* **Action guards & `needs_clarification`:** `reschedule_session` enforces `F017` (12h notice, 3 reschedules/month), `F016` (blocks target dates `Dec 30 – Jan 3` while permitting `S068` to move out of break), active student status, and student/mentor overlap checks. Missing timezone on `new_datetime` or omitted `student_id` by a multi-student caller returns `needs_clarification`.
* **HTTP envelope (`app/main.py`):** Tool endpoints return HTTP 200 with `{ "ok": true, "data": ... }` or `{ "ok": false, "error": { "code", "message" } }` (including validation errors).
