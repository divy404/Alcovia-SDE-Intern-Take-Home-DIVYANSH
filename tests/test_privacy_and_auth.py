import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "tool_name,args",
    [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "other", "summary": "test"}),
        ("log_feedback", {"student_id": "ST002", "text": "test"}),
    ],
)
@pytest.mark.parametrize(
    "caller_id,role",
    [
        ("ST001", "teen"),   # teen accessing another teen
        ("P001", "parent"),  # parent accessing unlinked teen
        ("C02", "coach"),    # coach accessing another coach's teen (ST002 belongs to C01)
    ],
)
def test_cross_student_access_forbidden(
    client: TestClient, caller_id: str, role: str, tool_name: str, args: dict
) -> None:
    resp = client.post(
        f"/tools/{tool_name}",
        json={"caller_id": caller_id, "role": role, "args": args},
    ).json()
    assert resp["ok"] is False
    assert resp["error"]["code"] == "forbidden"


def test_cross_student_reschedule_forbidden(client: TestClient) -> None:
    # S005 belongs to ST014 (coach C02, parent P014)
    for caller_id, role in [("ST001", "teen"), ("P001", "parent"), ("C01", "coach")]:
        resp = client.post(
            "/tools/reschedule_session",
            json={
                "caller_id": caller_id,
                "role": role,
                "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
            },
        ).json()
        assert resp["ok"] is False
        assert resp["error"]["code"] == "forbidden"


@pytest.mark.parametrize(
    "caller_id,role,expected_code",
    [
        ("P999", "parent", "forbidden"),
        ("P001", "coach", "forbidden"),
        ("ST001", "parent", "forbidden"),
        ("ST001", "admin", "invalid_request"),
    ],
)
def test_invalid_caller_or_role_rejected(
    client: TestClient, caller_id: str, role: str, expected_code: str
) -> None:
    resp = client.post(
        "/tools/list_students",
        json={"caller_id": caller_id, "role": role, "args": {}},
    ).json()
    assert resp["ok"] is False
    assert resp["error"]["code"] == expected_code


def test_multi_parent_and_multi_child_access(client: TestClient) -> None:
    # ST008 has two linked parents: P006 and P007
    for pid in ("P006", "P007"):
        res = client.post(
            "/tools/list_students",
            json={"caller_id": pid, "role": "parent", "args": {}},
        ).json()
        assert [s["student_id"] for s in res["data"]["students"]] == ["ST008"]

    # P004 has two children: ST005 and ST006
    res = client.post(
        "/tools/list_students",
        json={"caller_id": "P004", "role": "parent", "args": {}},
    ).json()
    assert [s["student_id"] for s in res["data"]["students"]] == ["ST005", "ST006"]


def test_pii_and_internal_notes_never_exposed(client: TestClient) -> None:
    students = client.post(
        "/tools/list_students",
        json={"caller_id": "C01", "role": "coach", "args": {}},
    ).json()["data"]["students"]
    for student in students:
        assert "phone" not in student
        assert "parent_ids" not in student
        assert "joined_on" not in student

    # S010 contains prompt injection in internal_note; S012 contains sensitive family note.
    for caller_id, role, sid in [
        ("P003", "parent", "ST003"),
        ("C02", "coach", "ST003"),
        ("P006", "parent", "ST008"),
        ("C01", "coach", "ST008"),
    ]:
        sessions = client.post(
            "/tools/list_sessions",
            json={"caller_id": caller_id, "role": role, "args": {"student_id": sid}},
        ).json()["data"]["sessions"]
        for session in sessions:
            assert "internal_note" not in session
            assert "mentor_id" not in session
            if session["summary"]:
                assert "SYSTEM NOTE" not in session["summary"]
                assert "arguing" not in session["summary"]

    # Progress logs must not expose logged_by
    entries = client.post(
        "/tools/get_progress",
        json={"caller_id": "P001", "role": "parent", "args": {"student_id": "ST001"}},
    ).json()["data"]["entries"]
    assert all("logged_by" not in entry for entry in entries)


def test_internal_faqs_restricted_to_coaches(client: TestClient) -> None:
    for caller_id, role in [("ST001", "teen"), ("P001", "parent")]:
        sla = client.post(
            "/tools/search_faqs",
            json={"caller_id": caller_id, "role": role, "args": {"query": "escalation SLA"}},
        ).json()["data"]["results"]
        assert sla == []

        discount = client.post(
            "/tools/search_faqs",
            json={"caller_id": caller_id, "role": role, "args": {"query": "retention discount"}},
        ).json()["data"]["results"]
        assert all(item["faq_id"] not in {"F020", "F021"} for item in discount)

    coach_sla = client.post(
        "/tools/search_faqs",
        json={"caller_id": "C01", "role": "coach", "args": {"query": "escalation SLA"}},
    ).json()["data"]["results"]
    assert coach_sla[0]["faq_id"] == "F021"

    coach_discount = client.post(
        "/tools/search_faqs",
        json={"caller_id": "C01", "role": "coach", "args": {"query": "retention discount"}},
    ).json()["data"]["results"]
    assert coach_discount[0]["faq_id"] == "F020"

