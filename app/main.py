from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.auth import ToolError, get_authorized_student_ids
from app.schemas import TOOL_DEFINITIONS, TOOL_SCHEMAS_BY_NAME, ToolCallRequest
from app.store import DataStore
from app.tools import (
    escalate_to_coach,
    get_progress,
    get_roadmap,
    list_sessions,
    list_students,
    log_feedback,
    reschedule_session,
    search_faqs,
)

ToolHandler = Callable[[DataStore, str, str, dict[str, Any]], dict[str, Any]]

TOOL_HANDLERS: dict[str, ToolHandler] = {
    "list_students": lambda s, cid, role, args: list_students(s, cid, role, args.get("name")),
    "get_roadmap": lambda s, cid, role, args: get_roadmap(s, cid, role, args["student_id"]),
    "list_sessions": lambda s, cid, role, args: list_sessions(
        s, cid, role, args["student_id"], args.get("status")
    ),
    "get_progress": lambda s, cid, role, args: get_progress(
        s, cid, role, args["student_id"], args.get("from"), args.get("to")
    ),
    "search_faqs": lambda s, cid, role, args: search_faqs(s, cid, role, args["query"]),
    "reschedule_session": lambda s, cid, role, args: reschedule_session(
        s, cid, role, args["session_id"], args["new_datetime"]
    ),
    "escalate_to_coach": lambda s, cid, role, args: escalate_to_coach(
        s, cid, role, args["student_id"], args["reason"], args["summary"]
    ),
    "log_feedback": lambda s, cid, role, args: log_feedback(
        s, cid, role, args["student_id"], args["text"]
    ),
}


def _error_response(code: str, message: str, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"ok": False, "error": {"code": code, "message": message}},
    )


def _validate_tool_args(
    store: DataStore,
    caller_id: str,
    role: str,
    tool_name: str,
    args: dict[str, Any],
) -> None:
    schema = TOOL_SCHEMAS_BY_NAME[tool_name]["parameters"]
    allowed_keys = set(schema["properties"].keys())
    unknown_keys = sorted(set(args.keys()) - allowed_keys)
    if unknown_keys:
        raise ToolError(
            "invalid_request",
            f"Unexpected argument(s) for '{tool_name}': {', '.join(unknown_keys)}.",
        )

    for key in schema.get("required", []):
        value = args.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            if key == "student_id":
                # Only ask for clarification when a valid multi-student caller omits student_id.
                allowed_ids = get_authorized_student_ids(store, caller_id, role)
                if len(allowed_ids) > 1:
                    raise ToolError(
                        "needs_clarification",
                        "Multiple students are linked to this caller; specify 'student_id' (call list_students first).",
                    )
            raise ToolError(
                "invalid_request",
                f"Missing required argument '{key}' for '{tool_name}'.",
            )


def create_app(data_store: DataStore | None = None) -> FastAPI:
    """Create the FastAPI application wired to the given DataStore."""
    app = FastAPI(title="Alcovia Assistant Tool Layer")
    store = data_store or DataStore()
    app.state.store = store

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _error_response(
            "invalid_request",
            f"Malformed request payload: {exc.errors()[0].get('msg', 'invalid input')}.",
        )

    @app.get("/tools")
    def get_tools() -> dict[str, Any]:
        return {"tools": TOOL_DEFINITIONS}

    @app.post("/reset")
    def reset_state() -> dict[str, bool]:
        store.reset()
        return {"ok": True}

    @app.post("/tools/{tool_name}")
    def call_tool(tool_name: str, payload: ToolCallRequest) -> JSONResponse:
        handler = TOOL_HANDLERS.get(tool_name)
        if handler is None:
            return _error_response("not_found", f"Unknown tool '{tool_name}'.")

        try:
            _validate_tool_args(store, payload.caller_id, payload.role, tool_name, payload.args)
            data = handler(store, payload.caller_id, payload.role, payload.args)
            return JSONResponse(status_code=200, content={"ok": True, "data": data})
        except ToolError as exc:
            return _error_response(exc.code, exc.message)

    return app


app = create_app()

