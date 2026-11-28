"""Patient Lab: the debug view of the patient engine (page in page.html).

    python -m vip.backend.apps.lab              # http://127.0.0.1:8765
    python -m vip.backend.apps.lab --port 9000

Shows everything: the sampled persona, voice, what they'd say, a chat with the real patient
prompt, the answer key (diagnosis, symptoms by difficulty, findings) and a story. For the
student's view, with none of this, see vip/backend/apps/student.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from vip.backend.cases import build_actions, load_cases
from vip.backend.llm import friendly_error, load_env, model_name
from vip.backend.llm.chat import stream_reply
from vip.backend.llm.story import stream_story
from vip.backend.llm.usage import record_usage, usage_totals
from vip.backend.patient.distributions import load_distributions
from vip.backend.patient.epidemiology import age_sex_distribution, match_condition, plausibility_warnings
from vip.backend.patient.prompt import build_patient_prompt, is_ice_fact
from vip.backend.patient.sampler import sample_persona

PAGE_FILE = Path(__file__).with_name("page.html")  # re-read on every request: edits show on reload


def _cases() -> dict[str, dict]:
    return load_cases()


def _tracked(kind: str, events):
    for ev in events:
        if ev.get("type") == "end_turn" and ev.get("usage"):
            record_usage(kind, ev["usage"])
            ev = {**ev, "session_usage": usage_totals()}
        yield ev


def _persona_payload(case: dict, seed: int) -> dict:
    d = load_distributions()
    persona = sample_persona(case, seed)
    pv = case["patient_view"]
    cells = age_sex_distribution(case, d)
    by_age: dict[int, float] = {}
    by_sex: dict[str, float] = {}
    for age, sex, p in cells:
        by_age[age] = by_age.get(age, 0.0) + p
        by_sex[sex] = by_sex.get(sex, 0.0) + p
    cond = match_condition(case, d)
    has_ice = bool((persona.get("ice") or {}).get("concern"))
    return {
        "persona": persona,
        "model": model_name(),
        "prompt": build_patient_prompt(persona, pv),
        "case": {k: case.get(k) for k in ("case_id", "title", "age_range", "sex")},
        "patient_view": {k: pv.get(k) for k in ("chief_complaint_lay", "facts", "pertinent_negatives")},
        "examiner_view": case["examiner_view"],
        "ice_replaced": [f["id"] for f in pv.get("facts", []) if has_ice and is_ice_fact(f)],
        "age_dist": [{"age": a, "p": p} for a, p in sorted(by_age.items())],
        "sex_split": by_sex,
        "condition": {"id": cond["id"], "label": cond["label"]} if cond else None,
        "warnings": plausibility_warnings(case, d),
        "actions": build_actions(case["examiner_view"], persona["sex"]),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    def _case_and_seed(self, query: dict) -> tuple[dict, int] | None:
        cases = _cases()
        case_id = query.get("case", [next(iter(cases), "")])[0]
        try:
            seed = int(query.get("seed", ["0"])[0])
        except ValueError:
            seed = -1
        if case_id not in cases or seed < 0:
            self._json({"error": "unknown case or bad seed"}, 400)
            return None
        return cases[case_id], seed

    def _stream(self, chunks: Iterator[str], ctype: str, on_error) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            for chunk in chunks:
                self.wfile.write(chunk.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser moved on to another patient
        except Exception as e:  # noqa: BLE001 - every failure is shown in the page
            try:
                self.wfile.write(on_error(friendly_error(e)).encode())
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_GET(self) -> None:
        url = urlparse(self.path)
        query = parse_qs(url.query)

        if url.path == "/":
            self._send(200, PAGE_FILE.read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/api/usage":
            self._json(usage_totals())
        elif url.path == "/api/cases":
            self._json(list(_cases()))
        elif url.path == "/api/persona":
            if picked := self._case_and_seed(query):
                try:
                    self._json(_persona_payload(*picked))
                except ValueError as e:
                    self._json({"error": str(e)}, 400)
        elif url.path == "/api/story":
            if picked := self._case_and_seed(query):
                case, seed = picked
                self._stream(stream_story(sample_persona(case, seed), on_usage=lambda us: record_usage("story", us)),
                             "text/plain; charset=utf-8",
                             lambda msg: f"\n[[error]]{msg}")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/chat":
            self._send(404, b"not found", "text/plain")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 400_000:
                raise ValueError("request too large")
            body = json.loads(self.rfile.read(length))
            question = str(body["question"]).strip()
            history = [{"q": str(t["q"]), "a": str(t["a"])} for t in body.get("history", [])]
        except (ValueError, KeyError, TypeError) as e:
            self._json({"error": f"bad request: {e}"}, 400)
            return
        if not question:
            self._json({"error": "empty question"}, 400)
            return
        if picked := self._case_and_seed({"case": [body.get("case", "")], "seed": [str(body.get("seed", ""))]}):
            case, seed = picked
            events = _tracked("chat", stream_reply(sample_persona(case, seed), case["patient_view"], history, question))
            self._stream((json.dumps(ev) + "\n" for ev in events), "application/x-ndjson",
                         lambda msg: json.dumps({"type": "error", "message": msg}) + "\n")




def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m vip.backend.apps.lab")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    load_env()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Patient Lab running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
