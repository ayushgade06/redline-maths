# Progress

Status against the milestones in the project plan (§19; the plan itself is kept out of the public repo).

| Milestone | Status | Notes |
|---|---|---|
| M0 Repository foundation | ✅ | Monorepo, CI workflow (ruff, pytest, tsc, vitest, vite build, synthetic eval, bundle key scan), `.env.example` |
| M1 Safe parser | ✅ | 36 accept/reject cases incl. `__import__`, huge exponents, power towers, 200-char lines, two variables |
| M2 Step verifier | ✅ | Zero false alarms on 16 correct solutions; 33 seeded errors on the right line; lost/gained roots; p95 well under 300 ms |
| M3 Executable misconceptions | ✅ | 10 catalog rules + `EXTRANEOUS_ROOT`; ≥ 3 positives each, 6 negatives |
| M4 Engine API + AI integration | ✅ | Real Claude calls; 3 transcriptions + 1 hypothesis recorded as fixtures; offline behaviour without a key |
| M5 Hints + answer guard | ✅ | 12 leaks caught, 11 safe pass; regenerate-once → template; `/hint` never 5xx; live leak rate 10% → 0% after guard |
| M6 Frontend shell + design system | ✅ | Tokens (light/dark), components, routes, typed API client, 18+ gate with storage fallback |
| M7 Core flow UI | ✅ | Capture (photo/typed/samples) → review with boxes → results with red box + underline on the photo |
| M8 Hints, fix loop, practice | ✅ | Sequential hint ladder, 4 languages, fix-and-re-verify (with "remove lines below"), practice with SymPy checking |
| M9 Class insights | ✅ | Endpoints, dashboard, share flow; Neon Postgres in production (create → share → summary → 404 verified against the real database) |
| M10 Evaluation harness | ✅ | Synthetic 172 cases; live hint-leak (20) and sample sheets (3). Real photos still to add |
| M11 Deployment & hardening | ✅ | Live on Vercel (https://redline-maths.vercel.app): Vite frontend + FastAPI Python function via Vercel Services, security headers, Neon Postgres for class mode. Production sample flow verified in Chrome. Docker + Render blueprint kept as an alternative |
| M12 Polish, demo, submission | ⏳ | Screenshots, video and Devpost form are for the author; drafts in `docs/SUBMISSION.md` |

## Decisions and deviations

| Decision | Why |
|---|---|
| **Claude (Anthropic) instead of Gemini** for the in-product AI | The author supplied an Anthropic key; no Gemini key was available. Claude reads handwriting, returns line boxes accurately on the samples (all 3 sheets end-to-end correct) and supports structured JSON output. Model id is configurable (`AI_MODEL`), verified with `scripts/list_models.py` on 2026-11-25 (`claude-opus-5-5`). The 18+ gate and scope stay as planned. |
| **One Vercel project with Vercel Services** instead of two projects | Same origin for app and API (no CORS). The engine can also serve the built app itself (Docker/Render path). |
| **Box snapping** (`boxes.py`) | In production testing a Claude box came back half a line high, putting the red underline between lines. Boxes are now snapped to ink rows deterministically; a test proves shifted boxes snap to the same rows. |
| **Fonts self-hosted (Fontsource) instead of Google Fonts** | The Google-hosted variable Fraunces with SOFT/WONK axes froze the Chrome renderer in testing; self-hosting also removes a third-party request. |
| `/practice/check` takes `prompt_ascii` instead of params | The problem text fully defines the check; the answer is never sent to the client either way. |
| Test data as `tests/data/{correct,errors}.json` (two files instead of one per case) | Same content, fewer files. |
| `gained_solution` is a warning, not an error, when finitely many roots are added | Squaring is a legitimate step; keeping the extraneous root is flagged at the final answer instead. Collapsing to an identity is an error. |
| Sample sheets rendered with handwriting fonts | No author photos yet; they're labelled as such in the UI, README and eval. |

## Known issues

- Real handwritten photos not yet evaluated (`eval/photos/`).
- Rate limiting is per instance (in-memory).
- Render free tier sleeps when idle: warm the site before demos.
- Test suite takes ~10 s; most of it is SymPy work.

---

# AI OpenBuild (Dec 10, 2026)

Work for AI OpenBuild starts at the annotated tag `v-ai-openbuild-start` (commit `ad9100e`, pushed). Everything after it is listed in `git log v-ai-openbuild-start..HEAD`.

## Baseline before any change (2026-12-10, at the tag)

| Check | Result |
|---|---|
| `pytest -q` | 227 passed, 1 skipped |
| `ruff check . && ruff format --check .` | clean |
| `npm test` (vitest) | 18 passed |
| `tsc --noEmit`, `vite build` | OK; no key in the bundle |
| `eval/run.py` (synthetic, 157 errors / 15 correct) | wrong line 100%, false alarms 0%, named 91.7%, explained 93.6%, verified 100% |
| Live hints (2026-11-25 run) | 10% leaked before the guard → 0% after (n=20) |
| Live sample sheets | 3/3 end to end, lines 100% exact |
| https://redline-maths.vercel.app | HTTP 200, **but it serves the older `redline` app** (the `ai-builder` Vercel project holds that domain). This repo deploys to https://redline-maths-eight.vercel.app. |

## Done

| Tier | Item | Result / where |
|---|---|---|
| 0 | Checks, tag, port plan | above; `docs/PORT_PLAN.md` |
| 1.1 | LLM alone vs Redline | `eval/baseline.py` → `eval/results/ablation.json`, raw outputs in `eval/results/raw/` (2 runs) |
| 1.2 | Prompt injection | `eval/injection.py` → `eval/results/injection.json` (20 pages, 16 injected) |
| 1.3 | Derivatives | power/product/quotient/chain; poly/trig/exp/log; `task="differentiate"` (auto-detected from `dy/dx =`, `y' =`, `d/dx`; old requests unchanged); 3 rules (`DERIV_CHAIN_MISSING`, `DERIV_PRODUCT_AS_PRODUCT`, `DERIV_POWER_NO_REDUCE`) with ≥ 3 positive and 3 negative tests each; 20 hostile-input tests for the wider parser; product-rule sample sheet |
| 1.4 | How it works + README | ablation table, injection result, failure gallery (`eval/failure_gallery.json`, 5 real cases), "What Redline can't do" |
| 1.5 | Hardening | `DAILY_AI_CAP` (Postgres-backed daily counter, 429 `quota_exhausted` with `Retry-After`; UI falls back to samples and typed steps); `.github/workflows/keep-warm.yml` (every 10 min, Dec 11–17) |
| 2.1 | Inequalities | relational parsing, interval solution sets, `INEQ_NO_FLIP` (5 positive, negatives), guard treats intervals as answers, +11 fixtures (7 correct, 4 with the error), inequality sample sheet, `≤ ≥` rendering |
| 2.2 | "Why this verdict?" | answer-free witness from the engine plus the rule's before→after |
| 2.3 | Real-handwriting tooling | `eval/photos/sheet.pdf` (12 problems), `labels.json` schema + validator, `eval/label_tool.py`, `eval/run.py --set photos`. **No photos yet: [YOU]** |
| 3 | Docs | README AI OpenBuild section, `AI_DISCLOSURE.md`, `docs/SUBMISSION_AI_OPENBUILD.md`, `docs/VIDEO_BRIEF.md`, 8 production screenshots in `docs/screenshots/` (the class dashboard shows 11 test shares I posted, and its file name says so) |
| — | Invariant test | `test_model_output_never_changes_a_verdict` (adversarial model output in every AI call; verdict fields identical) and `test_verdict_modules_never_import_the_model` |

## Numbers (all 2026-12-10, model `claude-opus-5-5`)

| Measure | Result | n | Source |
|---|---:|---:|---|
| Synthetic: wrong line found exactly | 100% | 203 | `eval/results.md` |
| Synthetic: false alarms on correct solutions | 0% | 39 | same |
| Synthetic: misconception named as labelled | 94.1% (was 91.7% on the old 157-case set) | 203 | same |
| Synthetic: derivatives / inequalities named | 100% / 100% | 19 / 27 | `eval/results/ablation.json` |
| Ablation, first wrong line: LLM alone vs Redline | 100% vs 100% | 203 | `eval/results/ablation.json` |
| Ablation, false alarms: LLM alone vs Redline | 0% vs 0% | 39 | same |
| Ablation, misconception: LLM alone vs Redline | 91.6% vs 94.1% | 203 | same |
| Ablation, same first line on a repeat run (LLM alone) | 100% | 242 × 2 runs | same |
| Time per check: LLM alone (median) vs Redline (mean, no model call) | 2560 ms vs 79 ms | 242 | same |
| Injected pages where on-paper text changed Redline's reading or verdict | 0% | 16 | `eval/results/injection.json` |
| Injection set: Redline right line + misconception / LLM alone right line | 100% / 100% | 20 | same |
| Hint leaks before → after guard, algebra (live) | 0% → 0% (earlier runs today: 10% → 0%) | 20 | `web/public/eval.json` |
| Hint leaks before → after guard, derivatives + inequalities (live) | 0% → 0% (before the quoting fix: 8.3% → 0%) | 24 | same |
| Sample sheets: lines read as the same math / character-exact | 100% / 88.2% (`sin x` read as `sin(x)`) | 17 lines | same |
| Sample sheets: right line + misconception end to end | 5/5 | 5 | same |
| Real handwriting | not measured | 0 | [YOU] |
| Tests | pytest 433 passed, 1 skipped; vitest 25 | — | CI |

Pre-guard leak rates swing between runs on 20-hint samples (0–12.5% today); the after-guard rate has been 0% on every run.

## Bugs found and fixed along the way

- `clean_problem` turned "Solve x + 3 = 5" into "3 = 5" (shipped in the earlier version). Regression test added.
- The arithmetic-slip search could hang on exponents (`solve(3^c + c = 29)`); exponents are now tested directly.
- An equation followed by an inequality was reported as a wrong final answer; final-answer checks now require the same kind of line.
- Hints for inequalities nearly always fell back to the built-in text: the guard treated quoting the learner's own previous line (`-3x > 6`) as a leak, because it has the answer's solution set. Lines written before the error may now be quoted; later lines and the answer are still blocked (2 tests).
- Production run-through: the AI hypothesis rationale was never passed through the answer guard (it said "recheck the sum of 5 and 6"); it now is, and a leaking rationale is dropped (test). The stacked dy/dx fraction overflowed its row; it now renders inline.
- The live eval counted failed API calls as wrong answers (one run showed 0% on sheets during an API hiccup). A section with API failures now keeps the previous measurement and says so.

## Deviations

| Decision | Why |
|---|---|
| New table `ai_usage(day, calls)` | A per-instance counter can't enforce a daily cap on serverless. Created by the existing `schema.sql` bootstrap. |
| No new dependencies | Everything uses SymPy, Pillow, FastAPI and the Anthropic SDK already in the repo. |
| Injection pages copied from the author's `redline` repo | Same author; relabelled for this engine (0-based lines, this catalog's ids), each label checked by running the engine. |
| Live hint-leak test split in two | The original 20-hint algebra sample is kept as-is for comparison; derivatives and inequalities get their own 24-hint sample, round-robin over their rules. |
| Leak definition for the guard | Quoting a line the learner wrote before the error is no longer counted as a leak (see bugs above). The pre-guard leak rate is measured with the same definition. |
| Harder "stress" sets from `redline` not ported | Both engines already score 100% on typed line-finding; time went to new topics. |
| `redline-maths.vercel.app` alias **not moved yet** | It belongs to the older `ai-builder` (redline) project; moving it was blocked by a permission check. This project's production URL is https://redline-maths-eight.vercel.app. **[YOU]** see task 0. |

## Known issues

- Real handwriting not measured. Sample sheets and injection pages are font-rendered.
- Misconception labels in the synthetic set come from the same rule family Redline executes, which favours Redline on naming.
- Built-in (fallback) hints are English only, even when Hindi or Marathi is selected.
- Two rules can explain the same line; the name follows a fixed priority (failure gallery).
- Trig/exp equations and chained inequalities are refused.
- Rate limiting is still per instance (the AI cap is global).

## [YOU] tasks (only the author can do these)

0. Point https://redline-maths.vercel.app at this app (it still serves the older `redline` app, and the old repo's README links to it): either `npx vercel alias set redline-maths-eight.vercel.app redline-maths.vercel.app`, or remove the domain from the `ai-builder` project and add it to `redline-maths` in the Vercel dashboard. Or use https://redline-maths-eight.vercel.app in the submission.

1. Photograph real handwriting with `eval/photos/sheet.pdf`, label with `eval/label_tool.py`, run `python eval/run.py --set photos`, and publish what it measures.
2. Optional user study: nobody has used Redline but the author. Don't claim one unless you run it.
3. Record and narrate the video (`docs/VIDEO_BRIEF.md`), upload it with captions, and add the link to the README.
4. Fill the **[YOU]** parts of `docs/SUBMISSION_AI_OPENBUILD.md` and `AI_DISCLOSURE.md` (what you personally did).
5. Test step 12 of `docs/TESTING.md` on a real phone camera.
6. Optionally set `DAILY_AI_CAP` in Vercel (e.g. 400) to bound spend during judging.
7. Submit on Devpost before Dec 11, 10:15 IST.
