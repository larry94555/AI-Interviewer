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
- The exact flow of the interview will follow the most effective approach that current best practice supports, to be settled by the state of the art analysis. The expectation is that it will be **depth first**: following a line of questioning down until it finds where the person's mastery breaks down.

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

## Time

- The target length of an interview is about **30 minutes**.
- Given a piece of content and a **target Accuracy Score**, the application should **estimate how much interview time is needed** to reach that accuracy.

## Constraints

- Runs locally on the user's laptop.
- Uses the user's Claude subscription for the language model, not a separately billed service.
- Speech in and out should sound and feel natural enough that the interview feels like a conversation.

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
5. **Scoring model.** Define exactly how answers become a Mastery Score and how coverage and time become an Accuracy Score, so the two scores are reproducible and the time estimate follows from them.
6. **Large content.** Decide how to handle content too large to fit in one model context, such as a big repository or a long video.
7. **Calibration.** Find a way to check the scores, for example by interviewing people (or simulated answerers) with known levels of mastery and comparing the results, and by reviewing transcripts.
