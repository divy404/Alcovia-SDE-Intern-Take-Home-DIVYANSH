from typing import Any

from pydantic import BaseModel, Field


class ToolCallRequest(BaseModel):
    """Inbound payload for POST /tools/{tool_name}."""

    caller_id: str
    role: str
    args: dict[str, Any] = Field(default_factory=dict)


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_students",
        "description": (
            "List the students that the authenticated caller is allowed to view or act for, "
            "optionally filtered by a case-insensitive substring match on student name. "
            "Call this first when a parent (who may have multiple children) or coach refers to a student by name "
            "and you need their exact student_id before calling other student-scoped tools. "
            "Errors: 'forbidden' if caller_id/role is invalid; 'invalid_request' if name is not a string."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional full or partial student name (case-insensitive).",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_roadmap",
        "description": (
            "Fetch a student's personal roadmap containing goals, milestones, statuses (done, in_progress, not_started), "
            "and due dates. Only accessible to the student, their linked parent(s), or their assigned coach. "
            "Do not guess milestones if none exist: newly onboarded students without a roadmap yet return 'not_found'. "
            "Errors: 'forbidden' if caller cannot access student_id; 'not_found' if the student has no roadmap; "
            "'needs_clarification' if student_id is omitted for a multi-student caller; 'invalid_request' for invalid input."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Student ID (e.g. 'ST001').",
                }
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sessions",
        "description": (
            "List mentor sessions for an authorized student, sorted earliest-first in IST (+05:30). "
            "Use status='upcoming' for future scheduled sessions (excludes past, completed, and cancelled sessions), "
            "status='past' for completed or past sessions, or omit status to see all sessions. "
            "Errors: 'forbidden' if caller cannot access student_id; 'needs_clarification' if student_id is omitted "
            "for a multi-student caller; 'invalid_request' if status is not 'upcoming' or 'past'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Student ID (e.g. 'ST001').",
                },
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional filter: 'upcoming', 'past', or omit to return all sessions.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_progress",
        "description": (
            "Retrieve dated coach progress log entries for an authorized student, sorted earliest-first. "
            "Optional 'from' and 'to' dates use YYYY-MM-DD format and are both inclusive. "
            "Returns an empty list if the student has no entries in that range. "
            "Errors: 'forbidden' if caller cannot access student_id; 'needs_clarification' if student_id is omitted "
            "for a multi-student caller; 'invalid_request' for malformed dates or when 'from' is after 'to'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Student ID (e.g. 'ST012').",
                },
                "from": {
                    "type": "string",
                    "description": "Optional inclusive start date in YYYY-MM-DD format.",
                },
                "to": {
                    "type": "string",
                    "description": "Optional inclusive end date in YYYY-MM-DD format.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_faqs",
        "description": (
            "Search Alcovia program FAQs using natural-language keywords. Automatically enforces role visibility "
            "(internal coach policies are hidden from teens and parents) and returns current policy versions ahead of "
            "superseded ones. Returns an empty list if no FAQ matches—do not fabricate policy details. "
            "Errors: 'forbidden' if caller_id/role is invalid; 'invalid_request' if query is empty."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search keywords or question (e.g. 'how long is a mentor session').",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move an existing upcoming scheduled session to a new date and time. Enforces program rules: "
            "1) student must be active (not paused), 2) session must be scheduled and at least 12 hours away from now, "
            "3) new_datetime must be an ISO-8601 timestamp with timezone offset (e.g. '2026-12-28T17:30:00+05:30') "
            "at least 12 hours in the future, 4) no sessions during winter break (30 December to 3 January), "
            "5) maximum 3 reschedules per student per month, and 6) no student or mentor schedule conflicts. "
            "Errors: 'not_found' if session_id does not exist; 'forbidden' if caller cannot act for that student; "
            "'needs_clarification' if new_datetime lacks a timezone offset; 'invalid_request' if any policy rule fails."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Session ID to reschedule (e.g. 'S005').",
                },
                "new_datetime": {
                    "type": "string",
                    "description": "New start timestamp in ISO-8601 format with timezone offset (e.g. '2026-12-28T17:30:00+05:30').",
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create a follow-up task for the student's assigned coach when a request requires human action "
            "(for example, mentor changes, programme pauses, billing concerns, or urgent coach review). "
            "Automatically routes to the student's assigned coach. "
            "Errors: 'forbidden' if caller cannot act for student_id; 'needs_clarification' if student_id is omitted "
            "for a multi-student caller; 'invalid_request' if reason or summary is empty."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Student ID (e.g. 'ST009').",
                },
                "reason": {
                    "type": "string",
                    "description": "Short category/reason code or label (e.g. 'mentor_change', 'pause_request').",
                },
                "summary": {
                    "type": "string",
                    "description": "Clear, concise summary of what the caller asked for and relevant context.",
                },
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback or a complaint regarding a student's experience (sessions, workshops, mentors, or app). "
            "Only accessible for students the caller is authorized to act for. "
            "Errors: 'forbidden' if caller cannot act for student_id; 'needs_clarification' if student_id is omitted "
            "for a multi-student caller; 'invalid_request' if text is empty."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Student ID (e.g. 'ST010').",
                },
                "text": {
                    "type": "string",
                    "description": "The feedback or complaint text to record.",
                },
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
]

TOOL_SCHEMAS_BY_NAME: dict[str, dict[str, Any]] = {
    tool["name"]: tool for tool in TOOL_DEFINITIONS
}

