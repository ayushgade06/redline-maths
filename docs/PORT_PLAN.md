# Port plan: `redline` → `redline-maths` (AI OpenBuild, Dec 2026)

`redline-maths` is the canonical repo. `redline` (github.com/ayushgade06/redline) is the earlier Global AI Builder's
Challenge entry, by the same author. It is used here read-only, as a source of ideas and data. No code was copied
wholesale: the two engines have different designs. `redline` checks expression equivalence numerically; `redline-maths`
compares solution sets and runs misconceptions as rewrite rules.

| Feature | `redline` | `redline-maths` at `v-ai-openbuild-start` | Decision | Status |
|---|---|---|---|---|
| Derivatives (power, product, quotient, chain; poly/trig/exp/log) | yes, numeric equivalence | no | **Port the scope, re-implement.** Each line is checked as `Derivative(f, x)` equivalence. The 3 derivative misconceptions run as an executable buggy differentiator (`bdiff`). | done |
| Hostile-input tests for the wider parser | 43 cases | 20+ algebra cases | **Port the idea**: 20 new hostile inputs once `sin/cos/tan/exp/ln/log` are allowed | done |
| "Engine's proof" next to the verdict | a value of x where the lines disagree | none in the UI | **Port.** A "Why this verdict?" panel with an answer-free witness: a solution of the learner's own line substituted back, a disagreeing x, or an interval point | done |
| LLM-only baseline (ablation) | yes, Sonnet/Haiku, typed + photos | no | **Port the method.** `eval/baseline.py`: ProcessBench-style prompt, same model as the product, raw outputs cached | done |
| Prompt-injection page set | 20 pages (`eval/data/set_inj`) | no | **Port the data** (copied to `eval/injection/`, relabelled for this engine). `eval/injection.py` measures whether on-paper text changes the reading or the verdict | done |
| Harder/stress synthetic sets (4–7 lines, big leaps) | yes | no | Skip: on typed steps both repos already hit a ceiling (100%). Time went to new topics instead | skipped |
| Inequalities | no (refused) | no | **New**, Tier 2: interval solution sets via `solveset` and the `INEQ_NO_FLIP` rule | done |
| Line boxes on the photo | yes | yes | already present | — |
| Hints in Hindi / Marathi | yes | yes (Hindi, Marathi) | already present | — |
| Confidence gate on reading | yes | yes | already present | — |
| Fallback model ladder | primary → fallback model | single model + typed-mode fallback | Skip: the typed and sample fallbacks already keep the app usable. Added a daily AI cap instead | skipped |
| Prune gateway (sponsor of the other event) | written, never run live | no | Skip: not relevant to this event | skipped |
| Misconception catalog, practice problems, class dashboard, 18+ gate | no | yes | keep | — |

Invariants kept throughout: the LLM never decides correctness and never sees the answer; every line passes the
allowlist before SymPy; the guard runs on every hint. `test_openbuild.py::test_model_output_never_changes_verdict`
checks the first two.
