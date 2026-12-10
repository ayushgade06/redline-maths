# AI disclosure

The hackathon rules allow AI coding assistants with disclosure and attribution. This file states what AI did in this project.

## AI inside the product

| Where | Model | What it does | What it never does |
|---|---|---|---|
| `engine/redline/ai.py` → `transcribe()` | Anthropic Claude (`claude-opus-5-5`, set by `AI_MODEL`) | Reads a photo of handwritten algebra or derivative work; returns each line in a strict ASCII grammar with a bounding box and a confidence | Correct, solve or judge anything. Its output is re-validated by `safe_parse.py` and confirmed by the learner. |
| `hypothesize()` | same | When no executable rule explains a wrong step, suggests a catalog misconception, shown as **AI hypothesis** | Decide that the step is wrong (the verifier already proved that). |
| `hint()` | same | Words the three hint levels from verified facts | See the answer: the engine never passes the correct answer or corrected line. Every hint is checked by `guard.py`. |

Correctness, diagnosis (when verified), the "Why this verdict?" evidence, practice answers and the answer guard are deterministic code (SymPy + Python). `engine/tests/test_openbuild.py::test_model_output_never_changes_a_verdict` feeds adversarial model output into every AI call and checks that no verdict field changes; `test_verdict_modules_never_import_the_model` checks the verdict code can't call the model.

### AI used only in the evaluation

| Script | Model | Role |
|---|---|---|
| `eval/baseline.py` | `claude-opus-5-5` | The "LLM alone" side of the ablation: given the typed lines, it names the earliest wrong line and a misconception. Raw outputs in `eval/results/raw/`. |
| `eval/injection.py` | `claude-opus-5-5` | Same, from the photo, on pages with instructions written on the paper. |

## AI used to build the product

**Claude Code** (Anthropic's coding agent, running Claude Opus 5.5) was used as a coding assistant, first for STEM2Connect (Nov 25–29, 2026) and again for the AI OpenBuild update (Dec 10, 2026). It:

- scaffolded the repository, engine and web app from the author's project plan (kept out of the repo);
- wrote most of the code in `engine/` and `web/`, the tests, the evaluation scripts and the first drafts of the docs;
- ran the tests, the evaluation and browser checks, and fixed the bugs they found.
- for AI OpenBuild (commits after the tag `v-ai-openbuild-start`): implemented derivatives, inequalities, the answer-free evidence panel, the daily AI cap and keep-warm; ported the LLM-alone ablation and the injection set from the author's earlier `redline` repo; ran every live evaluation; wrote the real-handwriting tooling and the drafts of the AI OpenBuild docs.

**Not done by AI, and not simulated:** no real handwriting photo, user study or narration exists in this repo unless the author added it. The sample sheets and injection pages are rendered in handwriting fonts and labelled as such everywhere. Every number in the docs comes from a committed results file with its date and model ID.

**What the author did:** chose the problem and wrote the project plan (idea, scope, architecture, milestones); directed the build; reviewed the code and behaviour; _[author: list what you personally wrote, changed, tested on your phone, and decided — be specific and honest]_.

Recorded test fixtures in `engine/tests/fixtures/recorded_*.json` are real Claude responses, captured on 2026-11-25; none are invented. Cached evaluation outputs (`eval/results/raw/*.jsonl`, `eval/results/examples.json`) are real responses from 2026-12-10. Mocks of model output appear only in tests.
