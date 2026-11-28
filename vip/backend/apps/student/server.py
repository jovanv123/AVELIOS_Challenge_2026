"""Student preview: the consultation exactly as an app user would see it, with no debug data.

    python -m vip.backend.apps.student          # http://127.0.0.1:8766
    python -m vip.backend.apps.student --port 9001

Unlike the Patient Lab (vip/backend/apps/lab), nothing examiner-side ever reaches the browser: each
consultation is an opaque session token; the case, seed, persona, diagnosis and exam results stay
on the server. The browser gets the patient's name, age, sex and presenting complaint; exam
results arrive one at a time when the student pays for them; the diagnosis is revealed only after
the student submits theirs.

The end-of-consultation check is a placeholder (diagnosis match + points spent) until Nikola's
score_session() grader exists.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from vip.backend.cases import build_actions, load_cases
from vip.backend.llm import friendly_error, load_env
from vip.backend.llm.chat import stream_reply
from vip.backend.llm.usage import record_usage
from vip.backend.patient.distributions import load_distributions
from vip.backend.patient.epidemiology import match_condition
from vip.backend.patient.sampler import sample_persona

PAGE_FILE = Path(__file__).with_name("page.html")
SESSION_TTL = 3 * 3600

_sessions: dict[str, dict] = {}
_lock = threading.Lock()


def _face(mood: str) -> str:
    """What the student can read off the patient's face, without the internal mood text."""
    for word, face in (("irritated", "angry"), ("impatient", "annoyed"), ("anxious", "worried"), ("uneasy", "uneasy")):
        if word in mood:
            return face
    return "calm"


def _new_session() -> tuple[str, dict]:
    cases = load_cases()
    case_id = random.choice(list(cases))
    case, seed = cases[case_id], random.randrange(10_000)
    persona = sample_persona(case, seed)
    session = {
        "case_id": case_id, "seed": seed, "created": time.time(), "spent": 0, "done": [], "turns": 0,
        # Opaque ids: internal ones like "test_trial_of_ppi" would hint at the diagnosis.
        "actions": {f"x{i}": {**a, "id": f"x{i}"} for i, a in enumerate(build_actions(case["examiner_view"], persona["sex"]))},
    }
    token = secrets.token_urlsafe(16)
    with _lock:
        now = time.time()
        for t in [t for t, s in _sessions.items() if now - s["created"] > SESSION_TTL]:
            del _sessions[t]
        _sessions[token] = session
    return token, session


def _public(session: dict) -> dict:
    case = load_cases()[session["case_id"]]
    persona = sample_persona(case, session["seed"])
    complaint = case.get("title") or case["patient_view"]["chief_complaint_lay"]
    return {
        "name": persona["name"], "age": persona["age"], "sex": persona["sex"],
        "complaint": complaint[0].upper() + complaint[1:],
        "actions": [{"id": a["id"], "group": a["group"], "label": a["label"], "cost": a["cost"]} for a in session["actions"].values()],
    }


def _diagnosis_correct(case: dict, answer: str) -> bool:
    answer = re.sub(r"\s+", " ", answer.lower()).strip()
    if len(answer) < 3:
        return False
    ev = case["examiner_view"]
    names = [ev["diagnosis"], *ev.get("diagnosis_accept", [])]
    if cond := match_condition(case, load_distributions()):
        names += [cond["label"], *cond.get("aliases", [])]
    names = [n.lower() for n in names if n]
    return any(n in answer or (len(answer) >= 6 and answer in n) for n in names)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    def _body(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 400_000:
                raise ValueError("too large")
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, TypeError):
            self._json({"error": "bad request"}, 400)
            return None

    def _session(self, body: dict) -> dict | None:
        with _lock:
            session = _sessions.get(str(body.get("token", "")))
        if session is None:
            self._json({"error": "This consultation has expired. Start a new one."}, 404)
        return session

    def do_GET(self) -> None:
        if urlparse(self.path).path == "/":
            self._send(200, PAGE_FILE.read_bytes(), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if (body := self._body()) is None:
            return

        if path == "/api/start":
            token, session = _new_session()
            self._json({"token": token, **_public(session)})
            return

        if (session := self._session(body)) is None:
            return
        case = load_cases()[session["case_id"]]

        if path == "/api/exam":
            action = session["actions"].get(str(body.get("action", "")))
            if action is None:
                self._json({"error": "unknown examination"}, 400)
                return
            with _lock:
                if action["id"] not in session["done"]:
                    session["done"].append(action["id"])
                    session["spent"] += action["cost"]
            self._json({"result": action["result"], "spent": session["spent"]})

        elif path == "/api/chat":
            question = str(body.get("question", "")).strip()
            history = [{"q": str(t.get("q", "")), "a": str(t.get("a", ""))} for t in body.get("history", [])]
            if not question:
                self._json({"error": "empty question"}, 400)
                return
            persona = sample_persona(case, session["seed"])
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for ev in stream_reply(persona, case["patient_view"], history, question):
                    if ev["type"] == "a":
                        out = {"type": "a", "delta": ev["delta"]}
                    elif ev["type"] == "end_turn":
                        if ev.get("usage"):
                            record_usage("student", ev["usage"])
                        session["turns"] += 1
                        out = {"type": "end", "face": _face(ev.get("mood", ""))}
                    else:
                        continue
                    self.wfile.write((json.dumps(out) + "\n").encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:  # noqa: BLE001 - shown to the student as a connection problem
                try:
                    self.wfile.write((json.dumps({"type": "error", "message": friendly_error(e)}) + "\n").encode())
                except (BrokenPipeError, ConnectionResetError):
                    pass

        elif path == "/api/finish":
            answer = str(body.get("diagnosis", ""))
            self._json({
                "correct": _diagnosis_correct(case, answer),
                "diagnosis": case["examiner_view"]["diagnosis"],
                "spent": session["spent"],
                "exams": len(session["done"]),
                "questions": session["turns"],
            })
        else:
            self._send(404, b"not found", "text/plain")


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m vip.backend.apps.student")
    ap.add_argument("--port", type=int, default=8766)
    args = ap.parse_args()
    load_env()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Student preview running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
