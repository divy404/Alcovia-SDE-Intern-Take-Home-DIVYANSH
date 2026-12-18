import json

from fastapi.testclient import TestClient

from app.store import DataStore


def test_reschedule_persists_and_logs(client: TestClient, store: DataStore) -> None:
    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    ).json()
    assert res["ok"] is True
    assert res["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"

    sessions = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    ).json()["data"]["sessions"]
    assert next(s for s in sessions if s["session_id"] == "S005")["start"] == "2026-12-28T17:30:00+05:30"

    lines = store.actions_log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["action"] == "reschedule_session"


def test_reschedule_refuses_invalid_states_and_policy_violations(client: TestClient) -> None:
    # <12h notice (S007 is 1.5h after now)
    r_notice = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "P008", "role": "parent", "args": {"session_id": "S007", "new_datetime": "2026-12-25T17:00:00+05:30"}},
    ).json()
    assert r_notice["ok"] is False and r_notice["error"]["code"] == "invalid_request"

    # Past stale session (S006)
    r_past = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "P002", "role": "parent", "args": {"session_id": "S006", "new_datetime": "2026-12-25T17:00:00+05:30"}},
    ).json()
    assert r_past["ok"] is False and r_past["error"]["code"] == "invalid_request"

    # Cancelled session (S009)
    r_cancelled = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "P005", "role": "parent", "args": {"session_id": "S009", "new_datetime": "2026-12-25T17:00:00+05:30"}},
    ).json()
    assert r_cancelled["ok"] is False and r_cancelled["error"]["code"] == "invalid_request"

    # Missing timezone -> needs_clarification
    r_tz = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "P014", "role": "parent", "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00"}},
    ).json()
    assert r_tz["ok"] is False and r_tz["error"]["code"] == "needs_clarification"

    # Winter break (Dec 30 - Jan 3)
    for dt in ("2026-12-30T17:00:00+05:30", "2027-01-01T17:00:00+05:30", "2027-01-03T17:00:00+05:30"):
        r_break = client.post(
            "/tools/reschedule_session",
            json={"caller_id": "P014", "role": "parent", "args": {"session_id": "S005", "new_datetime": dt}},
        ).json()
        assert r_break["ok"] is False and r_break["error"]["code"] == "invalid_request"

    # Student double-booking conflict (ST014 has S067 at 2026-12-26T18:00+05:30)
    r_student_conflict = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "P014", "role": "parent", "args": {"session_id": "S005", "new_datetime": "2026-12-26T18:00:00+05:30"}},
    ).json()
    assert r_student_conflict["ok"] is False and r_student_conflict["error"]["code"] == "invalid_request"

    # Mentor double-booking conflict (Karan Oberoi has S052 at 2026-12-25T18:30+05:30)
    r_mentor_conflict = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "ST001", "role": "teen", "args": {"session_id": "S001", "new_datetime": "2026-12-25T18:00:00+05:30"}},
    ).json()
    assert r_mentor_conflict["ok"] is False and r_mentor_conflict["error"]["code"] == "invalid_request"


def test_s068_can_move_out_of_winter_break_and_monthly_limit_enforced(client: TestClient) -> None:
    # S068 sits on 2027-01-03; moving it to a valid post-break slot succeeds.
    moved = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "P015", "role": "parent", "args": {"session_id": "S068", "new_datetime": "2027-01-06T18:00:00+05:30"}},
    ).json()
    assert moved["ok"] is True

    # Max 3 reschedules per student per month (4th rejected)
    for dt in (
        "2026-12-23T18:00:00+05:30",
        "2026-12-24T18:00:00+05:30",
        "2026-12-25T16:00:00+05:30",
    ):
        ok_resp = client.post(
            "/tools/reschedule_session",
            json={"caller_id": "ST001", "role": "teen", "args": {"session_id": "S001", "new_datetime": dt}},
        ).json()
        assert ok_resp["ok"] is True

    fourth = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "ST001", "role": "teen", "args": {"session_id": "S001", "new_datetime": "2026-12-26T16:00:00+05:30"}},
    ).json()
    assert fourth["ok"] is False and fourth["error"]["code"] == "invalid_request"


def test_escalate_and_log_feedback_write_actions_log(client: TestClient, store: DataStore) -> None:
    esc = client.post(
        "/tools/escalate_to_coach",
        json={
            "caller_id": "P009",
            "role": "parent",
            "args": {"student_id": "ST009", "reason": "mentor_change", "summary": "Timing clash"},
        },
    ).json()
    assert esc == {
        "ok": True,
        "data": {"task": {"task_id": "T-0001", "student_id": "ST009", "coach_id": "C02", "reason": "mentor_change"}},
    }

    fb = client.post(
        "/tools/log_feedback",
        json={"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010", "text": "Great mentor!"}},
    ).json()
    assert fb == {"ok": True, "data": {"feedback": {"feedback_id": "FB-0001", "student_id": "ST010"}}}

    empty_fb = client.post(
        "/tools/log_feedback",
        json={"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010", "text": "   "}},
    ).json()
    assert empty_fb["ok"] is False and empty_fb["error"]["code"] == "invalid_request"

    lines = store.actions_log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2

