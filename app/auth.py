from typing import Any, Literal
from app.store import DataStore, normalize_student_id

ErrorCode = Literal["forbidden", "not_found", "invalid_request", "needs_clarification"]
VALID_ROLES = {"teen", "parent", "coach"}

class ToolError(Exception):
    """Structured error raised by auth or tool handlers and serialized into the HTTP envelope."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def validate_caller(store: DataStore, caller_id: str, role: str) -> tuple[str, str, dict[str, Any]]:
    """Verify that role is valid and caller_id exists for that role."""
    if not isinstance(role, str) or role.strip().lower() not in VALID_ROLES:
        raise ToolError(
            "invalid_request",
            f"Invalid role {role!r}. Expected one of 'teen', 'parent', or 'coach'.",
        )
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolError("invalid_request", "caller_id must be a non-empty string.")

    normalized_role = role.strip().lower()
    normalized_caller_id = caller_id.strip().upper()

    role_tables: dict[str, dict[str, dict[str, Any]]] = {
        "teen": store.students,
        "parent": store.parents,
        "coach": store.coaches,
    }
    caller = role_tables[normalized_role].get(normalized_caller_id)
    if caller is None:
        raise ToolError(
            "forbidden",
            f"Caller {normalized_caller_id} is not authorized for role '{normalized_role}'.",
        )

    return normalized_role, normalized_caller_id, caller


def get_authorized_student_ids(store: DataStore, caller_id: str, role: str) -> list[str]:
    """Return the list of student IDs the authenticated caller may view or act on."""
    normalized_role, _, caller = validate_caller(store, caller_id, role)
    if normalized_role == "teen":
        return [caller["student_id"]]
    return list(caller.get("student_ids", []))


def authorize_student(
    store: DataStore,
    caller_id: str,
    role: str,
    student_id: str | None,
) -> dict[str, Any]:
    """Ensure the caller is permitted to access student_id and return the student record.

    Enforces ownership before checking existence so unauthorized callers cannot
    probe whether arbitrary student IDs exist.
    """
    allowed_ids = get_authorized_student_ids(store, caller_id, role)
    if not isinstance(student_id, str) or not student_id.strip():
        raise ToolError("invalid_request", "student_id must be a non-empty string.")

    sid = normalize_student_id(student_id)
    if sid not in allowed_ids:
        raise ToolError(
            "forbidden",
            f"Caller {caller_id.strip().upper()} is not authorized to access student {sid}.",
        )

    student = store.students.get(sid)
    if student is None:
        raise ToolError("not_found", f"Student {sid} was not found.")
    return student


def can_view_internal_faqs(role: str) -> bool:
    """Only coaches may access internal-audience FAQ entries."""
    return isinstance(role, str) and role.strip().lower() == "coach"


def can_view_internal_session_note(role: str) -> bool:
    """Only coaches may view internal session notes; families must never see them."""
    return isinstance(role, str) and role.strip().lower() == "coach"