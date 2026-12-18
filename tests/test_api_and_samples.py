import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.store import DataStore

SAMPLES_PATH = Path(__file__).resolve().parent.parent / "data" / "sample_calls.json"


def test_get_tools_returns_all_eight_schemas(client: TestClient) -> None:
    resp = client.get("/tools")
    assert resp.status_code == 200
    tools = resp.json()["tools"]
    assert len(tools) == 8

    names = {t["name"] for t in tools}
    assert names == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    for tool in tools:
        assert isinstance(tool["description"], str) and len(tool["description"]) > 20
        assert tool["parameters"]["type"] == "object"
        assert "properties" in tool["parameters"]


def test_sample_calls_parity(client: TestClient) -> None:
    samples = json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))
    for sample in samples:
        tool_name = sample["tool"]
        resp = client.post(f"/tools/{tool_name}", json=sample["request"])
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        if tool_name == "search_faqs":
            assert body["data"]["results"][0] == sample["response"]["data"]["results"][0]
        else:
            assert body == sample["response"]


def test_reset_restores_dataset_and_clears_action_log(
    client: TestClient, store: DataStore
) -> None:
    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    ).json()
    assert res["ok"] is True
    assert store.actions_log_path.read_text(encoding="utf-8").strip() != ""

    reset_resp = client.post("/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json() == {"ok": True}
    assert store.actions_log_path.read_text(encoding="utf-8") == ""

    sessions = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    ).json()["data"]["sessions"]
    s005 = next(s for s in sessions if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-29T16:30:00+05:30"


def test_http_contract_error_envelopes(client: TestClient) -> None:
    unknown = client.post(
        "/tools/nonexistent_tool",
        json={"caller_id": "ST001", "role": "teen", "args": {}},
    ).json()
    assert unknown["ok"] is False and unknown["error"]["code"] == "not_found"

    missing_caller = client.post("/tools/list_students", json={"role": "teen", "args": {}}).json()
    assert missing_caller["ok"] is False and missing_caller["error"]["code"] == "invalid_request"

    extra_arg = client.post(
        "/tools/list_students",
        json={"caller_id": "ST001", "role": "teen", "args": {"unknown": "x"}},
    ).json()
    assert extra_arg["ok"] is False and extra_arg["error"]["code"] == "invalid_request"

    ambiguous_parent = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "P004", "role": "parent", "args": {}},
    ).json()
    assert ambiguous_parent["ok"] is False and ambiguous_parent["error"]["code"] == "needs_clarification"

