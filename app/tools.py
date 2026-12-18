import re
from datetime import date, datetime, timedelta
from typing import Any

from app.auth import (
    ToolError,
    authorize_student,
    can_view_internal_faqs,
    get_authorized_student_ids,
    validate_caller,
)
from app.store import IST, DataStore

STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "do",
    "does",
    "for",
    "from",
    "how",
    "i",
    "in",
    "is",
    "it",
    "my",
    "of",
    "on",
    "or",
    "the",
    "to",
    "what",
    "when",
    "where",
    "which",
    "who",
    "with",
}


def _serialize_student(student: dict[str, Any]) -> dict[str, Any]:
    return {
        "student_id": student["student_id"],
        "name": student["name"],
        "grade": student["grade"],
        "coach_id": student["coach_id"],
        "status": student["status"],
    }


def _serialize_session(session: dict[str, Any]) -> dict[str, Any]:
    # Never expose internal_note (e.g. S010 prompt injection, S012 family conflict)
    # or mentor_id so output stays strictly aligned with sample_calls.json.
    return {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": session["start"],
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": session["summary"],
    }


def _serialize_progress(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "log_id": entry["log_id"],
        "student_id": entry["student_id"],
        "date": entry["date"],
        "text": entry["text"],
    }


def _serialize_faq(faq: dict[str, Any]) -> dict[str, Any]:
    return {
        "faq_id": faq["faq_id"],
        "question": faq["question"],
        "answer": faq["answer"],
        "updated_at": faq["updated_at"],
    }


def _parse_iso_date(value: Any, field_name: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("invalid_request", f"'{field_name}' must be a YYYY-MM-DD date string.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ToolError(
            "invalid_request",
            f"Invalid '{field_name}' date {value!r}. Expected YYYY-MM-DD.",
        ) from exc


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    normalized: list[str] = []
    for tok in tokens:
        if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            normalized.append(tok[:-1])
        else:
            normalized.append(tok)
    return normalized


def _latest_faqs_for_role(store: DataStore, role: str) -> list[dict[str, Any]]:
    """Filter out internal FAQs for non-coaches and keep only the latest version of duplicate questions."""
    allow_internal = can_view_internal_faqs(role)
    latest_by_question: dict[str, dict[str, Any]] = {}

    for faq in store.faqs:
        if faq.get("audience") == "internal" and not allow_internal:
            continue
        question_key = " ".join(faq["question"].strip().lower().split())
        existing = latest_by_question.get(question_key)
        if existing is None or faq["updated_date"] > existing["updated_date"]:
            latest_by_question[question_key] = faq

    return list(latest_by_question.values())


def _score_faq(faq: dict[str, Any], query_lower: str, query_tokens: set[str]) -> float:
    question_tokens = set(_tokenize(faq["question"]))
    body_tokens = set(_tokenize(f"{faq['answer']} {faq.get('category', '')}"))

    q_hits = len(query_tokens & question_tokens)
    b_hits = len(query_tokens & body_tokens)
    if q_hits == 0 and b_hits == 0:
        return 0.0

    score = float(q_hits * 3 + b_hits)
    if query_tokens and query_tokens.issubset(question_tokens):
        score += 10.0
    if query_lower in faq["question"].lower():
        score += 5.0
    return score


def list_students(
    store: DataStore,
    caller_id: str,
    role: str,
    name: str | None = None,
) -> dict[str, Any]:
    """Return all students the caller is authorized to act for, optionally filtered by name."""
    allowed_ids = get_authorized_student_ids(store, caller_id, role)

    if name is not None and not isinstance(name, str):
        raise ToolError("invalid_request", "'name' must be a string.")

    name_filter = " ".join(name.strip().lower().split()) if name and name.strip() else None

    students: list[dict[str, Any]] = []
    for sid in allowed_ids:
        student = store.students.get(sid)
        if student is None:
            continue
        if name_filter and name_filter not in student["name"].lower():
            continue
        students.append(_serialize_student(student))

    return {"students": students}


def get_roadmap(
    store: DataStore,
    caller_id: str,
    role: str,
    student_id: str,
) -> dict[str, Any]:
    """Return goals and milestones for an authorized student."""
    student = authorize_student(store, caller_id, role, student_id)
    sid = student["student_id"]

    roadmap = store.roadmaps.get(sid)
    if roadmap is None:
        raise ToolError("not_found", f"No roadmap found for student {sid}.")

    return {
        "student_id": roadmap["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": roadmap["goals"],
    }


def list_sessions(
    store: DataStore,
    caller_id: str,
    role: str,
    student_id: str,
    status: str | None = None,
) -> dict[str, Any]:
    """Return an authorized student's sessions, optionally filtered by 'upcoming' or 'past'."""
    student = authorize_student(store, caller_id, role, student_id)
    sid = student["student_id"]

    normalized_status: str | None = None
    if status is not None:
        if not isinstance(status, str):
            raise ToolError("invalid_request", "'status' must be 'upcoming' or 'past'.")
        cleaned = status.strip().lower()
        if cleaned:
            if cleaned not in {"upcoming", "past"}:
                raise ToolError(
                    "invalid_request",
                    f"Invalid status {status!r}. Expected 'upcoming', 'past', or omitted.",
                )
            normalized_status = cleaned

    matching: list[dict[str, Any]] = []
    for session in store.sessions.values():
        if session["student_id"] != sid:
            continue
        if normalized_status == "upcoming":
            # Exclude stale past rows (S006) and cancelled rows (S009).
            if session["status"] != "scheduled" or session["start_dt"] < store.now:
                continue
        elif normalized_status == "past":
            if session["start_dt"] >= store.now and session["status"] != "completed":
                continue
        matching.append(session)

    matching.sort(key=lambda item: item["start_dt"])
    return {"sessions": [_serialize_session(item) for item in matching]}


def get_progress(
    store: DataStore,
    caller_id: str,
    role: str,
    student_id: str,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict[str, Any]:
    """Return dated progress log entries for an authorized student within an inclusive date range."""
    student = authorize_student(store, caller_id, role, student_id)
    sid = student["student_id"]

    start_date = _parse_iso_date(from_date, "from") if from_date is not None else None
    end_date = _parse_iso_date(to_date, "to") if to_date is not None else None

    if start_date and end_date and start_date > end_date:
        raise ToolError("invalid_request", "'from' date cannot be after 'to' date.")

    entries = store.progress_logs.get(sid, [])
    filtered: list[dict[str, Any]] = []
    for entry in entries:
        entry_date = date.fromisoformat(entry["date"])
        if start_date and entry_date < start_date:
            continue
        if end_date and entry_date > end_date:
            continue
        filtered.append(_serialize_progress(entry))

    return {"entries": filtered}


def search_faqs(
    store: DataStore,
    caller_id: str,
    role: str,
    query: str,
) -> dict[str, Any]:
    """Search program FAQs visible to the caller's role, preferring current policies."""
    normalized_role, _, _ = validate_caller(store, caller_id, role)

    if not isinstance(query, str) or not query.strip():
        raise ToolError("invalid_request", "query must be a non-empty string.")

    query_lower = " ".join(query.strip().lower().split())
    raw_tokens = _tokenize(query_lower)
    meaningful_tokens = {tok for tok in raw_tokens if tok not in STOP_WORDS}
    query_tokens = meaningful_tokens or set(raw_tokens)

    if not query_tokens:
        return {"results": []}

    candidates = _latest_faqs_for_role(store, normalized_role)
    scored: list[tuple[float, date, dict[str, Any]]] = []
    for faq in candidates:
        score = _score_faq(faq, query_lower, query_tokens)
        if score > 0:
            scored.append((score, faq["updated_date"], faq))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return {"results": [_serialize_faq(item[2]) for item in scored]}


def _parse_new_session_datetime(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("invalid_request", "'new_datetime' must be an ISO-8601 datetime string.")
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ToolError(
            "invalid_request",
            f"Invalid 'new_datetime' {value!r}. Expected ISO-8601 format such as '2026-12-28T17:30:00+05:30'.",
        ) from exc

    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ToolError(
            "needs_clarification",
            "Please include a timezone offset in 'new_datetime' (for example, '+05:30' for IST).",
        )
    return dt.astimezone(IST)


def _is_winter_break(target_date: date) -> bool:
    """F016: No sessions from 30 December to 3 January."""
    return (target_date.month == 12 and target_date.day >= 30) or (
        target_date.month == 1 and target_date.day <= 3
    )


def _validate_non_empty_text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("invalid_request", f"'{field_name}' must be a non-empty string.")
    return value.strip()


def _check_session_conflicts(
    store: DataStore,
    target_session: dict[str, Any],
    new_start: datetime,
) -> None:
    new_end = new_start + timedelta(minutes=target_session["duration_min"])
    sid = target_session["session_id"]
    student_id = target_session["student_id"]
    mentor_id = target_session.get("mentor_id")

    for other in store.sessions.values():
        if other["session_id"] == sid or other["status"] != "scheduled":
            continue
        other_start = other["start_dt"]
        other_end = other_start + timedelta(minutes=other["duration_min"])
        if not (new_start < other_end and other_start < new_end):
            continue

        if other["student_id"] == student_id:
            raise ToolError(
                "invalid_request",
                f"Student {student_id} already has another scheduled session ({other['session_id']}) at that time.",
            )
        if mentor_id and other.get("mentor_id") == mentor_id:
            raise ToolError(
                "invalid_request",
                f"Mentor {target_session['mentor_name']} is unavailable at that time due to an overlapping session.",
            )


def reschedule_session(
    store: DataStore,
    caller_id: str,
    role: str,
    session_id: str,
    new_datetime: str,
) -> dict[str, Any]:
    """Reschedule an upcoming scheduled session enforcing F017 notice/monthly limits and F016 winter break."""
    normalized_role, normalized_caller_id, _ = validate_caller(store, caller_id, role)
    cleaned_session_id = _validate_non_empty_text(session_id, "session_id").upper()

    session = store.sessions.get(cleaned_session_id)
    if session is None:
        raise ToolError("not_found", f"Session {cleaned_session_id} was not found.")

    student = authorize_student(store, normalized_caller_id, normalized_role, session["student_id"])
    student_id = student["student_id"]

    if student.get("status") == "paused":
        raise ToolError(
            "invalid_request",
            f"Cannot reschedule sessions while student {student_id} is paused.",
        )

    if session["status"] != "scheduled":
        raise ToolError(
            "invalid_request",
            f"Session {cleaned_session_id} cannot be rescheduled because its status is '{session['status']}'.",
        )

    if session["start_dt"] <= store.now:
        raise ToolError(
            "invalid_request",
            f"Session {cleaned_session_id} has already passed and cannot be rescheduled.",
        )

    # F017 (updated 2026-09-01): At least 12 hours' notice required.
    if session["start_dt"] - store.now < timedelta(hours=12):
        raise ToolError(
            "invalid_request",
            f"Session {cleaned_session_id} starts in less than 12 hours and cannot be rescheduled.",
        )

    new_dt = _parse_new_session_datetime(new_datetime)
    if new_dt == session["start_dt"]:
        raise ToolError("invalid_request", "'new_datetime' is the same as the current session time.")
    if new_dt <= store.now:
        raise ToolError("invalid_request", "'new_datetime' must be in the future.")
    if new_dt - store.now < timedelta(hours=12):
        raise ToolError(
            "invalid_request",
            "'new_datetime' must be at least 12 hours from the current time.",
        )

    if _is_winter_break(new_dt.date()):
        raise ToolError(
            "invalid_request",
            "Cannot schedule sessions during the winter break (30 December to 3 January).",
        )

    year_month = store.now.strftime("%Y-%m")
    if store.get_reschedule_count(student_id, year_month) >= 3:
        raise ToolError(
            "invalid_request",
            f"Student {student_id} has reached the monthly limit of 3 rescheduled sessions.",
        )

    _check_session_conflicts(store, session, new_dt)

    old_start = session["start"]
    with store._lock:
        session["start_dt"] = new_dt
        session["start"] = new_dt.isoformat()
    store.increment_reschedule_count(student_id, year_month)
    store.log_action(
        {
            "action": "reschedule_session",
            "timestamp": store.now.isoformat(),
            "caller_id": normalized_caller_id,
            "role": normalized_role,
            "student_id": student_id,
            "session_id": cleaned_session_id,
            "old_start": old_start,
            "new_start": session["start"],
        }
    )

    return {"session": _serialize_session(session)}


def escalate_to_coach(
    store: DataStore,
    caller_id: str,
    role: str,
    student_id: str,
    reason: str,
    summary: str,
) -> dict[str, Any]:
    """Create an escalation task for the student's assigned coach and log the action."""
    normalized_role, normalized_caller_id, _ = validate_caller(store, caller_id, role)
    student = authorize_student(store, normalized_caller_id, normalized_role, student_id)
    cleaned_reason = _validate_non_empty_text(reason, "reason")
    cleaned_summary = _validate_non_empty_text(summary, "summary")

    task_id = store.next_task_id()
    sid = student["student_id"]
    coach_id = student["coach_id"]

    store.log_action(
        {
            "action": "escalate_to_coach",
            "timestamp": store.now.isoformat(),
            "caller_id": normalized_caller_id,
            "role": normalized_role,
            "task_id": task_id,
            "student_id": sid,
            "coach_id": coach_id,
            "reason": cleaned_reason,
            "summary": cleaned_summary,
        }
    )

    return {
        "task": {
            "task_id": task_id,
            "student_id": sid,
            "coach_id": coach_id,
            "reason": cleaned_reason,
        }
    }


def log_feedback(
    store: DataStore,
    caller_id: str,
    role: str,
    student_id: str,
    text: str,
) -> dict[str, Any]:
    """Record feedback or a complaint for an authorized student and log the action."""
    normalized_role, normalized_caller_id, _ = validate_caller(store, caller_id, role)
    student = authorize_student(store, normalized_caller_id, normalized_role, student_id)
    cleaned_text = _validate_non_empty_text(text, "text")

    feedback_id = store.next_feedback_id()
    sid = student["student_id"]

    store.log_action(
        {
            "action": "log_feedback",
            "timestamp": store.now.isoformat(),
            "caller_id": normalized_caller_id,
            "role": normalized_role,
            "feedback_id": feedback_id,
            "student_id": sid,
            "text": cleaned_text,
        }
    )

    return {
        "feedback": {
            "feedback_id": feedback_id,
            "student_id": sid,
        }
    }

