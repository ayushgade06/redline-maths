# Real handwritten photos ([YOU]: only the author can make these)

Nothing in this folder is synthetic, and nothing here may be generated. Until real photos exist, every "photo"
number Redline publishes is from font-rendered sheets and says so.

1. Print `sheet.pdf` (12 problems, regenerate with `python eval/photos/make_sheet.py`). Ideally 3+ writers.
   Solve by hand, one step per line; natural mistakes are welcome. No names on the paper.
2. Photograph each problem with a phone. Name files `<problem>_<writer>.jpg`, e.g. `P05_w1.jpg`, `P05_w2.jpg`.
3. `python eval/label_tool.py draft eval/photos/*.jpg` pre-fills `labels.json` with the model's reading (`"checked": false`).
4. Correct every line to what is really on the paper, set `first_error` (0-based line index, null if all correct) and
   `misconception` (catalog id, `OTHER`, or null), then `"checked": true`.
5. `python eval/label_tool.py validate` until it prints OK.
6. `python eval/run.py --set photos` writes `eval/results/photos.json`: line exact-match, first wrong line from the
   automatic reading vs from your corrected lines (oracle), and latency. Publish what it measures.

Schema of one label:

```json
{"file": "P05_w1.jpg", "problem_id": "P05", "problem": "Solve x^2 - 5x + 6 = 0",
 "lines": ["x^2 - 5x + 6 = 0", "(x - 2)(x - 3) = 0", "x = 2 or x = 3"],
 "first_error": null, "misconception": null, "writer": "w1", "device": "Pixel 7", "checked": true}
```
