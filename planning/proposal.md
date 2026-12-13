# Proposal: How to build the AI Interviewer

This proposal answers the analysis asked for in [Goal.md](Goal.md): the recommended way to build the AI Interviewer, how complex it is, how well it will meet the goal, where it will fall short, and what has to be settled first. Research was done in December 2026; sources are listed at the end and cited inline as [S1], [S2], and so on.

## 1. Summary

**The goal is achievable** as a single user app on a laptop, driven by Larry's own Claude subscription, with one important caveat on terms (section 3.1) and a few places where the goal as written needs a decision (section 8).

Recommendations in one paragraph each:

1. **Model access.** Use the **Claude Agent SDK (Python)** signed in with Larry's own Claude plan. Anthropic's current support article says the Agent SDK and `claude -p` "still draw from your subscription limits" when signed in with a plan [S2], and the terms forbid only offering Claude.ai login to *other* users or routing *their* requests through a plan [S1]. Put the model behind a small adapter so an API key can be swapped in if the terms change, which they already did once in 2026 [S2].
2. **Architecture.** A local Python server with a browser chat page on `localhost`. Keep the LLM in charge of *language* (building the topic tree, phrasing questions, grading answers) and keep plain code in charge of *decisions and numbers* (which topic to ask next, the scores, the time estimate). That split is what makes the scores reproducible and auditable.
3. **Interview flow.** Keep the Goal's depth first default, but add a **breadth floor**: one quick question on every core (level 1) topic first, then adaptive depth first rounds. The topic for each round is chosen by expected reduction in Mastery Score uncertainty, with the Goal's random sampling kept as the baseline policy to compare against.
4. **Grading.** Follow the pattern HackerRank's Chakra uses [S4]: a **separate grader** that rates each answer against explicit expectations ("knowledge claims") on a Met / Partially met / Not met / Not assessed scale, and that must quote the **verbatim words** in the transcript that justify each rating. Grade each answer several times and use agreement as a confidence signal [S7].
5. **Scoring.** Keep the Goal's hierarchical weights unchanged. Estimate each topic's mastery with a **hierarchical Bayesian model** so that topics the interview never reached get an estimate from their parent and siblings, with wide uncertainty, instead of a silent zero or a silent omission.
6. **Accuracy.** Define the Accuracy Score as the **probability that the Mastery Score is within ±5 points of the score full coverage would give**, rescaled so no coverage is 0.00 and full coverage is 100.00. The Goal's 10 sample consistency idea is kept as a baseline and compared against this (section 5.6). It has structural problems that I expect will make it lose.
7. **Voice.** Local speech in and out: Silero VAD for turn detection, Whisper (whisper.cpp or faster-whisper) or Parakeet for speech to text, and Kokoro-82M for text to speech, streamed sentence by sentence [S9][S10]. Final choices depend on Larry's laptop (open issue 1).
8. **Calibration.** Build an evaluation harness early with **simulated candidates of known mastery**, and compare every default against its alternative on that harness before trusting any score.

Complexity: **medium**. Roughly 10 components, 5 to 9 thousand lines of Python and TypeScript, about 8 to 12 weeks of part time work for one developer working with Claude Code (section 7). The hardest parts are not the plumbing but the measurement: getting grading that agrees with a human and an Accuracy Score that is actually calibrated.

## 2. What has been achieved elsewhere

| System | What it shows | What it does not show |
|---|---|---|
| **HackerRank Chakra** (GA in late 2026, 500,000+ beta interviews) [S3][S4] | A planner sets expectations up front, an interviewer agent follows the plan while "probing for depth, and covering every section in the allotted time", and a separate reporter agent scores each expectation from the full transcript. "Every score traces back to a specific, verbatim moment in the interview transcript"; without one, the expectation is not scored. | No published calibration or agreement data. Scores are on a 0 to 5 scale per expectation, not a statistically grounded estimate of overall mastery or of its uncertainty. |
| **Viva by NYU Stern** (2025 to 2026, ~70 students) [S5] | A voice AI oral exam. Three LLMs grade each transcript, then deliberate; agreement between them (Krippendorff's alpha) rose from 0.52 to 0.86 and from 0.65 to 0.90 after deliberation. Low agreement cases go to a human. Graded under $1 per exam within a subscription. | No measured agreement with human graders; the authors note "reliability (AI graders agree) is not validity". Early failures: stacked questions, cutting in on thinking pauses. |
| **Viva voce simulator** (2025) [S6] | An LLM examiner asking 4 to 5 "why" and "how" questions about a submitted essay. | Only a demonstration. Notes risks we share: content can carry hidden instructions aimed at the examiner; question difficulty differs between candidates. |
| **Rubric conditioned LLM grading** (2026) [S7] | Measured LLM grader agreement with human labels: κ 0.51 on a 2 level scale, κ 0.34 on a 5 level scale. Sampling 10 gradings and deferring low agreement items raised accuracy (77% to 81% at 86% coverage on 2 levels). | Used an open 72B model on a science short answer set. Frontier models with claim level rubrics should do better, but that is an expectation to test, not a fact. |
| **Computerized adaptive testing (CAT) with LLMs** (2026) [S8] | Choosing the next question by expected information about the person's ability beats fixed selection, including for open ended code answers. | Needs a calibrated item bank; we have to estimate difficulty on the fly. |

Takeaways that shape this proposal:

- The proven pattern is **plan, interview, then grade separately with evidence**. Nobody publishes a calibrated overall mastery estimate with an uncertainty that has been checked against ground truth. That part of the Goal goes beyond the state of the art, so the proposal treats it as the main research risk.
- **Fewer grading levels agree better with humans** [S7]. Grade at the level of small claims on a 3 level scale, and let the hierarchy produce the fine grained 0.00 to 100.00 score.
- **Repeated grading plus deferral** is the practical way to get a confidence signal on each grade [S5][S7].

## 3. Feasibility findings

### 3.1 Using Larry's Claude subscription from a local app

What Anthropic's pages say today:

- The Claude Code legal page: OAuth (subscription) sign in "is designed to support ordinary use of Claude Code and other native Anthropic applications". Developers "building products or services ... including those using the Agent SDK, should use API key authentication". Anthropic "does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users." Advertised plan limits "assume ordinary, individual usage of Claude Code and the Agent SDK." [S1]
- The support article on Agent SDK usage (updated 7 October 2026): "when you're signed in with your Claude plan, the Claude Agent SDK and claude -p still draw from your subscription limits." On 15 June 2026 Anthropic "paused the previously-announced changes to Claude Agent SDK usage". Max, Ultra and Team plans now also include monthly API credits that cover the Agent SDK when run with an API key. [S2]

**Conclusion.** Larry running his own tool, on his own laptop, signed in to his own plan through the Agent SDK (which runs the unmodified Claude Code binary) matches the "ordinary, individual usage" the terms describe. It would **not** be allowed to share the app with other people using Larry's sign in, or to add a "log in with Claude" feature for others. The Goal already puts hosting for others out of scope, so this fits.

**Caveats.** The policy changed and then was paused within 2026, and the legal page reserves the right to enforce "without prior notice" [S1]. So:

- The app talks to the model only through one `ModelClient` interface, with two implementations: Agent SDK on the subscription (default) and the Anthropic API with a key (fallback). If Larry is on a Max plan, the included API credits [S2] make the fallback close to free.
- The app never reads, stores or passes on Claude.ai credentials; sign in happens through Claude Code's own flow.
- This is my reading of public pages, not legal advice. If Larry wants certainty, the legal page offers a sales contact for questions about permitted authentication [S1].

**A useful side effect.** The Agent SDK gives Claude Code's file tools (Read, Grep, Glob) for free. That is exactly what exploring a large code repository needs when building the topic tree.

### 3.2 Voice

Feasible with local models on a recent laptop. Current options [S9][S10][S11]:

| Job | Recommended | Alternatives | Notes |
|---|---|---|---|
| Turn detection | Silero VAD | Browser VAD | Needs a tunable silence threshold; thinking pauses must not end a turn [S5]. |
| Speech to text | whisper.cpp (Apple Silicon, Metal) or faster-whisper (NVIDIA or CPU), `large-v3-turbo` | Parakeet (via parakeet-mlx or NeMo), Moonshine on weak hardware, Chrome's on-device Web Speech API | Whisper handles technical vocabulary well; pass the topic tree's key terms as a prompt to bias recognition. |
| Text to speech | Kokoro-82M (Apache 2.0, runs on CPU, ~0.03 real-time factor on a good GPU) | Chatterbox Turbo (MIT, more expressive, needs ~4 to 6 GB VRAM), Orpheus 3B (needs ~8 to 12 GB VRAM), OS voices | Stream by sentence so speech starts before the LLM finishes. Avoid XTTS, F5 and Fish weights for anything beyond personal use: their licenses are non-commercial. |

Speech to speech models (the kind that make voice assistants feel fully conversational) are not available through a Claude subscription, so the interview will be a **turn based pipeline**: listen, transcribe, think, speak. It can feel natural, but not like a human talking over you.

### 3.3 Content of any form

Feasible for text and code, partly feasible for video and slides.

| Kind | Normalize with | Working form |
|---|---|---|
| Code (zip, local repo) | Unzip; Agent SDK file tools explore it | Source tree plus a generated map (files, modules, key symbols) |
| PDF, Word, slides, HTML | MarkItDown for speed, Docling for layout heavy PDFs [S12]; Claude can also read PDFs directly | Markdown with page or slide anchors |
| Web site | Fetch and convert to Markdown; crawl depth is a setting | Markdown per page |
| Audio, video | `ffmpeg` to extract audio, then the same Whisper model as above | Timestamped transcript |

**Gap.** Anything that is only visual (diagrams in slides, what is on screen in a video) is lost by a transcript. A later step can sample video frames and slide images and describe them with Claude's vision, but that is not in the first version.

### 3.4 Large content

Feasible. The topic tree is built map reduce style: summarize each chunk (file, directory, chapter, transcript segment), then merge summaries upward into a hierarchy. Every leaf keeps **pointers to its source spans** (file and line range, page, timestamp). During the interview only the spans for the current topic are put in context, which keeps each turn small and fast. No vector database is needed at first because the pointers are explicit.

## 4. High level design

```
 ┌───────────────────────── Browser (localhost) ─────────────────────────┐
 │  Chat view · mic button / always-on mic · audio playback · review UI  │
 └───────────────▲──────────────────────────────────────────┬────────────┘
                 │ WebSocket: text, audio chunks, events    │
 ┌───────────────┴──────────────────────────────────────────▼────────────┐
 │                      Local server (Python, FastAPI)                   │
 │                                                                       │
 │  Voice I/O ── VAD ── STT ─┐                   ┌── TTS (sentence-wise) │
 │                           ▼                   │                       │
 │                   Interview controller (code) ┤                       │
 │                    │  ▲             │         │                       │
 │        next topic  │  │ posterior   │ answer  │ question text         │
 │                    ▼  │             ▼         │                       │
 │   Question policy (code)   Grader (LLM, async)   Interviewer (LLM)    │
 │                    ▲               │                                  │
 │                    └── Estimator (code): mastery, accuracy, time ◄────┘
 │                                                                       │
 │  Ingest & normalize ──► Topic modeler (LLM) ──► topics.json            │
 │  ModelClient: Agent SDK on subscription │ API key fallback            │
 │  Storage: one folder per interview (transcript, grades, scores, ...)  │
 │  Evaluation harness: simulated candidates, policy comparisons         │
 └───────────────────────────────────────────────────────────────────────┘
```

### 4.1 Components

| # | Component | LLM or code | Responsibility |
|---|---|---|---|
| 1 | **Ingest and normalize** | Code | Turn the input into the working form of section 3.3, in a content workspace. |
| 2 | **Topic modeler** | LLM (strongest model, offline) | Build the topic tree: level 1 core ideas down to leaves. Each leaf holds 1 to 5 **knowledge claims** (short, checkable statements with source pointers) and a difficulty guess. Output is `topics.json`, which Larry can review and edit before interviewing. Built once per content and cached. |
| 3 | **Question policy** | Code | Decide the next topic and depth (section 5.2). Deterministic given a seed, so a run can be replayed. |
| 4 | **Interviewer** | LLM (fast model) | Phrase the next question about the chosen claims, in conversational style, using only the relevant source spans and the recent dialog. Ask one thing at a time. Never reveal the answer. Streams text. |
| 5 | **Grader** | LLM (strong model, asynchronous) | After each answer, rate each targeted claim Met, Partially met, Not met or Not assessed, quoting the exact words that justify it. Run k = 3 times (more when they disagree); keep the majority and the agreement. Runs in the background so it never delays the next question. |
| 6 | **Estimator** | Code | Hierarchical Bayesian update of topic mastery; Mastery Score, Accuracy Score, time to target (sections 5.3 to 5.5). Recomputes from stored grades, so scores are reproducible. |
| 7 | **Voice I/O** | Local models | VAD, STT, TTS, barge in (speaking stops TTS), adjustable pause tolerance. |
| 8 | **Interview controller** | Code | Runs the loop and the clock; ends near the time budget or when the target accuracy is reached. |
| 9 | **Storage and transcript** | Code | Per interview: `transcript.jsonl` (every turn with timestamps), `grades.jsonl` (all grader runs with evidence), `topics.json` snapshot, `scores.json`, model names and versions, prompts version, and a readable `report.md`. Audio is optional. |
| 10 | **Review UI** | Code | Read the transcript with grades and evidence inline; let Larry override any grade, which recomputes scores and is saved as calibration data. |
| 11 | **Evaluation harness** | Code plus LLM | Simulated candidates and policy comparisons (section 6). |

### 4.2 Why this split

- **Reproducibility.** The Goal asks that the scores be reproducible. LLM output is not deterministic, so the only variable LLM step in scoring is the grade of each claim, and every grade is stored with its evidence. Given the stored grades, the scores are a pure function and recompute exactly.
- **Latency.** The fast path for each turn is only the interviewer call; grading happens in the background (section 7.2).
- **Auditability.** Every point of Mastery Score traces back to grades, and every grade traces to quoted words, which is what makes transcript review useful.
- **Prompt injection.** Content is data. The interviewer and grader prompts put the content inside clearly marked blocks, the Agent SDK runs with no write or shell tools during the interview, and the topic modeler only gets read tools inside the content workspace [S6].

### 4.3 Technology choices

- **Backend: Python 3.12, FastAPI, WebSocket.** Python because the Agent SDK has a Python package, and the voice and document libraries (faster-whisper, Kokoro, MarkItDown, Docling, Silero) are Python first.
- **Frontend: a small TypeScript page** served by the backend and opened in the browser. A desktop wrapper (Tauri or Electron) is not needed for one user and can come later.
- **Models (via the Agent SDK `model` option):** strongest available model (Opus 5.5) for the topic tree and grading; a fast model (Sonnet 5.5, or Haiku 5.5 if latency demands) for interviewer turns. Agent SDK streaming with `include_partial_messages=True` feeds TTS as text arrives [S13]. Structured outputs for topic and grade JSON.
- **Persistent session.** Keep one long-lived Agent SDK session per role for the interview, so the Claude Code process start up cost is paid once, not per turn.

## 5. Interview and scoring design

### 5.1 Topics and claims

A **topic** is a node of the tree; a **leaf** is a topic small enough that 1 to 3 questions can test it; a **claim** is one checkable statement in a leaf. Per kind of content:

- **Code:** level 1 is the system's main responsibilities or architecture parts; lower levels are modules, data flows, key design decisions, then specific behaviors, edge cases and reasons ("why does X retry before Y"). This is where AI written code is most revealing: the claims about *why* and *what happens when* are the ones a person who only skimmed the code cannot answer.
- **Documents and talks:** level 1 is the core arguments; lower levels are supporting points, then specifics (definitions, numbers, examples).

Larry can review and edit the tree before an interview. Weighting stays exactly as in the Goal (equal share of parent).

### 5.2 Interview flow (recommended policy)

1. **Breadth floor** (first ~25% of the time): one question on each level 1 topic, in random order. Core topics carry the most weight, so this gives the fastest drop in uncertainty and matches the Goal's "score should rise quickly at first" expectation.
2. **Adaptive depth first rounds:** pick the level 1 topic whose further questioning is expected to reduce the variance of the Mastery Score the most (its weight squared times its current uncertainty, with a small random term to keep variety). Inside it, go **depth first**: descend while answers are Met; when an answer is Not met, or two in a row are Partially met, treat that as where mastery breaks down, then check the **breadth** of the sibling subtopics at that level with one question each. Then start a new round.
3. **Stop** at the time budget, or early if the target Accuracy is reached.

This keeps the Goal's depth first character and its random starts, and adds two things best practice supports: guaranteed coverage of the core [S4] and information based choice of where to spend time [S8]. The Goal's default policy (purely random topic choice, then depth then breadth) is kept as a selectable policy, and the harness compares them (section 6).

**Follow ups.** The interviewer can ask one follow up on a vague answer ("can you be more specific about what happens to the queue?") before the grader decides. Questions favor *why* and *how* over recall [S6]. One question at a time, never stacked [S5].

### 5.3 From answers to topic scores

Each graded claim gives evidence about its leaf: Met = 1, Partially met = 0.5, Not met = 0 (Not assessed gives none), weighted by grader agreement.

Each topic's mastery is a probability with a **Beta distribution**. The model is hierarchical:

- A leaf's prior is centered on its parent's current estimate, so evidence on siblings moves the estimate of an untested leaf (partial pooling).
- Evidence on a leaf updates the leaf, and flows up to its parent and the level 1 topic.
- A difficulty adjustment (deeper and harder claims are expected to be met less often) is estimated from the topic modeler's difficulty guess and refined with data.

The **Mastery Score** is the Goal's formula unchanged: the weighted sum of leaf mastery, times 100, with each topic's score being the average of its subtopics.

### 5.4 Topics the interview never reaches

This was an open question in the Goal. The recommendation:

- The **headline Mastery Score** uses the posterior mean, so an unreached leaf counts at what its parent and siblings suggest, and a completely untouched level 1 topic counts at the overall average with very wide uncertainty. This is the unbiased estimate.
- The report also shows a **Demonstrated score** (unreached = 0, the lower bound of what was actually shown) and the fraction of weight that was actually examined.
- The uncertainty from unreached topics flows directly into the Accuracy Score, so a large unexplored area cannot hide.

Alternative (open issue 4): make the Demonstrated score the headline. It is simpler to explain but systematically underestimates anyone who was not asked about everything, which is nearly everyone in 30 minutes.

### 5.5 Accuracy Score

The Goal defines accuracy as "the probability that the interview's sample of topics is representative of the person's actual mastery", 0.00 with no coverage and 100.00 with complete coverage. Recommended formula:

- Let **M** be the Mastery Score that complete coverage would give and **M̂** the current estimate. From the posterior, compute **P = Pr(|M̂ − M| ≤ δ)**, with δ = 5 points by default.
- Let **P₀** be the same probability before any questions (from the prior alone).
- **Accuracy = 100 × (P − P₀) / (1 − P₀)**, clipped to 0..100.

This reads directly as "the chance the score is within 5 points of the full coverage score", it is 0.00 with no coverage and 100.00 with complete coverage, and it falls out of the same model as the Mastery Score. It also gives the **time estimate**: simulate continuing the interview from the current posterior (Monte Carlo over likely answers), find how many more questions reach the target Accuracy, and multiply by Larry's measured seconds per exchange. Before the interview starts, the estimate uses the content's topic tree and a typical answer rate from past interviews or the harness.

Note on grader error: if the grades themselves are noisy, even complete coverage does not give a perfect score. The formula above treats sampling uncertainty only, to keep 100.00 meaning complete coverage as the Goal defines. Grading reliability is shown next to it as a separate **Grading confidence** (average grader agreement and the share of deferred grades). Whether to fold grading error into the Accuracy Score is open issue 3.

### 5.6 Evaluation of the 10 sample consistency hypothesis

The idea: split the interview into ~10 independent samples of topics, score each, and treat close agreement as evidence the score is representative. Findings:

- **Corrected, it is a known method.** Agreement between sub-samples measured by their standard deviation is the idea behind the **jackknife and split-half** estimates of a standard error. The right quantity is the standard deviation divided by √(number of samples), not the raw spread. With that correction, it becomes a reasonable, model free estimate.
- **Samples are too small.** A 30 minute interview has roughly 25 to 40 exchanges (section 7.2). Ten samples are 3 or 4 answers each, so each sample's score is very noisy, and the method will report low accuracy even when the overall estimate is good.
- **It confuses real unevenness with error.** A person who knows topic A well and topic B not at all will produce disagreeing samples whatever the coverage. Spread measures how uneven the person is as much as how trustworthy the score is.
- **The adaptive flow breaks independence.** Depth first questioning chooses later questions based on earlier answers, so later samples are not independent random draws.
- **It does not reach 100.00 at full coverage** unless a finite population correction is added.

Recommendation: implement it, corrected as a jackknife over rounds with the finite population correction, as the **baseline Accuracy method**, and compare it with the Bayesian Accuracy (section 5.5) and a bootstrap over answers. The test is **calibration**: on simulated candidates with known true mastery, the fraction of interviews where the true score lies within ±5 of the estimate should match the stated Accuracy. My expectation is that the Bayesian method is better calibrated, but the harness decides.

## 6. Calibration and evaluation plan

The Goal's defaults are baselines, so evaluation is part of the product, not an afterthought.

1. **Simulated candidates.** An LLM answers the interview while given only part of the content: a chosen subset of leaves, so its true mastery under the Goal's weights is known exactly. Profiles: knows the core only, knows one area deeply, knows everything vaguely, random 50%, and so on. Known weakness: LLMs leak general knowledge beyond what they were given, so the simulated answerer prompt must forbid it and the harness measures leakage on held out leaves.
2. **Comparisons on the harness**, each with 30+ simulated interviews per content:
   - Interview policy: Goal default vs. recommended (5.2) vs. pure breadth.
   - Accuracy method: 10 sample baseline vs. jackknife vs. bootstrap vs. Bayesian.
   - Unreached topic handling: posterior vs. zero.
   - Weighting: Goal equal share vs. importance weights from the topic modeler (reported as an alternative score, not replacing the default).
   - Metrics: mean absolute error of the Mastery Score, calibration of the Accuracy Score, questions needed to reach Accuracy 80.
3. **Grader agreement with a human.** Larry regrades a sample of answers in the review UI; measure Cohen's κ against the grader. This is the one measurement simulation cannot replace.
4. **Self tests.** Larry interviews on content he knows well, content he studied for 30 minutes, and content he has not seen. Scores should be clearly ordered.
5. **Transcript review checklist.** Was each question relevant and fair, was the answer leaked in the question, did coverage match the plan, does each grade's evidence support it.

## 7. Quality and performance expectations

These are targets for the recommended approach. Numbers marked *estimate* come from component specs and the sources, not from measurement on Larry's laptop; milestone M0 measures them.

### 7.1 Quality targets

| Measure | Target | Basis |
|---|---|---|
| Grader agreement with Larry (3 levels) | Cohen's κ ≥ 0.6 | Literature shows 0.34 to 0.51 for an open 72B model on unconstrained rubrics [S7]; claim level rubrics, a frontier model and deferral should do better. Unproven. |
| Mastery Score error on simulated candidates, 30 min, content with ≤ 60 leaves | Mean absolute error ≤ 8 points | Estimate. |
| Accuracy Score calibration | Stated accuracy within 10 points of observed hit rate | Estimate. This is the core research risk. |
| Same person, same content, two interviews | Mastery Scores within ±10 points | Estimate; depends on mastery being stable. |
| Self tests ordered correctly | Known > studied > unseen, every time | Sanity check. |
| Questions judged fair and relevant in review | ≥ 90% | Review checklist. |

### 7.2 Performance targets

| Measure | Target | Notes |
|---|---|---|
| End of speech to first spoken word of next question | p50 ≤ 2.5 s, p90 ≤ 4 s | *Estimate:* end of turn silence 0.6 to 0.8 s, final transcription 0.2 to 0.5 s, model time to first sentence 1 to 2 s, first TTS audio 0.2 to 0.4 s. The subscription path through Claude Code may add overhead; measured in M0. |
| Exchanges in 30 minutes | 25 to 40 | Spoken answers of 30 to 60 s plus questions of 10 to 15 s. |
| Topic tree build | ≤ 10 min for a 20k line repo or a 100 page PDF; cached | Map reduce over chunks; one time per content. |
| Grading lag | Every answer graded before the next is finished | Grading is asynchronous. |
| Subscription usage per interview | Fits comfortably in a Pro plan usage window for small content; Max recommended for large repos | *Estimate:* ~40 interviewer turns at small context, ~40 × 3 grader calls, plus the one time topic build. Measured in M0. |

### 7.3 How well this satisfies the goal

| Goal requirement | Expected result |
|---|---|
| Local app on the laptop, Claude subscription | **Met**, under current terms (3.1). |
| Single chat window, natural voice, typed or spoken answers | **Met**, turn based (3.2). |
| Content of any form | **Met for code, documents, web, and speech in audio and video.** Visual only content is not covered in the first version. |
| Mastery judged only by questions | **Met.** |
| Topic hierarchy, breadth first scoring with the default weights | **Met**, unchanged. |
| Depth first flow, compared with state of the art | **Met**, with the breadth floor and a harness comparison. |
| Mastery and Accuracy scores, 0.00 to 100.00 | **Met.** Accuracy calibration is the main risk. |
| About 30 minutes; time estimate for a target accuracy | **Met.** The estimate is rough before the interview and improves during it. |
| Saved transcripts for review | **Met**, with grades, evidence and overrides. |
| Defaults used as baselines | **Met**, via the evaluation harness. |

### 7.4 Where it will not satisfy the goal

- **Mastery is measured as the ability to explain.** Someone who understands code but explains poorly out loud will score lower; someone fluent at talking will look better than they are. Typed answers reduce this but do not remove it.
- **Unreached topics are inferred, not measured.** In 30 minutes on large content, a sizable share of the weight will be estimated from neighbors. The Accuracy Score will say so, but the score is still partly an inference.
- **The topic tree is the ruler.** If the LLM leaves out an important idea or splits the content oddly, the equal share weights faithfully measure the wrong thing. Review of `topics.json` mitigates this; nothing removes it.
- **100.00 Accuracy is reachable only for small content.** For a large repository, full coverage would take hours.
- **Not a fully natural conversation.** No talking over each other, and pauses of 2 to 4 seconds between turns.
- **Visual only content** (diagrams, on screen demos) is not examined in the first version.
- **No cheat detection** (out of scope by the Goal): nothing stops the person from reading the content while answering.
- **Cannot be shared** with other people on Larry's subscription (3.1).

## 8. Open issues to settle

| # | Issue | Recommendation |
|---|---|---|
| 1 | **Laptop and OS** (Apple Silicon? NVIDIA GPU? RAM?) decide the speech models. | Tell me; default assumption is Apple Silicon with 16 GB or more, using whisper.cpp and Kokoro. |
| 2 | **Claude plan** (Pro or Max) decides how much content and how many interviews per day fit in usage limits. | Measure in M0. Max is safer for large repos and gives API credits for the fallback [S2]. |
| 3 | **Does Accuracy include grading error?** The Goal defines 100.00 as complete coverage, which only holds if grading error is excluded. | Exclude it, and show Grading confidence separately (5.5). |
| 4 | **Headline score for unreached topics:** posterior estimate or demonstrated lower bound? | Posterior as headline, demonstrated shown beside it (5.4). |
| 5 | **Should Larry review the topic tree before each interview?** | Optional, on by default for new content. |
| 6 | **Weights:** keep equal share only, or also show importance weighted? | Keep equal share as the score; report importance weighted as a comparison in the harness. |
| 7 | **What counts as "mastery breaks down"** in depth first rounds? | One Not met, or two Partially met in a row, at a level (5.2). Tuned in the harness. |
| 8 | **May the person look at the content during the interview?** | No, by convention; not enforced. |
| 9 | **Language.** | English only at first. |
| 10 | **Accuracy tolerance δ.** | ±5 points by default, configurable. |

## 9. Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Anthropic changes the subscription terms for the Agent SDK | Medium (it changed once in 2026) | High | `ModelClient` adapter with API key fallback; Max plan credits. |
| Grader does not agree with a human well enough | Medium | High | Claim level rubric, 3 levels, repeated grading with deferral, human override in review, κ measured early (M0). |
| Accuracy Score is badly calibrated | Medium | High | Harness compares four methods; calibration is a release criterion. |
| Simulated candidates leak knowledge, making the harness optimistic | High | Medium | Leakage check on held out leaves; confirm with Larry's self tests. |
| Topic tree is poor for some content | Medium | Medium | Review and edit step; source pointers on every leaf; regenerate a subtree. |
| Turn latency feels slow | Medium | Medium | Asynchronous grading, sentence streaming, fast model for turns, persistent session; measured in M0. |
| Subscription usage limits hit during an interview | Low to medium | Medium | Cache topic tree; small per turn context; fallback to API key mid interview. |
| Prompt injection in content | Low (own content) | Medium | Content in marked blocks, no write or shell tools during interviews. |
| Speech recognition mangles technical terms | Medium | Low to medium | Bias STT with topic terms; show the transcription and let Larry correct it before sending. |
| The interviewer leaks the answer in the question | Medium | Medium | Interviewer prompt rule plus a grader check that flags questions containing the claim. |

## 10. Plan and complexity

| Milestone | Scope | Exit criteria | Rough effort |
|---|---|---|---|
| **M0 Spikes** | Agent SDK on subscription with streaming and a persistent session; voice loop with VAD, STT and TTS; grader agreement mini study on 50 answers. | Latency, usage and κ measured; open issues 1 to 3 settled. | 1 week |
| **M1 Text interview** | Ingest Markdown and code; topic modeler; policy; interviewer; grader; estimator; storage; plain report. | A typed 30 minute interview on a repo produces both scores and a transcript. | 2 to 3 weeks |
| **M2 Voice** | Voice I/O in the browser, barge in, pause tolerance. | Latency targets met; spoken interview works end to end. | 1 to 2 weeks |
| **M3 Formats** | PDF, Word, slides, web, audio and video ingestion. | Each format produces a usable topic tree. | 1 to 2 weeks |
| **M4 Harness** | Simulated candidates, policy and accuracy comparisons. | Comparison report; defaults confirmed or replaced on evidence. | 2 to 3 weeks |
| **M5 Review and calibration** | Review UI with overrides; time estimate; self tests. | Quality targets in 7.1 measured and reported. | 1 to 2 weeks |

Total: about 8 to 12 weeks of part time work. Size estimate: 5 to 9 thousand lines (about 70% Python backend, the rest frontend and prompts). The plumbing (M1 to M3) is routine; M4 and M5 carry the uncertainty, because they are where the app finds out whether its scores mean what they claim.

## Sources

- [S1] Anthropic, Claude Code docs, *Legal and compliance*: https://code.claude.com/docs/en/legal-and-compliance (read 13 Dec 2026)
- [S2] Anthropic support, *Using the Claude Agent SDK and claude -p with your Claude plan* (updated 7 Oct 2026, dated 30 Oct 2026): https://support.claude.com/en/articles/15036540
- [S3] TechCrunch, *HackerRank's AI interviewer offers a glimpse into what job interviews could become* (5 Oct 2026): https://techcrunch.com/2026/10/05/hackerranks-ai-interviewer-offers-a-glimpse-into-what-job-interviews-could-become/
- [S4] HackerRank, *How Chakra scores an interview*: https://www.hackerrank.com/blog/how-chakra-scores-an-interview/
- [S5] *Viva by NYU Stern* field report (arXiv 2603.18221): https://arxiv.org/abs/2603.18221
- [S6] *Using LLMs to support assessment of student work in higher education: a viva voce simulator* (arXiv 2511.05530): https://arxiv.org/html/2511.05530v1
- [S7] *Rubric-Conditioned LLM Grading: Alignment, Uncertainty, and Robustness* (arXiv 2601.08843): https://arxiv.org/abs/2601.08843
- [S8] *CodeGENCAT: Generative Computerized Adaptive Testing* (arXiv 2602.20020): https://arxiv.org/abs/2602.20020
- [S9] Local AI Master, *Best local TTS models 2026* (updated 2 Nov 2026): https://localaimaster.com/blog/best-local-tts-models
- [S10] *Local speech-to-text stack by hardware: 2026 setup guide* (19 Oct 2026): https://andrew.ooo/answers/how-to-choose-local-speech-to-text-stack-by-hardware-2026/
- [S11] MDN, *SpeechRecognition: processLocally* (on-device Web Speech API): https://developer.mozilla.org/docs/Web/API/SpeechRecognition/processLocally
- [S12] *MarkItDown vs Docling vs Marker*: https://www.danilchenko.dev/posts/markitdown-vs-docling-vs-marker/
- [S13] Anthropic, Agent SDK docs, *Stream responses in real-time*: https://code.claude.com/docs/en/agent-sdk/streaming-output
