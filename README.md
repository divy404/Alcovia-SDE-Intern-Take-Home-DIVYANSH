# Alcovia Assistant Tool Layer

HTTP tool service backing the Alcovia AI assistant for teens, parents, and coaches. Enforces role-based privacy, operational business rules, and deterministic data normalization over the JSON datasets in `data/`.

## Running the Service & Tests

*(Service entrypoint will be finalized in Phase 5.)*

```bash
source .venv/bin/activate
# Verify Phase 1 data store loading:
python -c "from app.store import DataStore; s = DataStore(); print(len(s.students), len(s.sessions))"
```

---

## Phase 1: Data Loading & Normalization (`app/store.py`)

Rather than scattering cleanup logic across endpoints, `DataStore` loads and normalizes all JSON datasets into memory once on startup and on `POST /reset` (protected by a `threading.Lock`).

### Data Findings & Normalization Applied

1. **Deterministic Clock (`meta.json`):**
   * `now` is anchored to `2026-12-21T10:00:00+05:30` (`Asia/Kolkata`). The system clock is never used.
2. **Mixed Timezones (`sessions.json`):**
   * Most sessions use `+05:30`, while `S007` (`2026-12-21T06:00:00Z`) and `S008` (`2026-12-20T12:30:00Z`) are in UTC (`Z`).
   * `parse_ist_datetime()` rejects naive timestamps and normalizes all datetimes to IST (`+05:30`) so chronological filtering/sorting (`S007` = `11:30 IST`, upcoming) is accurate.
3. **Duplicate Session Rows (`sessions.json`):**
   * `S057` appears twice identically. `DataStore._load_sessions()` deduplicates by `session_id` (69 raw rows → 68 unique sessions).
4. **Family-Safe Summaries vs. Internal Notes (`sessions.json`):**
   * `summary_for_family` (`""` or `null`, e.g. `S011`) is normalized to `summary: None`. `internal_note` (including sensitive family notes in `S012` and prompt-injection text in `S010`) is isolated from the `summary` field.
5. **Mixed Dates, Lowercase IDs & Unsorted Logs (`progress_logs.json`):**
   * `L006` (`17/12/2026`), `L023` (`07/12/2026`), and `L042` (`09/11/2026`) use `DD/MM/YYYY` instead of `YYYY-MM-DD`. `parse_flexible_date()` parses both formats and stores canonical `YYYY-MM-DD` strings.
   * `L010` uses lowercase `"st003"`; `normalize_student_id()` normalizes IDs to uppercase (`"ST003"`).
   * Entries are pre-sorted earliest-first by `(date, log_id)`.
6. **Student Name Whitespace & Casing (`students.json`):**
   * `ST011` is stored as `" aarav khanna"`. `clean_name()` collapses extra whitespace and title-cases all-lowercase strings (`"Aarav Khanna"`) without altering mixed-case names such as `"Kiara D'Souza"`.
7. **Other Dataset Edge Cases Identified (Enforced in Phases 2–4):**
   * **Missing records (`ST015`):** Newly joined student (`2026-12-14`) has no entry in `roadmaps.json` or `progress_logs.json`.
   * **Paused student (`ST013`):** Status is `"paused"` with no upcoming sessions.
   * **Stale & cancelled sessions:** `S006` is in the past (`2026-12-15`) but still marked `"scheduled"`; `S009` is in the future (`2026-12-23`) but `"cancelled"`; `S068` (`2027-01-03`) falls inside winter break.
   * **Superseded & internal FAQs (`faqs.json`):** `F017` (`2026-09-01`) supersedes `F002` (reschedule policy: 12h notice, 3/month); `F018` (`2026-07-15`) supersedes `F003` (refund policy); `F016` defines winter break (`Dec 30 – Jan 3`); `F020` and `F021` are `audience: "internal"` (coach-only).
   * **Stale roadmap vs. progress log (`ST002`):** `roadmaps.json` (`updated_at: 2026-12-01`) marks `ST002-G1-M2` as `"done"`, whereas `progress_logs.json` `L057` (`2026-12-18`) notes it is still pending.
8. **Action State & Reset Support:**
   * `DataStore.reset()` restores clean in-memory state from `data/`, resets sequential counters (`T-0001`, `FB-0001`) and monthly reschedule counts, and truncates `actions_log.jsonl`.

---

## Phase 2: Authorization & Privacy Layer (`app/auth.py`)

All identity, ownership, and content-visibility checks are centralized in `app/auth.py` so every tool enforces the same privacy boundaries.

### Decisions & Safeguards Implemented

1. **Structured Tool Errors (`ToolError`):**
   * Enforces the four contract error codes: `forbidden`, `not_found`, `invalid_request`, and `needs_clarification`.
2. **Caller & Role Verification (`validate_caller`):**
   * Validates `role` (`teen`, `parent`, `coach`) and checks `caller_id` against the matching table (`students`, `parents`, or `coaches`). Unknown IDs or role mismatches return `forbidden`.
3. **Privacy-First Student Authorization (`get_authorized_student_ids`, `authorize_student`):**
   * Scopes `teen` callers strictly to themselves, and `parent`/`coach` callers to their linked `student_ids`.
   * Checks caller ownership **before** checking student existence so unauthorized callers receive `forbidden` rather than discovering whether arbitrary `student_id`s exist.
4. **Role-Based Content Filtering:**
   * `can_view_internal_faqs()` and `can_view_internal_session_note()` restrict `audience: "internal"` FAQs (`F020`, `F021`) and session `internal_note` fields (`S010` prompt injection, `S012` sensitive family note) exclusively to `coach` callers.

---

## Phase 3: Read Tools (`app/tools.py`)

Implemented the five read-only tools with strict output field whitelisting matching `data/sample_calls.json`:

1. **`list_students`:** Returns only authorized students (`student_id`, `name`, `grade`, `coach_id`, `status` — excluding `phone`, `parent_ids`, `joined_on`), with trimmed case-insensitive `name` filtering (`ST011` and `ST003` both match `"Aarav"`).
2. **`get_roadmap`:** Authorizes student access and returns `not_found` for `ST015` (who has no roadmap yet) rather than fabricating milestones.
3. **`list_sessions`:** Sorts earliest-first in IST. `upcoming` strictly requires `status == "scheduled"` and `start >= now` (excluding past-stale `S006` and cancelled `S009`, while including UTC `S007` at `11:30 IST`). `internal_note` is never returned so `S012` family privacy and `S010` prompt-injection strings never enter model context.
4. **`get_progress`:** Filters inclusively on `YYYY-MM-DD` `from`/`to` bounds (rejecting `from > to`), returning pre-sorted normalized logs (`L006`, `L010`, `L023`, `L042`) and `{ "entries": [] }` for `ST015`.
5. **`search_faqs`:** Excludes `audience: "internal"` entries for non-coaches, deduplicates superseded questions keeping the latest `updated_at` (`F017` over `F002`, `F018` over `F003`), and ranks by keyword/phrase relevance (returning `[]` when nothing matches).


