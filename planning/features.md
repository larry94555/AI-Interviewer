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
| GATE-1 | **Permitted use gate.** Re-read the terms at build time and record whether a personal single user app on the Agent SDK with Larry's own plan reads as ordinary, individual use. No question is sent to Anthropic (Larry, 2026-12-14). If the terms clearly rule it out, stop and decide with Larry before building further. **Re-check the terms before each release** as well. | M0, then each release | 3.1, 9 | In progress: terms read and recorded in `planning/gates.md` (R1); re-check before each release still to do |
| GATE-2 | **Plan capacity gate.** Run a full topic build plus a full 30 minute interview (with k = 3 final grading) on Larry's Max plan and record usage. If it does not fit, shrink the design (fewer grader runs, smaller contexts, cheaper models) or Larry decides on a plan change. **Re-measured end to end** once the real topic builder, voice path and speculative questions exist, before release, including retries and final grading. | M0 | 3.1, 7.2 | In progress (R7: passed on 2026-12-25 with `interviewer spike capacity`, at most about 6% of the plan's limits, recorded in `planning/gates.md`; to be measured again end to end before release) |
| GATE-3 | **Gate failure path.** If Gate 2 (capacity) fails, first shrink the usage: cheaper models, fewer grader runs, smaller contexts, tighter caps (MODEL-10, MODEL-12). If that is not enough, or Gate 1 fails, Larry decides: stop, or change his plan. **Never an API key** (Larry, 2026-12-14). | M0 | 8 (#6) | In progress (R1: failure path recorded in `planning/gates.md`; R27: both gates passed in M0, so it was not needed; it stays for the re-checks before release). Changed (Larry, 2026-12-14): API key option removed |
| SPIKE-1 | Agent SDK spike: streaming, persistent session, interrupting a running query. | M0 | 10 | In progress (R5: streaming; R6: `interviewer spike session` measures the persistent session and the interrupt; the run on Larry's laptop is still to do) |
| SPIKE-2 | Voice loop spike: latency and barge in measured on Larry's laptop with STT, TTS, browser and Claude Code running together under load; rated side by side against Larry's Chakra experience. Picks the Whisper model size by measured latency and accuracy on Larry's voice. | M0 | 3.2, 4.4, 10 | Done (R24: the speech models are measured on Larry's laptop and voice, and the Whisper size is `base.en`; under load speech is too slow, see `planning/m0-results.md`. R24a: with Windows' power saving switched off for the program, speech is fast enough with the browser busy; R25: a voice loop works on the laptop, but T-11 and T-12 are missed; R25a: the voice loop can be interrupted, T-13 is met on the laptop, and Larry rates it comparable to Chakra (T-14)) |
| SPIKE-3 | Grader agreement mini study on 50 answers (Cohen's κ against Larry). | M0 | 10 | Dropped (Larry, 2026-12-14): the app must not depend on Larry grading. The grader is checked through the audit (evidence quotes, AUDIT-1 to AUDIT-5) and Larry's own testing at each milestone. |
| HARNESS-0 | **Minimal M0 harness:** Tier 0 simulator (EVAL-1) driving the per topic estimates (SCORE-6 to SCORE-8), the question policies (FLOW-1 to FLOW-6), the Accuracy calculation and calibration (ACC-1, ACC-5) and the time estimate (TIME-1, TIME-2), with initial prior fitting on training runs (SCORE-10, EVAL-4). The product versions of these stay in their own milestones. **Exit criteria:** on held out Tier 0 runs the Mastery Score is unbiased enough against M\* for every profile type (EVAL-5, EVAL-6) and each topic's confidence is calibrated over all profiles together (T-3); otherwise the method is revised before M1. | M0 | 6.1, 10 | Done (R15 to R22: simulator, policies, runner, metrics, fitted priors, calibration and the estimated number of questions; R23: the exit passes with priors `v2` and calibration `v2`, see `planning/m0-results.md`). Changed (Larry's scoring rule, 2026-12-14) |
| SPIKE-4 | Measure the estimates marked *estimate* in the proposal: model update time, time to results, end of speech latencies, subscription usage. | M0 | 7 | Done (R7: subscription usage and final grading time; R11: score update time; R25 and R25a: end of speech latencies; R27: all of them beside the proposal's estimates in `planning/m0-results.md`) |

## 2. Platform and model access

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| PLAT-1 | Runs locally on Larry's Windows 11 laptop (i7-1360P, 15.7 GB RAM, no GPU). Every speech model is a CPU build. | M1 | 3.2, 4.3 | In progress: project skeleton installs with `pip` into a `venv` on Windows (R2) |
| PLAT-2 | Local server: Python 3.12, FastAPI, WebSocket carrying text, audio and interrupt events. | M1 | 4, 4.3 | Done (R33: `interviewer serve`. The messages for text, audio and interrupts are defined; R36 is the first to use text, and Milestone 12 audio and interrupts) |
| PLAT-3 | Single user only. Not hosted, not shared with others, no "log in with Claude" for other people. | M1 | 3.1, 7.4 | Done (R33: the server listens on `127.0.0.1` only, and refuses other web sites that are open in the browser) |
| MODEL-1 | **Claude Agent SDK (Python)** signed in with Larry's own plan, **subscription only**. No API key path in the design. | M1 | 3.1 | In progress (R5: the client and `interviewer ask`; anything but a Claude plan is refused before a prompt is sent) |
| MODEL-2 | `ModelClient` interface, so every Claude call goes through one place (the model gate and caps) and tests can use a fake. No API key implementation is planned (Larry, 2026-12-14). | M1 | 3.1 | In progress (R4: interface and test fake; the gate is built in R4a, the caps in R4b, the real client in R5). Changed (Larry, 2026-12-14) |
| MODEL-3 | The app never reads, stores or passes on Claude.ai credentials; sign in happens through Claude Code's own flow. | M1 | 3.1 | In progress (R5: Claude Code signs in by itself; the app only looks at which kind of sign-in is in use) |
| MODEL-4 | Model roles through the Agent SDK `model` option, set in the model configuration file (MODEL-10). **Each role uses the simplest and cheapest model that does its job** (Larry, 2026-12-14): starting defaults are Haiku 5.5 for interviewer turns, provisional grades, chunk summaries and the Tier 1 answerer, and Sonnet 5.6 for the topic tree and final grading. A role moves up to a stronger model only when a check shows the cheaper one is not good enough (Tier 1 known answers, EVAL-2, or Larry's milestone testing), and **never above the limit of the allowed list** (MODEL-11: Opus 5.6 by default). | M1 | 4.3 | In progress (R4a: roles and their default models; R5: used with the Agent SDK; checking them in R55b). Changed: cheapest model per role; the limit is the allowed list (Larry, 2026-12-24), was Opus 5.5; Sonnet 5.6 for the topic tree and final grading (Larry, 2026-12-24), was Sonnet 5.5 |
| MODEL-5 | Streaming with `include_partial_messages=True`, feeding TTS as text arrives. | M1 | 4.3 | In progress (R5: replies are streamed as they arrive; feeding speech follows with the voice work) |
| MODEL-6 | Structured outputs for topic tree and grade JSON. | M1 | 4.3 | In progress (R31: the topics; R31a: the claims; the grades with the grader) |
| MODEL-7 | One long lived Agent SDK session per role for the interview, so start up cost is paid once. | M1 | 4.3, 4.4 | In progress (R6: one session is reused across turns and its start up is measured; the interview follows) |
| MODEL-8 | Cancel a running model call (Agent SDK interrupt), used by barge in. | M2 | 4.4 | In progress (R6: a running call is interrupted and the time to stop is logged; barge in follows with the voice work) |
| MODEL-10 | **Model configuration file** (`models.toml`): which model each role uses, which models are allowed (MODEL-11), and the usage caps (MODEL-12). Larry edits it; the app reads it at start. | M0 | Larry, 2026-12-14 | In progress (R4a: the model of each role and the allowed list; R4b: the caps) |
| MODEL-11 | **Model gate:** every Claude call goes through one place that allows only the models on an allowed list, which Larry can change in the configuration file. The default list goes up to Opus 5.6: Haiku 5.5, Sonnet 5.5 and 5.6, Opus 5.5 and 5.6. **Never Fable**, even if the configuration file names it: the app refuses to start and says why. | M0 | Larry, 2026-12-14 | In progress (R4a: the gate, applied at start; R5: every Claude call goes through it, and Claude Code may not switch models by itself). Changed (Larry, 2026-12-24): the list is configurable and its default limit is Opus 5.6, was fixed at Opus 5.5 |
| MODEL-12 | **Usage cap:** an optional limit on the number of Claude calls, per model, per run and per day, set in the configuration file. When a cap is reached the app stops before the next call, saves its state, and tells Larry, so a run cannot use up his plan. | M0 | Larry, 2026-12-14 | In progress (R4b: the caps, the count of every call, and the stop with its message; R5: Claude calls go through them; R30a: each call that follows a lookup counts too; if Claude asks for a tool that does not exist, one call for each open session, at most 3 in one `topics summarize`, `topics plan` or `topics build` run, can start past the cap and is counted, and each command that has state to keep saves it when it is built) |
| MODEL-9 | **Prompt injection guard.** Content is put in clearly marked blocks in interviewer and grader prompts; no write or shell tools during the interview; the topic modeler gets read tools only inside the content workspace. | M1 | 4.2 | In progress (R30: content goes to Claude in a marked block that it cannot end itself; R30a: read tools only, inside the workspace, each use checked; the interviewer in R38) |

## 3. Content ingest and normalization

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| INGEST-1 | Content workspace per piece of content, holding its normalized working form. | M1 | 4.1 (#1) | Done (R28: `interviewer ingest` creates or refreshes it in the data folder; each later format adds its own working form) |
| INGEST-2 | **Code** from a zip file or a local repository: unzip, explore with the Agent SDK file tools (Read, Grep, Glob); working form is the source tree plus a generated map (files, modules, key symbols). | M1 | 3.3 | Done (R29: `interviewer ingest` reads the code of a repository or a zip; R29a: it writes the map, `code_map.md`; R30a: Claude explores it with the file tools) |
| INGEST-3 | **Markdown and plain text** documents. | M1 | 10 | Done (R28: copied as UTF-8 with the same paths and line numbers) |
| INGEST-4 | **PDF, Word, slides, HTML** to Markdown with page or slide anchors: MarkItDown for speed, Docling for layout heavy PDFs; Claude can also read PDFs directly. | M3 | 3.3 | Planned |
| INGEST-5 | **Web site:** fetch and convert to Markdown, one file per page, with crawl depth as a setting. | M3 | 3.3 | Planned |
| INGEST-6 | **Audio and video:** `ffmpeg` extracts the audio, the same Whisper model transcribes it; working form is a timestamped transcript. | M3 | 3.3 | Planned |

## 4. Topic modeler

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| TOPIC-1 | Build the **topic tree** with the model configured for the topic modeler role (MODEL-4), offline: level 1 core ideas down to details. Built once per content and cached as `topics.json`. | M1 | 4.1 (#2) | Done (R31: `interviewer topics plan` makes the topics; R31a: `interviewer topics build` writes their claims and `topics.json`). Changed (review alignment, 2026-12-14): configured model, was strongest |
| TOPIC-2 | **A question pool on every node**, not only leaves: 5 to 15 short, checkable knowledge claims per node (each one the basis of a question), each with a source pointer (file and line range, page, or timestamp) and a difficulty guess (easy, medium, hard). An interview asks only a sample of a node's pool, and different interviews may ask different claims. | M1 | 5.1 | Done (R8: the data model and the file format; R31a: `interviewer topics build` has Claude write the pools, and checks that each claim leads to lines that exist). Changed (Larry's scoring rule, 2026-12-14): pool of 5 to 15 claims, was 1 to 5 |
| TOPIC-3 | **Shape constraints:** 3 to 8 level 1 topics (more are grouped under an extra level), 2 to 8 children per node, 5 to 15 claims per node. | M1 | 5.1 | Done (R8: `interviewer tree check` reports every broken rule; R31: applied to the topics Claude plans, which it corrects when they break a rule, with at most `max_topics` (60) topics and `max_levels` (4) levels, both settings; R31a: applied to the claims in the same way). Changed (Larry's scoring rule, 2026-12-14): 5 to 15 claims, was 1 to 5 |
| TOPIC-4 | **Per kind topic definitions.** Code: level 1 is main responsibilities or architecture parts; lower levels are modules, data flows and design decisions, then specific behaviors, edge cases and reasons ("why" and "what happens when"). Documents and talks: core arguments, then supporting points, then specifics (definitions, numbers, examples). | M1 | 5.1 | Done (R31: both definitions are in the instructions to Claude for the plan of topics) |
| TOPIC-5 | **Large content, map reduce:** summarize each chunk (file, directory, chapter, transcript segment), merge summaries upward into the hierarchy. No vector database; explicit source pointers instead. | M1 | 3.4 | In progress (R30: `interviewer topics summarize` sums up each part with source pointers; R31: they are merged into one hierarchy of topics, and parts in no topic are shown with the reason; the time for large content, T-16, is still to be measured with `interviewer topics build`, which logs it (R31a); content above the setting `max_summary_chars`, by default roughly 80,000 lines, is refused, and merging it in several rounds is optional work in the roadmap) |
| TOPIC-6 | During the interview only the source spans for the current topic are put in context. | M1 | 3.4 | Planned |
| TOPIC-7 | The modeler **proposes level shares** with the tree, using the default rule (SCORE-2). | M1 | 5.2 | Done (R32: `interviewer topics build` writes them into `topics.json`, without asking Claude) |
| TOPIC-8 | **Tree review and edit** before an interview: Larry can edit topics and claims, change level shares, set level 1 importance weights, and regenerate a subtree. On by default for new content, optional otherwise. | M1 | 4.1 (#2), 8 (#7, #8), 9 | In progress (R34: the server reads a tree, checks and saves a changed one, keeps the earlier ones, and holds the review flag; regenerating a subtree in R34a, the page in R35) |

## 5. Interview flow (question policy and controller)

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| FLOW-1 | **Question policy in code:** decides the next node and its claims, and the next move for each possible grade before the answer arrives. Deterministic given a seed, so a run can be replayed. | M1 | 4.1 (#3), 5.7 | Done (R16: `src/interviewer/policy.py`) |
| FLOW-2 | **Breadth floor** (recommended policy, step 1): one question on the core claims of each level 1 topic, in random order, using at most 25% of the expected exchanges. If the budget is too short for all, sample level 1 topics at random without replacement; uncovered ones keep the largest uncertainty so step 2 picks them first. | M1 | 5.6 | Done (R16; the first part of the `adaptive` policy since R17) |
| FLOW-3 | **Adaptive depth first rounds** (step 2): start each round at the topic whose next answer is expected to add the most confidence (P_t, ACC-1; compared before the calibration of ACC-5, whose steps hide what one more answer adds) times its weight, with a small random term for variety. An unreached topic counts as a confidence of 0; the Accuracy Score leaves it out, so following that score itself would mostly never open a new topic. The choice is among level 1 topics, those with no question yet first, and the subtopics of topics that were answered well. After a Not answered that broke a round off, the next round starts at another topic if there is one. Keep asking from a topic's pool until its confidence reaches the target, mastery breaks down (FLOW-4) or no claims are left. **Descend to a topic's subtopics only when the topic itself was answered well**: its confidence reached the target and mastery never broke down in it. A topic that ran out of claims below the target does not qualify. | M1 | 5.6 | Done (R17: `adaptive`). Changed (Larry's scoring rule, 2026-12-14; made precise in R17, 2026-12-26: how topics are compared, where a round can start, what answered well means) |
| FLOW-4 | **Mastery breakdown rule:** one Not met, or two Partially met in a row. Not answered counts as Not met. At breakdown, check the breadth of the sibling subtopics at that level with one question for each that has had none yet, then start a new round. Rule tuned in the harness. | M1 | 5.6, 8 (#9) | Done (R17). Changed (R17, 2026-12-26): siblings already asked about are skipped. Changed (Larry, 2026-12-27): Not answered counts as breakdown |
| FLOW-5 | **Stop** at the time budget, or earlier only when every topic the interview can still reach has been covered to the target Accuracy. A topic whose claims were all asked is always covered. The Accuracy Score alone never stops an interview, because unreached topics score 0. | M1 | 5.6 | In progress (R17: the early stop; the time budget and the live estimates come in R40 and R41). Changed (Larry, 2026-12-14; R17, 2026-12-26: running out of claims; Larry, 2026-12-27: a Not answered claim has a grade that counts, so no topic runs out below the target) |
| FLOW-6 | **Goal default policy** kept as a selectable baseline: random topic, depth first, then breadth, no floor. | M1 | 5.6 | Done (R16: `goal_default`) |
| FLOW-7 | **Pure breadth policy**, selectable for comparison. | M4 | 6.2 | Planned |
| FLOW-8 | **Interview controller:** runs the loop and the clock; default target length about 30 minutes (25 to 40 exchanges). | M1 | 4.1 (#8), 7.2 | Planned |
| FLOW-9 | Settings: English only at first; δ = ±10 points per topic, configurable (Larry's scoring rule, 2026-12-14; was ±5 on the Mastery Score); interview time budget; **target Accuracy, 90 by default** (Larry, 2026-12-14; lowered if interviews run too long). All of these live in the settings file `interviewer.toml`. | M1 | 8 (#11) | Changed (Larry's scoring rule, 2026-12-14): δ per topic |
| FLOW-10 | By convention the person does not look at the content during the interview; not enforced. | M1 | 8 (#10) | Planned |

## 6. Interviewer (fast model, during the interview)

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| ASK-1 | **One call per turn:** when an answer arrives, a single fast model call returns a provisional grade of the targeted claims (structured output) and the next question for the branch that grade selects. Streams text. | M1 | 4.1 (#4), 5.7 | Planned |
| ASK-2 | **Provisional grades steer only.** They never enter a score. | M1 | 5.7 | Planned |
| ASK-3 | **Question style:** conversational, one question at a time, never stacked, favors *why* and *how* over recall, never reveals the answer. | M1 | 4.1 (#4), 5.6 | Planned |
| ASK-4 | **Natural responses:** reacts to the answer as the model naturally would, adds information when it helps (for example correcting a stated misunderstanding), then asks the next question. Must not give away claims not yet asked. | M1 | 5.6 | Planned |
| ASK-5 | **One follow up** on a vague answer before the claim is graded. | M1 | 5.6 | Planned |
| ASK-6 | **Reasonable effort on unresponsive or unclear answers:** one rephrase, one clarifying follow up if needed, a gentle prompt after about 20 s of silence; then move on to the next topic. The claim is graded **Not answered**, which counts as wrong (SCORE-4). | M1 | 5.6, 8 (#12) | Changed (Larry, 2026-12-27): counts as wrong, was scored as unasked |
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
| SCORE-1 | **Level shares weights:** each level gets a share of the total, written in points adding to 100 (as fractions, adding to 1), split among its topics: level 1 by importance (equal by default), deeper levels equally among a parent's subtopics. Claims split their topic's weight equally. | M1 | 5.2, 5.9 | Done (R9, R10) |
| SCORE-2 | **Default level shares** (each level at most half the level above, last level about 25% of the level above): 100; 80 / 20; 62 / 31 / 7; 56 / 28 / 13 / 3 for 1 to 4 levels. Per content setting, changeable before an interview. | M1 | 5.2, 8 (#3) | Done (R9: `level_shares` in `topics.json`; the page to change them is TOPIC-8) |
| SCORE-3 | **Shallow branches:** a topic with no subtopics takes the shares of the levels below it in its branch. | M1 | 5.2 | Done (R9) |
| SCORE-4 | **Topic score** is estimated from the sample of its own claims that was asked: the average grade (Met 1, Partially met 0.5, Not met 0) of its asked claims, independent of its parent. Claims not asked in a reached topic do not count against it. **A topic the interview never reached scores 0**: it is never guessed from other answers. A Not answered claim was asked and counts as Not met, so a topic with only such claims was reached and scores 0. The grade itself is kept as Not answered, for the audit and GRADE-8. | M1 | 5.2, 5.3 | Done (R10, R23). Changed (Larry's scoring rule, 2026-12-14). Changed (Larry, 2026-12-27): Not answered counts as Not met, was left out of the sample |
| SCORE-5 | **Mastery Score** = Σ over all topics of (topic score × topic weight), with weights in points (adding to 100); equivalently 100 × the same sum with weights as fractions (adding to 1), as in AUDIT-1. Range 0.00 to 100.00. Because unreached topics score 0, **100 requires every level of every topic to be reached**. The reported score is rounded half up to 2 decimals, and 100.00 is kept for full mastery: anything less that would round to it is reported as 99.99. | M1 | 5.2 | Done (R10). Changed (Larry's scoring rule, 2026-12-14): unreached topics count 0 |
| SCORE-6 | **Per topic estimate:** each reached topic's grades follow a three outcome distribution (Not met 0, Partially met 0.5, Met 1) with a Dirichlet posterior from its asked grades (prior per level, uniform Dirichlet(1, 1, 1) until fitted, SCORE-10). The topic's pool score is the average of its asked grades and the grades its unasked claims would get, predicted by the Dirichlet multinomial. Replaces the joint hierarchical model of proposal 5.3: no topic borrows evidence from another. The Mastery Score itself stays the sample average (SCORE-4). | M1 | 5.3 | Done (R11). Changed (review alignment, 2026-12-14): three grade Dirichlet, replaces the joint hierarchical model |
| SCORE-7 | **Calculation** in closed form: the exact distribution of a topic's pool score by convolution over its unasked claims (at most 15), with no random draws, so every number is exactly reproducible; well under 1 s for a few hundred nodes. An M0 test checks it against brute force enumeration and simulation. | M1 | 5.3, 7.2 | Done (R11: `tests/test_estimate.py`). Changed (review alignment, 2026-12-14): closed form, was MCMC or Laplace |
| SCORE-8 | **Claim values:** asked claims take their observed grade (1, 0.5, 0). Unasked claims in a reached topic are not given a value: the topic score is the sample average (SCORE-4). Every claim in an unreached topic counts 0 through its topic. | M1 | 5.3, 5.4, 5.6 | Done (R10, R12). Changed (Larry's scoring rule, 2026-12-14) |
| SCORE-9 | **Headline Mastery Score** is the score of SCORE-4 and SCORE-5. The report also shows, per topic, how many of its claims were asked out of its pool, and the share of topic weight reached. (The separate Demonstrated score of proposal 5.4 is no longer needed: the headline already counts unreached topics as 0.) | M1 | 5.4, 7.5 (#2) | Done (R12). Changed (Larry's scoring rule, 2026-12-14): no Demonstrated score |
| SCORE-10 | **Priors fitted** (Dirichlet α₀ = (α_not_met, α_partial, α_met) per level): uniform (1, 1, 1) at first; fitted on Tier 0 training runs in M0 (HARNESS-0), refit with Tier 1 and comparison runs in M4, then refined from Larry's real interviews (empirical Bayes). The prior only affects the Accuracy Score, never the Mastery Score. Fitted on the grades of the claims that were asked, because a real interview has no others. A level keeps the uniform prior if fewer than 100 of its topics have 2 answers or more, or if its topics settle no prior. Each version records the run it was fitted on. Versions are never changed, and the app uses the latest. | M0, M4, ongoing | 5.3 | In progress (R20: `v1`, fitted on Tier 0 training runs; R23: `v2`, refitted because Not answered now counts as Not met; the refits follow in R75 and R84). Changed (Larry's scoring rule, 2026-12-14) |
| SCORE-11 | **Live estimates during the interview:** the same per topic estimates on provisional grades guide the policy and the time estimate. | M1 | 4.1 (#6) | Changed (Larry's scoring rule, 2026-12-14) |
| SCORE-12 | Larry's seven **worked examples** are automated acceptance tests for the scoring gate (25.00, 25.00, not possible, 37.50, 6.25, 81.25, 99.375), as arithmetic on topic scores. (Example 5 scores subtopics whose parent was not known; the interview would not reach that case under FLOW-3, but the arithmetic still holds.) | M1 | 5.2 | Done (R10: `tests/test_score.py`) |

## 9. Accuracy Score and time estimate

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| ACC-1 | **Accuracy Score:** how confident we are that each reached topic's sample of questions is representative of its whole pool. For a reached topic t, P_t = Pr(\|pool score − sample score\| ≤ δ \| its answers), where the pool score is the topic's score if every claim in its pool were asked (Dirichlet multinomial over its unasked claims, SCORE-6), and δ = 10 points on the topic's 0 to 100 scale by default. **Accuracy Score = 100 × the weighted average of P_t over reached topics**, by topic weight. Above 0 from the first answer; a topic whose claims were all asked has P_t = 1. A Not answered claim counts as Not met (SCORE-4). **As reported**, the Accuracy Score and each P_t (in percent) are rounded half up to 2 decimals, with both ends kept: 100.00 only when no grades of the open claims could move any reached topic's score by more than δ (anything less that would round to it is 99.99), and 0.00 only for a true 0, as with no answers (anything above 0 that would round to it is 0.01). | M1 | 5.5 | Done (R13: calculated and shown by `interviewer score`; R21: P_t is corrected by the calibration of ACC-5, except when it is certain, and T-3 is measured). Changed (Larry's scoring rule, 2026-12-14): per topic sample confidence, was closeness to a full coverage score. Changed (Larry, 2026-12-27): Not answered counts as Not met, was predicted like an unasked claim |
| ACC-2 | **No answers:** with no reached topic the Accuracy Score is 0.00. Each topic's P_t is shown in the report. | M1 | 5.5, 7.5 (#1) | Done (R13). Changed (Larry's scoring rule, 2026-12-14): replaces the chance level P₀ |
| ACC-3 | **Coverage index** 100 × (P − P₀) / (1 − P₀). | M1 | 5.5, 8 (#4) | Dropped (Larry's scoring rule, 2026-12-14): Accuracy is 0 with no answers by definition, so no index is needed |
| ACC-4 | **Grading confidence** reported separately: agreement between repeated gradings and share of deferred grades. | M1 | 5.5 | Planned |
| ACC-5 | **Calibration:** reliability plot of P_t against the topics' true pool scores in the harness, monotone recalibration fitted on training runs, reliability reported on held out profiles and runs before the score is trusted. An accepted recalibration is applied to the product Accuracy Score as a versioned table; each interview records the version it used. Fitted on the interviews of the recommended policy only, because how often a P_t is right depends on when a policy leaves a topic. A version is used only with the scoring rule, method, priors and δ it was fitted for, so `v1`, from before Not answered counted as wrong, is refused. The policy compares topics by the P_t before the calibration, but a topic has reached the target only by the calibrated P_t, as it is shown. | M0 | 5.5, 6.1 | Done (R21: `v1`, fitted with `interviewer harness calibrate`; R23: `v2`, refitted for priors `v2`; T-3 is met over all profiles together, not for each profile by itself). Changed (review alignment, 2026-12-14; made precise in R21, 2026-12-26) |
| ACC-6 | **10 sample consistency baseline:** the Goal's hypothesis, implemented per topic as a jackknife over the topic's asked claims with finite population correction (standard deviation divided by √n, corrected for the pool size), compared with ACC-1. A topic with fewer than 2 asked claims is reported as "too few answers" by this method. | M4 | 5.8 | Changed (review alignment, 2026-12-14) |
| ACC-7 | **Bootstrap over a topic's asked answers** as a third method for the per topic confidence, for comparison. A topic with fewer than 2 asked claims is reported as "too few answers" by this method. | M4 | 5.8, 6.2 | Changed (review alignment, 2026-12-14) |
| TIME-1 | **Time estimate for a target Accuracy:** Monte Carlo continuation with the active policy from the current per topic estimates, number of questions to reach the target, times the measured seconds per exchange. Improves during the interview. Answers are drawn from each topic's grades so far and the fitted priors. As many of the wrong ones are Not answered as so far, because the policy goes on differently after those. The estimate is the median of 40 continuations, with a range meant to hold 8 times in 10, or "never" if that continuation runs out of questions first: a forecast, because others can still reach the target. | M5 | 5.5 | In progress (R22: the number of questions, checked in the harness; the seconds per exchange and the display come in R80). Changed (Larry's scoring rule, 2026-12-14) |
| TIME-2 | **Pre-interview time estimate** from the tree (pool sizes) and the fitted priors. | M5 | 5.5 | Planned |

## 10. Deterministic scoring gate

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| GATE-S1 | Plain Python, no language model. Runs **after the interview ends**. Same inputs always give the same scores. | M1 | 5.9 | Planned |
| GATE-S2 | **Validate structure:** schema; claim and topic ids exist in the `topics.json` snapshot; turn ids exist in the transcript; the question turn really targeted that claim (from the policy log). | M1 | 5.9 | Planned |
| GATE-S3 | **Validate traceability:** every quote appears verbatim at the stated offsets in the stated answer turn; Met or Partially met with no valid quote is rejected; every asked claim has exactly k runs. | M1 | 5.9 | Planned |
| GATE-S4 | **Validate weights:** level shares add to 100; topic weights add to each level's share; no orphans. | M1 | 5.9 | Planned |
| GATE-S5 | **Combine runs:** majority grade per claim with agreement rate; no majority is flagged for human review and counted at the median grade. | M1 | 5.9 | Planned |
| GATE-S6 | **Calculate** topic scores, Mastery and Accuracy (with each P_t). | M1 | 5.9 | Changed (Larry's scoring rule, 2026-12-14) |
| GATE-S7 | **Cross check** against the scores Claude stated; differences go in the audit; the gate's numbers are always the ones reported. | M1 | 5.9 | Planned |
| GATE-S8 | **No silent drops:** failed records are listed with the reason, and the report marks scores **provisional** until they are fixed (regrade or override) and the gate is run again. | M1 | 5.9 | Planned |
| GATE-S9 | Records every step of the calculation for the audit. | M1 | 5.9 | Planned |

## 11. Storage, transcript and audit

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| STORE-1 | Per interview: `transcript.jsonl` (every turn with timestamps and interruptions), `policy.jsonl` (each move and why), `scoring_inputs.jsonl`, `topics.json` snapshot, `scores.json`, model names, versions, seed and prompts version, and a **scoring snapshot**: the scoring rule, priors version, calibration version, δ and Accuracy method used, so later refits never change an old interview's scores and the audit can be replayed exactly. | M1 | 4.1 (#9) | Planned |
| STORE-2 | Optional audio recording. | M2 | 4.1 (#9) | Planned |
| STORE-3 | **`transcript.html`**: the full conversation, one numbered turn per question or answer, saved beside the CSV files. | M1 | 5.9 | Planned |
| STORE-4 | **`report.md`**: both scores, each topic's score and confidence (asked out of its pool, or not reached), grading confidence, the share of topic weight reached, the spreadsheet formulas, the gate's results and Claude's stated scores side by side, provisional status, evasion flag. | M1 | 4.1 (#9), 5.9 | Planned |
| AUDIT-1 | **`audit_mastery.csv`**, one row per topic: topic_id, level, weight, weight_reason, pool_size, asked, sum_of_grades, score, score_reason. Weights add to 1. score = sum_of_grades / asked, or 0 when asked = 0. Mastery = 100 × SUMPRODUCT(weight, score). The reported value is rounded as in SCORE-5. A second file, **`audit_claims.csv`**, has one row per claim: claim_id, topic_id, asked, grade, question_turn, answer_turn, reason; each topic's asked and sum_of_grades are COUNTIFS and SUMIFS over it. | M1 | 5.9 | Changed (Larry's scoring rule, 2026-12-14) |
| AUDIT-2 | **`audit_accuracy.csv`**, one row per reached topic: topic_id, weight, pool_size, n_not_met, n_partial, n_met (the three grade counts), the three prior parameters, δ, raw P_t, calibrated P_t, with a first row naming the method and the interview's scoring snapshot (priors version, calibration version, δ, method). Accuracy = 100 × SUMPRODUCT(weight, calibrated P_t) / SUM(weight). The reported values are rounded as in ACC-1, whose test for 100.00 needs only the pool size, the grade counts and δ. P_t is exact (no random draws) and recomputable with `interviewer audit verify`. | M1 | 5.9 | Changed (Larry's scoring rule, 2026-12-14) |
| AUDIT-3 | **`audit_checks.csv`** with the gate's validation results. | M1 | 5.9 | Planned |
| AUDIT-4 | **Concise reason per input number:** where it came from and the value used; an asked claim's reason names its grader runs, question and answer turns and quote; a topic's score reason says how many of its pool were asked and their grades, or that it was not reached; a weight's reason shows how it follows from the level shares. | M1 | 5.9 | Changed (Larry's scoring rule, 2026-12-14) |
| AUDIT-5 | **`interviewer audit verify <interview>`** recomputes every topic score and each P_t exactly (pinned library versions). Optional; the spreadsheet check does not depend on it. | M1 | 5.9 | Planned |

## 12. Chat interface and voice

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| UI-1 | **Single chat window** in the browser on `localhost` (small TypeScript page served by the backend). Interviewer turns are shown as text. | M1 | 4, 4.3 | Planned |
| UI-2 | **Typed answers** in the same chat. | M1 | 4 | Planned |
| UI-3 | **Spoken answers** transcribed into the chat as text; the transcription is shown and can be corrected before sending. | M2 | 3.2, 9 | Planned |
| UI-4 | **Settings page:** the user sees and changes the settings of `interviewer.toml` in the app itself. | M1 | Larry, 2026-12-28 | Planned (R31: the first of them, the limits on a topic tree, are in the file; the page in R36a) |
| VOICE-1 | **Turn detection:** Silero VAD (ONNX, CPU) with a tunable silence threshold, so thinking pauses do not end a turn. | M2 | 3.2 | Planned |
| VOICE-2 | **Pause tolerance controls:** hold to keep talking, or press a key to end the turn at once. | M2 | 4.4 | Planned |
| VOICE-3 | **Streaming speech to text:** faster-whisper `base.en` int8 on CPU in short chunks (fallbacks whisper.cpp, Moonshine or Parakeet on ONNX, Chrome on-device Web Speech), with the topic tree's key terms passed as a prompt. | M2 | 3.2 | Changed (R24, 2026-12-27): `base.en`, was `small.en`, because it is as accurate on Larry's voice and almost 3 times as fast |
| VOICE-4 | **Natural voice:** Kokoro-82M on CPU via ONNX, streamed sentence by sentence (fallbacks Piper, Windows voices). No XTTS, F5 or Fish weights (non-commercial licenses). | M2 | 3.2 | Planned |
| VOICE-5 | **Always listening:** microphone open while the interviewer speaks, with browser echo cancellation; VAD threshold raised while speaking; headphones as a fallback. | M2 | 4.4, 9 | Planned |
| VOICE-6 | **Barge in:** when the person speaks or types, playback stops at once and the model stream is cancelled; the cut off question is saved as interrupted, with how much was spoken. | M2 | 4.4 | Planned |
| VOICE-7 | **Spoken controls:** "wait", "repeat that", "can you rephrase", "skip", handled without a model call where possible. | M2 | 4.4 | Planned |
| VOICE-8 | **Warm start and full speed:** speech models stay loaded between turns, and Windows may not save power on the speech process. | M2 | 4.4 | Changed (R24a, 2026-12-27): full speed added, because with the browser busy speech was 3 to 4 times slower without it |

## 13. Review and evaluation

| ID | Feature | M | Ref | Status |
|---|---|---|---|---|
| REVIEW-1 | **Review UI:** transcript with provisional and final grades, evidence inline, interruptions and overrides. | M5 | 4.1 (#10) | Planned |
| REVIEW-2 | **Grade override:** Larry can override any grade; the gate reruns and the override is saved as calibration data. | M5 | 4.1 (#10) | Planned |
| REVIEW-3 | **Blind independent grading** mode: Larry grades a sample of real answers without seeing the AI grade; Cohen's κ is computed and the confusion rates feed the Tier 0 noise model. | M5 | 6.3 | Dropped (Larry, 2026-12-14): as SPIKE-3; Larry reviews scores through the audit when he chooses. |
| REVIEW-4 | **Transcript review checklist:** was each question relevant and fair, did it leak the answer, did coverage match the plan, does each grade's evidence support it. | M5 | 6.3 | Dropped (Larry, 2026-12-14): Larry reviews transcripts himself at each milestone, with the review UI (REVIEW-1). |
| EVAL-1 | **Tier 0 simulator** (no LLM): profiles assign every claim a true outcome; each simulated interview pre-generates a complete noisy grade vector through a grader noise model, with a usable grade also for the claims an evasive candidate would not answer; the policy sees only the grades it selects. Thousands of runs in minutes. | M0 | 6.1 | Done (R15: `interviewer harness simulate`; the grader's error rates are assumed) |
| EVAL-2 | **Tier 1 controlled answers:** an LLM answerer given the claim table answers each claim correctly, partly, with "I don't know" or a plausible misconception; a check pass verifies each answer matches its outcome; every claim is graded once by the real grader for a complete graded reference. | M1 | 6.1 | Planned |
| EVAL-3 | **Two references** per run. **Sampling reference M\***: the Mastery Score if every claim in each **reached** topic's pool had been asked (asked claims keep the grade they received; the rest take the grade that asking them would give, in Tier 0 from the pre-generated grades and in Tier 1 from the complete graded reference; Not answered counts as Not met), with unreached topics still 0. Accuracy calibration is measured against each topic's pool score, from the same grades. The same score if the candidate had also answered every one of those claims is a separate diagnostic: it shows how much skipping lowers a score. **True mastery M_true**: the weighted score of the assigned true outcomes over every topic, reported for information (a short interview is expected to score below it, because unreached topics count 0). | M0 | 6.1 | In progress (R18: both references for Tier 0, in the results of `interviewer harness run`; Tier 1 follows in M1). Changed (Larry's scoring rule, 2026-12-14; Codex's review of R15, 2026-12-26: evaded claims; follows SCORE-4 as Larry changed it, 2026-12-27: an evaded claim counts as wrong in M\* too) |
| EVAL-4 | **Fit and test on separate data:** priors and recalibration fitted on training runs; all metrics reported on held out profiles and runs. | M0 | 6.1 | Done (R18: runs are split 70 / 30, and no held out run shares its tree or candidate with a training run; R19: the metrics use held out runs only; R20: the priors are fitted on training runs only; R21: so is the calibration) |
| EVAL-5 | **Uneven profiles:** core only; one branch deep, rest absent; details without core; uniform partial; misconception prone; evasive; random. | M0 | 6.1, 9 | Done (R15) |
| EVAL-6 | **Per profile metrics:** signed bias and mean absolute error of the Mastery Score against M\*, the per topic confidence reliability plot, questions needed to reach the target Accuracy (90). | M0 | 6.1 | Done (R19: in the report of `interviewer harness run`). Changed (Larry's scoring rule, 2026-12-14) |
| EVAL-7 | **Comparisons** with enough Tier 0 runs and 30+ Tier 1 runs per content: policy (Goal default, recommended, pure breadth); per topic Accuracy method (corrected 10 sample, bootstrap, Dirichlet based P_t), each per topic; level share settings; provisional grading decision change rate and its effect on error. Produces a comparison report; defaults are confirmed or replaced on evidence. | M4 | 6.2 | Changed (review alignment, 2026-12-14): the unasked claims experiment is dropped, superseded by Larry's scoring rule |
| EVAL-8 | **Fuller assessment reference:** a long untimed session that reaches every topic, whatever the normal descent, breakdown and stop rules would do, and asks a large share of each pool; compared with a normal 30 minute interview on the same content and person, topic by topic for the topics both reached (T-7). | M5 | 6.3 | Changed (review alignment, 2026-12-14) |
| EVAL-9 | **Self tests:** content Larry knows well, content studied for 30 minutes, and unseen content must score in that order. | M5 | 6.3 | Planned |
| EVAL-10 | **Repeat test:** same person, same content, two interviews. | M5 | 7.1 | Planned |

## 14. Acceptance targets

A feature is not finished until the targets that depend on it are measured. Targets come from proposal section 7; numbers marked *estimate* are checked in M0 and may change here.

| ID | Measure | Target |
|---|---|---|
| T-1 | Grader agreement with Larry (3 levels) | Dropped (Larry, 2026-12-14), with SPIKE-3 and REVIEW-3 |
| T-2 | Mastery error against M\* on ground truth profiles (Tier 0 and 1), 30 min, ≤ 60 nodes | MAE ≤ 8 points; signed bias within ±5 for every profile type |
| T-3 | Accuracy calibration (per topic P_t) | Observed hit rate within 10 points of the stated probability in every band, over all profiles together, for the recommended policy (Larry, 2026-12-27). The bands that miss for one profile by itself are listed in the report, and do not decide |
| T-4 | Provisional vs. final grade | Policy move differs in ≤ 15% of turns; Accuracy in 30 min within 5 points of a run that waited for final grades |
| T-5 | Spreadsheet check | Recomputed Mastery and Accuracy match the reported scores exactly (tested automatically on recorded interviews) |
| T-6 | Input reasons | Every input number has a reason; every asked claim's reason names its question and answer turns |
| T-7 | Fuller assessment | Each topic reached in both: 30 minute topic score within ±10 points of the fuller one |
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
| T-18 | Estimate update during the interview | < 1 s for a few hundred nodes |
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
| Reasonable effort, then move on; unclear answers and faking scored as not mastered | ASK-6, GRADE-3, SCORE-8, FLOW-4, GRADE-8 |
| Depth first flow, best practice, defaults as baselines | FLOW-1 to FLOW-7, EVAL-7 |
| Default scoring: level shares, topic weights, shallow branches, independent topic scores, worked examples | SCORE-1 to SCORE-5, SCORE-12 |
| Mastery Score 0.00 to 100.00, breadth first | SCORE-1 to SCORE-11 |
| Accuracy Score 0.00 to 100.00 | ACC-1, ACC-2, ACC-4, ACC-5 |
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
- An API key path for the model (proposal 3.1). Ruled out by Larry on 2026-12-14: the app uses his subscription only.
- Languages other than English (proposal 8, #11).
- Speech to speech voice models (not available through a Claude subscription, proposal 3.2).
- A vector database for large content (proposal 3.4, not needed at first).

## Change log

| Date | Change |
|---|---|
| 2026-12-28 | R34: TOPIC-8 In progress. While `interviewer serve` runs, a topic tree can be read and changed over HTTP: topics, claims, level shares, importance and the review flag, `needs_review`, which is on for a new tree. A change that breaks a rule is refused with the reason, and each earlier tree is kept in `topic_versions`. Regenerating a subtree is split off as R34a; the page is R35. |
| 2026-12-28 | R33: PLAT-2 and PLAT-3 Done. `interviewer serve` starts the app on this computer only and opens its page in the browser, which shows that it is connected. The page can do nothing else yet. The port is a setting, `port`. |
| 2026-12-28 | R32: TOPIC-7 Done. `interviewer topics build` writes the default level shares for the tree's number of levels into `topics.json` as `level_shares`, where they can be changed, and prints them; `interviewer tree weights` shows them with the weight of each topic. Claude is not asked for them: the default rule sets them. |
| 2026-12-28 | R31a: TOPIC-1, TOPIC-2 and TOPIC-3 Done; MODEL-6 and TOPIC-5 stay In progress. `interviewer topics build` has Claude write 5 to 15 claims for each planned topic, each with its file and lines and a difficulty, and saves the tree as `topics.json`. A tree that is there is never replaced, because it may have been edited; if the content has changed since, the command says that it no longer fits. MODEL-12 names this command too: it makes missing summaries itself, within the same limit of 3 calls past a cap. |
| 2026-12-28 | R31: TOPIC-4 Done, TOPIC-1 and MODEL-6 In progress, TOPIC-3 and TOPIC-5 updated. `interviewer topics plan` has Claude merge the summaries into one hierarchy of topics that keeps the shape rules, and shows what it left out and why. **Decision (Larry): the limits are the user's choice**, in `interviewer.toml` and later on a settings page in the app (UI-4, added; R36a). The defaults are 60 topics, 4 levels and roughly 80,000 lines of content. Writing the claims and `topics.json` (TOPIC-1, TOPIC-2) is split off as R31a. MODEL-12 names the new command too: it sums up new parts itself, within the same limit of 3 calls past a cap. |
| 2026-12-28 | R30a: INGEST-2 Done, MODEL-9 stays In progress. While Claude sums up a part it can look things up in the workspace with Read, Grep and Glob, and nowhere else. MODEL-12 keeps its meaning: each further call to Claude that a lookup leads to counts for the caps. **Decision (Larry): in the rare case that Claude asks for a tool that does not exist, one run may start up to 3 calls past a cap;** they are counted. |
| 2026-12-28 | R30: TOPIC-5 and MODEL-9 In progress. `interviewer topics summarize` has Claude sum up each part of the content, with the file and lines of each point, and saves the summaries for the next run. Exploring the content with the file tools (INGEST-2, MODEL-9) is split off as R30a. |
| 2026-12-28 | R29a: INGEST-2 stays In progress. `interviewer ingest` also writes `code_map.md`, a map of the code files and their key symbols with their lines. |
| 2026-12-28 | R29: INGEST-2 In progress. `interviewer ingest` reads the code of a local repository or a zip file, without build output and what git ignores. **Decision (Larry): a file or folder that git ignores is read when it is itself given to the command.** The map of its key symbols is now R29a (Larry split R29), and exploring the code with the file tools is part of R30. |
| 2026-12-28 | R28: INGEST-1 and INGEST-3 Done. `interviewer ingest <path>` copies the Markdown and text files of a folder into a content workspace with a manifest, and refreshes it when run again. |
| 2026-12-28 | R25a results: SPIKE-2 Done. All 3 of Larry's interruptions were noticed, with silence after 0.18 to 0.24 s (T-13: 0.3 s), and he rates the voice loop comparable to Chakra for response speed and interrupting (T-14). |
| 2026-12-28 | R27: SPIKE-4 Done, GATE-3 updated. `planning/m0-results.md` sums up the M0 exit: both gates and the harness pass, T-11 and T-12 are missed, and T-14 waits for Larry's rating. **Decision (Larry): building goes on with the typed interview (M1)** although T-11 and T-12 are missed. Both targets stay, and the speed is worked on with the voice features of M2 (ASK-7). |
| 2026-12-28 | R25a: SPIKE-2 stays In progress. The voice loop prototype stops speaking and stops Claude when the person speaks, and measures the time to silence (T-13); the run on Larry's laptop and his rating against Chakra (T-14) are still to come. |
| 2026-12-27 | R25 results: SPIKE-2 stays In progress. The voice loop was measured on Larry's laptop: first sound after 2.56 s (T-11: 1.5 s) and question after 4.87 s (T-12: 2.0 s). Kokoro keeps up. |
| 2026-12-27 | R24a: with the browser busy, speech was 3 to 4 times faster once Windows' power saving was off for the program; other causes are not excluded. Changed VOICE-8: the speech process switches that off for itself. Kokoro stays, and nothing so far calls for Piper. |
| 2026-12-27 | R25: SPIKE-2 stays In progress. `spikes/voice/loop.py` is a voice loop prototype that measures the end of speech to the first sound and to the question; the run on Larry's laptop is still to come. |
| 2026-12-27 | R24a, split from R25: SPIKE-2 stays In progress. `spikes/voice/slowdown.py` looks for the cause of the slowdown under load; the run on Larry's laptop is still to come. |
| 2026-12-27 | R24: SPIKE-2 In progress. `spikes/voice/bench.py` measured the speech models on Larry's laptop and voice. Changed VOICE-3: Whisper `base.en`, was `small.en`. Under load Whisper takes more than 1 s and Kokoro cannot keep up with speech, so R25 looks for the cause first. |
| 2026-12-27 | R23: HARNESS-0 Done. The harness exit first failed, because the Mastery Score was about 11 points too high for a candidate who mostly skips what they are unsure of. **Decision (Larry): a Not answered claim counts as wrong**, was left out of the score. Changed FLOW-3, FLOW-4, FLOW-5, ASK-6, SCORE-4, SCORE-10, ACC-1, ACC-5, TIME-1 and EVAL-3, and Goal.md. M\* follows the rule, so an evaded claim counts as wrong there too. Priors `v2` and calibration `v2` were fitted for it, and with them the exit passes (`planning/m0-results.md`). **Decision (Larry): T-3 is judged over all profiles together**, for the recommended policy. From Codex's review: every result names the scoring rule (STORE-1), results and the calibration `v1` from before the change are refused (ACC-5), and the estimate of TIME-1 also plays skipped answers. |
| 2026-12-26 | R22: TIME-1 In progress. The app can estimate how many questions an interview needs to reach the target Accuracy Score, and the harness report compares the estimates made after 0, 10 and 20 questions with the number needed, for each profile. |
| 2026-12-26 | R21: ACC-1, ACC-5 and EVAL-4 Done. The Accuracy Score uses calibration `v1`, which corrects each P_t to how often such chances were right on the Tier 0 training runs of the `adaptive` policy; `interviewer harness calibrate` fits a new one. The harness report shows the bands and gaps before and after. ACC-5 now says which interviews are used and when a version applies; FLOW-3 says that topics are compared by the P_t before the calibration; the target is about the P_t as shown (Codex's review). |
| 2026-12-26 | R20: SCORE-10 In progress. The Accuracy Score uses priors `v1`, one per level, fitted on the Tier 0 training runs with `interviewer harness fit`; the uniform prior stays available as `uniform`. The harness report shows the average gap between stated and observed confidence beside that of the uniform prior. SCORE-10 now says which grades are used and when a level keeps the uniform prior. |
| 2026-12-26 | R19: EVAL-6 Done, HARNESS-0 In progress. `interviewer harness run` also writes an HTML report on the held out runs: bias and error of the Mastery Score against T-2, reliability plots of P_t against T-3, and the questions needed to reach an Accuracy of 90, for each policy and profile. |
| 2026-12-26 | R18: EVAL-3 and EVAL-4 In progress. `interviewer harness run` runs many simulated interviews for each policy and profile and saves, for each, the Mastery Score, M\*, M_true, the Accuracy Score and every reached topic's P_t and pool score, split into training and held out runs. |
| 2026-12-26 | R17: FLOW-3 and FLOW-4 Done, FLOW-5 In progress. The recommended policy is complete as `adaptive`: the breadth floor, then depth first rounds, the breakdown rule and the early stop. The three rows now say exactly how topics are compared, where a round can start, which siblings the breadth check asks about, and that running out of claims ends the questions on a topic but does not count as covering it (Codex's review). |
| 2026-12-26 | R16: FLOW-1, FLOW-2 and FLOW-6 Done. A question policy gives the next claim to ask about and the next move for each possible grade; the breadth floor and the Goal default are written, and `interviewer harness replay` shows either on a simulated candidate. |
| 2026-12-26 | R15: EVAL-1 and EVAL-5 Done. `interviewer harness simulate` makes up candidates of the seven profiles, with a true outcome and a noisy grade for every claim, and prints their true mastery. The grader's error rates are assumed (right 9 times in 10) until Tier 1 can measure them (R55). EVAL-3 now says that the references use a usable grade for every claim, also for one that was Not answered. |
| 2026-12-26 | R13: ACC-2 Done, ACC-1 In progress until its calibration (T-3) is measured. `interviewer score` prints each reached topic's P_t and the Accuracy Score, exact and tested against brute force enumeration. A scoring snapshot (method, priors version, calibration version, δ) goes with every result. ACC-1 now says how the ends are reported: 100.00 only when certain, 0.00 only for a true 0; AUDIT-2 follows it. |
| 2026-12-26 | R12: SCORE-8 and SCORE-9 Done. `interviewer score` prints, per topic, how many of its claims were asked out of its pool, or "not reached", and the share of topic weight reached. 100.00 is shown there only when every topic was reached. |
| 2026-12-26 | R11: SCORE-6 and SCORE-7 Done. `estimate_topics` gives the exact chance of each score a reached topic's whole pool could have, tested against brute force enumeration, simulation and the T-18 time limit. ACC-1 now says that P_t = 1 needs a grade for every claim of the topic, not only that every claim was asked. |
| 2026-12-26 | R10: SCORE-1, SCORE-4, SCORE-5 and SCORE-12 Done. `interviewer score` prints each topic's score and the Mastery Score from a file of grades, 100.00 is reported only for full mastery (SCORE-5; AUDIT-1 follows it), and Larry's seven worked examples are tests. |
| 2026-12-26 | R9: SCORE-2 and SCORE-3 Done, SCORE-1 In progress. `interviewer tree weights` prints the points of every topic, from the default level shares or the content's own. |
| 2026-12-25 | R8: TOPIC-2 and TOPIC-3 In progress. The topic tree has its data model and JSON schema, and `interviewer tree check` names each topic that breaks a shape rule. |
| 2026-12-25 | R7: GATE-2 and SPIKE-4 In progress. `interviewer spike capacity <repo>` measures what a topic build, a 35 turn interview and k = 3 final grading use of the plan. Larry's run passed Gate 2. |
| 2026-12-25 | R6: MODEL-7 and MODEL-8 In progress; SPIKE-1 updated. `interviewer spike session` times 10 turns in one session and an interrupt. |
| 2026-12-25 | R5: SPIKE-1, MODEL-1, MODEL-3 and MODEL-5 In progress; MODEL-2, MODEL-4, MODEL-11 and MODEL-12 updated. The app calls Claude through the Agent SDK on Larry's plan, through the model gate and the caps, and streams the reply (`interviewer ask`). |
| 2026-12-24 | R4b: MODEL-12 In progress. Optional caps per run and per day, for one model or all together, in `models.toml`; every call is counted and the app stops before a call that would go over a cap. |
| 2026-12-24 | Decision (Larry): use the latest Sonnet and Opus. The topic tree and final grading default to Sonnet 5.6, was Sonnet 5.5; where Opus is used, it is Opus 5.6. Changed MODEL-4. |
| 2026-12-24 | Decision (Larry): the allowed models are configurable (`allowed_models` in `models.toml`), and the default limit is Opus 5.6, was Opus 5.5. Changed MODEL-4, MODEL-10 and MODEL-11. Fable stays ruled out (2026-12-14). |
| 2026-12-24 | R4a: MODEL-4, MODEL-10 and MODEL-11 In progress. `models.toml` sets each role's model and the model gate refuses any model that is not on the allowed list; the caps follow in R4b and the first real call in R5. |
| 2026-12-24 | R4: MODEL-2 In progress. The `ModelClient` interface and the test fake are built; the gate and caps follow in R4a and R4b. |
| 2026-12-14 | R2: PLAT-1 In progress. The project skeleton (Python 3.12 package, `interviewer --version`, `scripts\check.bat`) is built. |
| 2026-12-14 | R1: GATE-1 and GATE-3 In progress. Gate 1 reading recorded in `planning/gates.md` (passed, with conditions); GATE-3 failure path recorded there. |
| 2026-12-14 | Second alignment from Codex's review: SCORE-10 and ACC-1 use the three parameter Dirichlet; AUDIT-2 records the three grade counts, three prior parameters, raw and calibrated P_t and the scoring snapshot. |
| 2026-12-14 | Alignment from Codex's review of PR 4: TOPIC-1 uses the configured model; SCORE-6 and SCORE-7 model the three grades with a Dirichlet so partial grades are predicted correctly; ACC-5 applies an accepted recalibration as a versioned table; STORE-1 snapshots the priors, calibration, δ and method per interview; ACC-6 and ACC-7 are per topic with a rule for tiny samples; EVAL-7 drops the superseded unasked claims experiment; EVAL-8 reaches every topic; GATE-2 is re-measured end to end before release. |
| 2026-12-14 | Decision (Larry): never an API key. GATE-3 now shrinks usage first, then Larry decides to stop or change plan; MODEL-2 keeps the interface only for the gate, caps and test fakes. |
| 2026-12-14 | Decision (Larry): target Accuracy 90 by default, set in the settings file `interviewer.toml`, to be lowered if interviews run too long; FLOW-5 stops only at the time budget or when every reachable topic is covered to the target. |
| 2026-12-14 | **Larry's scoring rule** replaces proposal sections 5.3 to 5.5: a topic is scored from the sample of its own questions that was asked; a topic the interview never reached scores 0 (never guessed), so 100 needs every level reached; the interview descends into a topic's subtopics only after the topic was answered well; the Accuracy Score is how confident we are that each reached topic's sample is representative of its whole question pool, and is above 0 from the first answer. Changed HARNESS-0, TOPIC-2, TOPIC-3 (pool of 5 to 15 claims per node), FLOW-3, FLOW-9, SCORE-4 to SCORE-11, ACC-1, ACC-2, ACC-5 to ACC-7, TIME-1, GATE-S6, AUDIT-1, AUDIT-2, AUDIT-4, AUDIT-5, STORE-4, EVAL-3, EVAL-6, EVAL-8 and targets T-2, T-3, T-5, T-7, T-18. Dropped ACC-3. |
| 2026-12-14 | Decision (Larry): the app is fully AI run and never depends on Larry grading. Dropped SPIKE-3, REVIEW-3, REVIEW-4 and targets T-1 and T-10. The grader is checked through the audit and Larry's own testing at the end of each milestone. |
| 2026-12-14 | Decisions (Larry): every check, including Gate 2, the grading study, Tier 1 and the comparisons, may use the subscription when Larry runs the app on his laptop. Added MODEL-10 (model configuration file), MODEL-11 (model gate: nothing above Opus 5.5, never Fable) and MODEL-12 (usage cap). MODEL-4 changed to the cheapest model that does each job. |
| 2026-12-14 | Decision (Larry): Gate 1 is a recorded reading of the terms, with no question sent to Anthropic, because the app is for Larry alone. GATE-1 changed to match. |
| 2026-12-14 | Alignment fixes from review: added HARNESS-0 (M0 harness scope and exit criteria); SCORE-10 split into initial M0 fit and later refits; units made explicit in SCORE-1 and SCORE-5; EVAL-3 states that asked claims keep their received grades in M\*; GATE-1 adds the re-check before each release. |
| 2026-12-14 | Created from proposal.md revision 6. All features Planned, except ASK-8 and ACC-3, which are Conditional. |
