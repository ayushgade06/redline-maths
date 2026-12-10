"""Labels for the real-handwriting set (eval/photos/labels.json).

    python eval/label_tool.py draft eval/photos/*.jpg   # live transcription pre-fills a draft per new photo
    python eval/label_tool.py validate                  # schema + engine checks; run.py --set photos refuses unchecked labels

A draft is the MODEL's reading, marked "checked": false. Open labels.json, correct each line to what is actually
on the paper, set first_error / misconception to the truth, then set "checked": true. Never label from the output.
"""

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))

PHOTOS = ROOT / "eval" / "photos"
LABELS = PHOTOS / "labels.json"
FIELDS = {"file": str, "problem_id": str, "problem": str, "lines": list, "first_error": (int, type(None)),
          "misconception": (str, type(None)), "writer": str, "checked": bool}


def load() -> list[dict]:
    return json.loads(LABELS.read_text(encoding="utf-8")) if LABELS.exists() else []


def errors(labels: list[dict]) -> list[str]:
    from redline.catalog import CATALOG
    from redline.safe_parse import ParseError
    from redline.verifier import verify_lines

    out, seen = [], set()
    for i, lab in enumerate(labels):
        where = f"#{i} {lab.get('file', '?')}"
        for k, t in FIELDS.items():
            if not isinstance(lab.get(k), t):
                out.append(f"{where}: field {k!r} missing or wrong type")
        if out and out[-1].startswith(where):
            continue
        if lab["file"] in seen:
            out.append(f"{where}: duplicate file")
        seen.add(lab["file"])
        if not (PHOTOS / lab["file"]).exists():
            out.append(f"{where}: photo not found in eval/photos/")
        if lab["misconception"] and lab["misconception"] not in CATALOG:
            out.append(f"{where}: unknown misconception {lab['misconception']}")
        if (lab["first_error"] is None) != (lab["misconception"] is None) and lab["misconception"] != "OTHER":
            out.append(f"{where}: first_error and misconception must both be set or both be null")
        if not lab["checked"]:
            continue
        try:
            r = verify_lines(lab["problem"], lab["lines"])
        except ParseError as e:
            out.append(f"{where}: a labelled line doesn't parse ({e})")
            continue
        bad = next((j for j, ln in enumerate(r.lines) if ln.status in ("invalid", "lost_solutions")), None)
        if bad != lab["first_error"]:
            out.append(f"{where}: engine puts the first wrong line at {bad}, label says {lab['first_error']} (check the label)")
    return out


def draft(paths: list[str]) -> None:
    import main
    from fastapi.testclient import TestClient

    probs = {p["id"]: p for p in json.loads((PHOTOS / "problems.json").read_text(encoding="utf-8"))}
    labels, have = load(), {lab["file"] for lab in load()}
    client = TestClient(main.app)
    for p in map(Path, paths):
        if p.name in have:
            continue
        mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
        t = client.post("/api/transcribe", json={"image_base64": base64.b64encode(p.read_bytes()).decode(), "mime": mime}).json()
        pid = p.stem.split("_")[0].upper()  # name photos like P05_w1.jpg
        labels.append({"file": p.name, "problem_id": pid, "problem": probs.get(pid, {}).get("problem", t.get("problem") or ""),
                       "lines": [ln["ascii"] for ln in t.get("lines", [])], "first_error": None, "misconception": None,
                       "writer": p.stem.split("_")[1] if "_" in p.stem else "w1", "device": "", "checked": False})
        print(f"drafted {p.name}: {labels[-1]['lines']}")
    LABELS.write_text(json.dumps(labels, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "validate"
    if cmd == "draft":
        draft(sys.argv[2:])
    else:
        labs = load()
        errs = errors(labs)
        print("\n".join(errs) or f"OK: {len(labs)} labels, {sum(lab['checked'] for lab in labs)} checked")
        sys.exit(1 if errs else 0)
