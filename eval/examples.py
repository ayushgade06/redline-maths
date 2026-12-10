"""Record real end-to-end examples (photo -> transcription -> verdict -> hint) for the README and submission.

    python eval/examples.py  -> eval/results/examples.json   (live; needs ANTHROPIC_API_KEY in engine/.env)

Everything in the output is what the deployed code returned on the recorded date. Nothing is edited by hand.
"""

import base64
import datetime
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
os.chdir(ROOT / "engine")

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from redline import ai  # noqa: E402

main._allow = lambda *a, **k: True  # local run: no per-IP limit
SAMPLES = ("negative-bracket", "product-rule", "inequality-flip")


def run() -> None:
    c = TestClient(main.app)
    out = []
    for sid in SAMPLES:
        img = (ROOT / "web" / "public" / "samples" / f"{sid}.jpg").read_bytes()
        t = c.post("/api/transcribe", json={"image_base64": base64.b64encode(img).decode(), "mime": "image/jpeg"}).json()
        v = c.post("/api/verify", json={"problem": t.get("problem"), "lines": t["lines"]}).json()
        m = v.get("misconception") or {}
        hints = {}
        for level, lang in ((1, "en"), (2, "en"), (1, "hi")):
            h = c.post("/api/hint", json={"problem": t.get("problem"), "lines": t["lines"], "error_line_id": v["first_error_id"],
                                          "misconception_id": m.get("id", "OTHER"), "level": level, "lang": lang}).json()
            hints[f"level{level}_{lang}"] = {"text": h.get("text"), "source": h.get("source"), "guard": h.get("guard")}
        out.append({"sample": f"web/public/samples/{sid}.jpg (font-rendered, not real handwriting)",
                    "transcription": {"problem": t.get("problem"), "lines": [{k: ln[k] for k in ("ascii", "confidence")} for ln in t["lines"]]},
                    "verdict": {"task": v.get("task"), "first_error_line": [ln["id"] for ln in t["lines"]].index(v["first_error_id"]) + 1
                                if v.get("first_error_id") else None,
                                "statuses": [ln["status"] for ln in v["lines"]], "evidence": v.get("evidence"),
                                "misconception": {k: m.get(k) for k in ("id", "name", "evidence", "rule", "focus")}},
                    "hints": hints})
        print(json.dumps(out[-1], ensure_ascii=False, indent=1))
    path = ROOT / "eval" / "results" / "examples.json"
    path.write_text(json.dumps({"date": datetime.date.today().isoformat(), "model": ai.MODEL, "examples": out},
                               ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    run()
