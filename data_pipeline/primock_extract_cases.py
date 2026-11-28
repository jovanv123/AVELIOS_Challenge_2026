"""PriMock57: turn each conversation (+ doctor's note) into a case in the data/simple_cases.json format.

Usage:
  python data_pipeline/primock_extract_cases.py day1_consultation01      # one consultation
  python data_pipeline/primock_extract_cases.py all                      # all 57
Reads  data/primock57/conversations/*.json
Writes data/primock57/cases/<id>.json  and  data/primock57/primock_cases.json (all combined)
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent.parent
CONV = ROOT / "data" / "primock57" / "conversations"
OUT = ROOT / "data" / "primock57" / "cases"
MODEL = os.getenv("EXTRACT_MODEL", "gpt-5.4-mini")

PROMPT = """You convert a recorded primary-care consultation into a structured patient case.

Fill this JSON shape exactly (same keys as our case files):
{
  "case_id": "<given id>",
  "age": <number or null>, "sex": "M" | "F" | null,
  "patient": {
    "chief_complaint": "...",
    "hpi": { "onset": "...", "character": "...", "location": "...", "radiation": "...", "duration": "...",
             "frequency": "...", "severity": "...", "triggers": [], "relief": [], "associated": [] },
    "negatives": [],
    "pmh": [], "medications": [], "allergies": [], "family_history": [],
    "social": { "smoking": "...", "alcohol": "...", "drugs": "...", "occupation": "...", "living": "...", "other": "..." }
  },
  "exam": { "vitals": {}, "findings": [] },
  "tests": {},
  "diagnosis": "...",
  "diagnosis_source": "doctor_note" | "inferred",
  "evidence": { "<dotted.field.path>": [<turn numbers>] }
}

Rules:
- "patient" = ONLY facts the patient actually said in the transcript. Short medical-record style phrases, not quotes.
- "negatives" = things the patient denied when asked (e.g. "no blood in stool"). Denials go ONLY here, never in "associated" or other fields.
- "associated" = other symptoms the patient HAS. "relief" = only things that make the main symptom better; "triggers" = things that bring it on or worsen it. Exposures/causes (e.g. a takeaway meal, sick contacts) go in "social.other".
- If something was never discussed, use null (string fields) or [] (lists). Never invent facts.
- "exam"/"tests": only if the transcript or note reports them (these are remote consultations, so usually empty).
- "diagnosis": the doctor's impression from the note; if the note has none, infer the most likely one and set diagnosis_source "inferred".
- "evidence": for each filled patient field, the turn numbers where the patient said it.
- Age/sex only if stated or clearly implied (doctor's note "he"/"she"/"Mr"/"Ms", "my wife"/"my husband", periods, pregnancy); otherwise null.
Return only the JSON object."""


def transcript_text(conv: dict) -> str:
    return "\n".join(f'[{t["turn"]}] {t["speaker"].upper()}: {t["text"]}' for t in conv["turns"])


def extract(client: OpenAI, cid: str) -> dict:
    conv = json.loads((CONV / f"{cid}.json").read_text(encoding="utf-8"))
    user = (f"case_id: {cid}\n\nDOCTOR'S NOTE:\n{conv['doctor_note']}\n\n"
            f"TRANSCRIPT:\n{transcript_text(conv)}")
    r = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "system", "content": PROMPT}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
    )
    case = json.loads(r.choices[0].message.content)
    case["case_id"] = cid
    case["source"] = {"dataset": "PriMock57", "licence": "CC BY 4.0", "consultation": cid,
                      "conversation_file": f"data/primock57/conversations/{cid}.json", "extracted_by": MODEL}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{cid}.json").write_text(json.dumps(case, indent=1, ensure_ascii=False), encoding="utf-8")
    return case


def main(arg: str):
    load_dotenv(ROOT / ".env")
    client = OpenAI()
    ids = sorted(p.stem for p in CONV.glob("*.json")) if arg == "all" else [arg]
    with ThreadPoolExecutor(8) as ex:
        for case in ex.map(lambda c: extract(client, c), ids):
            print(f'{case["case_id"]:22} -> {case.get("diagnosis")}')
    all_cases = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(OUT.glob("*.json"))]
    (OUT.parent / "primock_cases.json").write_text(
        json.dumps({"_about": "Cases extracted from PriMock57 (CC BY 4.0) by " + MODEL, "cases": all_cases},
                   indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "day1_consultation01")
