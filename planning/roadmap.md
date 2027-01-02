# Roadmap: AI Interviewer

This file lists every PR needed to build [features.md](features.md), in build order, grouped into milestones that each end with something a person can see working.

The order follows the proposal's milestones (M0 to M5, [proposal.md](proposal.md) section 10): the riskiest questions come first (may the app run on Larry's subscription, does a full interview fit the plan, can the scores mean what they claim on simulated candidates, can a CPU voice loop be fast enough), and only then the routine plumbing of the text interview, voice, formats, comparisons and validation.

Ids like R12 are roadmap ids, **not** GitHub PR numbers. Items such as `SCORE-6` are the stable feature ids in `features.md`, which serve as its item numbers. Targets such as `T-11` are the acceptance targets in `features.md` section 14.

## Milestones

| # | Milestone (what can be demonstrated) | PRs | Count | % completed | Done | % of PRs |
|---|---|---|---|---|---|---|
| 1 | **[Claude access and the gates](#milestone-1-claude-access-and-the-gates).** A command streams a reply from Claude on Larry's plan, keeps one session open and cancels a running query; the terms reading for permitted use is recorded and a full interview's worth of calls has been run with its usage recorded. | R1 to R7 | 9 | 100% | 9 of 9 | 9.0% |
| 2 | **[Scoring core](#milestone-2-scoring-core).** Given a topic tree and grades, the app computes level share weights and the Mastery Score by Larry's scoring rule, and his seven worked examples pass. | R8 to R10 | 3 | 100% | 3 of 3 | 3.0% |
| 3 | **[Topic estimates and Accuracy](#milestone-3-topic-estimates-and-accuracy).** From the questions asked so far, each reached topic gets its estimate and its confidence, and the Accuracy Score is computed exactly. | R11 to R13 | 3 | 100% | 3 of 3 | 3.0% |
| 4 | **[Tier 0 harness](#milestone-4-tier-0-harness).** Thousands of simulated interviews run in minutes; a report shows per profile bias, error and Accuracy calibration, and the M0 harness exit is decided. | R15 to R23 | 9 | 100% | 9 of 9 | 9.0% |
| 5 | **[Voice spike and M0 results](#milestone-5-voice-spike-and-m0-results).** A prototype voice loop on Larry's laptop speaks, listens and can be interrupted, with latencies measured; M0 results and decisions are recorded. | R24 to R27 | 5 | 100% | 5 of 5 | 5.0% |
| 6 | **[Content to topic tree](#milestone-6-content-to-topic-tree).** Point the app at a repository or a folder of Markdown and get a cached `topics.json` with claims, source pointers and proposed level shares. | R28 to R32 | 8 | 100% | 8 of 8 | 8.0% |
| 7 | **[Browser app shell](#milestone-7-browser-app-shell).** Open `localhost` in the browser, review and edit the topic tree, change the settings, and chat with Claude by typing. | R33 to R36a | 6 | 100% | 6 of 6 | 6.0% |
| 8 | **[Typed interview](#milestone-8-typed-interview).** A typed 30 minute interview runs end to end in the browser, steered by the policy and the live model, with the transcript and policy log saved. | R37 to R41 | 5 | 100% | 5 of 5 | 5.0% |
| 9 | **[Final grading and scoring gate](#milestone-9-final-grading-and-scoring-gate).** After the interview the grader and the gate produce `scores.json` with Mastery and Accuracy, or list exactly which records failed and why. | R42 to R48 | 7 | 100% | 7 of 7 | 7.0% |
| 10 | **[Audit files and report](#milestone-10-audit-files-and-report).** The audit CSV files open in a spreadsheet whose formulas reproduce the reported scores exactly, beside `transcript.html` and `report.md`. | R49 to R53a | 6 | 100% | 6 of 6 | 6.0% |
| 11 | **[Tier 1 answers and M1 exit](#milestone-11-tier-1-answers-and-m1-exit).** Controlled LLM answers are graded and scored in the harness, and `planning/m1-results.md` records the M1 exit, with its gaps named; the typed interview waits for R69a. | R54 to R56 | 5 | 100% | 5 of 5 | 5.0% |
| 12 | **[Voice interview](#milestone-12-voice-interview).** A spoken interview: answers are transcribed into the chat, the interviewer speaks in a natural voice and stops at once when interrupted, and the latency targets are measured. | R57 to R65a | 10 | 30% | 3 of 10 | 10.0% |
| 13 | **[More content formats](#milestone-13-more-content-formats).** A PDF, a Word file, slides, a web site and a recorded talk each produce a usable topic tree, and Larry does a typed interview on a real topic. | R66 to R69a | 6 | 0% | 0 of 6 | 6.0% |
| 14 | **[Comparisons](#milestone-14-comparisons).** A comparison report confirms or replaces each default (policy, Accuracy method, unasked claims, level shares, provisional grading) on evidence. | R70 to R75 | 10 | 0% | 0 of 10 | 10.0% |
| 15 | **[Validation and release](#milestone-15-validation-and-release).** Larry reviews an interview, overrides a grade and sees the scores rerun; the time estimate is shown; the quality targets are measured and reported; the terms are re-checked for release. | R76 to R85 | 8 | 0% | 0 of 8 | 8.0% |
| | **Total** | | **100** | **69.0%** | **69 of 100** | **100%** |

Sizes: 30 Simple, 70 Medium, no Large or Very large. Percentages are rounded to one decimal. A PR counts as done when it is merged into `main`.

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

**When the subscription is used** (Larry, 2026-12-14). Automated tests never use it. When Larry runs the app on his laptop, any check may use it: Gate 2, Tier 1 runs and the comparisons. Every call goes through the model gate and the usage caps (R4a, R4b), using the cheapest model that does the job and only models on the allowed list (up to Opus 5.6 by default, never Fable).

**Testing without paid services or special hardware.**

- Unit tests never call Claude. A `FakeModelClient` (R4) returns scripted, streamed responses, including structured grade and topic JSON and mid stream interrupts.
- Speech tests use recorded WAV fixtures and a fake speech engine; the real models run in manual checks and in the spike and measurement PRs. A few tests of `scripts\check.bat` use the real Whisper and Silero VAD too, so that no test is left out of it (Larry, 2026-12-31).
- The scoring gate, the mastery model and the harness are plain Python with fixed seeds, so they are fully covered by tests.
- Tests that need Claude or a microphone are marked `manual` and are run by hand on Larry's laptop; their results go in the PR's proof.
- Everything runs on Larry's laptop, tests included. GitHub is for version control only: no CI there (Larry, 2026-12-14). A single command, `scripts\check.bat`, runs the tests, lint and type checks, and each PR's proof shows its output.

**Decisions.** This table lists only decisions that change what Larry sees or does. Every row is one decision, and every row is decided. Technical details (libraries, build tools, file formats, internal settings, run counts) are decided in the PR that needs them and explained in its description; the entries mark such choices *(default)*. A new decision gets its own row once it is made, starting with "Decided", with the date, what was picked and what was rejected, and it is recorded in `features.md` too.

| Before | Decision |
|---|---|
| R1 | **Decided** 2026-12-14 (Larry): no question is sent to Anthropic. Gate 1 is a dated reading of the terms at build time, re-checked before each release, because the app is for Larry alone on his own laptop and plan. Rejected: sending Anthropic a question, as more effort than a single user tool needs. |
| R1 | **Decided** 2026-12-14 (Larry): never an API key. If Gate 2 fails, usage is shrunk first (cheaper models, fewer grader runs, tighter caps); if that is not enough, or Gate 1 fails, Larry chooses to stop or to change his plan (GATE-3). |
| R2 | **Decided** 2026-12-14 (Larry): everything runs on Larry's laptop, tests included. GitHub is for version control only, with no CI. Rejected: CI on GitHub. |
| R2 | **Decided** 2026-12-14 (Larry): the standard `pip` and `venv`. Rejected: `uv`, an extra tool with no real gain here. |
| R4a | **Decided** 2026-12-14 (Larry): a model configuration file sets each role's model, always the simplest and cheapest model that does the job; never Fable, enforced by a model gate (MODEL-4, MODEL-10, MODEL-11). Its limit of Opus 5.5 is replaced by the next row. |
| R4a | **Decided** 2026-12-24 (Larry): the allowed models are configurable, and the default limit is Opus 5.6 (MODEL-11). Rejected: a fixed limit of Opus 5.5, because Opus 5.6 is available. |
| R4a | **Decided** 2026-12-24 (Larry): use the latest Sonnet and Opus: the topic tree and final grading default to Sonnet 5.6, and where Opus is used it is Opus 5.6 (MODEL-4). Rejected: staying on Sonnet 5.5, which is older at the same API list price. |
| R4b | **Decided** 2026-12-14 (Larry): an optional cap on Claude calls per model, per run and per day, so a run cannot use up the plan (MODEL-12). |
| R5 | **Decided** 2026-12-14 (Larry): automated tests never use the subscription. When Larry runs the app on his laptop, any check may use it: Gate 2, Tier 1 runs and the comparisons, within the caps. |
| R7 | **Decided** 2026-12-14 (Larry): no content is fixed in the plan. Every command that needs content, including Gate 2 (R7) and the comparisons (R73), takes it as an argument and Larry picks it when he runs the program. Checks during development use this project's own repository. |
| R10 | **Decided** 2026-12-14 (Larry): Larry's scoring rule. A topic is scored from the sample of its own question pool that was asked; a topic never reached scores 0, so 100 needs every level reached; the interview goes into a topic's subtopics only after the topic was answered well. Rejected: the proposal's model that estimated unreached topics (proposal 5.3, 5.4). |
| R13 | **Decided** 2026-12-14 (Larry): the Accuracy Score is the confidence that each reached topic's sample represents its whole pool, weighted by topic; 0 with no answers and above 0 from the first answer. Rejected: closeness to a full coverage score (proposal 5.5). |
| R23 | **Decided** 2026-12-27 (Larry): a question that gets no usable answer (Not answered) counts as wrong, after the reasonable effort of ASK-6. It was left out of the score, which put a simulated candidate who skips most of what they are unsure of about 11 points too high. Rejected: keeping the rule with a warning or as it was, and counting such a question as half right. |
| R23 | **Decided** 2026-12-27 (Larry): the confidence in each topic (T-3) is judged over all kinds of simulated candidate together, for the recommended policy, and the misses of single kinds are listed. Rejected: judging each kind by itself, because in a real interview the app cannot know which kind it has. |
| R24 | **Decided** 2026-12-14 (Larry): the app never depends on Larry grading answers. He checks it through the audit and his own testing at the end of each milestone. Rejected: the grader study, blind grading and review checklist (SPIKE-3, REVIEW-3, REVIEW-4). |
| R27 | **Decided** 2026-12-14 (Larry): the proposal's open issues 1 to 5 are closed: 1 and 2 are his laptop and Max plan, 3 is his level share rule, 4 and 5 are replaced by his scoring rule (rows R10 and R13). |
| R28 | **Decided** 2026-12-28 (Larry): Milestone 6 starts although the voice prototype misses T-11 and T-12. The targets stay, and the speed is worked on in Milestone 12 (R63) and measured again in R65. Rejected: fixing the speed first, because Milestones 6 to 11 are typed and do not depend on it, and relaxing the targets. |
| R29 | **Decided** 2026-12-28 (Larry): `ingest` leaves out what git ignores, but reads a file or folder that git ignores when Larry names it himself (INGEST-2). Rejected: refusing it, because naming it is a deliberate choice. |
| R30a | **Decided** 2026-12-28 (Larry): in the rare case that Claude asks for a tool that does not exist, one `topics summarize` run may start up to 3 calls past a usage cap (MODEL-12). They are counted. Rejected: no exception at all, which could cost speed or the lookups. |
| R31 | **Decided** 2026-12-28 (Larry): the limits on a topic tree (topics, levels, amount of content) are the user's choice, because the app is meant for users who prepare for AI interviews. They are in `interviewer.toml` (R31), and a settings page in the app changes them (R36a). Rejected: limits fixed in the code. |
| R40 | **Decided** 2026-12-14 (Larry): target Accuracy 90 by default, set in `interviewer.toml`, to be lowered if interviews run too long. |
| R40 | **Decided** 2026-12-14 (Larry): an interview stops at the time budget, or earlier only when every topic it can still reach is covered to the target Accuracy. Accuracy alone never stops it. Rejected: stopping as soon as Accuracy reaches the target, which would leave unreached topics at 0. |
| R46 | **Decided** 2026-12-30 (Larry): after a crash of the app, the person can confirm that the interview is over, so that its scores can become final (GATE-S8). Rejected: leaving the scores of such an interview provisional for good, although every answer before the crash is saved. |
| R56 | **Decided** 2027-01-01 (Larry): Milestone 11 closes without the typed interview by Larry, which he does later on a topic that he wants to learn (R69a). Until then its exit criteria stay open. Rejected: doing it now on this project's own code, because his time should go into topics that he needs to learn. |
| R59 | **Decided** 2027-01-02 (Larry): 2.5 s of silence end a spoken answer by default (`turn_pause_ms`), so a pause of about 2 s to think does not. Enter or Esc ends an answer at once. T-11 and T-12 stay, and can only be met for answers that are ended with a key. Rejected: 0.7 s, which ends the answer at a pause to think unless Ctrl is held, and 1.5 s, which still misses T-11. |

## Milestone 1: Claude access and the gates

The proposal puts the two feasibility gates first, because if the app may not run on Larry's subscription, or a full interview does not fit the plan, nothing else matters. This milestone also sets up the project and proves the Agent SDK features the interview depends on (SPIKE-1).

**Milestone test:** from a fresh clone on the laptop, `scripts\check.bat` passes, `interviewer ask` streams a reply within the model gate and caps, and `planning/gates.md` holds the terms reading and the capacity report.

### R1. Permitted use reading recorded (Simple) · items GATE-1 (part 1), GATE-3 (partial) · Done in [PR #6](https://github.com/larry94555/ai-interviewer/pull/6)
- Adds `planning/gates.md`: the terms read at build time (with links and dates) and the reading that a personal single user app on the Agent SDK with Larry's own plan is ordinary, individual use. No question is sent to Anthropic (decision row R1).
- Records the gate failure path from GATE-3 (shrink usage, then stop or change plan; never an API key).
- No code and no log lines.
- **Can show:** `planning/gates.md` holds the dated reading of the terms. If the terms have changed so that this use is clearly not allowed, building past M0 stops until Larry decides (GATE-3).
- **Built:** `planning/gates.md` with the Gate 1 reading of 2026-12-14 (passed: nothing in the terms rules this use out), the sources read with quotes, the gray area stated plainly, the conditions that keep the reading true, when to read again, and the GATE-3 failure path. Gate 2 has a placeholder for R7. As planned.

### R2. Project skeleton (Simple) · item PLAT-1 (part 1) · Done in [PR #7](https://github.com/larry94555/ai-interviewer/pull/7)
- Python 3.12 package `interviewer` installed with `pip` into a `venv`, with pinned versions in `requirements.txt`; `pytest`, `ruff` (lint and format) and `mypy`; `scripts\check.bat` runs them all on the laptop (no CI on GitHub).
- A command line entry point `interviewer` with `--version`.
- CPU only dependencies, so it installs on Larry's Windows 11 laptop as is.
- **Can show:** `interviewer --version` prints the version; `scripts\check.bat` passes on the laptop.
- **Built:** package `interviewer` under `src/` with `pyproject.toml` (setuptools), a `--version` command (also `python -m interviewer`), pinned `pytest`, `pytest-cov`, `ruff` and `mypy` in `requirements.txt`, `scripts\check.bat` (tests with an 80% coverage floor, lint, format check, strict type check; prints `CHECK PASSED` or `CHECK FAILED`), a `manual` test marker that the check leaves out, and Windows setup steps for both shells in the README. No runtime dependencies yet. As planned.

### R3. Configuration and logging (Medium) · Done in [PR #8](https://github.com/larry94555/ai-interviewer/pull/8)
- Settings from a `interviewer.toml` file with environment overrides, validated at start; `interviewer config show` prints the effective settings.
- Structured JSON logging to a rotating file under the data folder, plus readable console output.
- Log lines: `app.start`, `config.loaded`.
- **Can show:** `interviewer config show` prints the settings; the log file holds `app.start` with the version.
- **Built:** `interviewer.toml` in the current folder (or the file `INTERVIEWER_CONFIG` names) with `INTERVIEWER_*` overrides, for three settings so far: `data_dir` (default `~/ai-interviewer-data`), `console_log_level` (`WARNING`) and `file_log_level` (`INFO`). A wrong value or an unknown name stops the app with the reason. `interviewer config show` also prints where each value came from. The log is `logs/interviewer.log` in the data folder, 5 MB with 5 old files kept. Standard library only. As planned, except that it was planned Simple and came out Medium because of the validation messages and their tests.

### R4. ModelClient interface and fake (Simple) · item MODEL-2 · Done in [PR #9](https://github.com/larry94555/ai-interviewer/pull/9)
- `ModelClient` interface: streamed text, structured output, sessions, interrupt.
- `FakeModelClient` with scripted streams for tests.
- **Can show:** tests drive a scripted streamed reply and a scripted interrupt through the fake.
- **Built:** `src/interviewer/model.py` with the `ModelClient` and `ModelSession` interfaces and `Reply`. A session is opened for a role; each prompt streams pieces of text and ends with one `Reply` (full text, structured data, interrupted or not); `interrupt` ends the running stream early and the session carries on; closing the session ends a running stream too. `FakeModelClient` is in `tests/fake_model.py`, with one script per role. As planned, with one detail settled: the JSON schema belongs to the session and not to each prompt, because the Agent SDK fixes it when a session starts. The interface is asynchronous, like the SDK.

### R4a. Model configuration file and model gate (Medium) · items MODEL-10, MODEL-11, MODEL-4 (partial) · Done in [PR #10](https://github.com/larry94555/ai-interviewer/pull/10)
- Added by Larry, 2026-12-14.
- `models.toml`: the model for each role, with the cheapest model that should do each job as the default (Haiku 5.5 for interviewer turns, provisional grades, chunk summaries and the Tier 1 answerer; Sonnet 5.6 for the topic tree and final grading (Larry, 2026-12-24; was Sonnet 5.5)).
- Every `ModelClient` call goes through a gate that allows only the models on the allowed list; a configuration giving a role any other model, or naming Fable, is refused at start with the reason. The list is `allowed_models` in `models.toml`; by default it goes up to Opus 5.6 (Larry, 2026-12-24; was fixed at Opus 5.5).
- Log lines: `model.config.loaded`, `model.gate.refused`.
- **Can show:** `interviewer config models` prints each role's model; putting Fable in the file makes the app refuse to start and name the line.
- **Built:** `src/interviewer/model_config.py` reads an optional `models.toml` (beside `interviewer.toml`, or in the current folder; git ignored) over defaults in the code, and `ModelConfig.model_for(role)` is the gate: it returns only models on the allowed list, by exact name (by default Haiku 5.5, Sonnet 5.5 and 5.6, Opus 5.5 and 5.6). Every role goes through it at start, and again each time a model is asked for. As planned, except that there are five roles (`interviewer`, `chunk_summarizer`, `tier1_answerer`, `topic_modeler`, `grader`): interviewer turns and provisional grades share one, because ASK-1 makes them a single call. Planned Simple; it came out Medium once the allowed list became configurable. The first real Claude call goes through the gate in R5.

### R4b. Usage cap (Medium) · item MODEL-12 · Done in [PR #11](https://github.com/larry94555/ai-interviewer/pull/11)
- Added by Larry, 2026-12-14.
- Optional caps on Claude calls per model, per run and per day, set in `models.toml`; counts kept in a small file under the data folder.
- When a cap is reached the app stops before the next call, saves its state and tells Larry how to raise the cap or resume.
- Log lines: `model.cap.count`, `model.cap.reached`.
- **Can show:** with a cap of 3 calls, a scripted run with the fake model stops before the fourth call and prints the message.
- **Built:** `src/interviewer/usage.py` with `CappedModelClient`, which wraps any `ModelClient`, counts each prompt before passing it on and raises `CapReached` with the message instead of going over a cap. Caps are optional tables `[caps.run]` and `[caps.day]` in `models.toml`, for one model or for `all` together. Counts are kept per day and model in `model_calls.db` (SQLite) in the data folder, also when no cap is set, and `interviewer config models` prints the caps and today's calls. As planned, with two notes: the counts are the only state there is to save so far, so each later command saves its own when it is built; and it was planned Simple but came out Medium because of the validation, the locking and their tests.

### R5. Agent SDK client with streaming (Medium) · items MODEL-1, MODEL-3, MODEL-5, SPIKE-1 (part 1) · Done in [PR #12](https://github.com/larry94555/ai-interviewer/pull/12)
- `AgentSdkClient` implementing `ModelClient` with the Claude Agent SDK, signed in through Claude Code's own flow; no API key path; never reads or stores credentials.
- Streaming with `include_partial_messages=True`; the model for each call comes from the role's entry in `models.toml` through the model gate (R4a), and every call goes through `CappedModelClient` (R4b); at a cap the command prints its message and stops.
- `interviewer ask "<prompt>"` streams a reply to the console.
- Log lines: `model.call.start`, `model.call.first_token`, `model.call.end` (with usage the SDK reports).
- **Can show:** `interviewer ask "Explain a hash map in one sentence"` streams the reply on Larry's plan, and the log shows the time to first token.
- **Built:** `src/interviewer/agent_sdk.py` with `AgentSdkClient`, used inside `CappedModelClient`, and `interviewer ask`, which uses the `interviewer` role's model. Claude Code runs as a plain model: no tools, no MCP servers, no settings, memory or `CLAUDE.md` of the user, prompts taken literally, no conversation saved on disk, no background call to name the session (the caps would not see it), and no switch to another model by itself. Before the first prompt of a session the app checks which sign-in Claude Code would use and refuses anything but a Claude plan, an API key above all. It also refuses to start when an environment variable sends Claude Code to another address (a gateway). The first runtime dependency is `claude-agent-sdk`, which brings its own Claude Code program (about 150 MB to download). As planned, with one addition: structured output and `interrupt` work too, because the `ModelClient` interface has them; R6 measures the interrupt and adds its log line.

### R6. Persistent session and interrupt (Medium) · items MODEL-7 (partial), MODEL-8 (partial), SPIKE-1 (part 2) · Done in [PR #13](https://github.com/larry94555/ai-interviewer/pull/13)
- One long lived Agent SDK session per role, reused across turns.
- Interrupting a running query mid stream.
- `interviewer spike session` runs 10 turns in one session and interrupts the 11th, reporting start up cost against per turn cost.
- Log lines: `model.session.open`, `model.session.close`, `model.call.interrupted`.
- **Can show:** the spike prints the first turn's start up time, the later turns' times, and the time from interrupt to the stream stopping.
- **Built:** `interviewer spike session` (`src/interviewer/spike.py`): 10 turns and an interrupted 11th in one `interviewer` session, 11 calls through the gate and the caps. Claude numbers its questions, so the printed answers show that the session remembers the earlier turns. The three log lines are in `agent_sdk.py`: the start up time, the length of a session and its number of calls, and the time from an interrupt until the session is free again. All model times now use a finer clock, because the old one moves in steps of 16 ms on Windows. As planned, with one note: a session already stayed open across turns since R5, so nothing was added to keep one per role; the typed interview opens its sessions once and keeps them. The figures on Larry's laptop come from his manual run.

### R7. Plan capacity measurement (Medium) · items GATE-2 (part 1), SPIKE-4 (partial) · Done in [PR #14](https://github.com/larry94555/ai-interviewer/pull/14)
- `interviewer spike capacity <repo>` replays a full interview's worth of calls on Larry's plan: a topic build sized workload, 35 interviewer turns on the fast model and k = 3 final grading on the strong model (decision rows R5 and R7).
- Records the usage the SDK reports per call and per phase, and times the final grading phase for the time to results estimate (R27); Larry notes the plan's usage meter before and after.
- Results go in `planning/gates.md`.
- Log lines: `capacity.phase.start`, `capacity.phase.end`.
- **Can show:** the capacity report in `planning/gates.md` says whether a topic build plus a full interview fits Larry's Max plan (T-19), or what to shrink.
- **Built:** `interviewer spike capacity <repo>` (`src/interviewer/capacity.py`), which reads the text files git tracks, up to about 20,000 lines, makes the calls and prints completed calls, minutes and tokens per phase, also when it stops early. `Reply` now carries the tokens of its call. Larry's run on 2026-12-25 passed Gate 2: 173 calls in 8.9 minutes, topic build 6.7 minutes, final grading 1.1 minutes, at most about 6% of the plan's normal limits. As planned, with one gap: the meter was not noted before the run, so its share is an upper limit.

## Milestone 2: Scoring core

The scores are the product, so the plain calculations come next: the topic tree data model, level share weights, and the Mastery Score by Larry's scoring rule, proven against his seven worked examples. Everything later builds on these.

**Milestone test:** on a hand written tree with grades, `interviewer tree check`, `interviewer tree weights` and `interviewer score` agree with the worked examples and with Larry's A.1 / A.1.1 example.

### R8. Topic tree model and schema (Medium) · items TOPIC-2 (partial), TOPIC-3 · Done in [PR #15](https://github.com/larry94555/ai-interviewer/pull/15)
- Pydantic models for topics, claims (text, source pointer, difficulty guess) and the tree; the JSON schema for `topics.json`.
- Shape checks: 3 to 8 level 1 topics, 2 to 8 children per node, a pool of 5 to 15 claims per node.
- A synthetic tree generator for tests and the harness.
- `interviewer tree check <topics.json>` reports shape problems.
- Log lines: `tree.loaded`, `tree.shape_error`.
- **Can show:** `interviewer tree check` passes a valid tree and names each node that breaks a shape rule.
- **Built:** `src/interviewer/tree.py` with the models (`TopicTree`, `Topic`, `Claim` and three kinds of source), `load_tree`, `shape_problems` and `synthetic_tree`, and `interviewer tree check`. The JSON schema comes from the models (`TopicTree.model_json_schema()`), so there is no second copy to keep in step. A source is a file with one place in it: a line range, a page or a time; the schema allows exactly these three. A file that does not match the schema is refused with the place of each mistake. As planned, with three additions: ids have a fixed form (`A.1.2` for a topic, `A.1.2-c3` for a claim) and an id used twice is reported, because the audit spreadsheets count rows by id and would change ids such as `1.10` or `JAN-1`; the log line `tree.load_error` marks a file that cannot be used; and `pydantic` is now a dependency of its own (the Agent SDK already installed it).

### R9. Level shares and weights (Medium) · items SCORE-1, SCORE-2, SCORE-3 · Done in [PR #16](https://github.com/larry94555/ai-interviewer/pull/16)
- Default level shares for 1 to 4 levels (100; 80 / 20; 62 / 31 / 7; 56 / 28 / 13 / 3), overridable per content.
- Topic weights: level 1 by importance (equal by default), deeper levels equally among a parent's subtopics; shallow branches take the shares of the missing levels.
- `interviewer tree weights <topics.json>` prints every topic's weight.
- **Can show:** the printed weights add to 100 points, and a shallow branch visibly takes the shares below it.
- **Built:** `level_shares`, `topic_weights` and `DEFAULT_SHARES` in `src/interviewer/tree.py`, and `interviewer tree weights`. The content's own settings are optional fields in `topics.json`: `level_shares` on the tree and `importance` on a main topic (the schema refuses it on a subtopic). As planned, with two additions: a tree with more than 4 levels has no default, so it needs its own `level_shares`; and `interviewer tree check` also reports shares that do not fit the tree (one for each level, adding to 100), logged as `tree.shape_error`.

### R10. Topic score and Mastery, with worked examples (Medium) · items SCORE-1, SCORE-4, SCORE-5, SCORE-12 · Done in [PR #17](https://github.com/larry94555/ai-interviewer/pull/17)
- Larry's scoring rule: a topic's score is the average grade of the claims asked from its pool; a topic never reached scores 0; Not answered claims are left out of the sample.
- Mastery as the weighted sum of topic scores, so 100 needs every level reached.
- Larry's seven worked examples as automated tests (25.00, 25.00, not possible, 37.50, 6.25, 81.25, 99.375), plus a test of his A.1 / A.1.1 example.
- **Can show:** `interviewer score <topics.json> <grades.json>` prints each topic's score and the Mastery Score; the worked example tests pass, including the "not possible" case being rejected.
- **Built:** `src/interviewer/score.py` with `load_grades`, `topic_scores`, `mastery_score` and `reported_mastery`, and `interviewer score`. `grades.json` is one JSON object with a grade for each claim id. A claim graded twice, an unknown claim, a wrong grade or a grade for a whole topic is refused with the reason. The last is the "not possible" example: a subtopic is known only through its claims, so nobody can be given a subtopic without its details. `topic_scores` makes the same checks on grades that come from no file. 100.00 is reported only for full mastery; a lower score that would round to it is 99.99. As planned, with two notes: it adds the log lines `grades.loaded`, `grades.load_error` and `score.end`, because the plan listed none; and it was planned Simple but came out Medium because of the checks on the grades file and their tests.

## Milestone 3: Topic estimates and Accuracy

Each reached topic's estimate and its confidence, from the sample of its pool that was asked (Larry's scoring rule, 2026-12-14, which replaced the joint mastery model planned here before). It is built as product code, so the harness in Milestone 4 can test it and the live interview can reuse it unchanged.

**Milestone test:** on the same tree, `interviewer score` prints each topic's score and P_t and the Accuracy Score, 0 with no answers and 100 when every claim of every reached topic has a grade (Met, Partially met or Not met).

### R11. Per topic estimate (Medium) · items SCORE-6, SCORE-7 · Done in [PR #18](https://github.com/larry94555/ai-interviewer/pull/18)
- Dirichlet posterior over each reached topic's three grades (Not met, Partially met, Met) from its asked grades, with a prior per level (uniform until fitted).
- The exact distribution of the topic's pool score over its unasked claims by convolution of the Dirichlet multinomial; no random draws. The Mastery Score stays the sample average (Larry's rule); this only feeds Accuracy.
- Log lines: `estimate.update` (topics, time).
- **Can show:** tests check the pool score distribution against brute force enumeration on small pools and against simulation with partial grades, and an update of 400 topics takes well under 1 s (T-18).
- **Built:** `src/interviewer/estimate.py` with `estimate_topics`, which gives each reached topic the chance of every score its whole pool could have, and `GradePrior`, one per level (uniform for a level without one). It takes the result of `topic_scores`, which now also holds each topic's three grade counts, so the grades are read and checked once. A Not answered claim is predicted like one that was not asked. A pool of more than 15 claims is refused. As planned, with one note: no command shows the estimates yet; `interviewer score` prints P_t and the Accuracy Score from them in R13.

### R12. Headline report of the scores (Simple) · items SCORE-8, SCORE-9 · Done in [PR #19](https://github.com/larry94555/ai-interviewer/pull/19)
- Asked claims keep their grade; unasked claims in reached topics get no value; unreached topics show 0 with "not reached".
- Reports, per topic, claims asked out of its pool, and the share of topic weight reached.
- **Can show:** `interviewer score` prints, per topic, "4 of 12 asked, score 80" or "not reached, 0", and the weight reached.
- **Built:** `interviewer score` has a new `Asked` column, such as `4 of 12` or `not reached`, and a last line with the points of the topics reached and how many topics that is. `TopicScore` has `asked` and `reached`, and `reported_reach` in `src/interviewer/score.py` gives the points. As planned, with three notes: a claim graded Not answered is not counted as asked, because it is not in the score's sample (SCORE-4); 100.00 is shown only when every topic was reached; and the log line `score.end` also has the topics and the weight reached. The scores themselves were already right since R10.

### R13. Accuracy Score (Medium) · items ACC-1, ACC-2 · Done in [PR #20](https://github.com/larry94555/ai-interviewer/pull/20)
- For each reached topic, P_t = probability that its pool score is within δ = 10 points of its sample score; the Accuracy Score is 100 × the weighted average of P_t over reached topics; 0.00 with no answers.
- Exact calculation, so the audit can recompute it (AUDIT-2). Uses the priors, calibration version, δ and method named in a scoring snapshot, which is saved with every result.
- **Can show:** `interviewer score` prints each P_t and the Accuracy Score; tests show it is 0 with no answers, above 0 after one answer, and P_t = 1 for a topic whose claims all have a grade (Met, Partially met or Not met; a Not answered claim has none, so it leaves P_t open).
- **Built:** `src/interviewer/accuracy.py` with `accuracy`, which gives each reached topic's P_t and the Accuracy Score, and `ScoringSnapshot`, which names the method, the priors, the calibration version and δ, and is part of every result. `interviewer score` has a new `Accuracy` column with each P_t in percent, and prints the Accuracy Score and the snapshot. As planned, with four notes: the only priors so far are the uniform ones and there is no calibration yet (R20, R21); no result file exists yet, so the snapshot is saved in the log line `score.end`, until `scores.json` (R45); P_t is also 1 when the claims still open are too few to move the score by more than δ, such as 1 of 15; and `interviewer score` now refuses a tree with a topic of more than 15 claims, because R11 cannot estimate it.


## Milestone 4: Tier 0 harness

This is the minimal M0 harness (HARNESS-0): a simulator with known truth that tests whether the estimator is unbiased for every kind of candidate and whether P is calibrated, before any interview is built. The question policies are written here as product code, so the typed interview reuses them (R41) rather than building them twice.

**Milestone test:** one `interviewer harness run` produces the full report (bias, calibration, time estimate) and `planning/m0-results.md` states the harness exit.

### R15. Tier 0 simulator (Medium) · items EVAL-1, EVAL-5 · Done in [PR #21](https://github.com/larry94555/ai-interviewer/pull/21)
- Profiles that assign every claim a true outcome: core only; one branch deep, rest absent; details without core; uniform partial; misconception prone; evasive; random.
- A grader noise model that pre-generates a complete noisy grade vector per simulated interview; the policy sees only the grades it selects.
- Log lines: `sim.run.start`, `sim.run.end`.
- **Can show:** `interviewer harness simulate --profile core_only --runs 1000` finishes in seconds and prints the profile's true mastery.
- **Built:** `src/interviewer/simulate.py` with the seven profiles, the grader noise and `simulate`, which gives one candidate per run: the true outcome of every claim, the grade it would get if answered (`full_grades`, the reference for R18 and R21) and the grade that asking gives (`grades`, Not answered for an evaded claim), all fixed before the first question. `SimulatedCandidate.ask` hands out only the grades of the claims asked, for the policies (R16). `interviewer harness simulate` uses one synthetic tree per seed and prints the true mastery and the scores if every claim were answered and if every claim were asked. As planned, with three notes: the grader's error rates are assumed (right 9 times in 10), because nothing has measured them yet; R55 can. `sim.run.start` and `sim.run.end` are logged once per command, not per candidate, so that thousands of candidates do not push everything else out of the log. An evasive candidate scores well above their true mastery (about 66 against 50 when every claim is asked), because Not answered claims are left out of the score (SCORE-4); R18 records both numbers for every run.

### R16. Question policy framework, breadth floor and Goal default (Medium) · items FLOW-1, FLOW-2, FLOW-6 · Done in [PR #22](https://github.com/larry94555/ai-interviewer/pull/22)
- Policy interface: the next node and claims, and the next move for each possible grade, decided before the answer arrives; deterministic given a seed.
- Breadth floor: one question on the core claims of each level 1 topic, in random order, within 25% of the expected exchanges, sampling without replacement when short.
- Goal default policy (random topic, depth first, then breadth, no floor) as a selectable baseline.
- Log lines: `policy.move` (node, claims, reason).
- **Can show:** a replay with the same seed gives the same sequence of moves; a test shows the floor stays within its 25% budget.
- **Built:** `src/interviewer/policy.py`. A policy is a generator: it yields a move (topic, claim, reason) and is sent the grade of the answer. `PolicyRun` runs one for an interview; its `next_moves` gives the move for each possible grade before the answer arrives. `POLICIES` holds the selectable ones: `goal_default` and, until R17 builds the rest of the recommended policy on it, `breadth_floor` alone. `interviewer harness replay` interviews one simulated candidate and prints each question with its reason. As planned, with four notes: a question is about one claim, drawn at random from the topic's pool, so that each answer has one grade to branch on; the Goal default samples main topics, never a subtopic directly, and gives each one a round before any gets a second, going on below a topic that was answered well when its own claims run out; its depth step uses the breakdown rule of FLOW-4, which R17 needs too; and `policy.move` is logged once the question is answered, so a move the interview had no time for is not in the log. R18 has to keep these lines out of the log for its thousands of interviews.

### R17. Adaptive depth first rounds, breakdown and stop (Medium) · items FLOW-3, FLOW-4, FLOW-5 (part 1) · Done in [PR #23](https://github.com/larry94555/ai-interviewer/pull/23)
- Picks the topic whose next question is expected to add the most weighted confidence (FLOW-3), with a small random term; keeps asking from a topic's pool until its confidence reaches the target or mastery breaks down.
- Descends into a topic's subtopics only when the topic was answered well (Larry's rule).
- Breakdown: one Not met, or two Partially met in a row (Not answered does not count); then one question on each sibling subtopic not asked about yet and a new round.
- Stops at the time budget, or earlier only when every topic it can still reach is covered to the target Accuracy (90 by default) or has no claims left.
- **Can show:** a simulated "one branch deep" candidate gets a deep round in that branch and shallow checks elsewhere, visible in the policy log.
- **Built:** `adaptive` in `src/interviewer/policy.py`, in place of the `breadth_floor` that R16 could select alone: the floor, then the rounds. `sample_chance` and `next_sample_chance` in `accuracy.py` give a topic's confidence now and what it is expected to be after one more answer, with the priors of the scoring snapshot. As planned, with five notes: an unreached topic counts as a confidence of 0 when topics are compared, because the Accuracy Score leaves it out and a first answer on a new topic mostly lowers that average; a round can also start at an unreached subtopic of a topic that was answered well, or the interview could stop with reachable topics never asked about; "answered well" means covered to the target with no breakdown in any round, so one Not met keeps a topic's subtopics closed, and so does running out of claims below the target (Codex's review); the breadth check skips siblings that have had a question already; and after Not answered the next round starts at another topic if there is one. The time budget is the caller's: `harness replay` counts questions, and R40 brings the clock. For R19 and R70: reaching 90 takes most of a topic's pool, so in 30 questions this policy reaches far fewer topics than the Goal default (about 6 against 18 for the `random` profile) at a much higher Accuracy Score (about 77 against 45).

### R18. Harness runner and references (Medium) · items EVAL-3, EVAL-4, HARNESS-0 (part 1) · Done in [PR #24](https://github.com/larry94555/ai-interviewer/pull/24)
- Runs many simulated interviews per profile and policy; computes the sampling reference M\* (every claim of each reached topic answered; unreached topics still 0; the claims without a usable grade take theirs from `full_grades`), each reached topic's true pool score from the same grades, and the true mastery M_true per run.
- Separate training and held out runs and profile instances, 70 / 30 *(default)*.
- Results saved as one row per run.
- Log lines: `harness.batch.start`, `harness.batch.end`.
- **Can show:** `interviewer harness run` writes a results file with the Mastery Score, M\*, M_true, Accuracy and each P_t for each run, split into training and held out.
- **Built:** `src/interviewer/harness.py` and `interviewer harness run`, which runs every policy with every profile (500 interviews of up to 30 questions each by default, 7,000 in 1 to 2 minutes), prints the averages of each group and saves `harness/results.jsonl` in the data folder, one JSON object per interview. Beside the scores, each reached topic has its P_t, its score and pool score, and its grades counted, so that R19 to R21 can work out exact hits and fit priors. As planned, with five notes: every run number has its own tree, the same for all policies and profiles, so that no held out run shares a tree with a training run; the trees have at most 60 topics, the size T-2 is about, and each row has the size of its tree (Codex's review); runs 8, 9 and 10 of every 10 are held out, so more runs never move one to the other side; a result's policy, profile, seed and questions show the same interview with `harness replay`; and `policy.move` and `estimate.update` are not logged for these interviews. For R19 and R23: the `evasive` profile already misses T-2, with a Mastery Score 12 (`adaptive`) and 14 (`goal_default`) points above M\* on average, because Not answered claims are left out of the score (SCORE-4); the other six profiles are within 2 points on average.

### R19. Per profile metrics and report (Medium) · items EVAL-6, HARNESS-0 (part 2) · Done in [PR #25](https://github.com/larry94555/ai-interviewer/pull/25)
- Per profile signed bias and mean absolute error of the Mastery Score against M\*, a per topic confidence reliability plot and questions needed to reach the target Accuracy (90), on held out runs only.
- Writes an HTML report with the plots.
- **Can show:** the report shows, for each profile type, bias and error against T-2 and the reliability plot against T-3.
- **Built:** `src/interviewer/metrics.py` works out the numbers and `src/interviewer/harness_report.py` writes them as one HTML file. `interviewer harness run` now ends by writing `harness/report.html` in the data folder: for each policy, a table with each profile's bias, error and questions to 90, each target met or missed, and a reliability plot per profile and for all profiles together. As planned, with six notes: each result now has `questions_to_target`, how many questions it took until the Accuracy Score first was 90, and an interview that never got there counts as slower than all others in the median; topics that no open claim could move are counted apart, because they are right by definition and would hide the mistakes of the others in the top band; a band with fewer than 100 topics is shown but not judged, and T-3 then stays open unless another band misses; T-2 is judged only for 25 to 40 questions, and only per profile; the results and the report are published together, by one run at a time, and the report names the SHA-256 of its results (all three from Codex's review); and the report logs `harness.report.written`. For R20, R21 and R23: on held out runs `evasive` misses T-2 (bias +11.6 for `adaptive`, +14.0 for `goal_default`), and every other profile meets it. T-3 is missed with the uniform prior: 7 of 9 judged bands on target for `adaptive` and 7 of 10 for `goal_default` over all profiles, mostly because the app is too unsure after one or two answers of a candidate who knows a topic fully or not at all. Good averages over all profiles hide opposite misses, so R20 and R21 should be judged per profile too.

### R20. Prior fitting on training runs (Medium) · item SCORE-10 (part 1) · Done in [PR #26](https://github.com/larry94555/ai-interviewer/pull/26)
- Fits the three parameter Dirichlet prior per level on training runs (empirical Bayes) and saves it as versioned priors; the prior affects only the Accuracy Score.
- The estimator loads the latest priors.
- Log lines: `priors.fit.end`, `priors.loaded`.
- **Can show:** held out calibration of P_t in the report improves after fitting, compared with the uniform prior.
- **Built:** `src/interviewer/priors.py`, `src/interviewer/prior_fit.py` and `interviewer harness fit`, which fits one prior per level on the training runs of the last `harness run` and saves it in `harness/priors.json` in the data folder. The app's versions are in `src/interviewer/accuracy_priors`; it uses the latest, now `v1`, and keeps `uniform`. The report shows the average gap between the stated chance and how often it was right, beside that of the uniform prior on the same topics: on held out runs 17.0 to 9.5 points for `adaptive` and 11.7 to 3.3 for `goal_default`. As planned, with five notes: a fit becomes a version only when its file is copied into the source in a PR, so that scores do not depend on what was run on a computer; it uses only the grades of the claims asked, which is all a real interview has (R75, R84); a level keeps the uniform prior, with the reason, if fewer than 100 of its topics have 2 answers or more or if its topics settle no prior (Codex's review), and so do level 4 and deeper now; each version records the settings of the run it was fitted on, and the results are checked before they are used (both from Codex's review); and `harness run` and `harness replay` have `--priors`, so that older results can be replayed and `v1` fitted again. For R21 and R23: `adaptive` still misses T-3 (5 of 8 judged bands on target), and `misconception_prone`, `evasive` and `random` have a somewhat larger gap than with the uniform prior, because one prior per level cannot fit every kind of candidate.

### R21. Accuracy calibration (Medium) · item ACC-5 · Done in [PR #27](https://github.com/larry94555/ai-interviewer/pull/27)
- Monotone recalibration of P_t fitted on training runs; reliability reported on held out profiles and runs, before and after.
- If accepted, saved as a versioned calibration table that the product Accuracy Score applies; older versions are kept so old interviews keep their scores.
- **Can show:** the reliability plot after recalibration sits within 10 points of the diagonal in every band (T-3), or the report names the bands that miss.
- **Built:** `src/interviewer/calibration.py`, `src/interviewer/calibration_fit.py` and `interviewer harness calibrate`, which fits steps that turn each P_t into how often such chances were right (isotonic regression) on the training runs of the last `harness run`, and saves them in `harness/calibration.json` in the data folder. The app's versions are in `src/interviewer/accuracy_calibration`; it uses the latest one made for its priors, now `v1`. The report shows bands and gaps before and after: on held out runs of `adaptive`, over all profiles, 5 of 8 to 6 of 6 judged bands on target and an average gap of 8.9 to 1.2 points. With `--seed 4`, run once after every choice was made, also 5 of 8 to 6 of 6, and 9.4 to 1.7. As planned, with four notes: it is fitted on `adaptive` only, because a fit on both policies left that policy missing T-3, and it makes `goal_default` worse (gap 3.3 to 15.1); the policy compares topics by the P_t before the calibration, whose steps hide what one more answer adds, but a topic has reached 90 only by the P_t as shown (Codex's review), so `adaptive` asks partly different questions; a version is refused with other priors, method or δ than it was fitted for, so new priors (R75, R84) need a new calibration; and `harness run` and `harness replay` have `--calibration`. For R23: T-3 is met over all profiles together, not for each by itself. `misconception_prone`, `evasive` and `random` have a larger gap than before, because their grades alone do not tell them apart from the others, and a kind of candidate that was left out of the fit had a larger gap than one that was in it. For R70 and R73: another policy needs its own calibration for a fair comparison.

### R22. Time estimate prototype (Medium) · items TIME-1 (partial), HARNESS-0 (part 3) · Done in [PR #28](https://github.com/larry94555/ai-interviewer/pull/28)
- Monte Carlo continuation with the active policy from the current per topic estimates, giving the number of questions to reach a target Accuracy.
- Checked in the harness against the questions actually needed.
- **Can show:** the report compares predicted and actual questions to reach the target Accuracy per profile.
- **Built:** `src/interviewer/time_estimate.py` with `estimate_questions`, which plays the rest of an interview 40 times with its policy, drawing the answers from each topic's grades so far and the fitted priors, and gives the median number of questions to the target with a range meant to hold 8 times in 10. `src/interviewer/estimate_check.py` checks it: `interviewer harness run` makes an estimate after 0, 10 and 20 questions and lets the interview go on past its usual end to find when the Accuracy Score is next 90, also if it had been there before and fell again (Codex's review), and the report compares the two for each profile. On held out runs the median interview is off by 3 questions before the first question and by 1 after 10 and after 20, over all profiles. As planned, with four notes: the estimate can be "never", a forecast that at least half of the plays run out of questions first, as `evasive` really does; only `adaptive` is checked, on the held out ones of the first 200 runs, to limit the time; the plan has no target for this estimate, so the report does not judge it; and the estimate is a number of questions, which R80 turns into minutes. For R81: before the first question the estimate is the same whoever the candidate is, so it is about 10 questions too low for `core_only` and wrong for `evasive`. For R80: no simulated profile skips only a few questions, and the estimate reacts strongly to that (1 of the first 3 Not answered can already give "never"), so check it before the number is shown.

### R23. Harness exit report (Simple) · item HARNESS-0 (part 4) · Done in [PR #29](https://github.com/larry94555/ai-interviewer/pull/29)
- Runs the full harness and records the exit result in `planning/m0-results.md`: Mastery bias against M\* per profile type, calibration of P_t, and whether the method must be revised before M1.
- If the exit fails, no Milestone 6 PR starts until the method is revised and the harness passes, or Larry decides otherwise.
- **Can show:** `planning/m0-results.md` states pass or fail against the HARNESS-0 exit criteria, with the report attached.
- **Built:** `planning/m0-results.md` with the harness exit: **pass**, after one change to the method. It first failed on one point: the Mastery Score was about 11 points too high for `evasive`, because Not answered claims were left out of the score. Larry decided that they count as wrong (decision row R23), so this PR also changes the scores, the policies, the estimate of the questions needed and the harness to that rule, and fits priors `v2` and calibration `v2` for it. Now, with `adaptive`, every profile meets T-2 with a bias of at most 1.6 points and T-3 is met over all profiles together (5 of 5 bands), with the default seed and with two others. As planned, except that the method had to be revised here, with five notes: every result names its scoring rule, so `harness fit` and `harness calibrate` refuse results from before the change, and `harness replay` cannot show those interviews again (Codex's review; the README says how to go back to that version); M\* follows the rule too, so an evaded claim counts as wrong in it, and the report has a new column, `Bias if all answered`, that shows the difference from what the candidate would score by answering everything (about 14 points for `evasive`); T-3 is judged over all profiles together (decision row R23), and is still not met for each by itself; a skipped question now ends a round as Not met does; and the HTML reports are attached in the project thread, not in the repository. For R80: the estimate no longer turns to "never" when a few questions are skipped, and it plays as many of the wrong answers as skipped ones as so far, because the policy goes on differently after those (Codex's review).

## Milestone 5: Voice spike and M0 results

The other M0 risk: whether a CPU only voice loop can be quick and easy to interrupt on Larry's laptop. The grader agreement study planned here was dropped by Larry on 2026-12-14 (SPIKE-3): the grader is checked through the audit and his testing at each milestone. The milestone ends with the M0 results recorded and Larry's decisions on the open issues.

**Milestone test:** Larry speaks to the voice prototype and interrupts it, and `planning/m0-results.md` shows every M0 exit item, pass or fail.

### R24. Speech latency benchmark (Medium) · item SPIKE-2 (part 1) · Done in [PR #30](https://github.com/larry94555/ai-interviewer/pull/30)
- `spikes/voice/bench.py` measures faster-whisper (`small.en` and `base.en`, int8) transcription latency and word error on Larry's recorded voice, and Kokoro time to first audio, with Claude Code and a browser running as load.
- Picks the Whisper model size by measured latency and accuracy.
- **Can show:** the benchmark table in `planning/m0-results.md`, with the chosen model size.
- **Built:** `spikes/voice/bench.py`, which records Larry reading 10 passages (`record`), then measures both Whisper sizes and Kokoro, alone and under load (`run`), and names the size by a rule fixed beforehand. On his laptop on 2026-12-27: **`base.en`**, as accurate on his voice as `small.en` (2.5% and 3.0% word errors) and almost 3 times as fast alone (0.57 s and 1.59 s). As planned, with two warnings for R25: under load no size stays within the 1.0 s limit, and Kokoro needs 1.45 s for each second of speech, so it cannot keep up. The cause of the slowdown is not known yet, and the numbers under load are preliminary: that run did not check that the load kept going, which the script does now (Codex's review); the results are in `planning/m0-results.md`.

### R24a. Cause of the slowdown (Medium) · item SPIKE-2 (part 1a) · Done in [PR #31](https://github.com/larry94555/ai-interviewer/pull/31) and [PR #32](https://github.com/larry94555/ai-interviewer/pull/32)
- Split from R25 on 2026-12-27, before either was opened, because together they were too large to review in one PR.
- `spikes/voice/slowdown.py` measures Whisper `base.en` and Kokoro again with the load checked (R24): Claude Code and the browser each by themselves and together, and with Windows kept from slowing the script down. It also reports how fast the processor ran.
- Compares two settings of Kokoro: its default number of threads, and 4, one for each fast core of the laptop. The smaller Kokoro model (int8) is left out: in Claude's container it was about 3 times slower than the normal one.
- **Can show:** the table in `planning/m0-results.md`, with the cause of the slowdown and the voice setting for R25.
- **Built:** `spikes/voice/slowdown.py` in PR #31; its fixes after the first laptop run, and the results, in PR #32. On Larry's laptop **switching off Windows' power saving for the program** made the difference: with that, Whisper takes 0.58 s for a passage and Kokoro 0.36 s for each second of speech with the browser busy, against 1.53 s and 1.45 s. Kokoro keeps its default threads. That it is the only cause is not shown: Claude at full speed was not measured, Claude and the browser together could not be counted, and the rows were not repeated.

### R25. Voice loop prototype (Medium) · item SPIKE-2 (part 2) · Done in [PR #32](https://github.com/larry94555/ai-interviewer/pull/32) and [PR #33](https://github.com/larry94555/ai-interviewer/pull/33)
- A throwaway browser page and local script: always on microphone with echo cancellation, Silero VAD, streaming STT and Kokoro speech, in a simple speak and answer loop.
- Measures end of speech to first audio.
- Uses the voice setting that R24a finds. If Kokoro still cannot keep up with speech in the loop, tries Piper (VOICE-4).
- **Can show:** Larry talks to the prototype and hears it answer; the measured end of speech times go in `planning/m0-results.md` (early read on T-11, T-12).
- **Built:** `spikes/voice/loop.py` and `loop.html`: the page keeps the microphone open, Whisper transcribes each stretch of speech at the pause after it, Claude streams its answer and Kokoro speaks it sentence by sentence. Larry held two conversations with it on his laptop. At full speed the first sound came after 2.56 s and the question after 4.87 s (medians), so **T-11 and T-12 are missed**: the silence that ends a turn and Claude alone take 1.85 s. Kokoro keeps up, so Piper was not tried. The results are in `planning/m0-results.md`, recorded in PR #33.

### R25a. Barge in prototype and rating (Medium) · item SPIKE-2 (part 3) · Done in [PR #34](https://github.com/larry94555/ai-interviewer/pull/34) and [PR #36](https://github.com/larry94555/ai-interviewer/pull/36)
- Added from Codex's review, 2026-12-14.
- Adds barge in to the prototype: playback stops and the model stream is cancelled when Larry speaks.
- Measures interruption to silence; Larry rates the loop side by side with his Chakra experience.
- **Can show:** Larry interrupts the prototype, it stops, and the measured times and his rating go in `planning/m0-results.md` (early read on T-13, T-14).
- **Built:** in PR #34, `spikes/voice/loop.py` goes silent and stops Claude when Larry speaks, tells Claude what he had heard, and measures the time to silence. On his laptop all 3 of his interruptions were noticed and took 0.18 to 0.24 s, so **T-13 is met**. He finds it comparable to Chakra for both response speed and interrupting, so **T-14 is met**, although T-11 and T-12 are missed. Both are early reads; the app is measured in R65. The rating is recorded in [PR #36](https://github.com/larry94555/ai-interviewer/pull/36).

### R27. M0 results and decisions (Simple) · items SPIKE-4, GATE-3 · Done in [PR #35](https://github.com/larry94555/ai-interviewer/pull/35)
- Completes `planning/m0-results.md` with every estimate the proposal marks *estimate*: model update time, time to results, end of speech latencies, subscription usage.
- Records Gate 1 and Gate 2 outcomes and, if either failed, Larry's decision.
- Open issues 1 to 5 were already decided by Larry on 2026-12-14 (decision row R27); this PR only confirms nothing measured in M0 contradicts them.
- **M1 does not start** (no Milestone 6 PR) until every M0 exit item passes, or Larry decides what to do about each one that fails.
- **Can show:** one page shows the M0 exit: both gates, latency, usage and the harness result, each pass or fail.
- **Built:** the M0 exit section of `planning/m0-results.md`. Both gates and the harness pass, and T-13 is met in all 3 interruptions. **T-11 and T-12 are missed** (about 2.5 s to the first sound and 4.0 to 4.3 s to the question), but Larry rates the voice loop comparable to Chakra, so T-14 is met (R25a, added in [PR #36](https://github.com/larry94555/ai-interviewer/pull/36)). The last estimate, the score update (T-18), is well under 1 s. Nothing contradicts the decisions on open issues 1 to 5. Larry decided on 2026-12-28 that Milestone 6 starts despite the missed targets (decision row R28). As planned.

## Milestone 6: Content to topic tree

M1 starts with content: ingest a repository or Markdown, then build the topic tree with claims and source pointers. This milestone is command line only, so the modeler can be judged on real content before any interview exists.

**Milestone test:** `interviewer ingest` then `interviewer topics build` on this project's repository gives a `topics.json` that passes the shape checks, with pools of 5 to 15 claims and proposed level shares.

### R28. Content workspace and Markdown ingest (Simple) · items INGEST-1, INGEST-3 · Done in [PR #37](https://github.com/larry94555/ai-interviewer/pull/37)
- A content workspace per piece of content under the data folder, holding its normalized working form and a manifest.
- Markdown and plain text files copied in with stable paths and line numbers.
- `interviewer ingest <path>` creates or refreshes the workspace.
- Log lines: `ingest.start`, `ingest.file`, `ingest.end`.
- **Can show:** `interviewer ingest docs/` creates a workspace and prints the files and their sizes.
- **Built:** `src/interviewer/ingest.py` and `interviewer ingest <path>`, for a folder or a single file. The workspace is `content\<name>-<code>` in the data folder, with a folder `source` that holds the copies in `files` and a `manifest.json` that gives each file's size, number of lines and SHA-256. Running it again replaces only `source`, as a whole, so that what later steps save beside it stays, and a run that fails keeps the earlier copies (Codex's review). Files that cannot be used are named with the reason, links are never followed, and the app's own `content` folder is refused as a source. As planned, except that with its tests it is about 500 lines, so Medium to review. For R29: files of other types, such as code, are only counted so far, and a folder such as `node_modules` is not left out yet. For R30 and R31: a refresh keeps their files, so they must notice by the SHA-256 values that the content changed.

### R29. Code ingest (Medium) · item INGEST-2 (part 1) · Done in [PR #38](https://github.com/larry94555/ai-interviewer/pull/38)
- Accepts a zip file or a local repository; copies the code into the workspace, skipping build output and binaries.
- **Can show:** `interviewer ingest repo.zip` creates a workspace with the code files of the repository and prints their lines and sizes.
- **Built:** `interviewer ingest` also takes a `.zip` file, and reads code as well as documents, from a folder, a zip or a single file. Left out are folders of build output, by name, and what git ignores, because that can be private and later steps send content to Claude (a file or folder that is itself given to the command is read all the same); a zip has no such ignore rules. A zip is read file by file and never unpacked under a path of its own; unsafe and conflicting paths in it are skipped, and one with more than 200 MB of text and code is refused. As planned, except that Larry split off the code map as R29a (2026-12-28), because the two together were too large for one review.

### R29a. Code map (Medium) · item INGEST-2 (part 2) · Done in [PR #39](https://github.com/larry94555/ai-interviewer/pull/39)
- Split from R29 by Larry, 2026-12-28.
- Generates a code map: files, modules and key symbols, by language aware parsing for Python and TypeScript and a plain fallback for other languages.
- **Can show:** `interviewer ingest repo.zip` produces `code_map.md` listing modules and key symbols with file and line.
- **Built:** `src/interviewer/code_map.py`; `interviewer ingest` writes `source\code_map.md` with each code file's classes, functions, methods and types and their lines. Python, TypeScript and JavaScript are read by the `tree-sitter` parser (new dependencies); other languages by a plain search for lines that start like a definition, which misses methods in Java and functions in C. A file the parser had trouble with is marked. As planned. For R30: the map is made from scratch by each `ingest`, and is missing when there is no code.

### R30. Chunk summaries (Medium) · items TOPIC-5 (part 1), MODEL-9 (part 1) · Done in [PR #40](https://github.com/larry94555/ai-interviewer/pull/40)
- Map step: summarize each chunk (file, directory, chapter) with the model configured for this role (MODEL-4), keeping source pointers.
- Content goes in clearly marked blocks.
- Summaries cached by content hash.
- Log lines: `topic.chunk.start`, `topic.chunk.end`.
- **Can show:** `interviewer topics summarize <workspace>` writes one summary per chunk, and a second run makes no Claude calls.
- **Built:** `src/interviewer/summaries.py` and `interviewer topics summarize <workspace>`. The content is put together into parts of at most 40,000 characters, as in Gate 2: small files share a part, and a long file is cut at a heading or between blocks. Each part is one Claude call, three at a time, in a block that the content cannot end itself. The answer is a summary and up to about 25 points, each with its file and lines; a point that leads outside its part is dropped and counted in the log. Each summary is saved in `summaries` in the workspace as soon as it is done, under a hash of the part, the model and the prompt, so a run that stops goes on where it was and only changed parts are summarized again. As planned, except that the read tools are split off as R30a, because the two together were about 800 lines. For R31: `summarize` returns the summaries in the order of the content, saved or new; files of earlier versions stay in `summaries`, so do not read that folder directly.

### R30a. Read tools for the modeler (Medium) · items INGEST-2 (part 3), MODEL-9 (part 2) · Done in [PR #41](https://github.com/larry94555/ai-interviewer/pull/41)
- Split from R30 before it was opened, 2026-12-28.
- The sessions that summarize the content and build the topic tree get read tools only (Read, Grep, Glob), inside the content workspace. Every use of a tool is checked first, and anything outside the workspace is refused.
- Log line: `model.tool.refused`.
- **Can show:** a test with the fake model checks that no tool outside the workspace is allowed; `interviewer topics summarize <workspace>` can look up another file while it summarizes a part.
- **Built:** `src/interviewer/read_guard.py`, and a `read_folder` that `open_session` takes. A session with one can use Read, Grep and Glob, and Claude Code asks the guard before each use: a path is made a full one and must be inside the folder, also after following links, and everything else is refused, also when the guard itself fails. `topics summarize` gives its sessions a temporary copy of the workspace's files, so an `ingest` during the run, or a link, cannot change what they read (Codex's review). A summary that used lookups holds the hash of all the files it could read, the code map too, and is made again when that changes. The usage caps count every call to the model that follows a lookup, at most 15 for one answer, and a small cap lets fewer parts run side by side, so that a run with 15 calls left finishes some. As planned, except that with these it is about 650 added lines, half of them tests. For R31: open the topic modeler's session with a `read_folder` in the same way.

### R31. Topic plan from the summaries (Medium) · items TOPIC-1 (part 1), TOPIC-3 (part 2), TOPIC-4, TOPIC-5 (part 2), MODEL-4 (part 1), MODEL-6 (part 1) · Done in [PR #42](https://github.com/larry94555/ai-interviewer/pull/42)
- Reduce step: merge the chunk summaries into one hierarchy of topics with the configured topic modeler model, using the per kind topic definitions (code, documents and talks).
- Structured output for the topics; the shape checks from R8 run on them, with a retry on failure.
- Log lines: `topic.plan.start`, `topic.plan.end`, `topic.plan.retry`.
- **Can show:** `interviewer topics plan <workspace>` prints the main topics and their subtopics, within the shape rules, and a second run makes no Claude calls.
- **Built:** `src/interviewer/topic_plan.py` and `interviewer topics plan <workspace>`. It sums up the parts that are new, then the topic modeler gets all summaries and points in one call, with the read tools, and lists the topics with their levels; the app makes the ids. The plan is checked (3 to 8 main topics, 2 to 8 subtopics, a description for each and no two alike side by side), and Claude is asked again with the reason, at most twice. It is saved in `topic_answers` in the workspace under a hash of all that Claude was given. Every part of the content must be in a topic or be left out with a reason, and what is left out is printed with its files and lines (Codex's review). The limits are settings in `interviewer.toml` (decision row R31), with these defaults *(default)*: `max_topics` 60, the size the harness tested; `max_levels` 4, which is also the highest value, because more levels have no default shares; `max_summary_chars` 400,000. Content of more than roughly 50 parts goes without the points, and is refused if the summaries alone are above that setting, by default at roughly 150 parts or 80,000 lines. As planned, except that the claims and `topics.json` are split off as R31a, because the two together were about 880 lines. For R31a: each topic names the parts it draws on, so a call for the claims of one main topic needs only those.

### R31a. Topic tree build with claims (Medium) · items TOPIC-1 (part 2), TOPIC-2, TOPIC-3 (part 3), MODEL-6 (part 2) · Done in [PR #43](https://github.com/larry94555/ai-interviewer/pull/43)
- Split from R31 before it was opened, 2026-12-28.
- Every planned topic gets a pool of 5 to 15 claims with a source pointer and a difficulty guess; the shape checks from R8 run on the result, with a retry on failure.
- Built once per content and cached as `topics.json`.
- Log lines: `topic.build.start`, `topic.build.end`, `topic.build.retry`.
- **Can show:** `interviewer topics build <workspace>` on a 20k line repository writes `topics.json` within 10 minutes (T-16) that passes the R8 shape checks, the share of builds needing a retry is logged, and every claim's pointer opens the right lines.
- **Built:** `src/interviewer/topic_build.py` and `interviewer topics build <workspace>`. It makes the summaries and the plan that are missing, then the topic modeler writes the claims of each main topic, with all that is below it, in a session of its own, up to three at the same time. A claim is left out when its lines are empty, do not exist or are in a part that the plan left out, or when it repeats another one word for word, also one of another main topic; a topic that then breaks the rule of 5 to 15 claims is asked for again with the reason, at most twice (Codex's review). The answers are saved in `topic_answers`, so a run that stops goes on where it was. The log has `retries` for each build; a share over many builds is not worked out. As planned, except that a `topics.json` that is there is never replaced, because it may have been edited *(default)*. It holds the hash of the content it was made from: when that has changed, the command stops and says so, and the tree is moved away by hand (Codex's review). The time of T-16 and the quality of the claims are not measured yet, because that needs real Claude calls on the laptop. For R32: a second run does not add level shares to a tree that is there. For R34: keep `content_hash` when a tree is edited, and compare it before an interview, as only `topics build` does so now.

### R32. Level share proposal (Simple) · item TOPIC-7 · Done in [PR #44](https://github.com/larry94555/ai-interviewer/pull/44)
- The modeler proposes level shares with the tree using the default rule (SCORE-2), stored in `topics.json`.
- **Can show:** `interviewer tree weights` on a built tree shows the proposed shares and the resulting weights.
- **Built:** `interviewer topics build` writes the default shares for the tree's number of levels into `topics.json` as `level_shares`, and prints them. Claude is not asked for them, because the default rule gives fixed numbers *(default)*. `interviewer tree weights` marks them as the default until they are changed. As planned. A tree built before this PR has no `level_shares` and scores with the same default. For R34: when an edit or a regenerated subtree changes the number of levels, the saved shares no longer fit, so propose new ones.

## Milestone 7: Browser app shell

The browser app: a local server, the tree review screen and the chat window. After this milestone everything Larry does happens in one page on `localhost`.

**Milestone test:** `interviewer serve` opens the app; Larry reviews and edits the tree built in Milestone 6, changes a setting, then chats with Claude.

### R33. Local server and WebSocket (Medium) · items PLAT-2, PLAT-3 · Done in [PR #45](https://github.com/larry94555/ai-interviewer/pull/45)
- FastAPI server bound to `localhost` only, single user, no sign in for anyone else.
- WebSocket protocol with typed messages for text, audio and interrupt events (audio and interrupt are defined here and used in Milestone 12).
- Serves a minimal TypeScript page bundled with `esbuild` *(default)*; `interviewer serve` starts it and opens the browser.
- Log lines: `server.start`, `ws.connect`, `ws.disconnect`.
- **Can show:** `interviewer serve` opens a page on `localhost` that shows "connected"; the server refuses connections from other machines.
- **Built:** `src/interviewer/server.py` and `interviewer serve`, which opens `http://127.0.0.1:8760`; the port is a new setting, `port`. The messages are in `src/interviewer/protocol.py`, all as JSON, sound as base64 *(default)*, and the same types are in `web/protocol.ts`. The page's source is in `web`, and its bundle is in the repository, so only a change to the page needs Node.js *(default)*; a test fails when the bundle is older than the source. As planned, with one addition: other web sites open in the same browser are refused too, because they can reach `127.0.0.1`. For R34 to R36a: that check is on the WebSocket only, so a request over HTTP that changes something must check its `Origin` as well.

### R34. Tree review and edit on the server (Medium) · item TOPIC-8 (part 1) · Done in [PR #46](https://github.com/larry94555/ai-interviewer/pull/46)
- API to read the tree, edit topics and claims, change level shares and set level 1 importance weights; every edit is validated with the shape and weight checks.
- Edits saved as a new version of `topics.json`; a review flag per content, on by default for new content.
- Log line: `tree.edit`.
- **Can show:** API tests edit a claim and change a share, and the weights still add to 100.
- **Built:** `src/interviewer/tree_edit.py`, and `/api/trees` in `server.py`: `GET` lists the trees or gives one with its weights, and `PUT` saves a changed one. The page sends the whole tree back, so that one check covers every kind of change *(default)*: the shape rules, the shares, that each claim leads to lines that exist, and that no two claims say the same word for word. Sources by page or time are refused until such content can be read (R66, R69), and so are folders that are links (Codex's review). Each earlier tree is kept in `topic_versions` in the workspace *(default)*. The review flag is `needs_review` in `topics.json`, `true` unless it says otherwise. A change is refused when the tree was changed elsewhere since it was read, when `ingest` has read other content since, or when the request does not come from the app's own page. When the number of levels changes and the shares do not, the default shares are proposed. As planned, except that regenerating a subtree is split off as R34a, because the two together were too large for one review. For R35: the errors come as `{"error": ...}`, written for the user; after a change by hand in the file, `problems` names the rules it breaks. For R37: check that the tree still fits the content before an interview, as `read_tree` does, and use `needs_review`.

### R34a. Regenerate a subtree on the server (Medium) · item TOPIC-8 (part 2) · Done in [PR #47](https://github.com/larry94555/ai-interviewer/pull/47)
- Split from R34 before it was opened, 2026-12-28.
- API to have Claude write one topic again with all that is below it, in the background, with progress and through the usage caps. The result is checked like an edit and saved as a new version; the rest of the tree, with the user's changes, stays as it is.
- When the number of levels changes, the default level shares are proposed again (R32).
- Log line: `tree.regenerate`.
- **Can show:** API tests with the fake model regenerate a subtree, the other topics are unchanged, and the weights still add to 100.
- **Built:** `src/interviewer/regenerate.py`, and `/api/trees/<name>/regeneration` in `server.py`: `POST` starts it and `GET` says how far it is. The topic keeps its title, id and importance *(default)*; Claude writes its claims anew and chooses the topics below it anew. Claude gets the whole tree with its claims, so that it does not repeat the rest, and the summaries of only the parts of the content that the topic's claims lead to; it can look up the others. The result goes into the tree as it is at the end, so changes to other topics meanwhile are kept; if the topic itself was changed, the change wins and the result is not saved. One topic of a tree at a time, each a run of its own for the usage caps, and the tree is marked for review again *(default)*. No new claim can be about lines that the plan left out of the interview: `topics build` now writes them into `topics.json` as `left_out`, and for a tree without that list only parts that have a claim already can be used (Codex's review). When the app ends, a save that has begun is finished, and nothing else is saved (Codex's review). As planned. For R35: ask with `GET` every second or so, then read the tree again; changes that the page has not saved by then are refused as made from an older version, so save them before the start or keep the page from editing meanwhile. There is no way to stop it but to stop the app.

### R35. Tree review page (Medium) · item TOPIC-8 (part 3) · Done in [PR #48](https://github.com/larry94555/ai-interviewer/pull/48)
- A page showing the tree with claims, sources and weights; inline editing, share and importance controls, and a regenerate button per subtree.
- **Can show:** Larry opens a built tree, edits a claim, changes the level shares and sees the weights update.
- **Built:** `web/tree.ts`, on the page that `interviewer serve` opens. Each topic shows its title, claims and points, and opens to change them: title, importance, and the text, difficulty, file and lines of each claim. Claims are added and removed, and topics removed; a topic is not added by hand *(default)*. The points of the topics are updated when the change is saved, not while typing, so that only the server holds the scoring rule *(default)*. While Claude writes a topic again the tree can be read but not changed *(default)*, and the page goes on following it after it is loaded again. When removed topics change the number of levels, the page fills in the default shares for the new number, or keeps those of the levels that are left where there is no default, from 5 levels on (Codex's review). `GET` now also gives `shares`, the points of each level that are in use, and `default_shares`. The page is tested in a real browser by `tests/test_page.py`, with Playwright and, on Windows, Edge. As planned. For R36 and R36a: everything is on one page so far, so decide how to move between the tree, the chat and the settings, and add their tests to `tests/test_page.py`.

### R36. Chat page with typed answers (Medium) · items UI-1, UI-2 · Done in [PR #49](https://github.com/larry94555/ai-interviewer/pull/49)
- Single chat window: interviewer turns shown as streamed text; a text box for typed answers.
- Wired to a plain streamed model reply for now (the interview arrives in Milestone 8).
- **Can show:** Larry types a message and sees Claude's reply stream into the chat.
- **Built:** `src/interviewer/chat.py` and `web/chat.ts`. Each open page has a conversation of its own with the `interviewer` role's model, which starts with the first message and is a run of its own for the usage caps *(default)*. A new message, `end`, tells the page that an answer is complete; an answer that fails ends with `error`. After an error of Claude, and after a lost connection, the conversation starts over, and the chat says so. The tree and the chat are parts of one page with links at the top *(default)*; the tree opens first. Log line: `chat.answer`. As planned. For R36a: add a link in `nav` and a `main` with `data-page` in `index.html`; `web/app.ts` does the rest. For R38: replace the system prompt and what `Chat.answer` does. When the page is closed, Claude is stopped at once, also while it starts or before its first word (Codex's review). For R61: the server reads messages during an answer too, but keeps them until it is complete; `_read_all` in `server.py` is where an `interrupt` can be acted on at once.

### R36a. Settings page (Medium) · item UI-4 · Done in [PR #50](https://github.com/larry94555/ai-interviewer/pull/50)
- Added by Larry, 2026-12-28.
- A page in the app that shows every setting of `interviewer.toml` with its meaning, its default and where its value came from, and changes it. Settings that later PRs add, such as the time budget and the target Accuracy (R40), appear there too.
- Saved to `interviewer.toml`, with the same checks as at start; a wrong value is refused with the reason. The user's own comments in the file are kept. A setting that an environment variable overrides is shown as such.
- `models.toml` (models and usage caps) stays a file for now *(default)*.
- Log line: `config.saved`.
- **Can show:** Larry lowers the number of topics on the page, `interviewer config show` prints the new value, and the next `topics plan` keeps to it.
- **Built:** `src/interviewer/settings_edit.py`, `/api/settings` in `server.py`, and `web/settings.ts`. The page is made from `SETTINGS` in `config.py`, which holds the meaning, the default and the allowed values of each setting. Only the changed settings are sent, and either all of them are saved or none. A change that another program makes to the file meanwhile is not overwritten: the save is refused (Codex's review). `tomlkit`, a new package, writes the file, because Python itself can only read TOML *(default)*. A data folder that the app cannot write in is refused, because the app could not start again. The running app keeps the values it started with, and the page names those that wait for a restart *(default)*. A setting that an environment variable overrides cannot be changed on the page. As planned. For R40: add a setting to `Settings` and `SETTINGS`, and it is on the page; numbers are whole numbers so far. An interview should take over changed settings without a restart: read them with `load_config` when it starts.

## Milestone 8: Typed interview

The interview itself, typed: storage, the one call per turn interviewer, the controller and the live model steering the policies built in Milestone 4.

**Milestone test:** Larry runs a typed interview on that tree from the browser; it descends only after good answers, stops by its rule, and the folder holds the transcript and policy log.

### R37. Interview storage (Medium) · item STORE-1 (part 1) · Done in [PR #51](https://github.com/larry94555/ai-interviewer/pull/51)
- One folder per interview: `transcript.jsonl` (every turn with timestamps and interruptions), `policy.jsonl` (each move and why), the `topics.json` snapshot, and the run metadata (model names, versions, seed, prompts version).
- Append only writes that survive a crash.
- Log lines: `interview.created`, `interview.saved`.
- **Can show:** tests create an interview, append turns and moves, and reload them exactly.
- **Built:** `src/interviewer/interview_store.py`. `create_interview` makes a folder in `interviews` in the data folder, named after the time and the workspace; `load_interview` reads one back, to look at it or to go on with it. The run metadata is `interview.json`. Besides what the plan names, it holds the policy, the expected number of questions and the scoring snapshot, so that the same grades give the same moves again. Each turn and each move is flushed to the disk before the call returns *(default)*, so it survives a crash of the app; for a power cut that is the best the app can do, because Windows gives no way to flush a new folder (Codex's review). A line that a crash cut short is left out when the interview is read, with a warning in the log. If an interview is open twice, the one that is behind is refused, so that it cannot overwrite what the other saved (Codex's review). The level shares are written out in the snapshot of the tree, so that another default later on changes no old interview *(default)*. An interview is refused when the tree breaks a rule, no longer fits the content, or still has `needs_review` *(default)*. As planned. Nothing in the app makes an interview yet: that is R40. For R38: save the policy's move with `add_move` before the question, which becomes the next turn; after a crash between the two, `pending_move` is the move that is still to be asked, and nothing else is accepted before it (Codex's review); give `create_interview` a version of the prompts. For R39: a follow up is a turn without a move, so it belongs to the last move before it. For R40: a save waits for the disk, so call it with `asyncio.to_thread`, one at a time; `TreeError`, `ContentError` and `InterviewError` hold a text for the user. For R41: add the provisional grade and the live scores to `SavedMove`. For R42: the grader's model is not in `interview.json`, so save it with the grades.

### R38. Interviewer turn (Medium) · items ASK-1, ASK-2, ASK-3, ASK-4, MODEL-4 (part 2), MODEL-9 (part 3), TOPIC-6 · Done in [PR #52](https://github.com/larry94555/ai-interviewer/pull/52)
- One fast model call per turn returns a provisional grade of the targeted claims (structured output) and the next question for the branch that grade selects, streaming the text.
- The prompt puts only the current topic's source spans in context, inside marked blocks; no write or shell tools.
- Question style and natural responses per ASK-3 and ASK-4; provisional grades steer only and never enter a score.
- Log lines: `ask.turn.start`, `ask.turn.first_token`, `ask.turn.end`.
- **Can show:** with the fake model, a turn yields a provisional grade and the matching next question; with Claude, a manual run shows one question at a time that does not reveal the answer.
- **Built:** `src/interviewer/ask.py`. `Interviewer.first_question` greets and asks; `next_question` takes the last question and answer and the moves of `PolicyRun.next_moves`, and gives the text as it arrives, then an `Asked` with the grade. The grade is the first line of what Claude writes, and is never shown, instead of structured output, because the Agent SDK streams no text with that *(default)*. If the grade is missing, nothing was shown yet, and Claude is asked once more. If only the question is missing, the reaction stays and Claude is asked for the question; a goodbye is shown only once it is complete and holds no question at its end (Codex's review). Claude gets only the claim that was asked and the claims that the four grades lead to, each with its own lines, up to 4,000 characters, so up to 20,000 in a turn. Gate 2 measured 4,000 for a turn, so this changes its assumptions, and R65a measures it again (Codex's review). `interviewer spike questions <workspace>` asks real questions in the console and prints each grade. As planned. How well Haiku asks and grades is not measured yet, because that needs real Claude calls on the laptop. For R39: add the follow ups to the prompt and to `next_question`, and change `PROMPTS_VERSION`. For R40: read the lines once with `claim_sources` when the interview starts, and give `PROMPTS_VERSION` to `create_interview`; give `next_question` no moves (`None` for each grade) when the time is up, and Claude says goodbye; a new session can take over after an error, because each message holds all that the turn needs. After a `ModelError` part of the text may be on the page, and the policy must not go on. For R61: an interrupted turn ends with `interrupted` set in `Asked`, with the text so far and the grade if it had arrived, and is not asked for again (Codex's review); what follows is decided there.

### R39. Follow ups and unresponsive answers (Medium) · items ASK-5, ASK-6 · Done in [PR #53](https://github.com/larry94555/ai-interviewer/pull/53)
- One follow up on a vague answer before the claim is graded.
- Reasonable effort: one rephrase, one clarifying follow up if needed, a gentle prompt after about 20 s of silence, then move on; the claim is recorded as Not answered.
- Log lines: `ask.followup`, `ask.rephrase`, `ask.silence_prompt`, `ask.not_answered`.
- **Can show:** scripted tests walk a vague answer and a silent answer through each step; the transcript shows each step.
- **Built:** in `src/interviewer/ask.py`. The first line of Claude's answer can now also be `Follow up` or `Rephrase`; the question is then about the same claim, `Asked.step` is set, and there is no grade. `next_question` takes all that was asked and answered about the claim, and tells Claude which first lines it can use this time; any other is refused like a missing grade. So each step comes at most once for a claim, the rephrase before the follow up, and a claim is Not answered only when no step is left *(default)*. A person who says that they do not know, or wants to skip the question, gets Not met at once *(default)*. When nothing was said, the app decides the first line, not Claude. `Listener` waits for the person: after 20 s of silence it shows a fixed prompt, without a call to Claude and once for each claim, also when the first silence comes only after a follow up (Codex's review), and another 20 s count as no answer *(default)*. A person who stays silent is thus moved on from after about 80 s. As planned, except that no page uses the wait yet: that is R40. `interviewer spike questions` shows the steps, where only Enter is no answer. How well Haiku tells a vague answer from a wrong one is not measured yet, because that needs real Claude calls on the laptop. For R40: use one `Listener` for the interview, put each answer in its queue, and None when the person types, so that nobody is cut off, which the page does not send yet; keep the exchanges of a claim until there is a grade, and only then call `PolicyRun.answer` and `add_move`; save the silence prompt and each further question as a turn, and no turn for a silence; give `steps=False` when the time is up; each step takes time from the budget, so count it in the expected number of questions. For R42 to R44: how several answers to one claim, or none, are graded and checked is now in those items (Codex's review).

### R40. Interview controller (Medium) · items FLOW-8, FLOW-9, FLOW-10, MODEL-7 (part 2) · Done in [PR #54](https://github.com/larry94555/ai-interviewer/pull/54)
- Runs the loop and the clock with the policy, the interviewer and storage; one long lived session per role for the whole interview.
- Settings in `interviewer.toml`: English only, δ = ±10 points per topic, time budget (30 minutes by default), target Accuracy (90 by default, decision row R40).
- The start screen reminds the person not to look at the content (not enforced).
- Saves with each of the interviewer's turns whether it is a follow up, a rephrase or the silence prompt, in a new optional field of `Turn`, because the text and the moves do not say it. To go on with an interview, the exchanges of the last move and `prompted` of the `Listener` are made from it: a question followed by another one, with no turn of the person between them, was met with silence (Codex's review of R39).
- Saves the end of the interview with its reason, and whether its last claim was left open (GRADE-4): the interview ended before the person said anything about it or a silence was waited out, or before its question was saved. R42 then does not take it for a silence.
- Log lines: `interview.start`, `interview.turn`, `interview.end` (with reason: time or target).
- **Can show:** Larry starts a typed interview from the chat page, answers a few questions and ends it; the folder holds the transcript and the policy log.
- **Built:** `src/interviewer/controller.py`, in place of the plain conversation of R36 *(default)*, with the start screen in `web/chat.ts`. `Controller` holds the interviews of one page in one task, with one session with Claude each. The four settings are `language`, `accuracy_margin` (δ), `interview_minutes` and `target_accuracy`; an interview reads them when it starts, without a restart. A calibration of the Accuracy Score is only used with a δ of 10, for which it was fitted. The expected number of questions is one for each 1.2 minutes, so 25 in 30 minutes, because follow ups take time too *(default)*. The clock starts with the first question. When the time is up, no new question comes, also not one that Claude was just preparing; the person has 2 minutes to send the last answer, also while typing, and then Claude says goodbye *(default)* (Codex's review). If Claude or a save fails, the clock stops and the person tries again or ends it *(default)*. While there is text in the box, the page says so every 5 seconds, and there is no silence prompt. `end.json` holds the reason (`target`, `time`, `user`, or `closed` when the page was closed or the app stopped) and `left_open`, which is made from the transcript, so that the two agree. As planned, with the reasons `user` and `closed` added. Going on with an interview is not built: it needs the provisional grades, which are saved from R41 on *(default)*. In Larry's first interview, "It is not clear" stopped the turn with an error, because Claude's first line was twice missing or not one that was possible. Now the app itself decides on the rephrase, or the follow up if there was one already, when Claude says that there is nothing to grade, or gives no usable first line twice *(default)*; `ask.turn.unusable` logs why an answer could not be used. For R41: the policy already gets the provisional grades, so what is left is to save them and the live scores in `SavedMove` and to log `live.update`. What the page showed of a turn that was stopped or failed is saved with `interrupted_at` and is no question; an answer that was sent is saved also when the interview is ended at once, and each answer names its question, so that a late one never counts for the next (Codex's review). A silence that was waited out is noted at once as a turn of `app`, "No answer", so that `left_open` is right also when Claude fails after it (Codex's review). Until its complete question is saved, a move stays in `pending_move`, and neither an answer nor another move is accepted (Codex's review). For R61: so an answer that breaks into the first question about a claim needs a rule of its own, in GRADE-4 too. For R42 and R43: the question turn of a move is the first complete turn from its `turn` on; after a crash there is no `end.json`; `Interview.left_open` works without it.

### R41. Live estimates during the interview (Medium) · items SCORE-11, FLOW-5 (part 2) · Done in [PR #55](https://github.com/larry94555/ai-interviewer/pull/55)
- The per topic estimates (R11) on provisional grades update after each answer and feed the adaptive policy and the early stop.
- The policies from R16 and R17 run unchanged on the live estimates.
- Log lines: `live.update` (time, Mastery, Accuracy).
- **Can show:** during a typed interview the policy log shows each move with the live Mastery and Accuracy, and an interview on a small tree stops early once every reachable topic is covered to the target.
- **Built:** in `src/interviewer/controller.py` and `interview_store.py`. After each graded answer, the Mastery Score and the Accuracy Score are worked out from the provisional grades, with the same code and scoring snapshot as the final scores will be. Each line of `policy.jsonl` has them in `live`, with the claim answered before it and its grade; if no move was saved after an answer, they are in `end.json` instead *(default)*, so each grade is in the folder once (Codex's review). The page does not show them *(default)*. The policies are unchanged, and a test shows the early stop with the target of 90. As planned, but it came out Simple, because R40 already gave the provisional grades to the policy. For R74: the provisional grades are the `live` of each move, in order, and then the `live` of `end.json` if it is not null. For going on with an interview: these grades and the seed give the same moves again.

## Milestone 9: Final grading and scoring gate

After the interview: the configured grader model grades every answer with verbatim evidence, and the deterministic gate validates the grades and calculates the scores. The gate is split into reviewable pieces because it is the part every score depends on.

**Milestone test:** after that interview, the grader and gate produce `scores.json` without manual steps (since R53a), and a forced bad record shows the provisional path.

### R42. Final grader (Medium) · items GRADE-1, GRADE-2, GRADE-3, GRADE-4, GRADE-5, STORE-1 (part 2) · Done in [PR #56](https://github.com/larry94555/ai-interviewer/pull/56)
- Gives every asked claim one grade with the configured grader model, k = 3 runs: Met, Partially met, Not met, Not answered, each with verbatim quotes and character offsets, unless the person said nothing; the faking it rule grades bluffing as Not met.
- Groups what was said by the policy moves: the turns from the question of a move up to the question of the next one belong to its claim, with every rephrase and follow up. The claim gets one grade for all of the person's turns among them; the quotes can come from several of these turns, and each names its turn (GRADE-4). A claim left open gets no records and counts as not asked *(default)*. For any other claim without a turn of the person, the app itself writes the k records as Not answered, with no answer turns and no quote, and does not ask Claude.
- Writes `scoring_inputs.jsonl`, one record per run per claim, and the scores the grader believes follow, for the cross check.
- Log lines: `grade.start`, `grade.claim`, `grade.end`.
- **Can show:** after a typed interview, `scoring_inputs.jsonl` holds three records per asked claim, each with a quote unless nothing was answered; tests cover quotes from two answers to one claim, a claim with none, and one left open, with and without a saved question.
- **Built:** `src/interviewer/grader.py`, with the command `interviewer grade <interview folder>`, and `src/interviewer/scoring_inputs.py`, which the gate can use without the grader: the records, `asked_claims`, which gives each claim with its question and answers, and reading and saving. Three sessions work side by side, one for each run. Claude gives only the quotes and the grade; the app finds each quote in the person's turns and works out the offsets, which count characters from 0, and asks again, at most twice, if one is not there *(default)*. Case, spaces and the shape of quotation marks may differ, but the record has the person's own words. The model, the version of the prompts and the scores that the grader states are in `grading.json` *(default)*; the stated scores take one more call. Each grade is saved at once, so a stopped grading goes on; a finished one is kept until the files are moved away *(default)*. If the content was replaced since the interview, the claims are graded without their lines *(default)*; `sources` in `grading.json` says which, and an unfinished grading starts over when that changes (Codex's review). For the scores it states, the grader gets the rules with the interview's own priors, calibration and δ (Codex's review); it can still only estimate the harder chances, so R45 should expect the stated Accuracy to differ a little. As planned. How well Sonnet grades is not measured yet, because that needs real Claude calls on the laptop. For R43: `load_inputs` stops at the first damaged record, so the gate needs its own reading to name each one; `ended` in `grading.json` is null if the grading is not finished; `interview` in a record is the name of the folder, so a renamed one no longer fits. For R46: a regrade can take the records out and have `_Grader` do the missing ones. For R53a: `grade_interview` waits up to 10 seconds for another grading and holds up the event loop meanwhile.

### R43. Gate: structure checks (Medium) · items GATE-S1 (part 1), GATE-S2 · Done in [PR #57](https://github.com/larry94555/ai-interviewer/pull/57)
- Plain Python, no language model, run after the interview.
- Validates the schema; claim and topic ids exist in the snapshot; turn ids exist in the transcript; the question turn targeted that claim per the policy log.
- The answer turns are exactly the person's turns of that move; none of them means Not answered and no quotes, and only then the list may be empty.
- Only the last move can be left open, only if the saved end and the transcript agree on it, and a record for it is rejected.
- Log lines: `gate.check` (name, passed, failed).
- **Can show:** tests feed records with a bad claim id, a missing turn, an untargeted claim, an answer turn of another move, a left out answer turn, a Met without answer turns and a record for a claim left open, and each is rejected with its reason.
- **Built:** `src/interviewer/gate.py`, with the command `interviewer gate <interview folder>`, which prints how many records passed each check and every rejected one with its line and the reason *(default)*; it writes nothing yet, and R45 adds the scores to it. `check_structure` returns the records that passed, the counts and the failures. The checks run in the order `schema`, `end`, `policy`, `ids`, `left open`, `question`, `answers`, and a record that fails one does not get to the next, so each has one reason *(default)*. `end` and `policy` are about the interview itself: it must have a saved end, with the claim left open that the transcript shows, and no claim can have two moves (Codex's review). After a crash there is no `end.json`, so such an interview fails until R46 lets the person confirm that it is over (Codex's review). Only a first question counts as the question of a move, never a silence prompt, a follow up or a rephrase (Codex's review). A record of another interview is rejected too, so a folder that was renamed must get its name back *(default)*. The gate refuses an interview that is not graded, whose grading is not finished, or whose transcript has another number of turns than when it was graded *(default)*. As planned. For R44: add the checks of the quotes to the steps in `check_structure`; that every claim has its k runs is a check of the interview, like `end`, and `asked_claims` gives the claims. For R46: a `Failure` has the record, and its line; a line that is damaged has no record, and `end` and `policy` have neither, so no regrade mends them.

### R44. Gate: traceability and weight checks (Medium) · items GATE-S3, GATE-S4 · Done in [PR #58](https://github.com/larry94555/ai-interviewer/pull/58)
- Every quote appears verbatim at its offsets in the turn it names, which is one of the record's answer turns; one claim can have quotes from several; a record with an answer but without a valid quote is rejected, whatever its grade; every claim of a move has exactly k runs, except one left open, which has none.
- Level shares add to 100, topic weights add to each level's share, no orphans.
- **Can show:** tests with a shifted quote, a quote that names the wrong one of two answers, a missing run and weights that add to 99 are each rejected with the reason.
- **Built:** in `src/interviewer/gate.py`, as three more checks of `interviewer gate`. `quotes` comes after `answers`, for each record: every grade of an answer needs a quote, as GRADE-2 says, and one wrong quote rejects the record (Codex's review). A quote can only be from what was said before an interruption, which `Turn.said` gives to the grader and the gate (Codex's review). `weights` is about the interview, like `end`: the level shares add to 100, and the points that `topic_weights` gives out add up to the share of each level, where a topic with no subtopics also counts for the levels below it. In the file a topic stands inside its parent, so none can be an orphan; instead, an id that is used twice is a problem *(default)*. `runs` comes last, for each asked claim, with the k of `grading.json`: exactly one valid record of each run. So a claim with a rejected record fails there too, because its grades cannot be combined (Codex's review). `check_structure` is now `check_records`. As planned, except that Not met and Not answered need a quote too. For R45: combine only the claims in `GateResult.claims` that are `complete`, never `GateResult.records` as they are. For R46: `ClaimRecords` has the runs of a claim that are `missing`, so to be graded again, and those that are `surplus`, so there more than once or out of range. A regrade does not mend `weights`.

### R45. Gate: combine, calculate and cross check (Medium) · items GATE-S1 (part 2), GATE-S5, GATE-S6, GATE-S7, GATE-S9 (part 1), STORE-1 (part 3) · Done in [PR #59](https://github.com/larry94555/ai-interviewer/pull/59)
- Majority grade per claim with agreement rate; no majority is flagged for review and counted at the median.
- Calculates topic scores, Mastery and Accuracy (exactly, no random draws); cross checks the grader's stated scores; the gate's numbers are always the ones reported.
- Writes `scores.json` with the scoring snapshot (priors version, calibration version, δ, method) and records every calculation step.
- Log lines: `gate.scores`, `gate.cross_check_diff`.
- **Can show:** `interviewer gate <interview>` writes `scores.json`; running it twice gives identical output; tests cover the no answer and full pool endpoints.
- **Built:** `src/interviewer/final_scores.py`, which `interviewer gate` uses once every check has passed. `combine_runs` gives each claim one grade, with the agreement rate and `needs_review` if no grade has more than half of the runs. Not met and Not answered are two grades there, although both count 0, and of two grades in the middle the lower one counts *(default)*. `final_scores` uses the same code as the live scores, with the interview's own scoring snapshot, and compares the scores as they are shown with those that the grader stated. `scores.json` has the scores as shown and before rounding, and the numbers of every step: the grades of each run, the counts, points and score of each topic, and its prior, its P_t before and after the calibration, and whether it is certain. `graded` names the grading it is from, because a new grading does not change `scores.json` until the gate runs again. If a check fails, or a file that the gate needs is missing or damaged, no scores are saved and those from before are removed *(default)*, except if this version of the app does not know the interview's scoring settings (Codex's review). Stated scores must be from 0 to 100, also when they are read back; if there are none although claims were asked, the gate says so and logs `gate.no_cross_check`, and its scores still count *(default)* (Codex's review). As planned. For R46: write provisional scores there instead, from the claims in `GateResult.claims` that are `complete`, with the failures. For R48: `agreement` and `needs_review` of each claim are there. For R49 and R50: all numbers of the audit files are in `scores.json`, except the reasons, the turns and quotes, which are in `scoring_inputs.jsonl`, and the results of the checks, which are in `GateResult.checks`; `points` add to 100, and AUDIT-1 wants fractions.

### R46. No silent drops and automatic regrade (Medium) · items GATE-S8, GRADE-7 · Done in [PR #60](https://github.com/larry94555/ai-interviewer/pull/60)
- Failed records are listed with the reason; scores are marked **provisional** until they are fixed.
- Records that fail are regraded automatically once, then the gate runs again.
- Added from Codex's review, 2026-12-30: after a crash an interview has no saved end, and the gate cannot tell it from one that still goes on. A command lets the person confirm that it is over, and saves its end with `Interview.finish`, which works out `left_open` from the transcript and refuses an interview that has an end already. Then the scores need not stay provisional (decision row R46).
- Log lines: `gate.failed_record`, `grade.regrade`.
- **Can show:** a test with a bad quote triggers a regrade; if it still fails, `scores.json` is marked provisional and lists the record; an interview without `end.json` passes the gate once the person has confirmed that it is over.
- **Built:** `interviewer gate` runs the checks, has the rejected grades made again by `regrade` in `src/interviewer/grader.py`, and runs the checks again. Only the runs that have no valid record go to Claude, and one more call states the scores anew. `regraded` in `grading.json` keeps it to once for each grading, and the records as they were are kept in a copy, `scoring_inputs-<date>-<time>.jsonl` *(default)*. While it goes on, the grading counts as not finished, so `interviewer grade` can finish one that stopped; until then `scores.json` has provisional scores of the grades so far, with `graded` null and the problem `grading`, and `gate` does not retry (Codex's review). `run_gate` takes the lock of the grader, and `regrade` refuses if a byte of the records changed since the check (Codex's review). Nothing is made again if the interview itself has a problem, the folder was renamed, or the model, the prompts or the content changed since, because all grades of an interview are made in the same way *(default)*. `scores.json` has `provisional` and `problems`, each with its check, line, claim, run and reason; provisional scores leave out the claims that do not have all their runs, and the command then ends with an error *(default)*. If the weights are wrong or a claim has two moves, there are still no scores *(default)*. `interviewer end` shows when the last turn was saved, asks for a yes, and saves the end with the new reason `crash`, whose `time` is when it was confirmed. As planned. For R47: its flags are no `problems`, because those make the scores provisional. For R53: `problems` has the reasons for the report. For R53a: call `run_gate`, `regrade` and `run_gate`, as `_gate` in `cli.py` does; a regrade that stopped needs `grade_interview`, then `run_gate`. For R77: an override must mend a claim without all its runs too.

### R47. Leak check and evasion flag (Simple) · items GRADE-6, GRADE-8 · Done in [PR #61](https://github.com/larry94555/ai-interviewer/pull/61)
- Flags questions (or added information) that contain the claim being tested.
- Flags a pattern of Not answered claims.
- Log lines: `grade.leaks`, `gate.leaks`, `gate.leaks_unusable`, `gate.evasion`.
- **Can show:** tests with a leaking question and an evasive transcript each raise their flag in `scores.json`.
- **Built:** the leak check is one more call at the end of `interviewer grade`, for the whole interview: Claude gets the statements that were asked, also those without an answer (Codex's review), and all that was said until the last of them was over. So it also finds what a reaction gave away before the claim was asked (ASK-4), and a claim that was given away in other words. A leak must be from before the person's last turn about the claim, or before the last silence, and its words must be in that turn of the interviewer; else the app asks again. The gate checks the same of what `grading.json` has, and damage in `leaks` alone does not stop the scores (Codex's review). The grades are saved before the check, so if it fails, the scores can still be final; `interviewer grade` then makes only the check again (Codex's review). `leaks` in `grading.json` has the words; `leaks` in `scores.json` has the claim and the turn, or is null if there is no usable check, as in a grading from before. A regrade does not repeat the check. It has no part in the version of the grader's prompts, because it changes no grade *(default)*. `evasion` in `scores.json` is worked out by the gate from the grades that count: flagged from 3 Not answered claims and a quarter of those asked on *(default)*. In 120 simulated interviews of 30 questions for each profile, that flagged every evasive one and no other; the other profiles never leave a claim unanswered there, so false alarms are not measured. The flags change no score and are no `problems` *(default)*. As planned. How well Claude finds leaks is not measured, because that needs real calls on the laptop. For R53: show both flags in the report, and `leaks` null as not checked. For R54 to R55b: made up leaks could measure the check.

### R48. Grading confidence (Simple) · item ACC-4 · Done in [PR #62](https://github.com/larry94555/ai-interviewer/pull/62)
- Reports agreement between the k gradings and the share of claims with no majority, separately from Accuracy.
- **Can show:** `scores.json` includes grading confidence, and a test with split runs lowers it.
- **Built:** `grading_confidence` in `src/interviewer/final_scores.py`, saved under that name in `scores.json` and printed by `interviewer gate`: `agreement` is the average over the claims of the share of the runs that gave the grade that counts, and `no_majority` is the share of the claims that need a review. Not met and Not answered are two grades there, as in R45. Only claims that the grader graded more than once count *(default)*: if the person said nothing, the app writes the same grade for each run, which would make an evasive interview look surely graded. `by_grader` of each claim in `scores.json` tells the two apart. If there are no such claims, both are null, and `gate` says that it is not known. It changes no score and makes none provisional, and claims left out of provisional scores are not in it. As planned. Runs that agree can still all be wrong; that is measured with Tier 1 (R55). For R53: `grading_confidence` is ready for the report.

## Milestone 10: Audit files and report

The audit makes every number checkable by hand in a spreadsheet. The automated spreadsheet check (T-5) is part of R49 and R50.

**Milestone test:** Larry ends a typed interview and the results appear on their own: report, transcript and audit files, and the spreadsheet formulas reproduce both scores.

### R49. Mastery audit file (Medium) · items AUDIT-1, AUDIT-4 (part 1), GATE-S9 (part 2) · Done in [PR #63](https://github.com/larry94555/ai-interviewer/pull/63)
- `audit_claims.csv`, one row per claim: asked, grade, question turn, answer turns (several, or none) and a concise reason (grader runs, turns and quotes). A claim left open is shown as not asked, with that reason.
- `audit_mastery.csv`, one row per topic: weight and its reason, pool size, asked, sum of grades, score (or 0 and "not reached") and its reason.
- A test recomputes each topic's asked and sum with COUNTIFS and SUMIFS over the claims file, and 100 × SUMPRODUCT(weight, score), and matches `scores.json` exactly.
- **Can show:** Larry opens the files in a spreadsheet, types the formulas, and gets the reported Mastery (T-5, T-6).
- **Built:** `src/interviewer/audit.py`, which `interviewer gate` uses whenever it saves `scores.json`, also for provisional scores. `audit_files` only writes out the numbers of `scores.json`, with reasons, and works out no score itself. `grade` in `audit_claims.csv` is the number that the grade counts, for SUMIFS, and its name is in the reason *(default)*. The reason has the grade of each run, the turns, and the quotes of the runs that gave the grade that counts, each once and shortened after 200 characters *(default)*. The turns in one cell are separated by semicolons, because a spreadsheet can take `2,4` for a number. A claim that was asked but has no usable grade has asked = 0 and says so, as provisional scores leave it out *(default)*. A weight's reason is a sum that can be worked out again, such as `20 (share of level 2) × 1/4 (importance of A) × 1/6 (subtopics of A)`. The files start with a byte order mark, without which Excel misreads letters such as é. `scores.json` marks the two files as complete: it is removed before they change and written after both, so audit files without it are not to be used, such as after `gate` was interrupted (Codex's review). If one cannot be written, such as because Excel has it open, there is no `scores.json` either, and `gate` says to close the file and run it again *(default)*. The formula in the README also keeps 100 for full mastery, as SCORE-5 does (Codex's review). Log line: `audit.written`. As planned. Checked with LibreOffice, not yet with Excel. The entry of R52 now names `audit_claims.csv`, which is the file with the turns. For R50: add the two files to `audit_files` and `AUDIT_FILES`; `gate` then saves and removes them too, but `audit_checks.csv` is also needed when there are no scores. For R53: the README has the formulas.

### R50. Accuracy and checks audit files (Simple) · items AUDIT-2, AUDIT-3, AUDIT-4 (part 2) · Done in [PR #64](https://github.com/larry94555/ai-interviewer/pull/64)
- `audit_accuracy.csv`: a first row naming the method, and the interview's scoring snapshot, then one row per reached topic with its weight, pool size, the three grade counts (Not met, Partially met, Met), the three prior parameters, δ, raw P_t and calibrated P_t.
- `audit_checks.csv`: the gate's validation results.
- A test recomputes Accuracy as 100 × SUMPRODUCT(weight, calibrated P_t) / SUM(weight) from the file.
- **Can show:** that formula in a spreadsheet gives the reported Accuracy.
- **Built:** in `src/interviewer/audit.py`, written by `interviewer gate` with the files of R49. `audit_accuracy.csv` only writes out numbers of `scores.json`. Its first row has the method, scoring rule, priors, calibration and δ in one cell and no numbers, so that a formula can take whole columns *(default)*. Beyond the planned columns, it has a reason for the weight, the grades (each asked claim with its grade), the priors and the chance (AUDIT-4), and `certain`, which the formula needs for the test for 100.00 (ACC-1). The README has that formula, which also gives 0 if nothing was asked. `audit_checks.csv` has a row for each check, with what it looks at and how many passed and failed, and below it one for each problem, with its line, claim and run *(default)*. It is the only audit file if there can be no scores. If `gate` could not even make its checks, such as because a file is missing or damaged, it has only the check `ready` with the reason (Codex's review). Text that a spreadsheet would take for a formula starts with an apostrophe in all audit files, and a problem with the runs of a claim names the claim (Codex's review). It is written before the others. The scores that Claude stated are not in it, but in `scores.json`, and in the report with R53. Log line: `audit.written`, also for the checks alone. As planned, but with its tests it is longer than a Simple PR. Checked with LibreOffice, not yet with Excel. For R53: the README has the formulas of both scores.

### R51. Audit verify command (Medium) · item AUDIT-5 · Done in [PR #65](https://github.com/larry94555/ai-interviewer/pull/65)
- `interviewer audit verify <interview>` recomputes every topic score and each P_t from the stored inputs and the interview's scoring snapshot, with the pinned library versions, and reports any difference.
- **Can show:** `interviewer audit verify` on a finished interview reports "identical", also after the priors are refit (a test refits, then replays an old interview).
- **Built:** `src/interviewer/verify.py`. It works out `scores.json` again with the code of `interviewer gate` and compares every number, to the last digit *(default)*, with the place, the saved value and the new one for each difference; then the command ends with an error. Only Python's own arithmetic takes part in the scores, so instead of library versions `scores.json` has the `runtime`: the Python, system and processor type. The last digits are only sure to be the same with the same one, so another, or none in a file from before, is reported apart from the differences, which still count (Codex's review). The test of the refit adds the fitted priors to a copy of the app as its next version, and that copy verifies the old interview. Because it uses the app's own code, it finds changed files, settings or calculations, but not a mistake that was always there; the spreadsheet formulas are the independent check. The app's version, the wording of problems and the audit files are not compared *(default)*. Provisional scores can be identical too, and it says that they are provisional. If the interview was graded again after `gate`, it says to run `gate` first. It changes no file of the interview and does not call Claude. For this, `gate.py` has `check_interview` and `add_scores`, which save nothing. Log line: `audit.verify`. As planned. For R53a: `gate` must run after every new grading, or `audit verify` refuses.

### R52. Transcript page (Simple) · item STORE-3 · Done in [PR #66](https://github.com/larry94555/ai-interviewer/pull/66)
- `transcript.html` beside the CSV files: the full conversation with one numbered turn per question or answer, interruptions marked.
- **Can show:** the turn numbers in `transcript.html` match the question and answer turns named in `audit_claims.csv`.
- **Built:** `src/interviewer/transcript_page.py`, with which `interviewer gate` writes `transcript.html` after the audit files and before `scores.json`. Each turn has its number from `transcript.jsonl`, the time since the first turn and its kind, such as a follow up, and a question that the policy chose names its claim. A silence that was waited out is a turn too, because it has a number. An interrupted turn shows what was said by then and the mark `Interrupted here`; the rest is only in `transcript.jsonl` *(default)*. If there can be no scores, the page is still written, but not if the gate could not make its checks *(default)*. The page has no grades *(default)*. Log line: `transcript.written`. As planned, but with its tests it is a little longer than a Simple PR. For R53: each turn has an anchor, such as `transcript.html#turn-5`, for links from the report. For R53a: `gate` writes the page, so the pipeline needs no step for it.

### R53. Report (Medium) · item STORE-4 · Done in [PR #67](https://github.com/larry94555/ai-interviewer/pull/67)
- `report.md`: both scores, each topic's score and confidence (asked out of its pool, or not reached), grading confidence, the share of topic weight reached, the spreadsheet formulas, the gate's results beside Claude's stated scores, provisional status and the evasion flag.
- Results appear in the browser when the interview ends.
- Log lines: `report.written`.
- **Can show:** after a typed interview, the report opens in the browser within 3 minutes of the end (T-17).
- **Built:** `src/interviewer/report.py`, with which `interviewer gate` writes `report.md` as the last file, after `scores.json`, and removes it first: the page takes it as the sign that the results are complete (Codex's review). It only shows numbers of `scores.json`. Beyond the plan, it names the claims that the interviewer gave away, those without a majority and the one left open, and links each leak to its turn in `transcript.html` *(default)*. If there can be no scores, it says why, but only if the gate could make its checks *(default)*. The app has a new page **Results** (`web/results.ts`, `src/interviewer/results.py`), which shows `report.md` of any interview, so there is one text for both. It has a small reader for just the Markdown that the report uses, instead of a new dependency *(default)*. Text from the content or from Claude is escaped, and shown only as text. A report never stays under the name of another interview, also if that one's report cannot be read (Codex's review). After an interview the page looks for the report every 3 seconds and opens it by itself, unless the user has gone to another page *(default)*. Until R53a, `interviewer grade` and `interviewer gate` must still be run by hand, and the page Results shows both commands; so the 3 minutes of T-17 are not measured yet. For R53a: the `note` at the end of an interview has the name of its folder in `interview`, and the page already waits for the report, so the pipeline only has to run and to say how far it is; the text of `waiting` in `web/results.ts` is then to be replaced.

### R53a. End of interview pipeline (Medium) · items GRADE-7 (partial), GATE-S8 (partial), STORE-4 (partial) · Done in [PR #68](https://github.com/larry94555/ai-interviewer/pull/68)
- Added from Codex's review, 2026-12-14.
- When an interview ends, the app runs final grading, the gate, automatic regrade and the gate again, then writes the audit files, transcript and report, with no manual commands.
- A failure at any step leaves the interview in a named state (for example "grading failed" or "scores provisional") that the browser shows, with a resume command.
- Log lines: `pipeline.step`, `pipeline.done`, `pipeline.failed`.
- **Can show:** Larry ends a typed interview and the results appear on their own; with a grader failure forced in a test, the browser shows the provisional state and resuming finishes it.
- **Built:** `src/interviewer/pipeline.py`. The controller starts it once the end of an interview is saved, and it calls `grade_interview`, `run_gate`, `regrade` and `run_gate`, as the commands `grade` and `gate` do, which stay. It runs in a thread with an event loop of its own, because the grader waits for locks and writes files in its loop, which would hold up another interview. One interview is graded at a time, each as a run of its own for the caps, and the others wait *(default)*. An interview that ended because the page was closed is graded too *(default)*. The state comes from the files of the interview, so it is right after a restart and after the commands: `not over`, `not graded`, `grading failed`, `scoring failed`, `no scores`, `provisional`, `rejected`, `leaks unchecked` or `done`, and while it runs `waiting`, `grading`, `scoring` or `regrading`. Why the last try failed is only kept until the app stops *(default)*. The resume command is a button on the page Results, which also grades older interviews; it calls `POST /api/interviews/<name>/grading` and does only what is missing. The app never resumes by itself, because that uses the plan *(default)*. An interview without a saved end is not graded until `interviewer end` confirms that it is over. If the last thing said could not be saved, `end.json` has `incomplete`, the state is `incomplete`, and it is only graded once the person asks for it; the report names it (Codex's review). If rejected grades are not made again, the state is `rejected`: the page says why and how to start a new grading, and has no button to retry (Codex's review). A report is only shown if it is of the grades and scores that are there now (Codex's review). The page opens the results once the pipeline is done or has failed, not at the first provisional report. Windows refuses to replace a file that is being read, so results are read, replaced and removed with a few tries within a second (found by `check.bat` on the laptop). As planned. For R56: `seconds` in `pipeline.done` is the time to results for T-17, which is not measured yet. For R77: an override must run the gate again, and `saved_state` in `src/interviewer/results.py` then has the new state.

## Milestone 11: Tier 1 answers and M1 exit

Realistic answers with known outcomes test the real grader and the whole scoring path, and the M1 exit is checked as far as it needs no typed interview: that one is R69a, on a topic that Larry wants to learn (Larry, 2027-01-01).

**Milestone test:** a Tier 1 run and the model role check complete on this project's repository, and `planning/m1-results.md` records the M1 exit.

### R54. Tier 1 controlled answerer (Medium) · item EVAL-2 (part 1) · Done in [PR #69](https://github.com/larry94555/ai-interviewer/pull/69)
- An LLM answerer given the claim table answers each claim correctly, partly, with "I don't know" or a plausible misconception, per an assigned profile.
- A check pass verifies each answer matches its assigned outcome; mismatches are regenerated or dropped and counted.
- Log lines: `tier1.answer`, `tier1.check_failed`.
- **Can show:** a run on a small tree prints each generated answer with its assigned outcome and the check result.
- **Built:** `src/interviewer/tier1.py`, with the command `interviewer harness answers <workspace> --profile <kind>`. What the candidate knows comes from the simulator of Tier 0. The interviewer asks its real question about each claim, Claude answers as assigned, and the check, in a conversation of its own that is not told the assignment, says what the answer reads as: up to 3 tries, then the claim is dropped *(default)*. It also refuses a question that gives the answer away or does not test the claim, and another one is asked; an answer that only repeats the question shows no knowledge, as for the grader (Codex's review). The check has the model of `tier1_answerer` and not the grader's, which else would choose the answers that it is tested on *(default)*. A claim that is Not met gets "I don't know" or a misconception at random, and always a misconception for `misconception_prone` *(default)*. A claim that an evasive candidate would skip gets "I don't know", so its right grade is Not met, where Tier 0 has Not answered; both count 0 *(default)*. `evaded` marks these claims, because "I don't know" only stands in for silence (Codex's review). 10 random claims by default, to limit the use of the plan. As planned. Not tried with the real Claude yet: how many answers are dropped is seen in the manual test. For R55: `open_answerer` and `assign` give the answers, but nothing is saved yet, and the claims are done one after the other, which is slow for a whole tree; several answerers can work side by side. The right grade to compare with follows from `kind`, not from `truth`; for the score if nothing were skipped (EVAL-3), the claims with `evaded` need another answer, by their `truth`.

### R55. Tier 1 complete graded reference (Medium) · item EVAL-2 (part 2) · Done in [PR #70](https://github.com/larry94555/ai-interviewer/pull/70)
- Every claim in a tree is answered by the answerer and graded once by the real grader, giving the complete graded reference that M\* needs.
- **Can show:** a reference file for a small tree, with every claim's assigned outcome and its real grade side by side.
- **Built:** `src/interviewer/reference.py`, with the command `interviewer harness reference <workspace> --profile <kind>`. It makes the answers with R54, and `grade_answers` of `src/interviewer/grader.py`, which `interviewer grade` uses too, grades each one once. `tier1/<kind>-<seed>.json` in the workspace has for each claim the truth, the kind of answer, the right grade and the real grade, with the question, the answer and the quotes, and names the tree, the models and the versions of the prompts. Each claim is saved at once, and a later run does those without a grade, dropped ones included; `--claims` does only some *(default)*. A file that was made with something else is refused and never replaced, because it cost many calls *(default)*. Up to 3 groups of 10 claims work side by side, each in sessions of its own *(default)*. The command prints which grades each kind of answer got and the share that is right, which Tier 0 assumes to be 9 in 10. Log lines: `tier1.grade`, `tier1.reference.start`, `tier1.reference.end`. Not tried with the real Claude yet. For R55a: a claim that was dropped in every run has no grade, so `complete` is then false; `if_answered` has the skipped claims once more, answered as the candidate would if they did not skip them, for the score if nothing were skipped (EVAL-3). For a skipped claim that is not in it, that answer is "I don't know" too, so its grade in `entries` counts. These extra answers are counted apart, and a saved file that contradicts itself is refused (Codex's review).

### R55a. Tier 1 interviews and metrics (Medium) · item EVAL-3 (Tier 1) · Done in [PR #71](https://github.com/larry94555/ai-interviewer/pull/71)
- Added from Codex's review, 2026-12-14.
- Full interviews with the answerer as the candidate through the real interviewer, grader and gate; M\* and M_true for each run; per profile metrics added to the harness report.
- **Can show:** the harness report gains Tier 1 rows: bias and error per profile against T-2.
- **Built:** `src/interviewer/tier1_interview.py`, with the command `interviewer harness interview <workspace> --profile <kind>`, one interview at a time. The candidate takes the place of the page: `LiveInterview` of `src/interviewer/controller.py` runs as in the app, and so does the grading, which is now `grade_and_score` in `src/interviewer/pipeline.py`. The interview ends after 25 claims and not after 30 minutes, because Claude answers faster than a person types *(default)*. After a follow up, all answers about the claim are checked together, as the grader grades them; an answer that passes no check in 3 tries is given all the same, and named *(default)*. For M\*, only the claims that were not asked in the topics that were reached are answered for the reference of R55, and the right grade stands in for a claim that is dropped there *(default)*; both kinds are named in the result, as is a question that was not fair, and an interview with any of these is listed apart and not judged against a target (Codex's review). It is measured by the same code as Tier 0, `measure` in `src/interviewer/harness.py`. All interviews of the same content, models, prompts, policy, settings of the scores and number of questions are averaged for each profile, in the console and in a part of `harness/report.html` that `harness run` keeps. Files: `tier1/interviews` in the workspace. Log lines: `tier1.interview.start`, `tier1.interview.end`, `tier1.interview.measured`. Not tried with the real Claude yet. For R55b: the models are part of what a result was made with, so results of two models are never mixed. For R56: how many interviews are fully checked is not known yet; a bias over a few interviews is mostly luck, and each interview takes several hundred calls.

### R55b. Model role check (Simple) · item MODEL-4 (partial) · Done in [PR #72](https://github.com/larry94555/ai-interviewer/pull/72)
- Added from Codex's review, 2026-12-14.
- Runs the Tier 1 reference with the configured grader and interviewer models and with the next stronger allowed model, on the same answers, and reports agreement with the known outcomes and the usage of each.
- For the topic modeler, reports the shape check pass rate and retries per model on this project's repository.
- A role moves up only when the cheaper model falls short; the result becomes the role's built-in default, with a dated note.
- **Can show:** a table per role: model, agreement or pass rate, usage, and the model chosen.
- **Built:** `src/interviewer/role_check.py`, with the command `interviewer harness models <workspace>`. The grader and the interviewer grade the same answers, with their own model and with `ModelConfig.next_stronger`: the newest allowed model of the same family, or else of the next one *(default)*. The interviewer must grade at once, without a follow up, and what it asks next is not judged *(default)*. The topic modeler builds a whole tree with each model in a copy of the workspace. The answers are not those of the reference (R55), which needs a working grader and interviewer: `src/interviewer/role_answers.py` makes them with R54, with questions from the strongest allowed model, saves them in `tier1/models-<seed>.json` and counts those that cannot be used (Codex's review). A role gets the cheaper model with 90% right grades, which Tier 0 assumes of the grader, or with 75% of the topic modeler's answers through the shape checks, because one that fails them costs only another call *(default)*. If neither has that, the check says that it is not settled and chooses none; so it does with fewer than 20 usable answers, or less than 80% of those asked for *(default)*. A saved file that contradicts itself is refused (Codex's review). 30 random claims by default. An answer that is never usable counts as wrong instead of stopping the check, for which `UnusableAnswer` now tells it apart from other errors. `chunk_summarizer` and `tier1_answerer` are not checked, as planned. It also brings the tokens of the failed call along (Codex's review). Log lines: `tier1.models.start`, `tier1.models.end`, which name the tree, the seed, the sample and the configured models. **Result:** Larry's run of 2027-01-01 on this repository, recorded with R56 in `planning/m1-results.md`, changed no default. The topic modeler's is not confirmed, as no model was good enough; R72c checks it again.

### R56. M1 exit run (Simple) · Done in [PR #80](https://github.com/larry94555/ai-interviewer/pull/80)
- Records the tables of the model role check (R55b), and changes the default model of a role that falls short, if the check chose another. Where it is not settled, that is recorded as a gap and not as a confirmed default.
- A Tier 1 interview with the real Claude on this project's repository; its results are recorded in `planning/m1-results.md` against the 7.1 targets, or the gaps named.
- The typed 30 minute interview by Larry moved to R69a (Larry, 2027-01-01). Its criteria stay open in `planning/m1-results.md`.
- **Can show:** `planning/m1-results.md` shows the M1 exit criteria, each pass, fail, a named gap or open until R69a.
- **Built:** the measuring is built in [PR #73](https://github.com/larry94555/ai-interviewer/pull/73), the results came later ([PR #74](https://github.com/larry94555/ai-interviewer/pull/74) and [PR #78](https://github.com/larry94555/ai-interviewer/pull/78) were merged before Larry's runs were done). `interviewer measure interview` (`src/interviewer/measure.py`) prints what a finished interview shows about each exit criterion, as a table for `planning/m1-results.md`: both scores, the files, the scores worked out again from the grades, the numbers of the audit files added up, the answers in 30 minutes (T-15) and the time to the results (T-17). Silences are shown but do not count as answers, a retry by the user does not count for T-17 (`pipeline.done` and `pipeline.failed` now have `automatic`), and the formulas themselves (T-5) are tried in a spreadsheet by hand (Codex's review). `interviewer harness interview` now also prints what T-2 covers and the bands of T-3 (Codex's review). T-15 is only judged if the interview ran its full 30 minutes *(default)*. Log line: `measure.interview`. **Results** (Larry's runs of 2027-01-01, in `planning/m1-results.md`): no default model changes. The interviewer and the grader have exactly the 90% that they need; the topic modeler is a gap, as neither model reached 75%. One Tier 1 interview ran from end to end with a Mastery Score 4.46 above M\*, but it was not fully checked, so T-2 and T-3 are named gaps. Claude as the candidate is often fully correct where it should be partly correct, and some questions are not fair: R72c checks the topic modeler again, R72a then works on both, and R72b measures T-2 and T-3 (Codex's review).

## Milestone 12: Voice interview

Voice in the real app, built on the measurements from R24 and R25: speech in and out, turn detection, barge in, spoken controls and speculative questions, ending with the latency targets measured.

**Milestone test:** Larry does a full spoken interview: transcription, natural voice, barge in, spoken controls and speculative questions together, followed by the latency report and the end to end usage recheck.

### R57. Streaming speech to text (Medium) · items VOICE-3, VOICE-8 (part 1), PLAT-1 (part 2) · Done in [PR #75](https://github.com/larry94555/ai-interviewer/pull/75)
- faster-whisper in the size chosen in R24, int8 on CPU, transcribing short chunks while the person speaks, with the topic tree's key terms as the prompt; fallbacks as listed in VOICE-3.
- Model loaded once and kept warm.
- The speech process switches off Windows' power saving for itself: with the browser busy it was 3 to 4 times slower without that (R24a).
- Limits how long Whisper may work on one stretch of speech: in R25 one took 4 s.
- Log lines: `stt.load`, `stt.partial`, `stt.final`.
- **Can show:** a recorded answer streamed through the service gives partial text while "speaking" and a final text at the end; tests use the WAV fixtures.
- **Built:** `src/interviewer/speech.py`, with the command `interviewer transcribe <recording>`, which takes in a WAV file as fast as it was spoken. `load_speech` loads Whisper `base.en` once, without the network if it was downloaded before, and uses it once so that it is warm. Each answer is a `Transcription`: `feed` takes the sound, the whole text so far is made again after each second of new sound, and `finish` gives the final text. After 12 s without a cut, the sound is cut at the quietest place in the second half of them, and the text before it stays, so the work does not grow with the answer *(default)*. The work on one stretch is kept short by one second try instead of five when the text looks wrong, and by a limit of 8 tokens a second, about twice as many as speech has *(default)*; a text that reaches it is marked as not complete and logs `stt.capped` (Codex's review); there is no limit in seconds on it, because Whisper cannot be stopped in a thread. `finish` waits at most 3 s for each 12 s of sound that is left; after that it gives the last partial text, marked as not complete *(default)*. What Whisper still does then is finished in the background, one stretch at a time, and thrown away. A later answer that must wait for it logs `stt.waiting`, within its own limit. A command shows its result first, but the program only ends once Whisper is done, because Python crashes otherwise (Codex's review). A process of its own could be stopped at once, at the price of loading Whisper again; the log lines show if that is ever needed. Log lines besides the planned ones: `stt.given_up`, `stt.late`, `stt.waiting`. The key terms are the titles of the topics and the names from the code in the claims, up to 600 characters. Whisper runs in a thread of the app and not in a process of its own, as in the prototype, so full speed is for the whole app *(default)*. No fallback of VOICE-3 is built, because `base.en` was good enough in R24 and R25; one would take the place of the function that `load_speech` returns. The recording in the tests is of the Kokoro voice. Tried with the real Whisper in Claude's container only: about 0.4 to 0.9 s for each partial text, and a right final text. For R58: noise without speech can still give a word such as "you", so only speech should be fed. For R59: `interviewer serve` does not load Whisper yet; the page must show when `Heard.complete` is false, because some of the answer can then be missing.

### R58. Turn detection and pause controls (Medium) · items VOICE-1, VOICE-2 (part 1) · Done in [PR #76](https://github.com/larry94555/ai-interviewer/pull/76)
- Silero VAD on CPU with a tunable silence threshold, so thinking pauses do not end a turn.
- Hold to keep talking; a key ends the turn at once.
- Log lines: `vad.speech_start`, `vad.turn_end`.
- **Can show:** a fixture with a 2 s thinking pause stays one turn; the end key ends a turn at once.
- **Built:** `src/interviewer/turns.py`. `load_vad` loads Silero VAD, the copy that comes with faster-whisper, so there is nothing to download. Each answer is a `SpokenTurn`: `feed` takes the sound and gives back the part for Whisper, `hold` keeps the turn open, `end` ends it at once, and `over` tells that it ended. Sound after the end, in the same piece, is in `rest`, and the next turn begins with it (Codex's review). A silence of 2.5 s ends it, from the new setting `turn_pause_ms`. **This value is only for trying it on recordings: Larry decides the real default in R59** (Codex's review). With the 0.7 s of the prototype a 2 s thinking pause would end the turn; with 2.5 s, T-11 and T-12 (median 1.5 s and 2.0 s after the last word) cannot be met unless the person ends the turn with the key. Both targets stay. After a hold, the wait starts anew *(default)*. Of each silence only the first 0.3 s and the last 0.2 s go to Whisper *(default)*. `interviewer transcribe` now splits a recording into answers, and `--pause-ms`, `--hold` and `--end-at` stand in for the setting and the keys. The prototype uses the same `load_vad`. Log lines besides the planned ones: `vad.load`; `vad.turn_end` has the reason and the longest pause. The test recording with the 2 s pause is made from that of R57. For R59: the keys themselves; and a noise can begin a turn in which Whisper finds no words, which is then no answer. For R61: a higher threshold while the interviewer speaks. For R63 and R65: work that starts during the 2.5 s, such as the final text and the next question, makes the reply faster after that silence, but cannot shorten the silence itself.

### R59. Microphone in the browser and correctable transcript (Medium) · items UI-3, VOICE-5 (part 1), VOICE-2 (part 2) · Done in [PR #82](https://github.com/larry94555/ai-interviewer/pull/82)
- Always open microphone with browser echo cancellation, streaming audio over the WebSocket.
- The transcription appears in the chat as text and can be corrected before sending.
- The keys of VOICE-2: one to hold to keep talking, one that ends the answer at once (R58 has what they do).
- The default of `turn_pause_ms`, which Larry decided after the PR was merged: it stays 2.5 s (see the decisions table).
- **Can show:** Larry speaks an answer, sees it typed into the chat, fixes a word and sends it.
- **Built:** `src/interviewer/microphone.py` for the app, `web/microphone.ts` and `web/voice.ts` for the page. A button turns the microphone on, and it stays on until the button or the end of the interview. The browser cancels echo and sends 64 ms pieces at 16000 Hz as `audio` messages. Whisper and Silero VAD are loaded at the first use, not when the app starts, and then kept *(default)*. What is heard shows on a line above the box, and goes to the end of the text in the box when the answer is over, so nothing that the user typed is ever replaced *(default)*. Keys *(default)*: Ctrl held keeps the answer open, Esc ends it, Enter ends it and sends it once the final text is there. **Send what I say as soon as I stop** is a box to tick, off by default, because UI-3 wants the correction first; without it, the time to correct would count for T-11 and T-12. It sends nothing of which words can be missing, nothing if the box had text before, and nothing that began before the question was complete. Speaking and holding count as typing, so no silence prompt comes. `turn_pause_ms` is read each time the microphone is turned on, so that values can be compared within one interview. If Whisper fails, the last partial text is used, marked as not complete. Any other failure of the speech models only turns the microphone off, and the interview goes on by typing (Codex's review). An answer that goes on while its first part is still made into text is sent as a whole (Codex's review). Log lines: `mic.on`, `mic.off`, `mic.failed`, `mic.text_failed`, `mic.wrong_rate`. Tried in Claude's container with a recording in place of the microphone, in Chromium with the real Whisper and VAD; not on Windows or with a voice. For R60: the browser cancels the echo of sound that it plays itself. For R61: what is said while Claude speaks is heard already, but stops nothing. For R65: whether T-11 and T-12 are measured with the box ticked.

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

### R65a. End to end usage recheck (Simple) · item GATE-2 (part 2)
- Added from Codex's review, 2026-12-14.
- Measures the plan usage of a real spoken interview from topic build to final results, including speculative questions, retries and k = 3 final grading, and compares it with R7. The interviewer's turn can hold up to 20,000 characters of the content instead of the 4,000 that R7 measured (R38), and a question can take up to 3 calls with its follow ups (R39).
- **Can show:** `planning/gates.md` gains the end to end usage and says whether it still fits the plan within the caps (T-19).

## Milestone 13: More content formats

The routine part of ingest: each format is normalized into Markdown or a timestamped transcript with anchors, and then goes through the topic modeler unchanged.

**Milestone test:** one session ingests a PDF, a Word file, slides, an HTML file, a web site, an audio file and a video, and each produces a usable tree. Larry does a typed interview on one that he wants to learn (R69a).

### R66. PDF and Word (Medium) · item INGEST-4 (part 1)
- MarkItDown converts each to Markdown with page anchors that source pointers can use.
- **Can show:** ingesting a PDF and a Word file produces Markdown with page anchors and a usable topic tree for each (T-20).

### R66a. Slides and HTML files (Simple) · item INGEST-4 (part 2)
- Added from Codex's review, 2026-12-14.
- MarkItDown converts slide decks with slide anchors and saved HTML pages with heading anchors.
- **Can show:** ingesting a slide deck and an HTML file produces anchored Markdown and a usable topic tree for each (T-20).

### R67. Layout heavy PDFs (Simple) · item INGEST-4 (part 3)
- Docling for PDFs where MarkItDown loses the layout (tables, columns), chosen automatically by a simple check or by a flag.
- **Can show:** a two column PDF with tables converts with its tables intact, and its tree builds within 10 minutes for 100 pages (T-16).

### R68. Web site ingest (Medium) · item INGEST-5
- Fetches and converts pages to Markdown, one file per page; crawl depth as a setting (same site, depth 1, at most 50 pages by default).
- Log lines: `ingest.page`.
- **Can show:** ingesting a documentation site produces one Markdown file per page and a usable tree (T-20).

### R69. Audio and video ingest (Medium) · item INGEST-6
- `ffmpeg` (bundled through `imageio-ffmpeg` *(default)*) extracts the audio; the same Whisper model transcribes it into a timestamped transcript.
- Source pointers are timestamps.
- **Can show:** ingesting an audio recording and, separately, a video produces a timestamped transcript and a tree whose claims point at times in each (T-20).

### R69a. Typed interview on a real topic (Simple)
- Split off from R56 on 2027-01-01, as Larry asked: he does the typed interview on something that he wants to learn, and not on this project's own code.
- Larry does a typed 30 minute interview; `interviewer measure interview` and the formulas in a spreadsheet give the results, recorded in `planning/m1-results.md`: both scores, the files, exchanges in 30 minutes (T-15), time to results (T-17) and the audit files in a spreadsheet (T-5).
- It can be done earlier, as soon as Larry names a topic in a format that the app reads: code, Markdown and text files today, and the other formats with this milestone.
- **Can show:** `planning/m1-results.md` shows each criterion of the typed interview as pass or fail.

## Milestone 14: Comparisons

The M4 comparisons on the harness: first Tier 1 runs that can count as evidence (built in the order R72c, R72a, R72b, so that no costly run is made before what it depends on is settled), the remaining policy and Accuracy methods, then a report that confirms or replaces each default on evidence.

**Milestone test:** `interviewer harness compare` followed by the report gives a recommendation for every default.

### R70. Pure breadth policy (Simple) · item FLOW-7
- A selectable pure breadth policy for comparison.
- **Can show:** a harness run with `--policy breadth` shows breadth first moves in the policy log.

### R71. 10 sample consistency baseline (Medium) · item ACC-6
- The Goal's hypothesis as a per topic method: jackknife over each topic's asked claims with finite population correction for its pool size; topics with fewer than 2 asked claims are reported as "too few answers".
- **Can show:** the harness reports this method's per topic reliability beside the Dirichlet based P_t.

### R72. Bootstrap Accuracy (Simple) · item ACC-7
- Bootstrap over each topic's asked answers as a third per topic method, with the same rule for fewer than 2 answers.
- **Can show:** the harness reports the bootstrap method's per topic reliability beside the other two.

### R72c. Topic modeler checked again (Simple) · item MODEL-4
- Added from Codex's review of PR #80, 2027-01-01. In R56 neither model reached 75% usable answers, so the default is not confirmed.
- Built before R72a and R72b: with another model or prompt the topic tree changes, and Tier 1 runs on the old tree would have to be made again.
- Logs why an answer is unusable, corrects the prompt or the check where that is the cause, and runs `interviewer harness models --role topic_modeler` again.
- **Can show:** a model with at least 75% usable answers is the confirmed default, or Larry has accepted the gap, recorded as a decision.

### R72a. Fully checked Tier 1 interviews (Medium) · items EVAL-2, ASK-1
- Added from Codex's review of PR #80, 2027-01-01. Needed before R72b, R73 and R75, which use Tier 1 runs as evidence: in the first run (R56) 7 of 25 answers did not pass the check and 5 of 25 questions were not fair, so it does not count.
- The candidate's partly correct answers are partly correct: in that run Claude mostly gave fully correct ones.
- The interviewer's questions test their claim and do not give it away. This is the interviewer of the app, so real interviews get better questions too.
- If this changes the prompt or the model of the interviewer, `interviewer harness models --role interviewer` must show at least 90% right grades again, before R72b.
- **Can show:** `interviewer harness interview` on this project's repository gives a fully checked interview, and the share of failed answers and unfair questions stands beside that of R56.

### R72b. Tier 1 targets measured again (Simple) · item EVAL-3
- Added from Codex's review of PR #80, 2027-01-01. Needed before R73.
- Runs enough fully checked interviews to judge T-2, for every one of the 7 profiles, and T-3, with at least 100 topics in each band; results in `planning/m1-results.md`. What is missed is fixed or named before the comparisons start.
- Starts only when R72c and R72a are done. The topic tree, models, prompts, policy and score settings are then fixed and recorded with the results. If one of them changes later, the results no longer count until the runs are made again.
- **Before this starts, Larry decides how many interviews are run.** The one of R56 took about 450 Claude calls and reached 7 topics, so one for each profile is about 3,000 calls, and T-3 needs many more.
- **Can show:** `planning/m1-results.md` shows T-2 and T-3 each as pass or fail, or as a gap that Larry accepted.

### R73. Comparison runner and configurations (Medium) · item EVAL-7 (part 1)
- Needs R72a and R72b: only fully checked Tier 1 runs count.
- Runs the comparisons with enough Tier 0 runs (10,000 per configuration by default) and at least 30 Tier 1 runs per content (EVAL-7), within the usage caps: policy, per topic Accuracy method and level share settings, each as a named configuration.
- The proposal's "unasked claims: model estimate against zero" experiment is not run: Larry's scoring rule settled it, and the old model is not reintroduced.
- **Can show:** `interviewer harness compare` runs every configuration and writes one results file per configuration.

### R73a. Comparison report (Simple) · item EVAL-7 (part 2)
- Added from Codex's review, 2026-12-14.
- A report with per topic reliability for each Accuracy method, bias and error for each policy and level share setting, and a recommendation per default.
- **Can show:** the comparison report, with each default marked confirmed or replaced and the evidence for it.

### R74. Provisional grading effect (Medium) · item EVAL-7 (part 3)
- Measures how often the policy move on provisional grades differs from the move on final grades, and its effect on error and Accuracy against a run that waited for final grades.
- **Can show:** the report shows the decision change rate and the Accuracy difference against T-4, and whether background grading (ASK-8) is needed.

### R75. Prior refit (Simple) · item SCORE-10 (part 2)
- Refits the priors with Tier 1 and comparison runs as a new version; held out metrics before and after; finished interviews keep the version in their scoring snapshot.
- **Can show:** the harness report shows the refit priors' bias and error beside the earlier ones.

## Milestone 15: Validation and release

The M5 validation: Larry reviews interviews and overrides grades when he chooses, runs the fuller assessment, self tests and repeat tests, and gets a time estimate. The milestone ends with the quality targets measured and the terms re-checked before release.

**Milestone test:** Larry reviews a finished interview, overrides a grade and sees the scores rerun, sees the time estimate before and during an interview, and `planning/m5-results.md` shows every target with the terms re-check.

### R76. Review page (Medium) · item REVIEW-1
- The transcript with provisional and final grades, evidence quotes inline, interruptions and overrides.
- **Can show:** Larry opens a finished interview and sees each answer with its grades and the quoted evidence.

### R77. Grade override and gate rerun (Medium) · item REVIEW-2
- Larry overrides any grade on the review page; the gate reruns and the scores and audit files update; overrides are saved as calibration data.
- Log lines: `review.override`.
- **Can show:** overriding one grade changes Mastery in `scores.json` and in the audit spreadsheet, and the override is listed in the report.

### R80. Time estimate during the interview (Medium) · item TIME-1
- The Monte Carlo time estimate from R22, using the measured seconds per exchange, shown live and improving during the interview.
- **Can show:** the chat shows "about N minutes to reach Accuracy 90", and the number changes as answers come in.

### R81. Pre-interview time estimate (Simple) · item TIME-2
- An estimate from the tree and the fitted priors before the interview starts.
- **Can show:** the start screen shows the estimated time to reach the target Accuracy for the chosen content.

### R82. Fuller assessment mode (Medium) · item EVAL-8
- A long untimed session that reaches every topic, overriding the normal descent, breakdown and stop rules, and asks a large share of each pool.
- Compared with a normal 30 minute interview on the same content and person, topic by topic for the topics both reached.
- **Can show:** a per topic comparison of the two sessions against T-7 (within ±10 points for each topic reached in both).

### R83. Self tests and repeat tests (Simple) · items EVAL-9, EVAL-10
- Tags interviews as known, studied or unseen content, and as repeats; a summary checks the order and the repeat difference.
- **Can show:** the summary shows known > studied > unseen (T-9) and repeat differences (T-8).

### R84. Prior refinement from real interviews (Simple) · item SCORE-10 (part 3)
- Refits the priors from Larry's real interviews and overrides (empirical Bayes), kept as a versioned step that can be rerun later.
- **Can show:** `interviewer priors refit` reports the change in held out bias with the new priors.

### R85. Quality report and release check (Simple) · item GATE-1 (part 2)
- `planning/m5-results.md` with every acceptance target in `features.md` section 14 measured, each pass or fail.
- Terms re-checked before the release, recorded in `planning/gates.md`.
- **Can show:** one page shows every remaining target in section 14 (T-1 and T-10 were dropped) with its measured value, and the dated terms re-check.

## Optional, not counted

These are not in any count.

- **Topic trees for very large content** (TOPIC-5). Content of more than roughly 150 parts, or 80,000 lines, is refused by `topics plan` by default (R31). Merging the summaries in several rounds would lift that. If wanted, it is one Medium PR after R31a.
- **Background grading during the interview** (ASK-8). Conditional in `features.md`: built only if R74 shows that provisional grades cost material Accuracy. If so, it is one Medium PR after R74.

The items in `features.md` section 16 (not planned for now) are out of scope and are not listed here. Items marked Dropped in `features.md` (SPIKE-3, REVIEW-3, REVIEW-4 and ACC-3, dropped by Larry on 2026-12-14) are not planned either.

## Other merged PRs

| PR | What it did |
|---|---|
| [#1](https://github.com/larry94555/ai-interviewer/pull/1) | Added `planning/Goal.md`, the project goal |
| [#2](https://github.com/larry94555/ai-interviewer/pull/2) | Added `planning/proposal.md`, the implementation proposal |
| [#3](https://github.com/larry94555/ai-interviewer/pull/3) | Added `planning/features.md`, the planned feature list |
| [#4](https://github.com/larry94555/ai-interviewer/pull/4) | Planning only: first `planning/roadmap.md` |
| [#5](https://github.com/larry94555/ai-interviewer/pull/5) | Planning only: added `planning/planning.md` (the planning process) and `planning/pr_policy.md` (the PR rules) |
| [#77](https://github.com/larry94555/ai-interviewer/pull/77) | Bug fix: Claude is asked again, up to 3 times in all, when a summary of a part of the content is unusable; before, one bad answer stopped `interviewer topics build` |
| [#79](https://github.com/larry94555/ai-interviewer/pull/79) | `scripts\check.bat` runs the tests on up to 8 cores at once; the few that limit how long something takes run after them, one at a time |
| [#81](https://github.com/larry94555/ai-interviewer/pull/81) | Bug fix in a test: the app graded the interview while the test wrote its results, so the test could fail on a busy computer |
| [#83](https://github.com/larry94555/ai-interviewer/pull/83) | Planning only: Larry's decision on the silence that ends a spoken answer (R59) |

## About this plan

**Why this order.** The proposal says the uncertainty sits in M0, M4 and M5 and the plumbing is routine. So Milestones 1 to 5 settle M0: may the app run on the subscription and does an interview fit the plan (1), are the calculations right (2), can the estimator and Accuracy mean what they claim on simulated candidates with known truth (3, 4), and can voice and grading be good enough (5). Only then is the text interview built (6 to 11), with voice after it (12) because typed answers already prove the whole scoring path. Formats (13) are routine and can move earlier if Larry needs a PDF sooner. Comparisons (14) need the full text path and Tier 1, and validation (15) needs real interviews.

**Code reuse.** The topic tree model, the scoring code, the estimator and the question policies are written once as product code in Milestones 2 to 4 and tested there by the harness; the interview reuses them (R41). This meets HARNESS-0, which wants them proven before M1, without building them twice.

**Milestone testing** (Larry, 2026-12-14). At the end of each milestone Larry tests the app on his laptop. Each milestone's **Milestone test** exercises its PRs together, and the **Can show** lines of its PRs are the detailed test list. The 20 minute review limit is checked when each PR is written, not only by its size label; a PR that grows past it is split with lettered ids before it is opened. Larry checks the scoring through the audit files (transcript, evidence quotes and spreadsheet formulas). Nothing in the app depends on Larry grading answers.

**Numbering rules.**

- Ids R1, R2, … are roadmap ids, not GitHub PR numbers.
- Items refer to the stable feature ids in `features.md` (for example `SCORE-6`), which are never reused or renumbered.
- A PR added later beside an existing one gets a letter (`R12a`, `R12b`; one beside R12a is `R12a2`), so no other id changes.
- R26, R78 and R79 were removed on 2026-12-14 when Larry dropped the grading by him (SPIKE-3, REVIEW-3, REVIEW-4), and R14 when his scoring rule made the estimate closed form. Their ids are not reused.
- PRs are built in the order they appear in this file, not in id order. On first creation the two are the same.
