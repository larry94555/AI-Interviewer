# Proposal: How to build the AI Interviewer

This proposal answers the analysis asked for in [Goal.md](Goal.md): the recommended way to build the AI Interviewer, how complex it is, how well it will meet the goal, where it will fall short, and what has to be settled first. Research was done in December 2026; sources are listed at the end and cited inline as [S1], [S2], and so on. Revision 2 addresses the first review: the mastery model (5.1 to 5.4), the Accuracy definition (5.5), ground truth for calibration (6), grading inside the turn (5.7), and subscription only operation as an M0 gate (3.1). Revision 3 replaces the proposed core share with Larry's level shares model, now also in Goal.md (5.2). Revision 4 adds Larry's constraints for a spreadsheet audit (simplified in revision 5 to CSV files with a reason per input number; revision 5 also lists all deviations from the Goal in 7.5; revision 6 records Larry's answers: default level shares, natural responses, unanswered questions scored as unasked, Max plan, the two deviations recommended as trial defaults, and Larry's laptop hardware (3.2, 4.4, 5.2, 5.6, 7.5, 8), a deterministic scoring gate with scoring at the end, and responsiveness and interruption matching Chakra (4.4, 5.7, 5.9).

## 1. Summary

**The goal looks achievable** as a single user app on a laptop, driven by Larry's own Claude subscription, subject to two feasibility gates checked first in milestone M0: that the terms permit this personal app on the subscription, and that the plan has the capacity for full interviews (section 3.1). A few places where the goal as written conflicts with itself need Larry's decision (section 8).

Recommendations, one paragraph each:

1. **Model access.** Use the **Claude Agent SDK (Python)** signed in with Larry's own Claude plan, **subscription only**, as the Goal requires. Anthropic's current support article says the Agent SDK and `claude -p` "still draw from your subscription limits" when signed in with a plan [S2], and the terms forbid offering Claude.ai login to *other* users or routing *their* requests through a plan [S1]. That working sign in is not by itself proof the terms cover this app, so permitted use and plan capacity are **M0 gates**. A separately billed API key is not part of the plan; it would be a scope change only if Larry agrees.
2. **Architecture.** A local Python server with a browser chat page on `localhost`. Keep the LLM in charge of *language* (building the topic tree, phrasing questions, grading answers) and keep plain code in charge of *decisions and numbers* (which topic to ask next, the scores, the time estimate). That split is what makes the scores reproducible and auditable.
3. **Interview flow.** Keep the Goal's depth first default, but add a **breadth floor**: one quick question on every core (level 1) topic first, then adaptive depth first rounds. The topic for each round is chosen by expected reduction in uncertainty, with the Goal's random sampling kept as the baseline policy. Depth first decisions use a fast **provisional grade** made in the same model call as the next question; final grading happens after the interview (5.7).
4. **Grading.** Follow the pattern HackerRank's Chakra uses [S4]: a **separate grader** that rates each answer against explicit expectations ("knowledge claims") on a Met / Partially met / Not met / Not assessed scale, and that must quote the **verbatim words** in the transcript that justify each rating. Grade each answer several times and use agreement as a confidence signal [S7].
5. **Scoring.** Claims live at every level of the topic tree, not only the leaves. Weights follow Larry's **level shares** model, now in Goal.md: each level gets a share of the total set per content (for example 75 for core ideas, 25 for subtopics), split among that level's topics, and each topic is scored on its own claims. Larry's seven worked examples are acceptance tests for the scoring gate (5.2). Mastery is estimated with **one joint hierarchical model**, so evidence is counted once and topics the interview never reached get a prediction with wide uncertainty rather than a silent zero or credit for untested detail (5.3, 5.4).
6. **Accuracy.** Define the Accuracy Score as the **probability that the Mastery Score is within ±5 points of the score full claim coverage would give**, and check on the harness that this probability is calibrated. Full coverage gives exactly 100.00; no coverage gives a small chance level rather than 0.00, which is the one departure from the Goal (5.5). The time estimate uses the same probability. The Goal's 10 sample consistency idea is kept as a baseline and compared against this (5.8); it has structural problems that I expect will make it lose.
7. **Voice.** Local speech in and out, all on the CPU of Larry's Windows laptop (no GPU): Silero VAD for turn detection, faster-whisper `small.en` (int8) for speech to text, and Kokoro-82M for text to speech, streamed sentence by sentence [S9][S10]. Smaller or faster fallbacks are listed in 3.2.
8. **Deterministic scoring and audit.** Claude only supplies **scoring inputs** (grades with verbatim evidence tied to transcript turns). A **deterministic scoring gate** in plain code validates them and calculates the scores after the interview ends. Every interview exports **audit CSV files**: each input number with a concise reason (where it came from and the value used, with transcript turn numbers), from which the scores can be recomputed in a spreadsheet (5.9).
9. **Responsiveness.** Response time is the priority as long as quality holds, and the interviewer stops talking as soon as the person speaks or types. Nothing slow runs during a turn. Next questions are prepared while the person is still answering, and speech is streamed (4.4). Chakra publishes no latency figures, so parity is judged against Larry's experience of it in M0.
10. **Calibration.** Build a minimal evaluation harness **in M0**, before the app: ground truth comes from **claim level profiles specified independently** (not from an LLM that read part of the content), tested first on simulated grades and then on controlled answers. Report bias per profile, including uneven ones, not just average error. Validate on real answers graded independently by Larry and on a fuller assessment (section 6).

Complexity: **medium**. Roughly 11 components, 6 to 10 thousand lines of Python and TypeScript, about 9 to 13 weeks of part time work for one developer working with Claude Code (section 10). The hardest parts are not the plumbing but the measurement: getting grading that agrees with a human and an Accuracy Score that is actually calibrated.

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

**Reading.** Larry running his own tool, on his own laptop, signed in to his own plan through the Agent SDK (which runs the unmodified Claude Code binary) appears to match the "ordinary, individual usage" the terms describe. It would **not** be allowed to share the app with other people using Larry's sign in, or to add a "log in with Claude" feature for others; the Goal already puts that out of scope.

**But a working sign in does not establish permission.** The legal page steers developers "building products or services ... including those using the Agent SDK" to API keys, and it is not explicit about a custom personal app. The policy also changed and was then paused within 2026, and Anthropic reserves the right to enforce "without prior notice" [S1]. This is my reading of public pages, not legal advice. So subscription use is treated as a **feasibility gate**, not an assumption:

- **Gate 1, permitted use (M0).** Confirm that a personal, single user app built on the Agent SDK with Larry's own plan is permitted, by re-reading the terms at build time and, for certainty, asking Anthropic through the contact the legal page offers [S1]. If the answer is no or unclear, stop and decide with Larry before building further.
- **Gate 2, plan capacity (M0).** Run a full topic build plus a full 30 minute interview (with repeated grading) on Larry's actual plan and record usage. If it does not fit in his plan's limits, the design must shrink (fewer grader runs, smaller contexts, cheaper models) or Larry decides on a plan change.
- **Subscription only.** The Goal requires the subscription and no separately billed service, so the design has no API key path. A `ModelClient` interface keeps one, so adding an API key implementation later is small, but that would be an **optional scope change that needs Larry's agreement**, even though Max plans now include some API credits [S2].
- The app never reads, stores or passes on Claude.ai credentials; sign in happens through Claude Code's own flow.

**A useful side effect.** The Agent SDK gives Claude Code's file tools (Read, Grep, Glob) for free. That is exactly what exploring a large code repository needs when building the topic tree.

### 3.2 Voice

**Larry's laptop:** Windows 11 Home, Intel Core i7-1360P (12 cores, 16 threads), 15.7 GB RAM, integrated Intel Iris Xe graphics (no NVIDIA GPU, no CUDA), 106 GB free disk. Every speech model therefore has to run well **on the CPU**. GPU-only voices (Chatterbox, Orpheus, Qwen3-TTS) and Apple-specific stacks are out, and Whisper `large-v3` or `large-v3-turbo` is likely too slow for live turns on this CPU. Current CPU-friendly options [S9][S10][S11]:

| Job | Recommended | Alternatives | Notes |
|---|---|---|---|
| Turn detection | Silero VAD (ONNX, CPU) | Browser VAD | Needs a tunable silence threshold; thinking pauses must not end a turn [S5]. |
| Speech to text | faster-whisper `small.en` with int8 on CPU, streamed in short chunks | faster-whisper `base.en` if latency demands; whisper.cpp; Moonshine or Parakeet via ONNX for faster streaming; Chrome's on-device Web Speech API | `small.en` balances accuracy on technical words against CPU latency; pass the topic tree's key terms as a prompt to bias recognition. Model size is picked in M0 by measured latency and accuracy on Larry's voice. |
| Text to speech | Kokoro-82M (Apache 2.0) on CPU via ONNX | Piper (very light, less natural); Windows' built-in voices | Kokoro runs on CPU; measured in M0 for time to first audio. Stream by sentence so speech starts before the model finishes. Avoid XTTS, F5 and Fish weights: their licenses are non-commercial. |

Speech recognition and synthesis share the CPU with the browser and the Claude Code process, so M0 measures them together under load, not one at a time.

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

Feasible. The topic tree is built map reduce style: summarize each chunk (file, directory, chapter, transcript segment), then merge summaries upward into a hierarchy. Every claim keeps **pointers to its source spans** (file and line range, page, timestamp). During the interview only the spans for the current topic are put in context, which keeps each turn small and fast. No vector database is needed at first because the pointers are explicit.

## 4. High level design

```
 ┌───────────────────────── Browser (localhost) ─────────────────────────┐
 │  Chat view · always-on mic with echo cancel · audio playback · review │
 └───────────────▲──────────────────────────────────────────┬────────────┘
                 │ WebSocket: text, audio, interrupt events │
 ┌───────────────┴──────────────────────────────────────────▼────────────┐
 │                      Local server (Python, FastAPI)                   │
 │                                                                       │
 │  DURING THE INTERVIEW (latency critical)                              │
 │  Voice I/O: VAD · streaming STT · sentence TTS · barge-in             │
 │        │ answer                                   ▲ question          │
 │        ▼                                          │                   │
 │  Interview controller (code) ◄──► Question policy (code)              │
 │        │                                          ▲                   │
 │        └──► Interviewer (fast LLM): provisional grade + next question │
 │                                                                       │
 │  AFTER THE INTERVIEW (no latency impact)                              │
 │  Grader (strong LLM) ──► scoring inputs (JSON)                        │
 │        ──► Scoring gate (deterministic code): validate, calculate     │
 │        ──► scores.json · audit CSV files · transcript.html            │
 │                                                                       │
 │  BEFORE: Ingest & normalize ──► Topic modeler (LLM) ──► topics.json    │
 │  ModelClient: Agent SDK on Larry's subscription                       │
 │  Evaluation harness: simulated candidates, policy comparisons         │
 └───────────────────────────────────────────────────────────────────────┘
```

### 4.1 Components

| # | Component | LLM or code | Responsibility |
|---|---|---|---|
| 1 | **Ingest and normalize** | Code | Turn the input into the working form of section 3.3, in a content workspace. |
| 2 | **Topic modeler** | LLM (strongest model, offline) | Build the topic tree: level 1 core ideas down to details. Every node holds 1 to 5 **knowledge claims** (short, checkable statements with source pointers) and a difficulty guess (5.1). Output is `topics.json`, which Larry can review and edit before interviewing. Built once per content and cached. |
| 3 | **Question policy** | Code | Decide the next node and its claims, and the next move for each possible grade (5.6). Deterministic given a seed, so a run can be replayed. |
| 4 | **Interviewer** | LLM (fast model) | When an answer arrives, return a provisional grade of the targeted claims and the next question for the branch that grade selects, in one call (5.7). Conversational, one thing at a time, never reveals the answer. Streams text. |
| 5 | **Grader** | LLM (strong model, after the interview) | Final grade: rate each targeted claim Met, Partially met, Not met or Not answered (scored as unasked, 5.6), quoting the exact words that justify it, k = 3 runs. Writes the **scoring inputs** (5.9). |
| 6 | **Scoring gate** | Code (deterministic) | Validate the scoring inputs and their traceability, run the mastery model with a fixed seed, calculate Mastery, Demonstrated and Accuracy, and record every step (5.2 to 5.5, 5.9). During the interview, a lighter copy of the model on provisional grades guides the policy and the time estimate. |
| 7 | **Voice I/O** | Local models | VAD, streaming STT, sentence TTS, barge in, spoken controls, adjustable pause tolerance (4.4). |
| 8 | **Interview controller** | Code | Runs the loop and the clock; ends near the time budget or when the target accuracy is reached. |
| 9 | **Storage, transcript and audit** | Code | Per interview: `transcript.jsonl` (every turn with timestamps and interruptions), `policy.jsonl` (each move and why), `scoring_inputs.jsonl`, `topics.json` snapshot, `scores.json`, model names, versions and seed, prompts version, `report.md`, `transcript.html` and the audit CSV files (5.9). Audio is optional. |
| 10 | **Review UI** | Code | Read the transcript with grades and evidence inline; let Larry override any grade, which reruns the gate and is saved as calibration data. |
| 11 | **Evaluation harness** | Code plus LLM | Simulated candidates and policy comparisons (section 6). |

### 4.2 Why this split

- **Reproducibility.** LLM output is not deterministic, so the only LLM step in scoring is the grade of each claim, and every grade is stored with its evidence as a scoring input. Given the stored inputs, the deterministic gate recomputes the scores exactly (5.9).
- **Latency.** The fast path for each turn is one fast model call that both grades provisionally and asks the next question, often prepared before the answer ends; final grading and scoring wait until the interview is over (4.4, 5.7).
- **Auditability.** Every point of Mastery Score traces back to grades, and every grade traces to quoted words, which is what makes transcript review useful.
- **Prompt injection.** Content is data. The interviewer and grader prompts put the content inside clearly marked blocks, the Agent SDK runs with no write or shell tools during the interview, and the topic modeler only gets read tools inside the content workspace [S6].

### 4.3 Technology choices

- **Platform: Windows 11** (Larry's laptop). Claude Code and the Agent SDK run natively on Windows; all speech models are CPU builds.
- **Backend: Python 3.12, FastAPI, WebSocket.** Python because the Agent SDK has a Python package, and the voice and document libraries (faster-whisper, Kokoro, MarkItDown, Docling, Silero) are Python first.
- **Frontend: a small TypeScript page** served by the backend and opened in the browser. A desktop wrapper (Tauri or Electron) is not needed for one user and can come later.
- **Models (via the Agent SDK `model` option):** strongest available model (Opus 5.5) for the topic tree and final grading; a fast model (Sonnet 5.5, or Haiku 5.5 if latency demands) for interviewer turns and provisional grades. Which models a plan allows, and how fast they use its limits, is part of Gate 2. Agent SDK streaming with `include_partial_messages=True` feeds TTS as text arrives [S13]. Structured outputs for topic and grade JSON.
- **Persistent session.** Keep one long-lived Agent SDK session per role for the interview, so the Claude Code process start up cost is paid once, not per turn.

### 4.4 Responsiveness and interruption

Larry's priority is the shortest response time that does not cost quality, with an interviewer that is easy to interrupt, matching his experience of Chakra. I found no published latency or interruption figures for Chakra (its product pages and coverage describe it only qualitatively [S3][S4]), so parity is judged against Larry's own experience in M0 rather than against a number.

What the design does for speed:

- **Nothing slow on the turn.** Final grading and scoring happen after the interview (5.7). Each turn is one fast model call.
- **Streaming speech recognition.** The answer is transcribed while the person speaks, so the text is ready when they stop.
- **Speculative questions.** While the person is answering, the controller asks the fast model for the next question for each likely outcome of the policy, using the partial transcript. When the answer ends, a matching prepared question can be spoken at once, while the provisional grade call confirms the branch; if the answer changed the picture, the normal call's question is used instead.
- **Natural first words.** The interviewer responds as the model naturally would (5.6); because speech starts with the first streamed sentence, the person hears the start of the reaction quickly even when the full turn is longer.
- **Sentence streaming.** Speech starts as soon as the first sentence of the question exists.
- **Warm sessions.** Long lived Agent SDK sessions and loaded speech models, so no start up cost per turn.

What the design does for interruption:

- **Always listening.** The microphone stays open while the interviewer speaks, with the browser's echo cancellation on so the interviewer's own voice is not mistaken for the person's.
- **Barge in.** When the person starts to speak, or types in the chat, playback stops at once, any model call still streaming is cancelled (the Agent SDK supports interrupting a running query), and the interviewer listens. The cut off question is saved in the transcript, marked as interrupted, with how much of it was spoken.
- **Spoken controls.** "Wait", "repeat that", "can you rephrase" and "skip" are handled without a model call where possible.
- **Pause tolerance.** End of turn detection waits through normal thinking pauses; the person can also hold to keep talking, or press a key to end their turn at once.

## 5. Interview and scoring design

> **Note, 2026-12-14.** Sections 5.3 to 5.5 (the joint mastery model, topics never reached, and the Accuracy Score) and open issues 4 and 5 are superseded by **Larry's scoring rule**, recorded in [features.md](features.md) (SCORE-4 to SCORE-11, ACC-1, ACC-2 and the change log): a topic is scored from the sample of its own questions that was asked, a topic never reached scores 0, and the Accuracy Score is the confidence that each reached topic's sample represents its whole question pool. The rest of this proposal stands as written.

### 5.1 Topics and claims

A **topic** is a node of the tree. A **claim** is one short, checkable statement with a source pointer and a difficulty guess (easy, medium, hard). **Every node has claims, not only the leaves**: a level 1 node holds the claims that state its core idea, a level 2 node the claims that state its own idea, and a leaf the specific details. A question always targets the claims of one node, so an answer is evidence about that node and nothing else directly. Per kind of content:

- **Code:** level 1 is the system's main responsibilities or architecture parts; lower levels are modules, data flows and key design decisions, then specific behaviors, edge cases and reasons ("why does X retry before Y"). This is where AI written code is most revealing: claims about *why* and *what happens when* are the ones a person who only skimmed the code cannot answer.
- **Documents and talks:** level 1 is the core arguments; lower levels are supporting points, then specifics (definitions, numbers, examples).

Shape constraints the topic modeler must meet: 3 to 8 level 1 topics (more get grouped under an extra level), 2 to 8 children per node, 1 to 5 claims per node. Larry can review and edit the tree before an interview.

### 5.2 Weights: level shares

The first version of the Goal split weight only by equal shares of each parent, with scores coming from the leaves. That arithmetic and the Goal's breadth first behavior conflicted: a person clear on all four core ideas but no detail demonstrated no leaf and scored 0.00, while a person who knew all of topic A scored 25.00, so depth beat breadth. Larry proposed **level shares**, now in [Goal.md](Goal.md) under Default scoring:

- Each level gets its own share of the total, set per content and adding up to 100 (for example 75 for level 1 and 25 for level 2).
- A level's share is split among its topics: level 1 by importance (equal by default), deeper levels equally among a parent's subtopics.
- A topic with no subtopics takes the shares of the levels below it in its branch, so mastering a whole topic earns exactly its share of the content.
- Each topic is scored on its **own claims** (5.1), independently of its parent: partial credit deeper down counts even when the core idea above it is missing.
- **Mastery Score = Σ over all topics of (topic score × topic weight)**, times 100 when the weights are fractions.

Larry's worked examples (4 equal level 1 topics with 4 subtopics each; 2 levels at 75 / 25 unless stated) are acceptance tests for the scoring gate:

| # | Person | Score |
|---|---|---|
| 1 | All 4 core ideas, no subtopics (level 1 share 25) | 25.00 |
| 2 | All of A (core, subtopics, details), nothing else | 25.00 |
| 3 | All core ideas and subtopics, no details | Not possible: a subtopic is made of its details |
| 4 | Core ideas of A and B only | 37.50 |
| 5 | Two topics; A's core unknown but 2 of A's 4 subtopics answered | 6.25 |
| 6 | All 4 core ideas plus all of A | 81.25 |
| 7 | Everything except one detail in D (90% of D's level 2) | 99.375 |

This gives the intended breadth first behavior whenever the level 1 share is larger than one level 1 topic's whole share (with 4 equal topics, a level 1 share above 25): knowing every core idea then beats mastering any one topic. The level shares are a **per content setting**: the topic modeler proposes them with the tree, and Larry can change them before an interview. The defaults follow Larry's rule (now in Goal.md): each level at most half of the level above it, and the last level about 25% of the level above it. That gives 100; 80 / 20; 62 / 31 / 7; and 56 / 28 / 13 / 3 for 1 to 4 levels. The worked examples above state their own shares (75 / 25), so they stay valid as tests.

### 5.3 The mastery model

One joint statistical model, so evidence is counted once and every number comes from the same posterior.

- **Latent ability per node.** Each node n has an ability a_n on a logit scale. Level 1 nodes: a ~ Normal(μ, σ²). A child c of node n: a_c ~ Normal(a_n − d, τ²), where **d ≥ 0 is a depth penalty** (details are harder than the idea they belong to) and τ is how much children of the same parent differ.
- **Grades.** Each graded claim j at node n has outcome Not met, Partially met or Met, modelled as ordered logistic in a_n − b_j, where b_j is the claim's difficulty (seeded from the modeler's guess and refined across interviews).
- **Claim mastery.** For a claim that was asked, its value is the observed grade (0, 0.5 or 1). For a claim that was not asked, its value is the posterior predictive expectation of that grade.
- **Scores.** Each topic's score is the average value of its own claims; the Mastery Score is the level share weighted sum of 5.2.
- **Inference.** Exact joint posterior by MCMC (NumPyro or PyMC) or a Laplace approximation; a tree of a few hundred nodes should take well under a second (estimate, checked in M0). Each grade enters the likelihood once, at the node it was observed on; the hierarchy priors do the propagation. There are no separate upward and downward passes, so nothing is double counted.

How a core answer affects details: a good answer on a core claim raises a_n, which raises the *prior* for that node's children by way of a_c ~ Normal(a_n − d, τ²). Because of the depth penalty d and the spread τ, an untested child is predicted at a moderate level with **wide uncertainty**, not credited as mastered. Detail mastery is only ever demonstrated by a graded detail claim.

d, τ, μ and σ start from priors and are fit on the harness (section 6), then refined from Larry's real interviews (empirical Bayes).

### 5.4 Topics the interview never reaches

This was an open question in the Goal. The recommendation:

- The **headline Mastery Score** is the model estimate (5.3): asked claims at their grades, unasked claims at their posterior predictive value. This minimizes expected squared error *if the model is right*; it is not guaranteed to be unbiased, so the harness measures its bias separately for each kind of profile (6.1), for example whether it overrates details for someone who only knows the core.
- The report also shows a **Demonstrated score** (unasked claims count 0, the lower bound of what was actually shown) and the share of claim weight that was examined.
- The uncertainty from unasked claims is exactly what the Accuracy Score measures (5.5), so a large unexplored area cannot hide.

Alternative (open issue 5): make the Demonstrated score the headline. Simpler to explain, but it systematically underrates anyone not asked about everything, which is nearly everyone in 30 minutes.

### 5.5 Accuracy Score

Definitions, so that the score is a real probability:

- **Coverage** means claims, not topics. **Full coverage** means every claim in the tree asked once and graded.
- **M\*** (the full coverage reference) is the Mastery Score that full coverage would produce, with the same grader. **M̂** is the current Mastery Score (5.3).
- M̂ and M\* differ only through the unasked claims: M̂ − M\* is a weighted sum, over unasked claims, of (predicted value − grade it would get). Its distribution comes from the posterior predictive.
- **P = Pr(|M̂ − M\*| ≤ δ | answers so far)**, with δ = 5 points by default.

**Recommended: Accuracy Score = 100 × P**, the probability itself. At full coverage the sum is empty, so P = 1 and Accuracy is exactly 100.00, whatever residual uncertainty remains about the person's underlying ability. With no answers, P equals a chance level P₀ (typically about 0.15 to 0.3 for δ = 5, depending on the prior), shown next to the score as the "chance level".

This departs from the Goal in one place: with no coverage the score is P₀, not 0.00. The Goal's endpoint can only be had with a rescaled index such as 100 × (P − P₀) / (1 − P₀), and that index is **not** a probability (with P₀ = 0.4 and P = 0.7 it reads 50 while the predicted hit rate is 70%). If Larry wants the 0.00 endpoint, the proposal shows the index separately, labelled **Coverage index**, and keeps the Accuracy Score as the probability (open issue 4).

**Calibration.** P must mean what it says: among interviews with Accuracy about 70, M̂ should be within ±δ of M\* about 70% of the time. The harness (section 6) measures this with a reliability plot against the sampling reference M\*, fits any monotone recalibration on training runs, and reports reliability on held out profiles and runs before the score is trusted.

**Grading error** is excluded by construction, because M\* is defined with the same grader. It is reported separately as **Grading confidence** (agreement between repeated gradings, share of deferred grades) and measured against Larry's own grading (6.3).

**Time estimate** uses the same P: simulate continuing the interview with the active policy from the current posterior (Monte Carlo over likely answers), find how many more questions bring P to the target, and multiply by the measured seconds per exchange. Before the interview, the estimate uses the tree and the fitted priors.

### 5.6 Interview flow (recommended policy)

1. **Breadth floor.** One question on the core claims of each level 1 topic, in random order, using at most 25% of the expected exchanges (about 6 to 10 questions in 30 minutes). Because the tree has at most 8 level 1 topics (5.1), the floor normally covers all of them; if a time budget is too short for that, the floor samples level 1 topics at random without replacement, and the uncovered ones keep the largest uncertainty, so step 2 picks them first.
2. **Adaptive depth first rounds.** Pick the level 1 topic whose questioning is expected to reduce the uncertainty of |M̂ − M\*| the most (from the posterior, with a small random term for variety). Inside it go **depth first**: descend to a child while answers are Met; when an answer is Not met, or two in a row are Partially met, mastery has broken down at that level, so check the **breadth** of the sibling subtopics there with one question each. Then start a new round.
3. **Stop** at the time budget, or early when the target Accuracy is reached.

The Goal's default (random topic, depth then breadth, no floor) is kept as a selectable policy, and the harness compares them.

**Follow ups.** The interviewer may ask one follow up on a vague answer ("can you be more specific about what happens to the queue?") before the claim is graded. Questions favor *why* and *how* over recall [S6]. One question at a time, never stacked [S5].

**Natural responses.** The interviewer responds as the model naturally would: it reacts to the answer, adds information when that helps (for example, correcting a misunderstanding the person stated), and asks the next question. The one guard is that added information must not give away claims that have not been asked yet, since that would inflate later answers; the prompt and the grader's question check enforce this.

**Unresponsive or unclear answers.** If the person does not answer (silence, off topic, or an answer too unclear to grade), the interviewer makes a reasonable effort (Larry's stated preference): one rephrase and, if needed, one clarifying follow up, and a gentle prompt after about 20 seconds of silence. If that fails, it moves on to the next topic. Such a claim is graded **Not answered**, which the scoring treats exactly like an unasked claim: it gets a model prediction, not a zero, and it does not count as mastery breaking down in the depth first rule. The exception is an answer that suggests the person is **faking it, pretending, or does not know** ("I don't know", confident but wrong, or vague words that hide a wrong idea): that is graded **Not met**, and the grader must quote the words that show it. Larry's reasoning is that the interview confirms mastery, so missing evidence is not evidence against the person.

### 5.7 Grading: provisional during the interview, final after it

Depth first needs a judgment of the last answer to choose the next question, but the full grader (strong model, 3 runs) is too slow for the turn. Larry's constraint that scores can be calculated at the end settles how the two stages fit:

- **Provisional grade (during the interview, on the critical path).** Before the answer arrives, the policy already knows its next move for each outcome (descend if Met, go to siblings if Not met, and so on). The single fast model call made when the answer arrives returns both a provisional grade of the targeted claims (structured output) and the question for the branch that grade selects. One call, so no extra round trip. Provisional grades only steer the interview; **they never enter a score**.
- **Final grade (after the interview).** When the interview ends, the full grader grades every answer against its targeted claims, k = 3 runs each, with verbatim evidence. This is the same pattern as Chakra's separate reporter agent, which scores after the interview ends [S4]. Its output is the set of **scoring inputs** for the scoring gate (5.9). No grading competes with the conversation for time or for the subscription's rate limits.
- **Cost of not reconciling during the interview.** Without final grades mid-interview, a wrong provisional grade can send one round of questions in a less useful direction. It cannot corrupt the score, because scores use final grades only, but it can waste time. The harness measures how often the provisional grade would have changed the policy's move and what that costs in Accuracy for the same time. If the cost is material, background grading can be switched on as an option (off by default) so the policy can correct itself mid-interview.
- **Time to results.** Final grading of 25 to 40 answers with 3 runs each, plus the gate, is expected to take about 1 to 3 minutes after the interview ends (*estimate*, measured in M0).

### 5.8 Evaluation of the 10 sample consistency hypothesis

The idea: split the interview into ~10 independent samples of topics, score each, and treat close agreement as evidence the score is representative. Findings:

- **Corrected, it is a known method.** Agreement between sub-samples measured by their standard deviation is the idea behind **jackknife and split-half** estimates of a standard error. The right quantity is the standard deviation divided by √(number of samples), not the raw spread. With that correction it becomes a reasonable, model free estimate.
- **Samples are too small.** A 30 minute interview has roughly 25 to 40 exchanges (section 7.2). Ten samples are 3 or 4 answers each, so each sample's score is very noisy, and the method will report low accuracy even when the overall estimate is good.
- **It confuses real unevenness with error.** A person who knows topic A well and topic B not at all produces disagreeing samples whatever the coverage. Spread measures how uneven the person is as much as how trustworthy the score is.
- **The adaptive flow breaks independence.** Depth first questioning chooses later questions based on earlier answers, so later samples are not independent random draws.
- **It does not reach 100.00 at full coverage** unless a finite population correction is added.

Recommendation: implement it, corrected as a jackknife over rounds with the finite population correction, as the **baseline Accuracy method**, and compare it with the model based P (5.5) and a bootstrap over answers. The test is the same calibration check as in 5.5. I expect the model based P to calibrate better, but the harness decides.

### 5.9 The deterministic scoring gate and the audit

**What Claude provides.** After the interview, the grader writes the **scoring inputs** as structured JSON, one record per grader run per claim: interview id, claim id, topic id, turn id of the question, turn id of the answer, grade (Met, Partially met, Not met, Not answered), the **verbatim evidence quote** and its character offsets in the answer, and the run number. Claude also states the scores it believes follow from these grades; the gate uses that only as a cross check.

**What the gate does.** The scoring gate is plain Python with no language model. It runs in a fixed order and records every step:

1. **Validate structure.** Every record matches the schema; every claim id and topic id exists in the interview's `topics.json` snapshot; every turn id exists in the transcript; the question turn really targeted that claim (from the policy log).
2. **Validate traceability.** Every evidence quote appears **verbatim** at the stated offsets in the stated answer turn. A grade of Met or Partially met with no valid quote is rejected. Every asked claim has exactly k runs.
3. **Validate the weights.** Level shares add up to 100; topic weights add up to each level's share; the tree has no orphans.
4. **Combine runs.** Majority grade per claim, with the agreement rate; a claim without a majority is flagged for human review and counted with the median grade.
5. **Calculate.** Claim values, topic scores, Demonstrated score, Mastery Score (5.2 to 5.4), and Accuracy (5.5).
6. **Cross check.** Compare its scores with the scores Claude stated; any difference is recorded in the audit. The gate's numbers are always the ones reported.

A failed check never silently drops data. Records that fail are listed in the audit with the reason, and the interview report says the scores are **provisional** until those records are fixed (by regrading or by Larry's override in the review UI) and the gate is run again.

**What the audit has to prove.** The one requirement is that, given all the input numbers, the scores can be recomputed in a spreadsheet. Each input number needs only a **concise reason**: where it came from and the specific value used. An input that is a judgment (a grade) or a model prediction (an unasked claim) is fine as an input, as long as its reason says so; the audit does not try to re-derive it.

**The audit files.** Each interview writes two plain CSV files for the scores, which open in Google Sheets, Excel or any other spreadsheet:

`audit_mastery.csv`, one row per claim:

| Column | Example |
|---|---|
| claim_id, topic_id, level | `B.2.c`, `B.2`, `2` |
| claim | "Retries use exponential backoff capped at 30 s" |
| weight | `0.03125` |
| weight_reason | "Level 2 share 25 × 1/4 (topic B) × 1/4 (subtopic B.2) × 1/2 (claims in B.2)" |
| asked | `1` or `0` |
| value | `1`, `0.5`, `0`, or a prediction such as `0.62` |
| value_reason | Asked: "Met in 3 of 3 grader runs. Q turn 14, A turn 15: '…backs off exponentially up to thirty seconds…'". Not asked: "Not asked; predicted 0.62 by the mastery model from B core Met (turn 7) and B.1 Partially met (turn 9)" |
| question_turn, answer_turn | `14`, `15` (blank when not asked) |

From this file: **Mastery = 100 × SUMPRODUCT(weight, value)** and **Demonstrated = 100 × SUMPRODUCT(weight, value, asked)**; the weights add up to 1.

`audit_accuracy.csv`, one row per simulation draw of the full coverage score M\*, with the current Mastery Score M̂ and the gap |M̂ − M\*| on each row, and a first row whose reason names the method, the number of draws and the seed. From this file: **Accuracy = 100 × COUNTIF(gap, "<=" & δ) / number of draws**.

The interview report states these formulas, the gate's results, and Claude's stated scores beside them, so a reviewer can paste the formulas and compare. The full transcript (`transcript.html`, one numbered turn per question or answer) is saved next to the CSV files, and the turn numbers in the reasons point into it. The gate's validation results go into a third file, `audit_checks.csv`.

**Reproducing the inputs themselves** is a separate, optional check: the model predictions and simulation draws come from deterministic code with a fixed seed and pinned library versions, so `interviewer audit verify <interview>` regenerates them exactly. The spreadsheet check does not depend on it.

## 6. Calibration and evaluation plan

The Goal's defaults are baselines, so evaluation is part of the product and starts in M0, before the bulk of the app is built.

### 6.1 Ground truth by construction

An LLM given part of the content does not have an exactly known mastery: it brings general knowledge, and what it "knows" from a passage is not a clean subset of claims. So exact ground truth comes from profiles specified independently, at the claim level:

- **Tier 0, grades only (no LLM).** A profile assigns every claim a true outcome (Met, Partially met, Not met). For each simulated interview, the simulator **pre-generates a complete noisy grade vector**: one observed grade for every claim, drawn from its true outcome through a grader noise model (confusion rates measured in 6.3). The policy only sees the grades of the claims it selects. This tests the estimator, the policies, the Accuracy calibration and the time estimate cheaply: thousands of interviews in minutes. **Built in M0.**
- **Tier 1, controlled answers.** The same profile drives an LLM answerer that is shown the claim table and told, per claim, to answer correctly, partly, or with "I don't know" or a plausible misconception. A check pass verifies each generated answer matches its assigned outcome before it is used. Every claim's controlled answer is also graded once by the real grader, giving a **complete graded reference** for that run; the interview itself sees only the claims it asks. This adds the real interviewer and grader to the loop. **Built in M1.**

Each run is scored against **two different references**, because they answer different questions:

- **Sampling reference M\*** (5.5): the level share weighted score of the full grade vector (Tier 0) or the complete graded reference (Tier 1), with the asked claims keeping the grades they actually received. Accuracy calibration is measured only against this one, since it is what the Accuracy Score claims to predict.
- **True mastery M_true**: the weighted score of the assigned true outcomes. Comparing M\* and M̂ against it measures grading error and overall mastery error, which the Accuracy Score deliberately excludes.

**Fit and test on separate data.** Priors (d, τ, μ, σ, claim difficulty) and any Accuracy recalibration are fitted on training runs. Reliability plots, bias and error are reported on **held out profiles and held out runs**, never on the runs used for fitting.

Profiles must be uneven, not just "50% of everything": core only; one branch deep, rest absent; details without core; uniform partial; misconception prone; evasive (often does not answer); random. Metrics are reported **per profile**: bias (signed error), not only mean absolute error, plus the Accuracy reliability plot and questions needed to reach Accuracy 80.

### 6.2 Comparisons on the harness

Each with enough Tier 0 runs for tight intervals and 30+ Tier 1 runs per content:

- Interview policy: Goal default vs. recommended (5.6) vs. pure breadth.
- Accuracy method: corrected 10 sample baseline vs. bootstrap vs. model based P.
- Unasked claims: model estimate vs. counted as zero.
- Level shares: a few settings per content shape (for example 75 / 25 vs. 50 / 50, and falling shares for deeper trees), and their effect on each profile's score.
- Provisional grading: decision change rate and its effect on score error.

### 6.3 Validation with realistic answers

Tier 0 and Tier 1 show the method is internally sound; they do not show it measures a real person. For that:

- **Independent grading.** Larry grades a sample of real answers in the review UI, blind to the AI grade; measure Cohen's κ. These confusion rates also feed the Tier 0 noise model.
- **Fuller assessment as reference.** For a few pieces of content, a long untimed session asks every claim (or a large stratified sample), giving a near full coverage M\*. A normal 30 minute interview on the same content and person is then compared with it.
- **Self tests.** Content Larry knows well, content he studied for 30 minutes, and content he has not seen; scores must come out in that order.
- **Transcript review checklist.** Was each question relevant and fair, did the question leak the answer, did coverage match the plan, does each grade's evidence support it.

## 7. Quality and performance expectations

These are targets for the recommended approach. Numbers marked *estimate* come from component specs and the sources, not from measurement on Larry's laptop or plan; M0 measures them.

### 7.1 Quality targets

| Measure | Target | Basis |
|---|---|---|
| Grader agreement with Larry (3 levels) | Cohen's κ ≥ 0.6 | Literature shows 0.34 to 0.51 for an open 72B model on unconstrained rubrics [S7]; claim level rubrics, a frontier model and deferral should do better. Unproven. |
| Mastery Score error on ground truth profiles (Tier 0 and 1), 30 min, content with ≤ 60 nodes | Mean absolute error ≤ 8 points overall, and **signed bias within ±5 points for every profile type**, including uneven ones (6.1) | Estimate. |
| Accuracy Score calibration | Observed hit rate within 10 points of the stated probability in every Accuracy band | Estimate. This is the core research risk. |
| Provisional vs. final grade | Policy move would have differed in ≤ 15% of turns; Accuracy reached in 30 minutes within 5 points of a run that waited for final grades | Estimate; measured jointly with latency (5.7). |
| Spreadsheet check | Mastery, Demonstrated and Accuracy recomputed from the audit CSV files with the stated formulas match the reported scores exactly | Requirement, tested automatically on recorded interviews. |
| Input reasons | Every input number has a concise reason; every asked claim's reason names its question and answer turns | Requirement (5.9). |
| Near full coverage reference (6.3) | 30 minute score within ±10 points of the fuller assessment | Estimate. |
| Same person, same content, two interviews | Mastery Scores within ±10 points | Estimate; depends on mastery being stable. |
| Self tests ordered correctly | Known > studied > unseen, every time | Sanity check. |
| Questions judged fair and relevant in review | ≥ 90% | Review checklist. |

### 7.2 Performance targets

| Measure | Target | Notes |
|---|---|---|
| End of speech to first audible response | p50 ≤ 1.5 s | First streamed sentence of the natural response, or a prepared question (4.4). |
| End of speech to first spoken word of next question | p50 ≤ 2.0 s, p90 ≤ 3.0 s; lower when a speculative question matches | *Estimate:* end of turn silence 0.6 to 0.8 s, streaming STT finalization ≤ 0.2 s, fast model call to first sentence 1 to 2 s, first TTS audio 0.2 to 0.4 s. The subscription path through Claude Code may add overhead. |
| Interruption: person starts speaking or typing to interviewer silent | ≤ 300 ms | VAD detection plus stopping playback; the model stream is cancelled at the same time. |
| Chakra parity | Larry rates responsiveness and interruption as comparable to Chakra in a side by side session | No public Chakra figures exist to compare with (4.4). |
| Exchanges in 30 minutes | 25 to 40 | Spoken answers of 30 to 60 s plus questions of 10 to 15 s. |
| Topic tree build | ≤ 10 min for a 20k line repo or a 100 page PDF; cached | Map reduce over chunks; one time per content. |
| Results after the interview ends | Scores and audit ready in ≤ 3 minutes | Final grading (k = 3) plus the gate. *Estimate*, measured in M0. |
| Model update during the interview | < 1 s for a few hundred nodes on the i7-1360P | *Estimate*, checked in M0. |
| Subscription usage | A topic build plus one full interview fits in Larry's plan limits (**Gate 2**) | *Estimate:* ~40 fast turns at small context, ~40 × 3 final grader calls, plus the one time topic build. Unknown until measured. |

### 7.3 How well this satisfies the goal

| Goal requirement | Expected result |
|---|---|
| Local app on the laptop, Claude subscription only | **Expected to be met, pending Gates 1 and 2** (3.1). If either fails, the Goal's constraint cannot be met as written. |
| Single chat window, natural voice, typed or spoken answers | **Met**, turn based (3.2). |
| Content of any form | **Met for code, documents, web, and speech in audio and video.** Visual only content is not covered in the first version. |
| Mastery judged only by questions | **Met.** |
| Topic hierarchy, breadth first scoring | **Met** with the level shares model now in Goal.md (5.2), when the level 1 share exceeds one level 1 topic's share. |
| Depth first flow, compared with state of the art | **Met**, with the breadth floor, provisional grades and a harness comparison. |
| Mastery and Accuracy scores, 0.00 to 100.00 | **Met**, except that Accuracy at zero coverage is a chance level, not 0.00, unless Larry prefers the Coverage index (5.5). Calibration is the main risk. |
| About 30 minutes; time estimate for a target accuracy | **Met.** The estimate is rough before the interview and improves during it. |
| Saved transcripts for review | **Met**, with provisional and final grades, evidence, interruptions and overrides. |
| Score audit in a spreadsheet | **Met.** CSV files list every input number with a concise reason and transcript turns; the scores recompute from them with three spreadsheet formulas (5.9). |
| Deterministic gate over Claude's scoring inputs; scoring at the end | **Met** (5.9). |
| Minimal response time without losing quality; easy to interrupt; Chakra parity | **Met for interruption.** Response time is **expected to be close** to Chakra but cannot be guaranteed: Chakra likely runs dedicated real time voice infrastructure, while this app goes through Claude Code on a subscription. |
| Defaults used as baselines | **Met**, via the evaluation harness. |

### 7.4 Where it will not satisfy the goal

- **Mastery is measured as the ability to explain.** Someone who understands code but explains poorly out loud will score lower; someone fluent at talking will look better than they are. Typed answers reduce this but do not remove it.
- **Unreached claims are predicted, not measured.** In 30 minutes on large content, a sizable share of the weight will be predicted by the model. The Accuracy Score says how much that matters, but the score is still partly an inference, and only as good as the model's assumptions (which the harness tests per profile).
- **The topic tree is the ruler.** If the LLM leaves out an important idea or splits the content oddly, the weights faithfully measure the wrong thing. Review of `topics.json` mitigates this; nothing removes it.
- **100.00 Accuracy is reachable only for small content.** For a large repository, full claim coverage would take hours.
- **Not a fully natural conversation.** The person can interrupt at any time, but the interviewer does not talk over the person, and there are pauses of about 1 to 3 seconds before a new question.
- **Chakra parity is a judgment, not a measurement**, because Chakra's latency is not published.
- **Visual only content** (diagrams, on screen demos) is not examined in the first version.
- **No cheat detection** (out of scope by the Goal): nothing stops the person from reading the content while answering.
- **Cannot be shared** with other people on Larry's subscription (3.1).

### 7.5 Deviations from Goal.md

Where the proposal departs from, or has to interpret, the Goal as written:

| # | Goal.md says | Proposal | Status |
|---|---|---|---|
| 1 | Accuracy is 0.00 with no coverage | Accuracy is a calibrated probability, so with no coverage it shows a small chance level P₀ (5.5) | **Deviation.** Recommendation: keep it as a trial default (Larry indicated he is fine with this); revisit after trying it. Open issue 4. |
| 2 | Mastery is "based on the quality of their answers to the topics that were asked about" | The headline counts unasked claims at a model prediction from related answers; the Demonstrated score (unasked = 0) is shown beside it (5.4) | **Interpretation.** Recommendation: keep it as a trial default (Larry indicated he is fine with this); revisit after trying it. Open issue 5. |
| 3 | Accuracy measures whether the sample of topics is representative | Accuracy covers sampling only; grading error is reported separately as Grading confidence (5.5) | Interpretation, consistent with the Goal's definition. |
| 4 | Default interview strategy: random topic, then depth, then breadth | Recommended policy adds a breadth floor and picks rounds by expected uncertainty reduction; the Goal's default is kept as the baseline and compared (5.6) | Allowed by the Goal (defaults are baselines). |
| 5 | Accuracy by repeated sampling (hypothesis) | Implemented as a corrected baseline; the model based probability is the recommended default, decided by calibration on the harness (5.8) | Allowed by the Goal (hypothesis to be tested). |
| 6 | Subscription only | Planned as subscription only, but **pending Gates 1 and 2** in M0 (3.1) | Not a deviation unless a gate fails (open issue 6). |
| 7 | Content of any form | Visual only content (diagrams, on screen demos) not covered in the first version (3.3) | Within the Goal's "normalized form" allowance. |
| 8 | Match Chakra's responsiveness as much as possible | Designed for it, but judged by Larry side by side, since Chakra publishes no figures (4.4) | Not guaranteed. |

## 8. Open issues to settle

| # | Issue | Recommendation |
|---|---|---|
| 1 | **Laptop and OS.** | Hardware: Windows 11, i7-1360P, 15.7 GB RAM, no GPU. Recommendation: CPU models, faster-whisper `small.en` int8 (or `base.en`) and Kokoro on ONNX, with Piper as fallback (3.2). |
| 2 | **Claude plan.** Larry is on **Max**. Plan limits decide how many interviews and how large a content fit (Gate 2). | Recommendation: confirm in Gate 2 by measuring a full interview's usage on Max in M0. |
| 3 | **Level shares per content.** | Recommendation (Larry's rule): each level at most half of the one above, last level about 25% of the one above (5.2). |
| 4 | **Accuracy at zero coverage.** | Recommendation: probability, as a trial default (7.5). |
| 5 | **Headline score for unasked claims.** | Recommendation: model estimate, Demonstrated beside it, as a trial default (7.5). |
| 6 | **If Gate 1 or 2 fails:** stop, change plan, or allow an API key? | Decide then; an API key is a scope change only Larry can approve (3.1). |
| 7 | **Should Larry review the topic tree before each interview?** | Optional, on by default for new content. |
| 8 | **Importance weights** for level 1 topics? | Goal.md now allows them; default equal, set by Larry when reviewing the tree. |
| 9 | **What counts as "mastery breaks down"** in depth first rounds? | One Not met, or two Partially met in a row (5.6). Tuned in the harness. |
| 10 | **May the person look at the content during the interview?** | No, by convention; not enforced. |
| 11 | **Language and δ.** | English only at first; δ = ±5 points, configurable. |
| 12 | **What counts as "reasonable effort"** before moving on from an unresponsive or unclear answer. | Recommendation (Larry's stated preference): one rephrase plus one clarifying follow up, and a prompt after about 20 s of silence (5.6). |
| 13 | **Background grading during the interview** so the policy can correct a wrong provisional grade? | Off, so scoring stays at the end as Larry asked; turn on only if the harness shows provisional grades cost material Accuracy (5.7). |

## 9. Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Terms do not permit this app on a subscription, or change later | Medium (it changed once in 2026) | High | Gate 1 in M0 before substantial building; re-check before each release; any fallback needs Larry's agreement. |
| Plan capacity too small for full interviews | Medium | High | Gate 2 in M0; fewer grader runs, smaller contexts, cheaper models for provisional grades. |
| Grader does not agree with a human well enough | Medium | High | Claim level rubric, 3 levels, repeated grading with deferral, human override in review, κ measured in M0. |
| Accuracy Score is badly calibrated | Medium | High | Calibration on Tier 0 from M0; recalibration fitted on harness data; release criterion. |
| Model assumptions (depth penalty, pooling) bias certain profiles | Medium | High | Per profile bias on ground truth profiles; Demonstrated score shown beside the estimate. |
| Tier 1 controlled answers drift from assigned outcomes | Medium | Medium | Check pass on every generated answer; Tier 0 does not depend on it. |
| Provisional grades steer the interview wrongly | Medium | Medium | Scores use final grades only; decision change rate measured; optional background grading (5.7). |
| Scoring inputs fail the gate's checks (for example, an evidence quote not verbatim) | Medium | Medium | Strict structured output, automatic regrade of failed records, scores marked provisional until fixed; failures listed in the audit. |
| Responsiveness falls short of Chakra | Medium | High | Speculative questions, sentence streaming of the natural response, streaming STT, fast model per turn, warm sessions; measured against Larry's side by side rating in M0. |
| Topic tree is poor for some content | Medium | Medium | Review and edit step; source pointers on every claim; regenerate a subtree. |
| Barge in triggers on the interviewer's own voice | Medium | Medium | Browser echo cancellation; VAD threshold raised while speaking; headphones as a fallback. |
| Prompt injection in content | Low (own content) | Medium | Content in marked blocks, no write or shell tools during interviews. |
| CPU-only speech is too slow or too inaccurate on Larry's laptop | Medium | Medium | Smaller Whisper model, Moonshine or Parakeet on ONNX, Piper for speech out; typed answers always available; measured under load in M0. |
| Speech recognition mangles technical terms | Medium | Low to medium | Bias STT with topic terms; show the transcription and let Larry correct it before sending. |
| Evasion: a person avoids hard questions, which are then scored as unasked rather than wrong | Medium | Medium | By design, per Larry's rule (the interview confirms mastery). Not answered claims keep their uncertainty, so Accuracy stays lower; a pattern of evasion is flagged in the report; an "evasive" profile is added to the harness. |
| The interviewer leaks the answer in the question or in added information | Medium | Medium | Interviewer prompt rule plus a grader check that flags questions containing the claim. |

## 10. Plan and complexity

| Milestone | Scope | Exit criteria | Rough effort |
|---|---|---|---|
| **M0 Gates and spikes** | Gate 1 (permitted use) and Gate 2 (plan capacity with a full interview's worth of calls). Agent SDK streaming and persistent session. Voice loop latency and barge in, rated side by side against Larry's Chakra experience. Grader agreement mini study on 50 answers. **Minimal harness:** Tier 0 simulator, estimator, policies, Accuracy calibration. | Both gates pass (or Larry decides open issue 6). Latency, usage and κ measured. Tier 0 shows the estimator is unbiased enough per profile and P is calibrated, or the model is revised before M1. Open issues 1 to 5 decided by Larry. | 1.5 to 2 weeks |
| **M1 Text interview** | Ingest Markdown and code; topic modeler; interviewer with provisional grades; final grader; **scoring gate and audit CSV files**; storage; plain report. **Tier 1 controlled answers** in the harness. | A typed 30 minute interview on a repo produces both scores, a transcript and audit CSV files whose spreadsheet recomputation matches the scores; Tier 1 results within 7.1 targets or the gaps named. | 2 to 3 weeks |
| **M2 Voice** | Voice I/O in the browser, streaming STT, barge in, spoken controls, speculative questions, pause tolerance. | Latency and interruption targets met; spoken interview works end to end. | 1 to 2 weeks |
| **M3 Formats** | PDF, Word, slides, web, audio and video ingestion. | Each format produces a usable topic tree. | 1 to 2 weeks |
| **M4 Comparisons** | Full policy, Accuracy method, level share and provisional grade comparisons (6.2). | Comparison report; defaults confirmed or replaced on evidence. | 1 to 2 weeks |
| **M5 Validation** | Review UI with overrides; independent grading by Larry; fuller assessment reference; self tests; time estimate. | Quality targets in 7.1 measured and reported. | 1 to 2 weeks |

Total: about 9 to 13 weeks of part time work (the gate, the audit and the latency work add about a week). Size estimate: 6 to 10 thousand lines (about 70% Python backend, the rest frontend and prompts). The plumbing (M1 to M3) is routine. The uncertainty sits in M0, M4 and M5, which is why the gates and a minimal harness come first: they find out early whether the app can run on the subscription and whether its scores can mean what they claim.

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
