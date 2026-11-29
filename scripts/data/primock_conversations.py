"""PriMock57: merge doctor + patient TextGrid transcripts into one conversation JSON per consultation.

Usage: python scripts/data/primock_conversations.py <path-to-primock57-repo>
Writes data/sources/primock57/conversations/day{D}_consultation{NN}.json
"""
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "data" / "sources" / "primock57" / "conversations"


def read_textgrid(path: Path):
    """Return [(start, end, text)] for non-empty intervals."""
    txt = path.read_text(encoding="utf-8")
    pat = re.compile(r'xmin = ([\d.]+)\s*\n\s*xmax = ([\d.]+)\s*\n\s*text = "((?:[^"]|"")*)"')
    out = []
    for a, b, t in pat.findall(txt):
        t = t.replace('""', '"')
        t = re.sub(r"</?UNSURE>|<UNIN/?>|<INAUDIBLE/?>", "", t)  # drop annotation tags
        t = re.sub(r"\s+", " ", t).strip()
        if t:
            out.append((float(a), float(b), t))
    return out


def main(src: Path):
    OUT.mkdir(parents=True, exist_ok=True)
    notes = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (src / "notes").glob("*.json")}
    n = 0
    for doc in sorted((src / "transcripts").glob("*_doctor.TextGrid")):
        cid = doc.stem.replace("_doctor", "")
        pat = doc.with_name(f"{cid}_patient.TextGrid")
        turns = [("doctor", *u) for u in read_textgrid(doc)] + [("patient", *u) for u in read_textgrid(pat)]
        turns.sort(key=lambda u: u[1])
        merged = []
        for spk, a, b, t in turns:  # join consecutive utterances by the same speaker
            if merged and merged[-1]["speaker"] == spk:
                merged[-1]["text"] += " " + t
                merged[-1]["t_end"] = round(b, 2)
            else:
                merged.append({"speaker": spk, "text": t, "t_start": round(a, 2), "t_end": round(b, 2)})
        for i, m in enumerate(merged):
            m["turn"] = i
        note = notes.get(cid, {})
        rec = {
            "consultation_id": cid,
            "presenting_complaint": note.get("presenting_complaint"),
            "doctor_note": note.get("note"),
            "audio": {"doctor": f"audio/{cid}_doctor.wav", "patient": f"audio/{cid}_patient.wav"},
            "duration_s": merged[-1]["t_end"] if merged else 0,
            "turns": merged,
        }
        (OUT / f"{cid}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        n += 1
    print(f"wrote {n} conversations to {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
