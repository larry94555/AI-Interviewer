# Features: AI Interviewer

This is the complete list of planned features for the AI Interviewer. It started as an exact match of [proposal.md](proposal.md) (revision 6) and is the **living document**: when a feature is added, changed, dropped or finished, it is updated here. The proposal stays as written.

If every feature below is done and its acceptance target (section 14) is met, the application should satisfy [Goal.md](Goal.md). Section 15 maps each Goal requirement to the features that deliver it.

## How to read and update this list

- **ID** is stable. Never reuse or renumber an ID; a dropped feature keeps its row with status Dropped.
- **M** is the milestone from proposal section 10: M0 gates and spikes, M1 text interview, M2 voice, M3 formats, M4 comparisons, M5 validation.
- **Ref** is the proposal section the feature comes from.
- **Status** is one of: Planned, In progress, Done, Changed (the row says how), Dropped (the row says why), Conditional (built only if the stated condition holds).
- Every change gets a line in the change log at the end.

All features start as **Planned** unless marked Conditional.

## 1. Feasibility gates and spikes

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| GATE-1 | **Permitted use gate.** Re-read the terms at build time and record whether a personal single user app on the Agent SDK with Larry's own plan reads as ordinary, individual use. No question is sent to Anthropic (Larry, 2026-12-14). If the terms clearly rule it out, stop and decide with Larry before building further. **Re-check the terms before each release** as well. | M0, then each release | 3.1, 9 | Planned |
| GATE-2 | **Plan capacity gate.** Run a full topic build plus a full 30 minute interview (with k = 3 final grading) on Larry's Max plan and record usage. If it does not fit, shrink the design (fewer grader runs, smaller contexts, cheaper models) or Larry decides on a plan change. | M0 | 3.1, 7.2 | Planned |
| GATE-3 | **Gate failure path.** If Gate 1 or 2 fails, Larry decides: stop, change plan, or allow an API key (a scope change only Larry can approve). | M0 | 8 (#6) | Planned |
| SPIKE-1 | Agent SDK spike: streaming, persistent session, interrupting a running query. | M0 | 10 | Planned |
| SPIKE-2 | Voice loop spike: latency and barge in measured on Larry's laptop with STT, TTS, browser and Claude Code running together under load; rated side by side against Larry's Chakra experience. Picks the Whisper model size by measured latency and accuracy on Larry's voice. | M0 | 3.2, 4.4, 10 | Planned |
| SPIKE-3 | Grader agreement mini study on 50 answers (Cohen's κ against Larry). | M0 | 10 | Dropped (Larry, 2026-12-14): the app must not depend on Larry grading. The grader is checked through the audit (evidence quotes, AUDIT-1 to AUDIT-5) and Larry's own testing at each milestone. |
| HARNESS-0 | **Minimal M0 harness:** Tier 0 simulator (EVAL-1) driving a prototype of the mastery estimator (SCORE-6 to SCORE-8), the question policies (FLOW-1 to FLOW-6), the Accuracy calculation and calibration (ACC-1, ACC-5) and the time estimate (TIME-1, TIME-2), with initial prior fitting on training runs (SCORE-10, EVAL-4). The product versions of these stay in their own milestones. **Exit criteria:** on held out Tier 0 runs the estimator is unbiased enough for every profile type (EVAL-5, EVAL-6) and P is calibrated; otherwise the model is revised before M1. | M0 | 6.1, 10 | Planned |
| SPIKE-4 | Measure the estimates marked *estimate* in the proposal: model update time, time to results, end of speech latencies, subscription usage. | M0 | 7 | Planned |

## 2. Platform and model access

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| PLAT-1 | Runs locally on Larry's Windows 11 laptop (i7-1360P, 15.7 GB RAM, no GPU). Every speech model is a CPU build. | M1 | 3.2, 4.3 | Planned |
| PLAT-2 | Local server: Python 3.12, FastAPI, WebSocket carrying text, audio and interrupt events. | M1 | 4, 4.3 | Planned |
| PLAT-3 | Single user only. Not hosted, not shared with others, no "log in with Claude" for other people. | M1 | 3.1, 7.4 | Planned |
| MODEL-1 | **Claude Agent SDK (Python)** signed in with Larry's own plan, **subscription only**. No API key path in the design. | M1 | 3.1 | Planned |
| MODEL-2 | `ModelClient` interface, so an API key implementation could be added later as a small change. Adding one is a scope change that needs Larry's agreement. | M1 | 3.1 | Planned |
| MODEL-3 | The app never reads, stores or passes on Claude.ai credentials; sign in happens through Claude Code's own flow. | M1 | 3.1 | Planned |
| MODEL-4 | Model roles through the Agent SDK `model` option, set in the model configuration file (MODEL-10). **Each role uses the simplest and cheapest model that does its job** (Larry, 2026-12-14): starting defaults are Haiku 5.5 for interviewer turns, provisional grades, chunk summaries and the Tier 1 answerer, and Sonnet 5.5 for the topic tree and final grading. A role moves up to a stronger model only when a check shows the cheaper one is not good enough (Tier 1 known answers, EVAL-2, or Larry's milestone testing), and **never above Opus 5.5**. | M1 | 4.3 | Changed: cheapest model per role, Opus 5.5 at most |
| MODEL-5 | Streaming with `include_partial_messages=True`, feeding TTS as text arrives. | M1 | 4.3 | Planned |
| MODEL-6 | Structured outputs for topic tree and grade JSON. | M1 | 4.3 | Planned |
| MODEL-7 | One long lived Agent SDK session per role for the interview, so start up cost is paid once. | M1 | 4.3, 4.4 | Planned |
| MODEL-8 | Cancel a running model call (Agent SDK interrupt), used by barge in. | M2 | 4.4 | Planned |
| MODEL-10 | **Model configuration file** (`models.toml`): which model each role uses, and the usage caps (MODEL-12). Larry edits it; the app reads it at start. | M0 | Larry, 2026-12-14 | Planned |
| MODEL-11 | **Model gate:** every Claude call goes through one place that allows only the models on an allowed list (Haiku 5.5, Sonnet 5.5, Opus 5.5). Nothing stronger than Opus, and **never Fable**, even if the configuration file names it: the app refuses to start and says why. | M0 | Larry, 2026-12-14 | Planned |
| MODEL-12 | **Usage cap:** an optional limit on the number of Claude calls, per model, per run and per day, set in the configuration file. When a cap is reached the app stops before the next call, saves its state, and tells Larry, so a run cannot use up his plan. | M0 | Larry, 2026-12-14 | Planned |
| MODEL-9 | **Prompt injection guard.** Content is put in clearly marked blocks in interviewer and grader prompts; no write or shell tools during the interview; the topic modeler gets read tools only inside the content workspace. | M1 | 4.2 | Planned |

## 3. Content ingest and normalization

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| INGEST-1 | Content workspace per piece of content, holding its normalized working form. | M1 | 4.1 (#1) | Planned |
| INGEST-2 | **Code** from a zip file or a local repository: unzip, explore with the Agent SDK file tools (Read, Grep, Glob); working form is the source tree plus a generated map (files, modules, key symbols). | M1 | 3.3 | Planned |
| INGEST-3 | **Markdown and plain text** documents. | M1 | 10 | Planned |
| INGEST-4 | **PDF, Word, slides, HTML** to Markdown with page or slide anchors: MarkItDown for speed, Docling for layout heavy PDFs; Claude can also read PDFs directly. | M3 | 3.3 | Planned |
| INGEST-5 | **Web site:** fetch and convert to Markdown, one file per page, with crawl depth as a setting. | M3 | 3.3 | Planned |
| INGEST-6 | **Audio and video:** `ffmpeg` extracts the audio, the same Whisper model transcribes it; working form is a timestamped transcript. | M3 | 3.3 | Planned |

## 4. Topic modeler

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| TOPIC-1 | Build the **topic tree** with the strongest model, offline: level 1 core ideas down to details. Built once per content and cached as `topics.json`. | M1 | 4.1 (#2) | Planned |
| TOPIC-2 | **Claims on every node**, not only leaves: 1 to 5 short, checkable knowledge claims per node, each with a source pointer (file and line range, page, or timestamp) and a difficulty guess (easy, medium, hard). | M1 | 5.1 | Planned |
| TOPIC-3 | **Shape constraints:** 3 to 8 level 1 topics (more are grouped under an extra level), 2 to 8 children per node, 1 to 5 claims per node. | M1 | 5.1 | Planned |
| TOPIC-4 | **Per kind topic definitions.** Code: level 1 is main responsibilities or architecture parts; lower levels are modules, data flows and design decisions, then specific behaviors, edge cases and reasons ("why" and "what happens when"). Documents and talks: core arguments, then supporting points, then specifics (definitions, numbers, examples). | M1 | 5.1 | Planned |
| TOPIC-5 | **Large content, map reduce:** summarize each chunk (file, directory, chapter, transcript segment), merge summaries upward into the hierarchy. No vector database; explicit source pointers instead. | M1 | 3.4 | Planned |
| TOPIC-6 | During the interview only the source spans for the current topic are put in context. | M1 | 3.4 | Planned |
| TOPIC-7 | The modeler **proposes level shares** with the tree, using the default rule (SCORE-2). | M1 | 5.2 | Planned |
| TOPIC-8 | **Tree review and edit** before an interview: Larry can edit topics and claims, change level shares, set level 1 importance weights, and regenerate a subtree. On by default for new content, optional otherwise. | M1 | 4.1 (#2), 8 (#7, #8), 9 | Planned |

## 5. Interview flow (question policy and controller)

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| FLOW-1 | **Question policy in code:** decides the next node and its claims, and the next move for each possible grade before the answer arrives. Deterministic given a seed, so a run can be replayed. | M1 | 4.1 (#3), 5.7 | Planned |
| FLOW-2 | **Breadth floor** (recommended policy, step 1): one question on the core claims of each level 1 topic, in random order, using at most 25% of the expected exchanges. If the budget is too short for all, sample level 1 topics at random without replacement; uncovered ones keep the largest uncertainty so step 2 picks them first. | M1 | 5.6 | Planned |
| FLOW-3 | **Adaptive depth first rounds** (step 2): pick the level 1 topic expected to reduce the uncertainty of \|M̂ − M\*\| the most, with a small random term for variety. Descend to a child while answers are Met. | M1 | 5.6 | Planned |
| FLOW-4 | **Mastery breakdown rule:** one Not met, or two Partially met in a row. Not answered does not count as breakdown. At breakdown, check the breadth of the sibling subtopics at that level with one question each, then start a new round. Rule tuned in the harness. | M1 | 5.6, 8 (#9) | Planned |
| FLOW-5 | **Stop** at the time budget, or early when the target Accuracy is reached. | M1 | 5.6 | Planned |
| FLOW-6 | **Goal default policy** kept as a selectable baseline: random topic, depth first, then breadth, no floor. | M1 | 5.6 | Planned |
| FLOW-7 | **Pure breadth policy**, selectable for comparison. | M4 | 6.2 | Planned |
| FLOW-8 | **Interview controller:** runs the loop and the clock; default target length about 30 minutes (25 to 40 exchanges). | M1 | 4.1 (#8), 7.2 | Planned |
| FLOW-9 | Settings: English only at first; δ = ±5 points, configurable; interview time budget; target Accuracy. | M1 | 8 (#11) | Planned |
| FLOW-10 | By convention the person does not look at the content during the interview; not enforced. | M1 | 8 (#10) | Planned |

## 6. Interviewer (fast model, during the interview)

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| ASK-1 | **One call per turn:** when an answer arrives, a single fast model call returns a provisional grade of the targeted claims (structured output) and the next question for the branch that grade selects. Streams text. | M1 | 4.1 (#4), 5.7 | Planned |
| ASK-2 | **Provisional grades steer only.** They never enter a score. | M1 | 5.7 | Planned |
| ASK-3 | **Question style:** conversational, one question at a time, never stacked, favors *why* and *how* over recall, never reveals the answer. | M1 | 4.1 (#4), 5.6 | Planned |
| ASK-4 | **Natural responses:** reacts to the answer as the model naturally would, adds information when it helps (for example correcting a stated misunderstanding), then asks the next question. Must not give away claims not yet asked. | M1 | 5.6 | Planned |
| ASK-5 | **One follow up** on a vague answer before the claim is graded. | M1 | 5.6 | Planned |
| ASK-6 | **Reasonable effort on unresponsive or unclear answers:** one rephrase, one clarifying follow up if needed, a gentle prompt after about 20 s of silence; then move on to the next topic. The claim is graded **Not answered**. | M1 | 5.6, 8 (#12) | Planned |
| ASK-7 | **Speculative questions:** while the person is answering, prepare the next question for each likely policy outcome from the partial transcript; speak a matching one at once when the answer ends, otherwise use the normal call's question. | M2 | 4.4 | Planned |
| ASK-8 | **Background grading during the interview**, so the policy can correct a wrong provisional grade. Off by default. | M4 | 5.7, 8 (#13) | Conditional: only if the harness shows provisional grades cost material Accuracy |

## 7. Final grader (strong model, after the interview)

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| GRADE-1 | After the interview, grade every answer against its targeted claims: **Met, Partially met, Not met, Not answered**, k = 3 runs each. | M1 | 4.1 (#5), 5.7 | Planned |
| GRADE-2 | Every rating quotes the **verbatim words** in the answer that justify it. | M1 | 4.1 (#5), 5.9 | Planned |
| GRADE-3 | **Faking it rule:** an answer that suggests faking, pretending or not knowing ("I don't know", confident but wrong, vague words hiding a wrong idea) is graded **Not met**, with the words that show it quoted. | M1 | 5.6 | Planned |
| GRADE-4 | Writes the **scoring inputs** as structured JSON, one record per grader run per claim: interview id, claim id, topic id, question turn id, answer turn id, grade, verbatim evidence quote with character offsets in the answer, run number. | M1 | 5.9 | Planned |
| GRADE-5 | States the scores it believes follow from its grades, for the gate's cross check only. | M1 | 5.9 | Planned |
| GRADE-6 | **Leak check:** flags questions (or added information) that contain the claim being tested. | M1 | 5.6, 9 | Planned |
| GRADE-7 | **Automatic regrade** of records that fail the gate's checks. | M1 | 9 | Planned |
| GRADE-8 | **Evasion flag:** a pattern of Not answered claims is flagged in the report. | M1 | 9 | Planned |

## 8. Scoring model

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| SCORE-1 | **Level shares weights:** each level gets a share of the total, written in points adding to 100 (as fractions, adding to 1), split among its topics: level 1 by importance (equal by default), deeper levels equally among a parent's subtopics. Claims split their topic's weight equally. | M1 | 5.2, 5.9 | Planned |
| SCORE-2 | **Default level shares** (each level at most half the level above, last level about 25% of the level above): 100; 80 / 20; 62 / 31 / 7; 56 / 28 / 13 / 3 for 1 to 4 levels. Per content setting, changeable before an interview. | M1 | 5.2, 8 (#3) | Planned |
| SCORE-3 | **Shallow branches:** a topic with no subtopics takes the shares of the levels below it in its branch. | M1 | 5.2 | Planned |
| SCORE-4 | **Topic score** is the average value of its own claims, independent of its parent. | M1 | 5.2, 5.3 | Planned |
| SCORE-5 | **Mastery Score** = Σ over all topics of (topic score × topic weight), with weights in points (adding to 100); equivalently 100 × the same sum with weights as fractions (adding to 1), as in AUDIT-1. Range 0.00 to 100.00. | M1 | 5.2 | Planned |
| SCORE-6 | **Joint hierarchical mastery model:** latent ability a_n per node on a logit scale; level 1 a ~ Normal(μ, σ²); child a_c ~ Normal(a_n − d, τ²) with depth penalty d ≥ 0; grades ordered logistic in a_n − b_j with claim difficulty b_j seeded from the modeler's guess. Each grade enters the likelihood once. | M1 | 5.3 | Planned |
| SCORE-7 | **Inference** by MCMC (NumPyro or PyMC) or Laplace approximation, with a fixed seed; under 1 s for a few hundred nodes on the i7-1360P. | M1 | 5.3, 7.2 | Planned |
| SCORE-8 | **Claim values:** asked claims take their observed grade (1, 0.5, 0); unasked and Not answered claims take the posterior predictive expectation. | M1 | 5.3, 5.4, 5.6 | Planned |
| SCORE-9 | **Headline Mastery Score** is the model estimate. The report also shows the **Demonstrated score** (unasked = 0) and the share of claim weight examined. | M1 | 5.4, 7.5 (#2) | Planned |
| SCORE-10 | **Priors fitted** (d, τ, μ, σ, claim difficulty): initial fit on Tier 0 training runs in M0 (HARNESS-0), refit with Tier 1 and comparison runs in M4, then refined from Larry's real interviews (empirical Bayes). | M0, M4, ongoing | 5.3 | Planned |
| SCORE-11 | **Live model during the interview:** a lighter copy of the model on provisional grades guides the policy and the time estimate. | M1 | 4.1 (#6) | Planned |
| SCORE-12 | Larry's seven **worked examples** are automated acceptance tests for the scoring gate (25.00, 25.00, not possible, 37.50, 6.25, 81.25, 99.375). | M1 | 5.2 | Planned |

## 9. Accuracy Score and time estimate

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| ACC-1 | **Accuracy Score = 100 × P**, where P = Pr(\|M̂ − M\*\| ≤ δ \| answers so far), M\* is the full coverage score with the same grader, coverage is counted in claims, and δ = 5 by default. Full coverage gives exactly 100.00. | M1 | 5.5 | Planned |
| ACC-2 | **Chance level P₀** (Accuracy with no answers) shown next to the score. | M1 | 5.5, 7.5 (#1) | Planned |
| ACC-3 | **Coverage index** 100 × (P − P₀) / (1 − P₀), shown separately and labelled, only if Larry wants the Goal's 0.00 endpoint. | M1 | 5.5, 8 (#4) | Conditional: only if Larry asks for it |
| ACC-4 | **Grading confidence** reported separately: agreement between repeated gradings and share of deferred grades. | M1 | 5.5 | Planned |
| ACC-5 | **Calibration:** reliability plot against M\*, monotone recalibration fitted on training runs, reliability reported on held out profiles and runs before the score is trusted. | M0 | 5.5, 6.1 | Planned |
| ACC-6 | **10 sample consistency baseline:** the Goal's hypothesis, implemented as a jackknife over rounds with finite population correction (standard deviation divided by √n). | M4 | 5.8 | Planned |
| ACC-7 | **Bootstrap over answers** as a third Accuracy method for comparison. | M4 | 5.8, 6.2 | Planned |
| TIME-1 | **Time estimate for a target Accuracy:** Monte Carlo continuation with the active policy from the current posterior, number of questions to reach the target, times the measured seconds per exchange. Improves during the interview. | M5 | 5.5 | Planned |
| TIME-2 | **Pre-interview time estimate** from the tree and the fitted priors. | M5 | 5.5 | Planned |

## 10. Deterministic scoring gate

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| GATE-S1 | Plain Python, no language model. Runs **after the interview ends**. Same inputs always give the same scores. | M1 | 5.9 | Planned |
| GATE-S2 | **Validate structure:** schema; claim and topic ids exist in the `topics.json` snapshot; turn ids exist in the transcript; the question turn really targeted that claim (from the policy log). | M1 | 5.9 | Planned |
| GATE-S3 | **Validate traceability:** every quote appears verbatim at the stated offsets in the stated answer turn; Met or Partially met with no valid quote is rejected; every asked claim has exactly k runs. | M1 | 5.9 | Planned |
| GATE-S4 | **Validate weights:** level shares add to 100; topic weights add to each level's share; no orphans. | M1 | 5.9 | Planned |
| GATE-S5 | **Combine runs:** majority grade per claim with agreement rate; no majority is flagged for human review and counted at the median grade. | M1 | 5.9 | Planned |
| GATE-S6 | **Calculate** claim values, topic scores, Demonstrated, Mastery and Accuracy. | M1 | 5.9 | Planned |
| GATE-S7 | **Cross check** against the scores Claude stated; differences go in the audit; the gate's numbers are always the ones reported. | M1 | 5.9 | Planned |
| GATE-S8 | **No silent drops:** failed records are listed with the reason, and the report marks scores **provisional** until they are fixed (regrade or override) and the gate is run again. | M1 | 5.9 | Planned |
| GATE-S9 | Records every step of the calculation for the audit. | M1 | 5.9 | Planned |

## 11. Storage, transcript and audit

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| STORE-1 | Per interview: `transcript.jsonl` (every turn with timestamps and interruptions), `policy.jsonl` (each move and why), `scoring_inputs.jsonl`, `topics.json` snapshot, `scores.json`, model names, versions, seed and prompts version. | M1 | 4.1 (#9) | Planned |
| STORE-2 | Optional audio recording. | M2 | 4.1 (#9) | Planned |
| STORE-3 | **`transcript.html`**: the full conversation, one numbered turn per question or answer, saved beside the CSV files. | M1 | 5.9 | Planned |
| STORE-4 | **`report.md`**: both scores, Demonstrated, chance level, grading confidence, examined share, the spreadsheet formulas, the gate's results and Claude's stated scores side by side, provisional status, evasion flag. | M1 | 4.1 (#9), 5.9 | Planned |
| AUDIT-1 | **`audit_mastery.csv`**, one row per claim: claim_id, topic_id, level, claim, weight, weight_reason, asked, value, value_reason, question_turn, answer_turn. Weights add to 1. Mastery = 100 × SUMPRODUCT(weight, value); Demonstrated = 100 × SUMPRODUCT(weight, value, asked). | M1 | 5.9 | Planned |
| AUDIT-2 | **`audit_accuracy.csv`**, one row per simulation draw of M\* with M̂ and the gap, and a first row naming the method, number of draws and seed. Accuracy = 100 × COUNTIF(gap, "<=" & δ) / number of draws. | M1 | 5.9 | Planned |
| AUDIT-3 | **`audit_checks.csv`** with the gate's validation results. | M1 | 5.9 | Planned |
| AUDIT-4 | **Concise reason per input number:** where it came from and the value used; an asked claim's reason names its grader runs, question and answer turns and quote; an unasked claim's reason names the prediction and the answers it came from; a weight's reason shows how it follows from the level shares. | M1 | 5.9 | Planned |
| AUDIT-5 | **`interviewer audit verify <interview>`** regenerates the model predictions and simulation draws exactly (fixed seed, pinned library versions). Optional; the spreadsheet check does not depend on it. | M1 | 5.9 | Planned |

## 12. Chat interface and voice

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| UI-1 | **Single chat window** in the browser on `localhost` (small TypeScript page served by the backend). Interviewer turns are shown as text. | M1 | 4, 4.3 | Planned |
| UI-2 | **Typed answers** in the same chat. | M1 | 4 | Planned |
| UI-3 | **Spoken answers** transcribed into the chat as text; the transcription is shown and can be corrected before sending. | M2 | 3.2, 9 | Planned |
| VOICE-1 | **Turn detection:** Silero VAD (ONNX, CPU) with a tunable silence threshold, so thinking pauses do not end a turn. | M2 | 3.2 | Planned |
| VOICE-2 | **Pause tolerance controls:** hold to keep talking, or press a key to end the turn at once. | M2 | 4.4 | Planned |
| VOICE-3 | **Streaming speech to text:** faster-whisper `small.en` int8 on CPU in short chunks (fallbacks `base.en`, whisper.cpp, Moonshine or Parakeet on ONNX, Chrome on-device Web Speech), with the topic tree's key terms passed as a prompt. | M2 | 3.2 | Planned |
| VOICE-4 | **Natural voice:** Kokoro-82M on CPU via ONNX, streamed sentence by sentence (fallbacks Piper, Windows voices). No XTTS, F5 or Fish weights (non-commercial licenses). | M2 | 3.2 | Planned |
| VOICE-5 | **Always listening:** microphone open while the interviewer speaks, with browser echo cancellation; VAD threshold raised while speaking; headphones as a fallback. | M2 | 4.4, 9 | Planned |
| VOICE-6 | **Barge in:** when the person speaks or types, playback stops at once and the model stream is cancelled; the cut off question is saved as interrupted, with how much was spoken. | M2 | 4.4 | Planned |
| VOICE-7 | **Spoken controls:** "wait", "repeat that", "can you rephrase", "skip", handled without a model call where possible. | M2 | 4.4 | Planned |
| VOICE-8 | **Warm start:** speech models stay loaded between turns. | M2 | 4.4 | Planned |

## 13. Review and evaluation

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| REVIEW-1 | **Review UI:** transcript with provisional and final grades, evidence inline, interruptions and overrides. | M5 | 4.1 (#10) | Planned |
| REVIEW-2 | **Grade override:** Larry can override any grade; the gate reruns and the override is saved as calibration data. | M5 | 4.1 (#10) | Planned |
| REVIEW-3 | **Blind independent grading** mode: Larry grades a sample of real answers without seeing the AI grade; Cohen's κ is computed and the confusion rates feed the Tier 0 noise model. | M5 | 6.3 | Dropped (Larry, 2026-12-14): as SPIKE-3; Larry reviews scores through the audit when he chooses. |
| REVIEW-4 | **Transcript review checklist:** was each question relevant and fair, did it leak the answer, did coverage match the plan, does each grade's evidence support it. | M5 | 6.3 | Dropped (Larry, 2026-12-14): Larry reviews transcripts himself at each milestone, with the review UI (REVIEW-1). |
| EVAL-1 | **Tier 0 simulator** (no LLM): profiles assign every claim a true outcome; each simulated interview pre-generates a complete noisy grade vector through a grader noise model; the policy sees only the grades it selects. Thousands of runs in minutes. | M0 | 6.1 | Planned |
| EVAL-2 | **Tier 1 controlled answers:** an LLM answerer given the claim table answers each claim correctly, partly, with "I don't know" or a plausible misconception; a check pass verifies each answer matches its outcome; every claim is graded once by the real grader for a complete graded reference. | M1 | 6.1 | Planned |
| EVAL-3 | **Two references** per run. **Sampling reference M\***: the level share weighted score in which every **asked claim keeps the grade it actually received in the interview**, and only the remaining claims take their grade from the full grade vector (Tier 0) or the complete graded reference (Tier 1). Accuracy calibration is measured only against M\*. **True mastery M_true**: the weighted score of the assigned true outcomes, which measures grading and overall mastery error. | M0 | 6.1 | Planned |
| EVAL-4 | **Fit and test on separate data:** priors and recalibration fitted on training runs; all metrics reported on held out profiles and runs. | M0 | 6.1 | Planned |
| EVAL-5 | **Uneven profiles:** core only; one branch deep, rest absent; details without core; uniform partial; misconception prone; evasive; random. | M0 | 6.1, 9 | Planned |
| EVAL-6 | **Per profile metrics:** signed bias, mean absolute error, Accuracy reliability plot, questions needed to reach Accuracy 80. | M0 | 6.1 | Planned |
| EVAL-7 | **Comparisons** with enough Tier 0 runs and 30+ Tier 1 runs per content: policy (Goal default, recommended, pure breadth); Accuracy method (corrected 10 sample, bootstrap, model based P); unasked claims (model estimate vs. zero); level share settings; provisional grading decision change rate and its effect on error. Produces a comparison report; defaults are confirmed or replaced on evidence. | M4 | 6.2 | Planned |
| EVAL-8 | **Fuller assessment reference:** a long untimed session asks every claim (or a large stratified sample) for near full coverage, compared with a normal 30 minute interview on the same content and person. | M5 | 6.3 | Planned |
| EVAL-9 | **Self tests:** content Larry knows well, content studied for 30 minutes, and unseen content must score in that order. | M5 | 6.3 | Planned |
| EVAL-10 | **Repeat test:** same person, same content, two interviews. | M5 | 7.1 | Planned |

## 14. Acceptance targets

A feature is not finished until the targets that depend on it are measured. Targets come from proposal section 7; numbers marked *estimate* are checked in M0 and may change here.

| ID | Measure | Target |
|---|---|---|
| T-1 | Grader agreement with Larry (3 levels) | Dropped (Larry, 2026-12-14), with SPIKE-3 and REVIEW-3 |
| T-2 | Mastery error on ground truth profiles (Tier 0 and 1), 30 min, ≤ 60 nodes | MAE ≤ 8 points; signed bias within ±5 for every profile type |
| T-3 | Accuracy calibration | Observed hit rate within 10 points of the stated probability in every band |
| T-4 | Provisional vs. final grade | Policy move differs in ≤ 15% of turns; Accuracy in 30 min within 5 points of a run that waited for final grades |
| T-5 | Spreadsheet check | Recomputed Mastery, Demonstrated and Accuracy match the reported scores exactly (tested automatically on recorded interviews) |
| T-6 | Input reasons | Every input number has a reason; every asked claim's reason names its question and answer turns |
| T-7 | Fuller assessment | 30 minute score within ±10 points |
| T-8 | Repeat interviews | Mastery Scores within ±10 points |
| T-9 | Self tests | Known > studied > unseen, every time |
| T-10 | Review | Dropped (Larry, 2026-12-14), with REVIEW-4; Larry judges this in his milestone testing |
| T-11 | End of speech to first audible response | p50 ≤ 1.5 s |
| T-12 | End of speech to first word of next question | p50 ≤ 2.0 s, p90 ≤ 3.0 s |
| T-13 | Interruption to silence | ≤ 300 ms |
| T-14 | Chakra parity | Larry rates responsiveness and interruption comparable in a side by side session |
| T-15 | Exchanges in 30 minutes | 25 to 40 |
| T-16 | Topic tree build | ≤ 10 min for a 20k line repo or a 100 page PDF |
| T-17 | Results after the interview | ≤ 3 minutes |
| T-18 | Model update during the interview | < 1 s for a few hundred nodes |
| T-19 | Subscription usage | Topic build plus one full interview fit Larry's plan (Gate 2) |
| T-20 | Each supported format | Produces a usable topic tree |

## 15. Goal coverage

Each requirement in [Goal.md](Goal.md) and the features that deliver it.

| Goal requirement | Features |
|---|---|
| Runs locally on the laptop | PLAT-1, PLAT-2, VOICE-3, VOICE-4 |
| Claude subscription only, no separately billed service | GATE-1, GATE-2, GATE-3, MODEL-1, MODEL-2, MODEL-3, MODEL-10, MODEL-11, MODEL-12 |
| Single chat window; text shown and spoken in a natural voice; typed or spoken answers | UI-1, UI-2, UI-3, VOICE-1 to VOICE-4 |
| Content: code, text, video, audio (one normalized form per kind to start) | INGEST-1 to INGEST-6 |
| Mastery judged solely by questions | ASK-1 to ASK-5, GRADE-1 to GRADE-3 |
| Topics organized from core ideas down to details | TOPIC-1 to TOPIC-8 |
| Reasonable effort, then move on; unclear answers scored as unasked; faking scored as not mastered | ASK-6, GRADE-3, SCORE-8, FLOW-4, GRADE-8 |
| Depth first flow, best practice, defaults as baselines | FLOW-1 to FLOW-7, EVAL-7 |
| Default scoring: level shares, topic weights, shallow branches, independent topic scores, worked examples | SCORE-1 to SCORE-5, SCORE-12 |
| Mastery Score 0.00 to 100.00, breadth first | SCORE-1 to SCORE-11 |
| Accuracy Score 0.00 to 100.00 (deviation at zero coverage, see proposal 7.5) | ACC-1 to ACC-5 |
| Repeated sampling accuracy hypothesis tested against standard methods | ACC-6, ACC-7, EVAL-7 |
| About 30 minutes; time estimate for a target accuracy | FLOW-5, FLOW-8, TIME-1, TIME-2 |
| Transcript for review of how well the interviewer does | STORE-1, STORE-3, REVIEW-1 |
| Score audit: every input number with a concise reason, recomputable in a spreadsheet from CSV | AUDIT-1 to AUDIT-5, STORE-4, T-5, T-6 |
| Deterministic gate; Claude supplies inputs only; scoring after the interview | GRADE-4, GRADE-5, GATE-S1 to GATE-S9 |
| Response time is the priority without losing quality | ASK-1, ASK-7, MODEL-5, MODEL-7, VOICE-3, VOICE-4, VOICE-8, T-11, T-12 |
| Easy to interrupt; Chakra parity | MODEL-8, VOICE-5, VOICE-6, VOICE-7, SPIKE-2, T-13, T-14 |
| Calibration of the scores | HARNESS-0, ACC-5, EVAL-1 to EVAL-10, REVIEW-2, SCORE-10, AUDIT-1 to AUDIT-5 |
| Large content | TOPIC-5, TOPIC-6 |

## 16. Not planned for now

Listed so that the scope is explicit. Moving one of these into the list above is a feature change and goes in the change log.

- Hosting the interviewer as a service for other people (Goal: out of scope).
- Proctoring or cheat detection (Goal: out of scope).
- Visual only content: sampling video frames and slide images and describing them with Claude's vision (proposal 3.3, a later step).
- A desktop wrapper (Tauri or Electron) (proposal 4.3, can come later).
- An API key path for the model (proposal 3.1; a scope change only Larry can approve).
- Languages other than English (proposal 8, #11).
- Speech to speech voice models (not available through a Claude subscription, proposal 3.2).
- A vector database for large content (proposal 3.4, not needed at first).

## Change log

| Date | Change |
|---|---|
| 2026-12-14 | Decision (Larry): the app is fully AI run and never depends on Larry grading. Dropped SPIKE-3, REVIEW-3, REVIEW-4 and targets T-1 and T-10. The grader is checked through the audit and Larry's own testing at the end of each milestone. |
| 2026-12-14 | Decisions (Larry): every check, including Gate 2, the grading study, Tier 1 and the comparisons, may use the subscription when Larry runs the app on his laptop. Added MODEL-10 (model configuration file), MODEL-11 (model gate: nothing above Opus 5.5, never Fable) and MODEL-12 (usage cap). MODEL-4 changed to the cheapest model that does each job. |
| 2026-12-14 | Decision (Larry): Gate 1 is a recorded reading of the terms, with no question sent to Anthropic, because the app is for Larry alone. GATE-1 changed to match. |
| 2026-12-14 | Alignment fixes from review: added HARNESS-0 (M0 harness scope and exit criteria); SCORE-10 split into initial M0 fit and later refits; units made explicit in SCORE-1 and SCORE-5; EVAL-3 states that asked claims keep their received grades in M\*; GATE-1 adds the re-check before each release. |
| 2026-12-14 | Created from proposal.md revision 6. All features Planned, except ASK-8 and ACC-3, which are Conditional. |
