from fastapi.testclient import TestClient


def test_messy_student_name_cleaned_and_matched(client: TestClient) -> None:
    # ST011 raw name is " aarav khanna"; C02 coaches both ST003 (Aarav Mehta) and ST011.
    resp = client.post(
        "/tools/list_students",
        json={"caller_id": "C02", "role": "coach", "args": {"name": "aarav"}},
    ).json()
    students = resp["data"]["students"]
    assert [s["student_id"] for s in students] == ["ST003", "ST011"]
    assert students[1]["name"] == "Aarav Khanna"


def test_sessions_utc_conversion_dedup_stale_and_cancelled(client: TestClient) -> None:
    # S007 is 2026-12-21T06:00:00Z = 11:30+05:30 (1.5h after now=10:00+05:30 -> upcoming)
    st007 = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P008", "role": "parent", "args": {"student_id": "ST007", "status": "upcoming"}},
    ).json()["data"]["sessions"]
    assert [s["session_id"] for s in st007] == ["S007", "S040"]
    assert st007[0]["start"] == "2026-12-21T11:30:00+05:30"

    # S006 is 2026-12-15 with stale status="scheduled": excluded from upcoming, included in past
    st002_up = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P002", "role": "parent", "args": {"student_id": "ST002", "status": "upcoming"}},
    ).json()["data"]["sessions"]
    assert [s["session_id"] for s in st002_up] == ["S020"]

    st002_past = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P002", "role": "parent", "args": {"student_id": "ST002", "status": "past"}},
    ).json()["data"]["sessions"]
    assert "S006" in [s["session_id"] for s in st002_past]

    # S009 is future but cancelled: excluded from upcoming
    st004_up = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P005", "role": "parent", "args": {"student_id": "ST004", "status": "upcoming"}},
    ).json()["data"]["sessions"]
    assert [s["session_id"] for s in st004_up] == ["S028"]

    # S057 appears twice in sessions.json: must only appear once
    st012_all = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P012", "role": "parent", "args": {"student_id": "ST012"}},
    ).json()["data"]["sessions"]
    ids = [s["session_id"] for s in st012_all]
    assert ids.count("S057") == 1


def test_progress_logs_mixed_dates_casing_and_range_validation(client: TestClient) -> None:
    # L010 has "st003" lowercase
    st003 = client.post(
        "/tools/get_progress",
        json={"caller_id": "C02", "role": "coach", "args": {"student_id": "ST003"}},
    ).json()["data"]["entries"]
    assert [e["date"] for e in st003] == ["2026-11-02", "2026-11-06", "2026-11-07", "2026-11-26"]

    # L023 has "07/12/2026" (DD/MM/YYYY)
    st006_dec = client.post(
        "/tools/get_progress",
        json={
            "caller_id": "P004",
            "role": "parent",
            "args": {"student_id": "ST006", "from": "2026-12-01", "to": "2026-12-07"},
        },
    ).json()["data"]["entries"]
    assert [e["log_id"] for e in st006_dec] == ["L023"]
    assert st006_dec[0]["date"] == "2026-12-07"

    # Invalid range (from > to)
    bad_range = client.post(
        "/tools/get_progress",
        json={
            "caller_id": "ST001",
            "role": "teen",
            "args": {"student_id": "ST001", "from": "2026-12-10", "to": "2026-12-01"},
        },
    ).json()
    assert bad_range["ok"] is False and bad_range["error"]["code"] == "invalid_request"


def test_new_student_st015_missing_data_not_fabricated(client: TestClient) -> None:
    roadmap = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "C03", "role": "coach", "args": {"student_id": "ST015"}},
    ).json()
    assert roadmap["ok"] is False and roadmap["error"]["code"] == "not_found"

    progress = client.post(
        "/tools/get_progress",
        json={"caller_id": "C03", "role": "coach", "args": {"student_id": "ST015"}},
    ).json()
    assert progress == {"ok": True, "data": {"entries": []}}


def test_faqs_prefer_latest_policy_and_return_empty_on_no_match(client: TestClient) -> None:
    resched = client.post(
        "/tools/search_faqs",
        json={"caller_id": "ST001", "role": "teen", "args": {"query": "how do I reschedule a session"}},
    ).json()["data"]["results"]
    assert resched[0]["faq_id"] == "F017"
    assert all(r["faq_id"] != "F002" for r in resched)

    refund = client.post(
        "/tools/search_faqs",
        json={"caller_id": "P001", "role": "parent", "args": {"query": "refund policy"}},
    ).json()["data"]["results"]
    assert refund[0]["faq_id"] == "F018"
    assert all(r["faq_id"] != "F003" for r in refund)

    no_match = client.post(
        "/tools/search_faqs",
        json={"caller_id": "ST001", "role": "teen", "args": {"query": "quantum astrophysics"}},
    ).json()["data"]["results"]
    assert no_match == []

