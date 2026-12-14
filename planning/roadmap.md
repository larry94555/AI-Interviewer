# Roadmap: AI Interviewer

This file lists every PR needed to build [features.md](features.md), in build order, grouped into milestones that each end with something a person can see working.

The order follows the proposal's milestones (M0 to M5, [proposal.md](proposal.md) section 10): the riskiest questions come first (may the app run on Larry's subscription, does a full interview fit the plan, can the scores mean what they claim on simulated candidates, can a CPU voice loop be fast enough), and only then the routine plumbing of the text interview, voice, formats, comparisons and validation.

Ids like R12 are roadmap ids, **not** GitHub PR numbers. Items such as `SCORE-6` are the stable feature ids in `features.md`, which serve as its item numbers. Targets such as `T-11` are the acceptance targets in `features.md` section 14.

## Milestones

| # | Milestone (what can be demonstrated) | PRs | Count | % completed | Done | % of PRs |
|---|---|---|---|---|---|---|
| 1 | **[Claude access and the gates](#milestone-1-claude-access-and-the-gates).** A command streams a reply from Claude on Larry's plan, keeps one session open and cancels a running query; the terms reading for permitted use is recorded and a full interview's worth of calls has been run with its usage recorded. | R1 to R7 | 9 | 0% | 0 of 9 | 10.3% |
| 2 | **[Scoring core](#milestone-2-scoring-core).** Given a topic tree and grades, the app computes level share weights, Mastery and Demonstrated, and Larry's seven worked examples pass. | R8 to R10 | 3 | 0% | 0 of 3 | 3.4% |
| 3 | **[Mastery estimator](#milestone-3-mastery-estimator).** From partial grades the model predicts the unasked claims in under a second and the Accuracy Score is computed. | R11 to R14 | 4 | 0% | 0 of 4 | 4.6% |
| 4 | **[Tier 0 harness](#milestone-4-tier-0-harness).** Thousands of simulated interviews run in minutes; a report shows per profile bias, error and Accuracy calibration, and the M0 harness exit is decided. | R15 to R23 | 9 | 0% | 0 of 9 | 10.3% |
| 5 | **[Voice and grading spikes](#milestone-5-voice-and-grading-spikes).** A prototype voice loop on Larry's laptop speaks, listens and can be interrupted, with latencies measured; grader agreement with Larry is measured; M0 results and decisions are recorded. | R24 to R27 | 4 | 0% | 0 of 4 | 4.6% |
| 6 | **[Content to topic tree](#milestone-6-content-to-topic-tree).** Point the app at a repository or a folder of Markdown and get a cached `topics.json` with claims, source pointers and proposed level shares. | R28 to R32 | 5 | 0% | 0 of 5 | 5.7% |
| 7 | **[Browser app shell](#milestone-7-browser-app-shell).** Open `localhost` in the browser, review and edit the topic tree, and chat with Claude by typing. | R33 to R36 | 4 | 0% | 0 of 4 | 4.6% |
| 8 | **[Typed interview](#milestone-8-typed-interview).** A typed 30 minute interview runs end to end in the browser, steered by the policy and the live model, with the transcript and policy log saved. | R37 to R41 | 5 | 0% | 0 of 5 | 5.7% |
| 9 | **[Final grading and scoring gate](#milestone-9-final-grading-and-scoring-gate).** After the interview the grader and the gate produce `scores.json` with Mastery, Demonstrated and Accuracy, or list exactly which records failed and why. | R42 to R48 | 7 | 0% | 0 of 7 | 8.0% |
| 10 | **[Audit files and report](#milestone-10-audit-files-and-report).** The audit CSV files open in a spreadsheet whose formulas reproduce the reported scores exactly, beside `transcript.html` and `report.md`. | R49 to R53 | 5 | 0% | 0 of 5 | 5.7% |
| 11 | **[Tier 1 answers and M1 exit](#milestone-11-tier-1-answers-and-m1-exit).** Controlled LLM answers are graded and scored in the harness, and the first real typed interview on a repository meets the M1 exit criteria. | R54 to R56 | 3 | 0% | 0 of 3 | 3.4% |
| 12 | **[Voice interview](#milestone-12-voice-interview).** A spoken interview: answers are transcribed into the chat, the interviewer speaks in a natural voice and stops at once when interrupted, and the latency targets are measured. | R57 to R65 | 9 | 0% | 0 of 9 | 10.3% |
| 13 | **[More content formats](#milestone-13-more-content-formats).** A PDF, a Word file, slides, a web site and a recorded talk each produce a usable topic tree. | R66 to R69 | 4 | 0% | 0 of 4 | 4.6% |
| 14 | **[Comparisons](#milestone-14-comparisons).** A comparison report confirms or replaces each default (policy, Accuracy method, unasked claims, level shares, provisional grading) on evidence. | R70 to R75 | 6 | 0% | 0 of 6 | 6.9% |
| 15 | **[Validation and release](#milestone-15-validation-and-release).** Larry reviews an interview, overrides a grade and sees the scores rerun; the time estimate is shown; the quality targets are measured and reported; the terms are re-checked for release. | R76 to R85 | 10 | 0% | 0 of 10 | 11.5% |
| | **Total** | | **87** | **0%** | **0 of 87** | **100%** |

Sizes: 29 Simple, 58 Medium, no Large or Very large. Percentages are rounded to one decimal. A PR counts as done when it is merged into `main`.

## How sizes were judged

Sizes are judged by how long a competent engineer needs to review the PR:

| Size | Review time | Rough yardstick |
|---|---|---|
| Simple | 10 minutes or less | One focused piece, under about 200 changed lines including tests |
| Medium | 10 to 20 minutes | Up to about 400 changed lines, or fewer if the logic is tricky (concurrency, media, a new model) |
| Large | 20 to 30 minutes | Only when it truly cannot be split, with the reason |
| Very large | More than 30 minutes | Never planned. Split it. |

The statistical PRs (R11, R13, R18, R21) and the real time voice PRs (R58, R59, R61, R63) are sized Medium even where they are short, because their logic is tricky.

## Assumptions and decisions needed

**Stack.** Windows 11 on Larry's laptop (i7-1360P, 15.7 GB RAM, no GPU). Python 3.12 backend with FastAPI and a WebSocket; a small TypeScript page served by the backend; the Claude Agent SDK (Python) signed in with Larry's own plan, subscription only. Speech models are CPU builds (faster-whisper, Silero VAD, Kokoro on ONNX).

**When the subscription is used** (Larry, 2026-12-14). Automated tests never use it. When Larry runs the app on his laptop, any check may use it: Gate 2, the grading study, Tier 1 runs and the comparisons. Every call goes through the model gate and the usage caps (R4a, R4b), using the cheapest model that does the job and never anything above Opus 5.5 or Fable.

**Testing without paid services or special hardware.**

- Unit tests never call Claude. A `FakeModelClient` (R4) returns scripted, streamed responses, including structured grade and topic JSON and mid stream interrupts.
- Speech tests use recorded WAV fixtures and a fake speech engine; the real models run in manual checks and in the spike and measurement PRs.
- The scoring gate, the mastery model and the harness are plain Python with fixed seeds, so they are fully covered by tests.
- Tests that need Claude or a microphone are marked `manual` and are run by hand on Larry's laptop; their results go in the PR's proof.
- Everything runs on Larry's laptop, tests included. GitHub is for version control only: no CI there (Larry, 2026-12-14). A single command, `scripts\check.bat`, runs the tests, lint and type checks, and each PR's proof shows its output.

**Decisions to make before a given PR starts.** Choices marked *(default)* in the entries are made on Larry's behalf and can be changed before the PR starts. Rows marked "technical choice made by Claude" are implementation details that do not change what Larry sees or does; the rest are Larry's.

| Before | Decision |
|---|---|
| R1 | **Decided 2026-12-14 (Larry):** no question is sent to Anthropic. Gate 1 is a recorded reading of the terms at build time, re-checked before each release, because the app is for Larry alone, on his own laptop and plan, which matches the "ordinary, individual usage" the terms describe. Rejected: Larry sending Anthropic a drafted question, as more effort than a single user tool needs. |
| R2 | **Decided 2026-12-14 (Larry):** the standard `pip` and `venv`, with a pinned `requirements.txt` (so `interviewer audit verify` can rebuild with the same versions), plus `pytest`, `ruff` and `mypy`. Rejected: `uv`, faster but an extra tool with no real gain for a single user project. |
| R7 | **Decided 2026-12-14 (Larry):** the repository is not fixed in the plan. Every command that needs content takes the repository as an argument, and Larry picks it when he runs the program. When a check during development needs a repository, it uses this project's own repository (AI Interviewer). Gate 2 runs on the subscription when Larry runs it, within the usage caps. |
| R8 | Schema library. Technical choice made by Claude (2026-12-14), which Larry can change: Pydantic v2 *(default)*, which also gives the JSON schemas for structured outputs. |
| R11 | Inference method for the mastery model (SCORE-7 allows MCMC or Laplace). Technical choice made by Claude (2026-12-14), which Larry can change: a Laplace approximation in NumPy and SciPy *(default)*, because it is fast enough for live updates; NumPyro MCMC is kept as a check in tests if Laplace proves biased. |
| R13 | Number of simulation draws for Accuracy. Technical choice made by Claude (2026-12-14), which Larry can change: 4,000 draws with a fixed seed *(default)*. |
| R18 | Training and held out split for the harness. Technical choice made by Claude (2026-12-14), which Larry can change: separate random seeds and separate profile instances, 70% training and 30% held out *(default)*. |
| R26 | Where the 50 answers for the grader study come from. The simplest option is one small repository Larry knows, with a hand checked claim set: about half Larry's own typed answers and half generated answers of known outcome, which Larry grades blind. |
| R27 | Open issues 1 to 5 of the proposal (laptop and models, plan, level shares, Accuracy at zero coverage, headline score for unasked claims). Larry decides them at the M0 exit; the recommendations in proposal section 8 are the defaults. |
| R28 | If Gate 1 or Gate 2 failed: stop, change plan, or allow an API key (GATE-3). Only Larry can decide; building M1 waits for it. |
| R33 | Frontend build. Technical choice made by Claude (2026-12-14), which Larry can change: plain TypeScript bundled with `esbuild`, no framework *(default)*. |
| R40 | Default target Accuracy for stopping early. The simplest option is 80 *(default)*, the level the harness reports questions for (EVAL-6). |
| R57 | Whisper model size, picked by the measurements in R24. |
| R64 | Audio recording format. The simplest option is off by default, saved as WebM Opus from the browser *(default)*. |
| R68 | Web crawl limits. Technical choice made by Claude (2026-12-14), which Larry can change: same site only, depth 1 by default, at most 50 pages *(default)*. |
| R69 | How `ffmpeg` is installed on Windows. Technical choice made by Claude (2026-12-14), which Larry can change: the `imageio-ffmpeg` Python package, which bundles a binary *(default)*; a system `ffmpeg` on the PATH is used if present. |
| R73 | Which contents the comparisons use: given as arguments when Larry runs them, as in R7, with this project's own repository during development. Comparisons may use the subscription when Larry runs them (Larry, 2026-12-14); the number of Tier 1 runs is an argument, 30 per content by default, within the usage caps. |

Once a decision is made, its row says what was picked, the date, and what was rejected and why, and the decision is recorded in `features.md` too.

## Milestone 1: Claude access and the gates

The proposal puts the two feasibility gates first, because if the app may not run on Larry's subscription, or a full interview does not fit the plan, nothing else matters. This milestone also sets up the project and proves the Agent SDK features the interview depends on (SPIKE-1).

### R1. Permitted use reading recorded (Simple) · items GATE-1 (part 1), GATE-3 (partial)
- Adds `planning/gates.md`: the terms read at build time (with links and dates) and the reading that a personal single user app on the Agent SDK with Larry's own plan is ordinary, individual use. No question is sent to Anthropic (decision row R1).
- Records the gate failure path from GATE-3 (stop, change plan, or an API key only with Larry's approval).
- No code and no log lines.
- **Can show:** `planning/gates.md` holds the dated reading of the terms. If the terms have changed so that this use is clearly not allowed, building past M0 stops until Larry decides (decision row R28).

### R2. Project skeleton (Simple) · item PLAT-1 (part 1)
- Python 3.12 package `interviewer` installed with `pip` into a `venv`, with pinned versions in `requirements.txt`; `pytest`, `ruff` (lint and format) and `mypy`; `scripts\check.bat` runs them all on the laptop (no CI on GitHub).
- A command line entry point `interviewer` with `--version`.
- CPU only dependencies, so it installs on Larry's Windows 11 laptop as is.
- **Can show:** `interviewer --version` prints the version; `scripts\check.bat` passes on the laptop.

### R3. Configuration and logging (Simple)
- Settings from a `interviewer.toml` file with environment overrides, validated at start; `interviewer config show` prints the effective settings.
- Structured JSON logging to a rotating file under the data folder, plus readable console output.
- Log lines: `app.start`, `config.loaded`.
- **Can show:** `interviewer config show` prints the settings; the log file holds `app.start` with the version.

### R4. ModelClient interface and fake (Simple) · item MODEL-2
- `ModelClient` interface: streamed text, structured output, sessions, interrupt.
- `FakeModelClient` with scripted streams for tests.
- **Can show:** tests drive a scripted streamed reply and a scripted interrupt through the fake.

### R4a. Model configuration file and model gate (Simple) · items MODEL-10, MODEL-11, MODEL-4 (partial)
- Added by Larry, 2026-12-14.
- `models.toml`: the model for each role, with the cheapest model that should do each job as the default (Haiku 5.5 for interviewer turns, provisional grades, chunk summaries and the Tier 1 answerer; Sonnet 5.5 for the topic tree and final grading).
- Every `ModelClient` call goes through a gate that allows only Haiku 5.5, Sonnet 5.5 and Opus 5.5; a configuration naming anything stronger, or Fable, is refused at start with the reason.
- Log lines: `model.config.loaded`, `model.gate.refused`.
- **Can show:** `interviewer config models` prints each role's model; putting Fable in the file makes the app refuse to start and name the line.

### R4b. Usage cap (Simple) · item MODEL-12
- Added by Larry, 2026-12-14.
- Optional caps on Claude calls per model, per run and per day, set in `models.toml`; counts kept in a small file under the data folder.
- When a cap is reached the app stops before the next call, saves its state and tells Larry how to raise the cap or resume.
- Log lines: `model.cap.count`, `model.cap.reached`.
- **Can show:** with a cap of 3 calls, a scripted run with the fake model stops before the fourth call and prints the message.

### R5. Agent SDK client with streaming (Medium) · items MODEL-1, MODEL-3, MODEL-5, SPIKE-1 (part 1)
- `AgentSdkClient` implementing `ModelClient` with the Claude Agent SDK, signed in through Claude Code's own flow; no API key path; never reads or stores credentials.
- Streaming with `include_partial_messages=True`; the model for each call comes from the role's entry in `models.toml` through the model gate (R4a).
- `interviewer ask "<prompt>"` streams a reply to the console.
- Log lines: `model.call.start`, `model.call.first_token`, `model.call.end` (with usage the SDK reports).
- **Can show:** `interviewer ask "Explain a hash map in one sentence"` streams the reply on Larry's plan, and the log shows the time to first token.

### R6. Persistent session and interrupt (Medium) · items MODEL-7 (partial), MODEL-8 (partial), SPIKE-1 (part 2)
- One long lived Agent SDK session per role, reused across turns.
- Interrupting a running query mid stream.
- `interviewer spike session` runs 10 turns in one session and interrupts the 11th, reporting start up cost against per turn cost.
- Log lines: `model.session.open`, `model.session.close`, `model.call.interrupted`.
- **Can show:** the spike prints the first turn's start up time, the later turns' times, and the time from interrupt to the stream stopping.

### R7. Plan capacity measurement (Medium) · items GATE-2, SPIKE-4 (partial)
- `interviewer spike capacity <repo>` replays a full interview's worth of calls on Larry's plan: a topic build sized workload, 35 interviewer turns on the fast model and k = 3 final grading on the strong model (decision row R7).
- Records the usage the SDK reports per call and per phase; Larry notes the plan's usage meter before and after.
- Results go in `planning/gates.md`.
- Log lines: `capacity.phase.start`, `capacity.phase.end`.
- **Can show:** the capacity report in `planning/gates.md` says whether a topic build plus a full interview fits Larry's Max plan (T-19), or what to shrink.

## Milestone 2: Scoring core

The scores are the product, so the plain calculations come next: the topic tree data model, level share weights, and Mastery and Demonstrated, proven against Larry's seven worked examples. Everything later builds on these.

### R8. Topic tree model and schema (Medium) · items TOPIC-2 (partial), TOPIC-3
- Pydantic models for topics, claims (text, source pointer, difficulty guess) and the tree; the JSON schema for `topics.json`.
- Shape checks: 3 to 8 level 1 topics, 2 to 8 children per node, 1 to 5 claims per node.
- A synthetic tree generator for tests and the harness.
- `interviewer tree check <topics.json>` reports shape problems.
- Log lines: `tree.loaded`, `tree.shape_error`.
- **Can show:** `interviewer tree check` passes a valid tree and names each node that breaks a shape rule.

### R9. Level shares and weights (Medium) · items SCORE-1, SCORE-2, SCORE-3
- Default level shares for 1 to 4 levels (100; 80 / 20; 62 / 31 / 7; 56 / 28 / 13 / 3), overridable per content.
- Topic weights: level 1 by importance (equal by default), deeper levels equally among a parent's subtopics, claims equally within a topic; shallow branches take the shares of the missing levels.
- `interviewer tree weights <topics.json>` prints every topic's and claim's weight.
- **Can show:** the printed weights add to 100 points, and a shallow branch visibly takes the shares below it.

### R10. Topic score, Mastery and Demonstrated, with worked examples (Simple) · items SCORE-4, SCORE-5, SCORE-9 (partial), SCORE-12
- Topic score as the average of its own claims; Mastery as the weighted sum; Demonstrated with unasked claims at 0.
- Larry's seven worked examples as automated tests (25.00, 25.00, not possible, 37.50, 6.25, 81.25, 99.375).
- **Can show:** the worked example tests pass, including the "not possible" case being rejected.

## Milestone 3: Mastery estimator

The model that predicts unasked claims and gives the Accuracy Score is the main statistical risk. It is built here as product code, so the harness in Milestone 4 can test it and the live interview can reuse it unchanged.

### R11. Hierarchical mastery model (Medium) · items SCORE-6, SCORE-7 (part 1)
- Latent ability per node on a logit scale; level 1 from Normal(μ, σ²); children from Normal(a_parent − d, τ²); grades ordered logistic in a − b with claim difficulty seeded from the modeler's guess. Each grade enters the likelihood once.
- Laplace approximation with a fixed seed *(default)*; NumPyro MCMC used only in a slow test that checks Laplace on small trees.
- Log lines: `model.fit.start`, `model.fit.end` (with time and node count).
- **Can show:** a test with planted abilities recovers them within tolerance; the MCMC check agrees on small trees.

### R12. Claim values and headline score (Simple) · items SCORE-8, SCORE-9
- Asked claims take their observed grade (1, 0.5, 0); unasked and Not answered claims take the posterior predictive expectation.
- Headline Mastery uses these values; Demonstrated and the share of claim weight examined are reported beside it.
- **Can show:** `interviewer score <topics.json> <grades.json>` prints Mastery, Demonstrated and the examined share.

### R13. Accuracy Score and chance level (Medium) · items ACC-1, ACC-2
- Draws of M\* from the posterior: asked claims keep their received grade, the rest are drawn; P = share of draws with |M̂ − M\*| ≤ δ, δ = 5 by default; full coverage gives exactly 100.00.
- Chance level P₀ with no answers.
- 4,000 draws with a fixed seed *(default)*; the draws are kept for the audit (AUDIT-2).
- **Can show:** `interviewer score` also prints Accuracy and P₀; a full coverage test gives 100.00 exactly.

### R14. Model update speed (Simple) · item SCORE-7 (part 2)
- `interviewer bench model` times a model update on trees of 60, 200 and 400 nodes on the laptop.
- If it misses the target, a warm start from the previous solution is added in the same PR.
- Log lines: `bench.model.result`.
- **Can show:** the benchmark shows an update under 1 s for a few hundred nodes on the i7-1360P (T-18).

## Milestone 4: Tier 0 harness

This is the minimal M0 harness (HARNESS-0): a simulator with known truth that tests whether the estimator is unbiased for every kind of candidate and whether P is calibrated, before any interview is built. The question policies are written here as product code, so the typed interview reuses them (R41) rather than building them twice.

### R15. Tier 0 simulator (Medium) · items EVAL-1, EVAL-5
- Profiles that assign every claim a true outcome: core only; one branch deep, rest absent; details without core; uniform partial; misconception prone; evasive; random.
- A grader noise model that pre-generates a complete noisy grade vector per simulated interview; the policy sees only the grades it selects.
- Log lines: `sim.run.start`, `sim.run.end`.
- **Can show:** `interviewer harness simulate --profile core_only --runs 1000` finishes in seconds and prints the profile's true mastery.

### R16. Question policy framework, breadth floor and Goal default (Medium) · items FLOW-1, FLOW-2, FLOW-6
- Policy interface: the next node and claims, and the next move for each possible grade, decided before the answer arrives; deterministic given a seed.
- Breadth floor: one question on the core claims of each level 1 topic, in random order, within 25% of the expected exchanges, sampling without replacement when short.
- Goal default policy (random topic, depth first, then breadth, no floor) as a selectable baseline.
- Log lines: `policy.move` (node, claims, reason).
- **Can show:** a replay with the same seed gives the same sequence of moves; a test shows the floor stays within its 25% budget.

### R17. Adaptive depth first rounds, breakdown and stop (Medium) · items FLOW-3, FLOW-4, FLOW-5
- Picks the level 1 topic expected to reduce the uncertainty of |M̂ − M\*| most, with a small random term; descends while answers are Met.
- Breakdown: one Not met, or two Partially met in a row (Not answered does not count); then one question on each sibling subtopic and a new round.
- Stops at the time budget, or early at the target Accuracy.
- **Can show:** a simulated "one branch deep" candidate gets a deep round in that branch and shallow checks elsewhere, visible in the policy log.

### R18. Harness runner and references (Medium) · items EVAL-3, EVAL-4, HARNESS-0 (part 1)
- Runs many simulated interviews per profile and policy; computes the sampling reference M\* (asked claims keep their received grade) and the true mastery M_true per run.
- Separate training and held out runs and profile instances, 70 / 30 *(default)*.
- Results saved as one row per run.
- Log lines: `harness.batch.start`, `harness.batch.end`.
- **Can show:** `interviewer harness run` writes a results file with M̂, M\*, M_true and P for each run, split into training and held out.

### R19. Per profile metrics and report (Medium) · items EVAL-6, HARNESS-0 (part 2)
- Per profile signed bias, mean absolute error, an Accuracy reliability plot and questions needed to reach Accuracy 80, on held out runs only.
- Writes an HTML report with the plots.
- **Can show:** the report shows, for each profile type, bias and error against T-2 and the reliability plot against T-3.

### R20. Prior fitting on training runs (Medium) · item SCORE-10 (part 1)
- Fits d, τ, μ, σ and claim difficulty adjustments on training runs (empirical Bayes) and saves them as versioned priors.
- The estimator loads the latest priors.
- Log lines: `priors.fit.end`, `priors.loaded`.
- **Can show:** held out bias in the report drops after fitting, compared with the hand set priors.

### R21. Accuracy calibration (Medium) · item ACC-5
- Monotone recalibration of P fitted on training runs; reliability reported on held out profiles and runs, before and after.
- **Can show:** the reliability plot after recalibration sits within 10 points of the diagonal in every band (T-3), or the report names the bands that miss.

### R22. Time estimate prototype (Medium) · items TIME-1 (partial), HARNESS-0 (part 3)
- Monte Carlo continuation with the active policy from the current posterior, giving the number of questions to reach a target Accuracy.
- Checked in the harness against the questions actually needed.
- **Can show:** the report compares predicted and actual questions to reach Accuracy 80 per profile.

### R23. Harness exit report (Simple) · item HARNESS-0 (part 4)
- Runs the full harness and records the exit result in `planning/m0-results.md`: estimator bias per profile type, calibration of P, and whether the model must be revised before M1.
- **Can show:** `planning/m0-results.md` states pass or fail against the HARNESS-0 exit criteria, with the report attached.

## Milestone 5: Voice and grading spikes

The other two M0 risks: whether a CPU only voice loop can be quick and easy to interrupt on Larry's laptop, and whether the grader agrees with Larry. The grading study also picks the cheapest grader model that agrees well enough (MODEL-4). The milestone ends with the M0 results recorded and Larry's decisions on the open issues.

### R24. Speech latency benchmark (Medium) · item SPIKE-2 (part 1)
- `spikes/voice/bench.py` measures faster-whisper (`small.en` and `base.en`, int8) transcription latency and word error on Larry's recorded voice, and Kokoro time to first audio, with Claude Code and a browser running as load.
- Picks the Whisper model size by measured latency and accuracy.
- **Can show:** the benchmark table in `planning/m0-results.md`, with the chosen model size.

### R25. Voice loop prototype with barge in (Medium) · item SPIKE-2 (part 2)
- A throwaway browser page and local script: always on microphone with echo cancellation, Silero VAD, streaming STT, Kokoro speech, and barge in that stops playback and cancels the model stream.
- Measures end of speech to first audio and interruption to silence; Larry rates it side by side with his Chakra experience.
- **Can show:** Larry talks to the prototype, interrupts it, and the measured times and his rating go in `planning/m0-results.md` (early read on T-11 to T-14).

### R26. Grader agreement mini study (Medium) · item SPIKE-3
- A prototype grader prompt (claim level rubric, Met, Partially met, Not met, Not answered, verbatim quotes, k = 3) run over 50 answers (decision row R26), first with Sonnet 5.5 and, only if κ falls short, with Opus 5.5.
- `interviewer spike kappa` takes Larry's blind grades as a CSV and computes Cohen's κ on 3 levels and the confusion table.
- **Can show:** κ and the confusion table in `planning/m0-results.md`, against T-1 (κ ≥ 0.6), and the grader model chosen, recorded in `models.toml`.
- Also covers item MODEL-4 (partial): the grader model choice.

### R27. M0 results and decisions (Simple) · items SPIKE-4, GATE-3
- Completes `planning/m0-results.md` with every estimate the proposal marks *estimate*: model update time, time to results, end of speech latencies, subscription usage.
- Records Gate 1 and Gate 2 outcomes and, if either failed, Larry's decision.
- Records Larry's decisions on open issues 1 to 5 in `features.md` and in the decision table above.
- **Can show:** one page shows the M0 exit: both gates, latency, usage, κ and the harness result, each pass or fail.

## Milestone 6: Content to topic tree

M1 starts with content: ingest a repository or Markdown, then build the topic tree with claims and source pointers. This milestone is command line only, so the modeler can be judged on real content before any interview exists.

### R28. Content workspace and Markdown ingest (Simple) · items INGEST-1, INGEST-3
- A content workspace per piece of content under the data folder, holding its normalized working form and a manifest.
- Markdown and plain text files copied in with stable paths and line numbers.
- `interviewer ingest <path>` creates or refreshes the workspace.
- Log lines: `ingest.start`, `ingest.file`, `ingest.end`.
- **Can show:** `interviewer ingest docs/` creates a workspace and prints the files and their sizes.

### R29. Code ingest and code map (Medium) · item INGEST-2
- Accepts a zip file or a local repository; unzips into the workspace, skipping build output and binaries.
- Generates a code map: files, modules and key symbols, by language aware parsing for Python and TypeScript and a plain fallback for other languages.
- **Can show:** `interviewer ingest repo.zip` produces `code_map.md` listing modules and key symbols with file and line.

### R30. Chunk summaries (Medium) · items TOPIC-5 (part 1), MODEL-9 (part 1)
- Map step: summarize each chunk (file, directory, chapter) with the strong model, keeping source pointers.
- The modeler's Agent SDK session gets read tools only (Read, Grep, Glob) inside the content workspace; content goes in clearly marked blocks.
- Summaries cached by content hash.
- Log lines: `topic.chunk.start`, `topic.chunk.end`.
- **Can show:** `interviewer topics summarize <workspace>` writes one summary per chunk; a test with the fake model checks that no tool outside the workspace is allowed.

### R31. Topic tree build with claims (Medium) · items TOPIC-1, TOPIC-2, TOPIC-4, TOPIC-5 (part 2), MODEL-4 (part 1), MODEL-6
- Reduce step: merge chunk summaries upward into the hierarchy with the strongest model, using the per kind topic definitions (code, documents and talks).
- Structured output for the tree; every node gets 1 to 5 claims with a source pointer and a difficulty guess; the shape checks from R8 run on the result, with a retry on failure.
- Built once per content and cached as `topics.json`.
- Log lines: `topic.build.start`, `topic.build.end`, `topic.build.retry`.
- **Can show:** `interviewer topics build <workspace>` on a 20k line repository writes `topics.json` within 10 minutes (T-16), and every claim's pointer opens the right lines.

### R32. Level share proposal (Simple) · item TOPIC-7
- The modeler proposes level shares with the tree using the default rule (SCORE-2), stored in `topics.json`.
- **Can show:** `interviewer tree weights` on a built tree shows the proposed shares and the resulting weights.

## Milestone 7: Browser app shell

The browser app: a local server, the tree review screen and the chat window. After this milestone everything Larry does happens in one page on `localhost`.

### R33. Local server and WebSocket (Medium) · items PLAT-2, PLAT-3
- FastAPI server bound to `localhost` only, single user, no sign in for anyone else.
- WebSocket protocol with typed messages for text, audio and interrupt events (audio and interrupt are defined here and used in Milestone 12).
- Serves a minimal TypeScript page bundled with `esbuild` *(default)*; `interviewer serve` starts it and opens the browser.
- Log lines: `server.start`, `ws.connect`, `ws.disconnect`.
- **Can show:** `interviewer serve` opens a page on `localhost` that shows "connected"; the server refuses connections from other machines.

### R34. Tree review and edit on the server (Medium) · item TOPIC-8 (part 1)
- API to read the tree, edit topics and claims, change level shares, set level 1 importance weights and regenerate a subtree; every edit is validated with the shape and weight checks.
- Edits saved as a new version of `topics.json`; a review flag per content, on by default for new content.
- Log lines: `tree.edit`, `tree.regenerate`.
- **Can show:** API tests edit a claim, change a share and regenerate a subtree, and the weights still add to 100.

### R35. Tree review page (Medium) · item TOPIC-8 (part 2)
- A page showing the tree with claims, sources and weights; inline editing, share and importance controls, and a regenerate button per subtree.
- **Can show:** Larry opens a built tree, edits a claim, changes the level shares and sees the weights update.

### R36. Chat page with typed answers (Medium) · items UI-1, UI-2
- Single chat window: interviewer turns shown as streamed text; a text box for typed answers.
- Wired to a plain streamed model reply for now (the interview arrives in Milestone 8).
- **Can show:** Larry types a message and sees Claude's reply stream into the chat.

## Milestone 8: Typed interview

The interview itself, typed: storage, the one call per turn interviewer, the controller and the live model steering the policies built in Milestone 4.

### R37. Interview storage (Medium) · item STORE-1 (part 1)
- One folder per interview: `transcript.jsonl` (every turn with timestamps and interruptions), `policy.jsonl` (each move and why), the `topics.json` snapshot, and the run metadata (model names, versions, seed, prompts version).
- Append only writes that survive a crash.
- Log lines: `interview.created`, `interview.saved`.
- **Can show:** tests create an interview, append turns and moves, and reload them exactly.

### R38. Interviewer turn (Medium) · items ASK-1, ASK-2, ASK-3, ASK-4, MODEL-4 (part 2), MODEL-9 (part 2), TOPIC-6
- One fast model call per turn returns a provisional grade of the targeted claims (structured output) and the next question for the branch that grade selects, streaming the text.
- The prompt puts only the current topic's source spans in context, inside marked blocks; no write or shell tools.
- Question style and natural responses per ASK-3 and ASK-4; provisional grades steer only and never enter a score.
- Log lines: `ask.turn.start`, `ask.turn.first_token`, `ask.turn.end`.
- **Can show:** with the fake model, a turn yields a provisional grade and the matching next question; with Claude, a manual run shows one question at a time that does not reveal the answer.

### R39. Follow ups and unresponsive answers (Medium) · items ASK-5, ASK-6
- One follow up on a vague answer before the claim is graded.
- Reasonable effort: one rephrase, one clarifying follow up if needed, a gentle prompt after about 20 s of silence, then move on; the claim is recorded as Not answered.
- Log lines: `ask.followup`, `ask.rephrase`, `ask.silence_prompt`, `ask.not_answered`.
- **Can show:** scripted tests walk a vague answer and a silent answer through each step; the transcript shows each step.

### R40. Interview controller (Medium) · items FLOW-8, FLOW-9, FLOW-10, MODEL-7 (part 2)
- Runs the loop and the clock with the policy, the interviewer and storage; one long lived session per role for the whole interview.
- Settings: English only, δ = ±5, time budget (30 minutes by default), target Accuracy (80 by default, decision row R40).
- The start screen reminds the person not to look at the content (not enforced).
- Log lines: `interview.start`, `interview.turn`, `interview.end` (with reason: time or target).
- **Can show:** Larry starts a typed interview from the chat page, answers a few questions and ends it; the folder holds the transcript and the policy log.

### R41. Live model during the interview (Medium) · items SCORE-11, FLOW-5 (part 2)
- A lighter copy of the mastery model on provisional grades updates after each answer and feeds the adaptive policy and the early stop.
- The policies from R16 and R17 run unchanged on the live model.
- Log lines: `live.update` (time, M̂, P).
- **Can show:** during a typed interview the policy log shows each move with the live M̂ and P, and an interview with a low target Accuracy stops early.

## Milestone 9: Final grading and scoring gate

After the interview: the strong model grades every answer with verbatim evidence, and the deterministic gate validates the grades and calculates the scores. The gate is split into reviewable pieces because it is the part every score depends on.

### R42. Final grader (Medium) · items GRADE-1, GRADE-2, GRADE-3, GRADE-4, GRADE-5, STORE-1 (part 2)
- Grades every answer against its targeted claims with the strong model, k = 3 runs: Met, Partially met, Not met, Not answered, each with a verbatim quote and character offsets; the faking it rule grades bluffing as Not met.
- Writes `scoring_inputs.jsonl`, one record per run per claim, and the scores the grader believes follow, for the cross check.
- Log lines: `grade.start`, `grade.claim`, `grade.end`.
- **Can show:** after a typed interview, `scoring_inputs.jsonl` holds three records per asked claim, each with a quote.

### R43. Gate: structure checks (Medium) · items GATE-S1, GATE-S2
- Plain Python, no language model, run after the interview.
- Validates the schema; claim and topic ids exist in the snapshot; turn ids exist in the transcript; the question turn targeted that claim per the policy log.
- Log lines: `gate.check` (name, passed, failed).
- **Can show:** tests feed records with a bad claim id, a missing turn and an untargeted claim, and each is rejected with its reason.

### R44. Gate: traceability and weight checks (Medium) · items GATE-S3, GATE-S4
- Every quote appears verbatim at its offsets in the stated answer turn; Met or Partially met without a valid quote is rejected; every asked claim has exactly k runs.
- Level shares add to 100, topic weights add to each level's share, no orphans.
- **Can show:** tests with a shifted quote, a missing run and weights that add to 99 are each rejected with the reason.

### R45. Gate: combine, calculate and cross check (Medium) · items GATE-S5, GATE-S6, GATE-S7, GATE-S9 (part 1), STORE-1 (part 3)
- Majority grade per claim with agreement rate; no majority is flagged for review and counted at the median.
- Calculates claim values, topic scores, Demonstrated, Mastery and Accuracy with the fixed seed; cross checks the grader's stated scores; the gate's numbers are always the ones reported.
- Writes `scores.json` and records every calculation step.
- Log lines: `gate.scores`, `gate.cross_check_diff`.
- **Can show:** `interviewer gate <interview>` writes `scores.json`; running it twice gives identical output.

### R46. No silent drops and automatic regrade (Medium) · items GATE-S8, GRADE-7
- Failed records are listed with the reason; scores are marked **provisional** until they are fixed.
- Records that fail are regraded automatically once, then the gate runs again.
- Log lines: `gate.failed_record`, `grade.regrade`.
- **Can show:** a test with a bad quote triggers a regrade; if it still fails, `scores.json` is marked provisional and lists the record.

### R47. Leak check and evasion flag (Simple) · items GRADE-6, GRADE-8
- Flags questions (or added information) that contain the claim being tested.
- Flags a pattern of Not answered claims.
- **Can show:** tests with a leaking question and an evasive transcript each raise their flag in `scores.json`.

### R48. Grading confidence (Simple) · item ACC-4
- Reports agreement between the k gradings and the share of claims with no majority, separately from Accuracy.
- **Can show:** `scores.json` includes grading confidence, and a test with split runs lowers it.

## Milestone 10: Audit files and report

The audit makes every number checkable by hand in a spreadsheet. The automated spreadsheet check (T-5) is part of R49 and R50.

### R49. Mastery audit file (Medium) · items AUDIT-1, AUDIT-4 (part 1), GATE-S9 (part 2)
- `audit_mastery.csv`, one row per claim with weight, value and a concise reason for each (grader runs, turns and quote for asked claims; prediction and its source answers for unasked ones; how the weight follows from the level shares).
- A test recomputes 100 × SUMPRODUCT(weight, value) and 100 × SUMPRODUCT(weight, value, asked) from the file and matches `scores.json` exactly.
- **Can show:** Larry opens the file in a spreadsheet, types the formula, and gets the reported Mastery and Demonstrated (T-5, T-6).

### R50. Accuracy and checks audit files (Simple) · items AUDIT-2, AUDIT-3, AUDIT-4 (part 2)
- `audit_accuracy.csv`: a first row naming the method, draws and seed, then one row per draw with M̂, M\* and the gap.
- `audit_checks.csv`: the gate's validation results.
- A test recomputes Accuracy with the COUNTIF formula from the file.
- **Can show:** the COUNTIF formula in a spreadsheet gives the reported Accuracy.

### R51. Audit verify command (Medium) · item AUDIT-5
- `interviewer audit verify <interview>` regenerates the model predictions and the simulation draws from the stored inputs with the fixed seed and pinned library versions, and reports any difference.
- **Can show:** `interviewer audit verify` on a finished interview reports "identical".

### R52. Transcript page (Simple) · item STORE-3
- `transcript.html` beside the CSV files: the full conversation with one numbered turn per question or answer, interruptions marked.
- **Can show:** the turn numbers in `transcript.html` match the question and answer turns named in `audit_mastery.csv`.

### R53. Report (Medium) · item STORE-4
- `report.md`: both scores, Demonstrated, chance level, grading confidence, examined share, the spreadsheet formulas, the gate's results beside Claude's stated scores, provisional status and the evasion flag.
- Results appear in the browser when the interview ends.
- Log lines: `report.written`.
- **Can show:** after a typed interview, the report opens in the browser within 3 minutes of the end (T-17).

## Milestone 11: Tier 1 answers and M1 exit

Realistic answers with known outcomes test the real grader and the whole scoring path, and the M1 exit is checked on a real typed interview.

### R54. Tier 1 controlled answerer (Medium) · item EVAL-2 (part 1)
- An LLM answerer given the claim table answers each claim correctly, partly, with "I don't know" or a plausible misconception, per an assigned profile.
- A check pass verifies each answer matches its assigned outcome; mismatches are regenerated or dropped and counted.
- Log lines: `tier1.answer`, `tier1.check_failed`.
- **Can show:** a run on a small tree prints each generated answer with its assigned outcome and the check result.

### R55. Tier 1 runs in the harness (Medium) · items EVAL-2 (part 2), EVAL-3 (Tier 1)
- Every claim graded once by the real grader for a complete graded reference; full interviews run with the answerer as the candidate through the real interviewer, grader and gate.
- M\* and M_true computed for Tier 1 runs; per profile metrics added to the harness report.
- **Can show:** the harness report gains Tier 1 rows: bias and error per profile against T-2.

### R56. M1 exit run (Simple)
- Larry does a typed 30 minute interview on a repository; results recorded in `planning/m1-results.md`: both scores, exchanges in 30 minutes (T-15), time to results (T-17), and the Tier 1 results against the 7.1 targets or the gaps named.
- **Can show:** `planning/m1-results.md` shows the M1 exit criteria, each pass or fail, with the audit files of the run.

## Milestone 12: Voice interview

Voice in the real app, built on the measurements from R24 and R25: speech in and out, turn detection, barge in, spoken controls and speculative questions, ending with the latency targets measured.

### R57. Streaming speech to text (Medium) · items VOICE-3, VOICE-8 (part 1), PLAT-1 (part 2)
- faster-whisper in the size chosen in R24, int8 on CPU, transcribing short chunks while the person speaks, with the topic tree's key terms as the prompt; fallbacks as listed in VOICE-3.
- Model loaded once and kept warm.
- Log lines: `stt.load`, `stt.partial`, `stt.final`.
- **Can show:** a recorded answer streamed through the service gives partial text while "speaking" and a final text at the end; tests use the WAV fixtures.

### R58. Turn detection and pause controls (Medium) · items VOICE-1, VOICE-2
- Silero VAD on CPU with a tunable silence threshold, so thinking pauses do not end a turn.
- Hold to keep talking; a key ends the turn at once.
- Log lines: `vad.speech_start`, `vad.turn_end`.
- **Can show:** a fixture with a 2 s thinking pause stays one turn; the end key ends a turn at once.

### R59. Microphone in the browser and correctable transcript (Medium) · items UI-3, VOICE-5 (part 1)
- Always open microphone with browser echo cancellation, streaming audio over the WebSocket.
- The transcription appears in the chat as text and can be corrected before sending.
- **Can show:** Larry speaks an answer, sees it typed into the chat, fixes a word and sends it.

### R60. Natural voice output (Medium) · items VOICE-4, VOICE-8 (part 2)
- Kokoro-82M on CPU through ONNX, streamed sentence by sentence as the model's text arrives; fallbacks Piper and Windows voices. No non-commercial weights.
- Log lines: `tts.sentence.start`, `tts.first_audio`.
- **Can show:** the interviewer's question starts playing after its first sentence, while the rest is still streaming.

### R61. Barge in (Medium) · items VOICE-6, VOICE-5 (part 2), MODEL-8
- When the person speaks or types, playback stops at once and the model stream is cancelled; the VAD threshold is raised while the interviewer speaks.
- The cut off question is saved as interrupted, with how much was spoken.
- Log lines: `bargein.detected`, `bargein.silent` (with time from detection).
- **Can show:** Larry talks over a question; playback stops and the transcript marks it interrupted, with the spoken part.

### R62. Spoken controls (Medium) · item VOICE-7
- "Wait", "repeat that", "can you rephrase" and "skip", recognized from the transcript and handled without a model call where possible.
- Log lines: `control.spoken`.
- **Can show:** saying "repeat that" replays the last question at once, and the log shows no model call.

### R63. Speculative questions (Medium) · item ASK-7
- While the person answers, the controller asks the fast model for the next question for each likely policy outcome from the partial transcript; a matching one is spoken at once when the answer ends, otherwise the normal call's question is used.
- Log lines: `speculate.prepared`, `speculate.hit`, `speculate.miss`.
- **Can show:** in a spoken interview the log shows speculative hits, and those turns start speaking sooner than misses.

### R64. Optional audio recording (Simple) · item STORE-2
- Off by default; when on, the session audio is saved beside the transcript as WebM Opus *(default)*.
- **Can show:** with recording on, the interview folder holds an audio file that plays back the session.

### R65. Latency and interruption measurement (Simple)
- `interviewer measure latency <interview>` computes from the logs: end of speech to first audible response, end of speech to the next question's first word, interruption to silence, p50 and p90.
- Larry's side by side rating against Chakra is recorded in `planning/m2-results.md`.
- **Can show:** `planning/m2-results.md` shows T-11, T-12, T-13 and T-14, each pass or fail.

## Milestone 13: More content formats

The routine part of ingest: each format is normalized into Markdown or a timestamped transcript with anchors, and then goes through the topic modeler unchanged.

### R66. PDF, Word, slides and HTML (Medium) · item INGEST-4 (part 1)
- MarkItDown converts each to Markdown with page or slide anchors that source pointers can use.
- **Can show:** ingesting a PDF, a Word file and a slide deck produces Markdown with anchors and a usable topic tree for each (T-20).

### R67. Layout heavy PDFs (Simple) · item INGEST-4 (part 2)
- Docling for PDFs where MarkItDown loses the layout (tables, columns), chosen automatically by a simple check or by a flag.
- **Can show:** a two column PDF with tables converts with its tables intact, and its tree builds within 10 minutes for 100 pages (T-16).

### R68. Web site ingest (Medium) · item INGEST-5
- Fetches and converts pages to Markdown, one file per page; crawl depth as a setting (same site, depth 1, at most 50 pages by default).
- Log lines: `ingest.page`.
- **Can show:** ingesting a documentation site produces one Markdown file per page and a usable tree (T-20).

### R69. Audio and video ingest (Medium) · item INGEST-6
- `ffmpeg` (bundled through `imageio-ffmpeg` *(default)*) extracts the audio; the same Whisper model transcribes it into a timestamped transcript.
- Source pointers are timestamps.
- **Can show:** ingesting a recorded talk produces a timestamped transcript and a tree whose claims point at times in the talk (T-20).

## Milestone 14: Comparisons

The M4 comparisons on the harness: the remaining policy and Accuracy methods, then a report that confirms or replaces each default on evidence.

### R70. Pure breadth policy (Simple) · item FLOW-7
- A selectable pure breadth policy for comparison.
- **Can show:** a harness run with `--policy breadth` shows breadth first moves in the policy log.

### R71. 10 sample consistency baseline (Medium) · item ACC-6
- The Goal's hypothesis as an Accuracy method: jackknife over rounds with finite population correction.
- **Can show:** the harness reports this method's reliability beside the model based P.

### R72. Bootstrap Accuracy (Simple) · item ACC-7
- Bootstrap over answers as a third Accuracy method.
- **Can show:** the harness reports the bootstrap method's reliability beside the other two.

### R73. Comparison runner and report (Medium) · item EVAL-7 (part 1)
- Runs the comparisons with enough Tier 0 runs and 30+ Tier 1 runs per content: policy, Accuracy method, unasked claims (model estimate against zero) and level share settings.
- Writes a comparison report with a recommendation per default.
- **Can show:** the comparison report, with each default marked confirmed or replaced and the evidence for it.

### R74. Provisional grading effect (Medium) · item EVAL-7 (part 2)
- Measures how often the policy move on provisional grades differs from the move on final grades, and its effect on error and Accuracy against a run that waited for final grades.
- **Can show:** the report shows the decision change rate and the Accuracy difference against T-4, and whether background grading (ASK-8) is needed.

### R75. Prior refit (Simple) · item SCORE-10 (part 2)
- Refits the priors with Tier 1 and comparison runs; held out metrics before and after.
- **Can show:** the harness report shows the refit priors' bias and error beside the earlier ones.

## Milestone 15: Validation and release

The M5 validation: Larry reviews interviews and overrides grades, grades blind for agreement, runs the fuller assessment, self tests and repeat tests, and gets a time estimate. The milestone ends with the quality targets measured and the terms re-checked before release.

### R76. Review page (Medium) · item REVIEW-1
- The transcript with provisional and final grades, evidence quotes inline, interruptions and overrides.
- **Can show:** Larry opens a finished interview and sees each answer with its grades and the quoted evidence.

### R77. Grade override and gate rerun (Medium) · item REVIEW-2
- Larry overrides any grade on the review page; the gate reruns and the scores and audit files update; overrides are saved as calibration data.
- Log lines: `review.override`.
- **Can show:** overriding one grade changes Mastery in `scores.json` and in the audit spreadsheet, and the override is listed in the report.

### R78. Blind grading mode (Medium) · item REVIEW-3
- Larry grades a sample of real answers without seeing the AI grade; Cohen's κ and the confusion rates are computed and fed into the Tier 0 noise model.
- **Can show:** after a blind session, κ is shown against T-1 and the noise model file is updated.

### R79. Transcript review checklist (Simple) · item REVIEW-4
- A checklist per interview on the review page: each question relevant and fair, no leaked answer, coverage matched the plan, each grade's evidence supports it; results saved.
- **Can show:** the share of questions judged fair and relevant, against T-10.

### R80. Time estimate during the interview (Medium) · item TIME-1
- The Monte Carlo time estimate from R22, using the measured seconds per exchange, shown live and improving during the interview.
- **Can show:** the chat shows "about N minutes to reach Accuracy 80", and the number changes as answers come in.

### R81. Pre-interview time estimate (Simple) · item TIME-2
- An estimate from the tree and the fitted priors before the interview starts.
- **Can show:** the start screen shows the estimated time to reach the target Accuracy for the chosen content.

### R82. Fuller assessment mode (Medium) · item EVAL-8
- A long untimed session that asks every claim, or a large stratified sample, for near full coverage; compared with a normal 30 minute interview on the same content and person.
- **Can show:** the comparison of the two scores against T-7.

### R83. Self tests and repeat tests (Simple) · items EVAL-9, EVAL-10
- Tags interviews as known, studied or unseen content, and as repeats; a summary checks the order and the repeat difference.
- **Can show:** the summary shows known > studied > unseen (T-9) and repeat differences (T-8).

### R84. Prior refinement from real interviews (Simple) · item SCORE-10 (part 3)
- Refits the priors from Larry's real interviews and overrides (empirical Bayes), kept as a versioned step that can be rerun later.
- **Can show:** `interviewer priors refit` reports the change in held out bias with the new priors.

### R85. Quality report and release check (Simple) · item GATE-1 (part 2)
- `planning/m5-results.md` with every acceptance target in `features.md` section 14 measured, each pass or fail.
- Terms re-checked before the release, recorded in `planning/gates.md`.
- **Can show:** one page shows T-1 to T-20 with their measured values, and the dated terms re-check.

## Optional, not counted

These are not in any count.

- **Coverage index** (ACC-3). Conditional in `features.md`: built only if Larry asks for the Goal's 0.00 endpoint. If he does, it is one Simple PR beside R13.
- **Background grading during the interview** (ASK-8). Conditional in `features.md`: built only if R74 shows that provisional grades cost material Accuracy. If so, it is one Medium PR after R74.

The items in `features.md` section 16 (not planned for now) are out of scope and are not listed here.

## Other merged PRs

| PR | What it did |
|---|---|
| [#1](https://github.com/larry94555/ai-interviewer/pull/1) | Added `planning/Goal.md`, the project goal |
| [#2](https://github.com/larry94555/ai-interviewer/pull/2) | Added `planning/proposal.md`, the implementation proposal |
| [#3](https://github.com/larry94555/ai-interviewer/pull/3) | Added `planning/features.md`, the planned feature list |
| [#4](https://github.com/larry94555/ai-interviewer/pull/4) | Planning only: first `planning/roadmap.md` |

## About this plan

**Why this order.** The proposal says the uncertainty sits in M0, M4 and M5 and the plumbing is routine. So Milestones 1 to 5 settle M0: may the app run on the subscription and does an interview fit the plan (1), are the calculations right (2), can the estimator and Accuracy mean what they claim on simulated candidates with known truth (3, 4), and can voice and grading be good enough (5). Only then is the text interview built (6 to 11), with voice after it (12) because typed answers already prove the whole scoring path. Formats (13) are routine and can move earlier if Larry needs a PDF sooner. Comparisons (14) need the full text path and Tier 1, and validation (15) needs real interviews.

**Code reuse.** The topic tree model, the scoring code, the estimator and the question policies are written once as product code in Milestones 2 to 4 and tested there by the harness; the interview reuses them (R41). This meets HARNESS-0, which wants them proven before M1, without building them twice.

**Numbering rules.**

- Ids R1, R2, … are roadmap ids, not GitHub PR numbers.
- Items refer to the stable feature ids in `features.md` (for example `SCORE-6`), which are never reused or renumbered.
- A PR added later beside an existing one gets a letter (`R12a`, `R12b`; one beside R12a is `R12a2`), so no other id changes.
- PRs are built in the order they appear in this file, not in id order. On first creation the two are the same.
