# Goal: AI Interviewer

## Why this project exists

HackerRank's AI interviewer was able to judge, in about 30 minutes, how well a candidate understood code that had been written entirely by AI. This project sets out to learn how state of the art and how thorough an AI interviewer can be when it runs **locally on a personal laptop** and uses an existing **Claude subscription** as its model.

The first deliverable is an analysis of the state of the art way to build such an interviewer. The longer term deliverable is a working application.

## What the application does

The AI Interviewer interviews a person about a piece of content and measures how well that person has mastered it.

### Interaction

- A single chat window is the whole interface.
- The interviewer's turns are **shown as text** and **spoken in a natural human voice**.
- The person answers in the same chat, either by **typing** or by **speaking into the microphone** (speech is transcribed into the chat as text).

### Content that can be interviewed on

The interview subject can be any of:

| Kind  | Example forms                                               |
|-------|-------------------------------------------------------------|
| Code  | A zip file or a local repository                            |
| Text  | PDF, slides, a web site, a Word document, and so on         |
| Video | Any video file or link                                      |
| Audio | A podcast or other recording                                |

Ideally there is no limit on the form the content takes. To start, it is fine to support only one normalized form per kind (for example, plain text or Markdown for documents, a transcript for video and audio, a source tree for code), as long as converting other forms into it is straightforward.

### How mastery is evaluated

- Mastery is evaluated **solely by asking questions** and judging how well the answers match the content being asked about.
- The interviewer first works out the set of **topics** in the content, organized from high level categories down to details, then chooses questions that cover as many of them as the time allows.
- If the person is **not responsive, or does not answer a question clearly**, the interviewer makes a reasonable effort (for example, rephrasing or asking a clarifying follow up) and then moves on to the next topic. That question is then scored **as if it had not been asked**, not as wrong, because the interview is meant to confirm mastery. The exception is an answer that suggests the person is **faking it, pretending, or does not know the answer**: that is scored as not mastered.
- The exact flow of the interview will follow the most effective approach that current best practice supports, to be settled by the state of the art analysis. The expectation is that it will be **depth first**: following a line of questioning down until it finds where the person's mastery breaks down. The starting point is the default strategy below.

## Defaults as a baseline

The interview strategy and scoring described in this section are **defaults**. They serve as a **baseline**: state of the art ideas found in the analysis will be compared against them to evaluate how effective those ideas are, and the defaults will be adjusted where best practice does better.

### Default interview strategy

1. Pick a topic by **random sampling** from the topics in the content.
2. Go **depth first** down that topic until the person's mastery breaks down.
3. Then evaluate the **breadth** of each subtopic at that level, to see how much of it the person has mastered.
4. Repeat with the next sampled topic.

Because the topics are a random sample, the interview is a sample of the person's knowledge, and the Accuracy Score measures how far that sample can be trusted.

### Default scoring

The content is organized as a tree of topics. Level 1 topics are the core ideas, level 2 topics are the subtopics of a level 1 topic, and so on down to the details.

- **Level weights.** Each level of the tree gets its own share of the total score, set per content. The shares add up to 100, and core ideas get the largest share. By default, each level's share is **at most half** of the level above it, and the **last level is about 25%** of the level above it. Default shares:

  | Levels | Default shares |
  |---|---|
  | 1 | 100 |
  | 2 | 80, 20 |
  | 3 | 62, 31, 7 |
  | 4 | 56, 28, 13, 3 |
- **Topic weights within a level.** A level's share is split among its topics. Level 1 topics split the level 1 share by their importance; by default they are equal. At each deeper level, a topic's share of that level is split equally among its subtopics, so each subtopic gets its parent's share divided by the number of subtopics of that parent.
- **Shallow branches.** If a topic has no subtopics, the shares of the levels below it in its branch go to that topic, so mastering a whole topic always earns that topic's full share of the content.
- **Topic score.** Each topic gets a mastery score from 0 to 1 for its own idea, from the answers about it. A topic's score does not depend on its parent: knowing a subtopic earns its share even if the core idea above it is not known.
- **Overall score.** The Mastery Score is the sum, over all topics at all levels, of the topic's score times its weight.

What follows from this:

- Knowing every core idea earns the full level 1 share, however little detail the person knows.
- Mastering an entire topic, with all of its subtopics, earns exactly that topic's share of the content, which is its share at every level added together.
- Because the core level carries the largest share, a gap in the core costs more than depth in one area, which gives the breadth first behavior described under Mastery Score.
- The score rises quickly as core ideas are shown, and more slowly as the remaining gains come from finer detail.

**Worked examples.** Content has 4 level 1 topics, A to D, of equal importance, each with 4 subtopics. Unless stated otherwise, there are 2 levels with shares of 75 (level 1) and 25 (level 2).

| # | Person | Score | Working |
|---|---|---|---|
| 1 | Explains all 4 core ideas clearly, knows no subtopics (with a level 1 share of 25) | 25.00 | All of the level 1 share. |
| 2 | Masters topic A completely (core, all subtopics and details), nothing of B, C or D | 25.00 | A's share at every level: (1/4) × 100. |
| 3 | Knows all core ideas and all subtopics but none of the details | Not possible | A subtopic is made of its details: knowing it means knowing them. |
| 4 | Knows the core ideas of A and B only, no subtopics | 37.50 | (2/4) × 75. |
| 5 | Two topics A and B instead of four. Knows nothing of A's core idea, but answers 2 of A's 4 subtopics correctly | 6.25 | 25 × (1/2) × (2/4). |
| 6 | Knows all 4 core ideas, plus all of A's subtopics and details | 81.25 | 75 + 25 × (1/4). |
| 7 | Masters everything except one detail in topic D, taken as 90% of D's level 2 | 99.375 | 75 + 25 × (3/4 + (1/4) × 0.9). |

### Default accuracy

The default Accuracy Score is the **probability that the interview's sample of topics is representative of the person's actual mastery**. Covering every topic leaves no sampling uncertainty (100.00), and covering none gives no information at all (0.00).

**Hypothesis (speculative, to be tested).** Accuracy could be measured by repeated sampling:

1. Split the interview into a series of independent samples of topics, for example 10.
2. Score each sample on its own. The first sample's score is the predictive score, and each later sample checks it.
3. If the sample scores agree closely, that agreement is unlikely to happen by chance, so the overall score is likely representative. The Accuracy Score would be based on the inverse of the probability that the scores would line up that closely at random. In practice "line up" means falling in roughly the same range, measured by their standard deviation, since exactly equal scores are unlikely.
4. Scores that spread widely mean the samples disagree, and the Accuracy Score is low.

This would also support the time estimate: watching how fast the scores converge shows how many more samples, and so how much more time, a target accuracy needs. The analysis should compare this idea with standard statistical approaches, such as confidence intervals or bootstrap resampling of the answers.

## Scores

Each interview produces two scores, both on a scale from **0.00 to 100.00**.

### Mastery Score

The estimated percentage of the content the person has mastered, based on the quality of their answers to the topics that were asked about.

Whatever the flow of the interview, the score is **breadth first**, because it measures overall mastery of the content:

- The core ideas carry the most weight. A person who is unclear on a core idea has less mastery than a person who is clear on all of the core ideas.
- In depth knowledge of particular areas does not make up for gaps in the core. A person with deep knowledge of some areas still scores lower than a person who is clear on all of the core ideas.
- Core information is easier to master than detailed information, so the score should rise quickly at first, as the person shows mastery of the core ideas.
- Once the core is mastered, each further gain comes from finer detail, so the score gets harder to increase the closer it gets to 100.00.

### Accuracy Score

How much the Mastery Score can be trusted. It depends on:

- the length of the interview,
- the topics covered in the interview, and
- the total number of topics in the content.

The ends of the scale are defined as:

- **100.00**: complete coverage. Every topic in the content was examined, so the Mastery Score reflects the whole content.
- **0.00**: no coverage. No topic was examined, so the Mastery Score is no better than a random guess.

## Transcript and review

- Every interview produces a **transcript** of the full conversation between the AI and the user, together with the scores.
- The transcript can be reviewed to evaluate **how well the AI interviewer is doing**: whether its questions were fair and relevant, whether it covered the right topics, and whether its judgments of the answers and its scores were sound.

## Score audit

- Every interview produces an **audit** of the Mastery Score and the Accuracy Score.
- The audit lists **every input number** used to build the scores. Each input has a **concise reason** that says where the number came from and the specific value used: for a grade, the question and answer in the transcript that led to it; for a weight, how it follows from the level shares.
- An input that is a judgment, such as the grade of an answer, does not have to be re-derived; its reason is enough.
- The only requirement is that, **given all the input numbers, the scores can be recomputed and checked in a spreadsheet**. A CSV file is enough; links are not required.

## Deterministic scoring

- Claude does not produce the final scores. Claude provides the **scoring inputs** (for example, the grade of each answer and the transcript evidence for it), and a **deterministic gate** (plain code, no language model) validates those inputs and calculates the scores from them.
- The gate checks that every input is complete and traceable to the transcript and the topic tree, refuses or flags any input that is not, and records each step of the calculation for the audit.
- Given the same inputs, the gate always produces the same scores.
- Scores can be calculated **after the interview ends**, so that scoring never slows down the conversation.

## Responsiveness

- **Response time is the priority**: the interviewer should answer as quickly as possible, as long as speed does not reduce the quality of the questions or the scores.
- The interviewer responds **as the language model naturally would**. What matters is the question, the evaluation of the answer, and adding information when it is needed.
- The interviewer must be **easy to interrupt**: when the person starts speaking or typing, the interviewer stops talking at once and listens.
- The benchmark is the experience of **HackerRank's Chakra** interviewer; as much as possible, responsiveness and interruptibility should match it.

## Time

- The target length of an interview is about **30 minutes**.
- Given a piece of content and a **target Accuracy Score**, the application should **estimate how much interview time is needed** to reach that accuracy.

## Constraints

- Runs locally on the user's laptop.
- Uses the user's Claude subscription for the language model, not a separately billed service.
- Speech in and out should sound and feel natural enough that the interview feels like a conversation.
- Response time is minimized without reducing quality, and the interviewer can be interrupted at any time (see Responsiveness).
- Final scores come only from the deterministic gate, and the scores can be recomputed in a spreadsheet from the audited inputs (see Score audit and Deterministic scoring).

## Out of scope for now

- Hosting the interviewer as a service for other people.
- Proctoring or cheat detection.
- Supporting every content format on day one (see the normalized form note above).

## Feasibility notes and open questions

The goal looks achievable. These are the points to settle during the state of the art analysis:

1. **Using the Claude subscription from a local app.** Confirm the supported way to drive Claude with a subscription from a local program (for example through Claude Code or the Claude Agent SDK) and that the terms allow this kind of personal use.
2. **Voice.** Choose speech to text and text to speech options that run locally or cheaply and sound natural, and decide how much latency is acceptable between an answer and the next question.
3. **Interview flow.** Confirm from current best practice whether a depth first flow (probing until mastery breaks down) is the most effective, and how it combines with the need to cover enough core ideas for a reliable breadth first score in about 30 minutes.
4. **Topic extraction.** Define what a "topic" is for each kind of content, and how to build the hierarchy from core ideas down to details that the interview flow and the breadth first weighting of the Mastery Score rely on.
5. **Scoring model.** Starting from the default scoring, define exactly how answers become a topic score, how topics the interview never reached are treated, and whether the repeated sampling hypothesis gives a sound Accuracy Score, so the two scores are reproducible and the time estimate follows from them.
6. **Large content.** Decide how to handle content too large to fit in one model context, such as a big repository or a long video.
7. **Calibration.** Find a way to check the scores, for example by interviewing people (or simulated answerers) with known levels of mastery and comparing the results, and by reviewing transcripts.
