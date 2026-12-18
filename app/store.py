import json
from datetime import date, datetime
from pathlib import Path
from threading import Lock
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BASE_DIR / "data"
DEFAULT_ACTIONS_LOG_PATH = BASE_DIR / "actions_log.jsonl"


def parse_ist_datetime(value: str) -> datetime:
    """Parse an ISO-8601 datetime string with timezone info and convert to IST."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Datetime string must be non-empty.")

    dt = datetime.fromisoformat(value.strip())
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"Datetime must include a timezone offset: {value!r}")

    return dt.astimezone(IST)


def parse_flexible_date(value: str) -> date:
    """Parse a date string in YYYY-MM-DD or DD/MM/YYYY format."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Date string must be non-empty.")

    raw = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Unsupported date format (expected YYYY-MM-DD or DD/MM/YYYY): {value!r}")


def normalize_student_id(value: str) -> str:
    """Normalize student ID casing and whitespace (e.g. 'st003' -> 'ST003')."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("student_id must be a non-empty string.")
    return value.strip().upper()


def clean_name(value: str) -> str:
    """Trim extra whitespace and title-case all-lowercase names without mangling mixed case."""
    cleaned = " ".join(value.strip().split())
    return cleaned.title() if cleaned.islower() else cleaned


class DataStore:
    """In-memory normalized store backed by the JSON files in data/ with reset support."""

    def __init__(
        self,
        data_dir: Path | None = None,
        actions_log_path: Path | None = None,
    ) -> None:
        self.data_dir = data_dir or DEFAULT_DATA_DIR
        self.actions_log_path = actions_log_path or DEFAULT_ACTIONS_LOG_PATH
        self._lock = Lock()
        self.reset()

    def _load_json(self, filename: str) -> Any:
        path = self.data_dir / filename
        return json.loads(path.read_text(encoding="utf-8"))

    def reset(self) -> None:
        """Reload the original dataset from disk and clear mutable action state/logs."""
        with self._lock:
            meta = self._load_json("meta.json")
            self.now: datetime = parse_ist_datetime(meta["now"])

            self.students: dict[str, dict[str, Any]] = {}
            for raw in self._load_json("students.json"):
                student = dict(raw)
                sid = normalize_student_id(student["student_id"])
                student["student_id"] = sid
                student["name"] = clean_name(student["name"])
                student["parent_ids"] = [pid.strip() for pid in student.get("parent_ids", [])]
                self.students[sid] = student

            self.parents: dict[str, dict[str, Any]] = {}
            for raw in self._load_json("parents.json"):
                parent = dict(raw)
                pid = parent["parent_id"].strip()
                parent["parent_id"] = pid
                parent["student_ids"] = [normalize_student_id(s) for s in parent.get("student_ids", [])]
                self.parents[pid] = parent

            self.coaches: dict[str, dict[str, Any]] = {}
            for raw in self._load_json("coaches.json"):
                coach = dict(raw)
                cid = coach["coach_id"].strip()
                coach["coach_id"] = cid
                coach["student_ids"] = [normalize_student_id(s) for s in coach.get("student_ids", [])]
                self.coaches[cid] = coach

            self.roadmaps: dict[str, dict[str, Any]] = {}
            for raw in self._load_json("roadmaps.json"):
                roadmap = dict(raw)
                sid = normalize_student_id(roadmap["student_id"])
                roadmap["student_id"] = sid
                self.roadmaps[sid] = roadmap

            self.sessions: dict[str, dict[str, Any]] = {}
            for raw in self._load_json("sessions.json"):
                session_id = raw["session_id"].strip()
                if session_id in self.sessions:
                    # Deduplicate identical operational rows (e.g. S057).
                    continue
                start_dt = parse_ist_datetime(raw["start"])
                session = dict(raw)
                session["session_id"] = session_id
                session["student_id"] = normalize_student_id(raw["student_id"])
                session["start_dt"] = start_dt
                session["start"] = start_dt.isoformat()
                session["summary"] = raw.get("summary_for_family") or None
                self.sessions[session_id] = session

            self.progress_logs: dict[str, list[dict[str, Any]]] = {}
            for raw in self._load_json("progress_logs.json"):
                sid = normalize_student_id(raw["student_id"])
                parsed_date = parse_flexible_date(raw["date"])
                entry = dict(raw)
                entry["student_id"] = sid
                entry["date"] = parsed_date.isoformat()
                self.progress_logs.setdefault(sid, []).append(entry)

            for entries in self.progress_logs.values():
                entries.sort(key=lambda item: (item["date"], item["log_id"]))

            self.faqs: list[dict[str, Any]] = []
            for raw in self._load_json("faqs.json"):
                faq = dict(raw)
                faq["updated_date"] = parse_flexible_date(raw["updated_at"])
                self.faqs.append(faq)

            self.task_counter = 0
            self.feedback_counter = 0
            self.reschedule_counts: dict[tuple[str, str], int] = {}
            self.actions_log_path.write_text("", encoding="utf-8")

    def next_task_id(self) -> str:
        """Generate a unique sequential escalation task ID."""
        with self._lock:
            self.task_counter += 1
            return f"T-{self.task_counter:04d}"

    def next_feedback_id(self) -> str:
        """Generate a unique sequential feedback ID."""
        with self._lock:
            self.feedback_counter += 1
            return f"FB-{self.feedback_counter:04d}"

    def get_reschedule_count(self, student_id: str, year_month: str) -> int:
        """Return how many times a student has rescheduled in the given YYYY-MM month."""
        return self.reschedule_counts.get((student_id, year_month), 0)

    def increment_reschedule_count(self, student_id: str, year_month: str) -> None:
        """Increment the monthly reschedule counter for a student."""
        with self._lock:
            key = (student_id, year_month)
            self.reschedule_counts[key] = self.reschedule_counts.get(key, 0) + 1

    def log_action(self, record: dict[str, Any]) -> None:
        """Append a successful action entry as one JSON line to actions_log.jsonl."""
        with self._lock:
            with self.actions_log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

