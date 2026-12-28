# M0 results

What milestone M0 measured, against its exit criteria. The two feasibility gates are in [gates.md](gates.md). The [M0 exit](#m0-exit) comes first and sums up the rest (roadmap R27): the harness exit (R23), the speed and accuracy of the speech models (R24), what slows them down (R24a), the times of a spoken conversation (R25), and how fast the interviewer stops when it is interrupted, with Larry's rating against Chakra (R25a).

## M0 exit

**Result (R27, 2026-12-28): both gates and the harness pass, and every estimate of the proposal is measured. The spoken answers are slower than their targets (T-11, T-12), but Larry finds the voice loop comparable to Chakra (T-14).** Larry decided that Milestone 6 starts all the same and that the speed is worked on in the voice milestone.

| Exit item | Target | Measured | Result |
|---|---|---|---|
| Gate 1, permitted use | The terms do not rule the app out | Read on 2026-12-14, one gray area noted ([gates.md](gates.md)) | **Pass**, with conditions |
| Gate 2, plan capacity (T-19) | A topic build and one interview fit the plan | 173 calls, at most about 6% of the plan's normal limits ([gates.md](gates.md)) | **Pass**, preliminary |
| Harness: Mastery Score (T-2) | Bias within 5 points, average error at most 8, for every profile | Bias at most 1.54, error at most 3.13 ([Harness exit](#harness-exit)) | **Pass** |
| Harness: confidence in each topic (T-3) | Within 10 points in every band, over all profiles together | Off by at most 8.0 points | **Pass** |
| End of speech to first sound (T-11) | Median at most 1.5 s | 2.51 s and 2.47 s ([Voice loop](#voice-loop), [Interrupting](#interrupting-the-interviewer)) | **Fail** |
| End of speech to the question (T-12) | Median at most 2.0 s, p90 at most 3.0 s | Medians 4.31 s and 3.95 s, p90 5.09 s and 4.97 s | **Fail** |
| Interruption to silence (T-13) | At most 0.3 s | 0.18 to 0.24 s | **Pass** in all 3 tries |
| As responsive as Chakra (T-14) | Larry rates it comparable | Comparable, for response speed and for interrupting ([Interrupting](#interrupting-the-interviewer)) | **Pass** |

The harness figures are for `adaptive`, the policy of real interviews. The two voice figures are from the two conversations with the corrected clock, of 7 turns each. The grader study that the proposal also lists was dropped (SPIKE-3).

**Decision on T-11 and T-12 (Larry, 2026-12-28): start Milestone 6, and fix the speed in the voice milestone (Milestone 12).** The targets stay as they are. Milestones 6 to 11 are typed, so nothing in them depends on it. Rejected: fixing the speed first, and relaxing the targets to about what was measured. R63 prepares the next question while the person speaks, which is the planned remedy, and R65 measures both targets again in the app. Whether R63 is enough is not known.

### The proposal's estimates

| Estimate | Proposal | Measured |
|---|---|---|
| Silence that ends a turn | 0.6 to 0.8 s | 0.70 s, a setting |
| Whisper after that silence | At most 0.2 s | 0.09 s and 0.11 s |
| Claude to its first sentence | 1 to 2 s | 1.18 s in both |
| Kokoro to its first sound | 0.2 to 0.4 s | 0.54 s and 0.48 s |
| Results after the interview (T-17) | 1 to 3 minutes | 1.1 minutes for the final grading. The scoring gate and the audit files come on top and are not built yet |
| Score update during the interview (T-18) | Under 1 s for a few hundred topics | Under 0.5 s for 400 topics on the laptop, see below |
| Use of the plan (T-19) | Fits | At most about 6% of the normal limits |

- **Of the voice stages, only Kokoro is slower than estimated.** Even the lowest estimates add up to 1.8 s before the first sound, more than T-11 allows. So the targets need a way to start before the turn ends, not only faster parts.
- **Score update.** The automated test for T-18 updates the estimates of 400 topics and fails at 0.5 s. It is part of `scripts\check.bat`, which passed on Larry's laptop on 2026-12-27. In Claude's cloud container, not on the laptop, everything that follows an answer took at most 0.01 s on trees of 214 to 238 topics: the scores, the Accuracy Score and the next question for each possible grade. The estimate of the questions still needed (R22) took at most 0.37 s more.

### Larry's earlier decisions

The proposal's open issues 1 to 5 were decided on 2026-12-14. Nothing measured in M0 contradicts them:

1. **Laptop:** the speech models keep up on it once Windows' power saving is off for them (R24a).
2. **Max plan:** a topic build and an interview fit (Gate 2).
3. **Level shares:** the harness used the default shares, and its exit passes. It does not show that they are the best ones; R73 and R73a compare them.
4. **Accuracy 0 with no answers** and 5. **unreached topics score 0:** the harness exit passes with this scoring rule.

### Still open, but not part of the exit

- `interviewer spike session` (R6), which times the start of a Claude session, has not been run on the laptop. Open sessions and stopping Claude were used there in R7 and R25a.
- Gate 1 is read again before each release, and Gate 2 is measured again with the real parts (R65a).

## Harness exit

**Result (2026-12-27): pass, after one change to the method.** Milestone 6 is no longer held back by the harness. It still waits for the rest of the M0 exit (R27).

| Exit criterion (HARNESS-0) | Target | Result |
|---|---|---|
| The Mastery Score is unbiased enough against M\* for every profile type | T-2: bias within 5 points either way, average error at most 8 | **Pass** for all 7 profiles |
| Each topic's confidence (P_t) is calibrated | T-3: within 10 points of how often it was right, in every band | **Pass over all profiles together**, 5 of 5 bands, which is how T-3 is judged (Larry). Not for each profile by itself |

### What was changed, and why

At first the exit failed. A question that got no usable answer (Not answered) was left out of the score, so `evasive`, a simulated candidate who skips 70% of the claims they do not fully know, scored about 11 points too high. The other six profiles passed.

**Decision (Larry, 2026-12-27): such a question counts as wrong.** The rephrase and the follow up of ASK-6 still come first. The rules that were tried, by their bias in points against what the candidate would score by answering everything (seed 1 / seed 5):

| Rule for Not answered | `evasive` | `uniform_partial`, 1 in 10 answers unusable | `core_only`, 1 in 10 answers unusable |
|---|---|---|---|
| Left out (before) | +11.3 / +10.7 | -0.2 / +0.0 | -0.6 / -0.5 |
| **Counts as wrong (chosen)** | -14.3 / -13.9 | -4.1 / -3.7 | -7.9 / -8.6 |
| Counts as half right | +5.4 / +5.6 | +0.0 / -0.2 | -4.0 / -4.6 |
| Up to 3 left out, the rest wrong | -10.6 / -10.6 | -0.9 / -0.7 | -1.8 / -2.3 |

These comparisons come from a one-off script outside the app, before the priors and the calibration were fitted again. With the final ones, the chosen rule gives -14.6 / -14.1, -4.1 / -4.1 and -8.2 / -9.0.

**What the change means for the pass.** M\* is the score if every claim of the topics that were reached had been asked. Under the new rule a claim that the candidate would skip is wrong in M\* as well, so `evasive` now passes because the yardstick follows the rule, not because its score got closer to what it knows. The score no longer rewards skipping. The price is that anyone who skips, or answers too unclearly to grade, scores lower than their knowledge. The report shows by how much under **Bias if all answered**.

Priors `v2` and calibration `v2` were fitted for the new rule on the training interviews of seed 1. With the earlier versions, T-3 was missed on seed 5 (4 of 6 bands).

### How it was measured

`interviewer harness run` with its default settings: 500 interviews of up to 30 questions for each policy and profile, priors `v2`, calibration `v2`. Only the 150 held out interviews of each group count. The numbers are for `adaptive`, the policy that real interviews will use. It was run three times:

- **Seed 1**, the default. The priors and the calibration were fitted on its training interviews.
- **Seed 5**: other trees and other candidates. It was also used to look at the rules above.
- **Seed 6**, run once, after every choice was made.

All ran in Claude's cloud container, not on Larry's laptop. The SHA-256 of `results.jsonl` starts with `d7cbc9af9d3b` for seed 1, `2935b45a62aa` for seed 5 and `fc197da2c6d9` for seed 6.

### Mastery Score against M\*

Bias is the average difference (above 0 means the score is too high), error the average distance.

| Profile | Bias, seed 1 / 5 / 6 | Error, seed 1 / 5 / 6 | T-2 | Bias if all answered, seed 1 / 5 / 6 |
|---|---|---|---|---|
| `core_only` | -1.05 / -1.02 / -1.54 | 1.91 / 2.00 / 2.24 | Pass | the same |
| `one_branch_deep` | +0.42 / +0.56 / +0.75 | 1.70 / 1.78 / 1.75 | Pass | the same |
| `details_without_core` | +0.16 / +0.41 / +0.13 | 1.19 / 1.10 / 1.14 | Pass | the same |
| `uniform_partial` | -0.46 / -0.42 / -0.45 | 2.14 / 2.22 / 2.44 | Pass | the same |
| `misconception_prone` | -1.42 / -1.28 / -0.50 | 3.13 / 2.72 / 2.49 | Pass | the same |
| `evasive` | -0.50 / -0.37 / -0.10 | 2.40 / 2.27 / 2.27 | Pass | **-14.56 / -14.14 / -13.81** |
| `random` | +0.17 / -0.17 / -0.61 | 2.31 / 2.46 / 2.43 | Pass | the same |

The baseline policy `goal_default` also passes, except for `misconception_prone` with seed 6, where the average error is 8.09. Real interviews do not use that policy.

### Confidence in each topic

Over all profiles together, every band is on target with all three seeds. The largest difference is 8.0 points, and the average gap 1.7, 0.9 and 0.3.

| Seed 1: stated, right | Seed 5: stated, right | Seed 6: stated, right |
|---|---|---|
| 56.7%, 48.7% | 56.7%, 63.4% | 56.7%, 57.4% |
| 65.2%, 69.2% | 65.2%, 65.8% | 65.2%, 65.5% |
| 74.7%, 74.8% | 74.2%, 77.8% | 74.3%, 74.6% |
| 86.3%, 87.2% | 86.3%, 84.4% | 86.2%, 85.8% |
| 94.0%, 94.2% | 94.0%, 93.9% | 94.0%, 94.1% |

For one kind of candidate the stated confidence can be well off, because the grades alone do not tell the kinds apart (R21). These are the bands of at least 100 topics that miss by more than 10 points:

| Profile | Seed | Stated | Right |
|---|---|---|---|
| `core_only` | 1 | 65.2% | 77.6% |
| `core_only` | 5 | 65.2% | 76.1% |
| `core_only` | 6 | 65.2% | 76.0% |
| `one_branch_deep` | 1 | 86.1% | 98.3% |
| `one_branch_deep` | 5 | 86.0% | 97.2% |
| `one_branch_deep` | 6 | 65.2% | 54.5% |
| `misconception_prone` | 1 | 93.9% | 78.9% |
| `random` | 1 | 65.2% | 46.4% |

**Decision (Larry, 2026-12-27): T-3 is judged over all profiles together**, for the policy that real interviews use. A real interview does not know which kind of candidate it has. So these misses do not decide the exit, but they are listed.

### What these results do not show

- The candidates are made up, and the priors and the calibration were fitted on the same seven kinds. Real people can be harder to score.
- The simulated grader is wrong 1 time in 10. That is an assumption until R55 measures it.
- No profile gives unclear answers to things it knows. The numbers above for that come from the one-off script.

## Speech models

**Result (2026-12-27, Larry's laptop and voice): the Whisper size is `base.en`. Under load, both Whisper and Kokoro were too slow; switching off Windows' power saving for the program fixed that in the one case tested, see [What slows speech down](#what-slows-speech-down).**

| Model | Load | Median | Slowest | Per second of audio | Word errors |
|---|---|---|---|---|---|
| small.en | alone | 1.59 s | 1.75 s | 0.16 s | 3.0% |
| small.en | Claude Code and browser | 1.67 s | 5.54 s | 0.23 s | 3.0% |
| base.en | alone | 0.57 s | 0.63 s | 0.06 s | 2.5% |
| base.en | Claude Code and browser | 1.65 s | 1.89 s | 0.17 s | 2.5% |
| Kokoro | alone | 1.00 s | 1.89 s | 0.34 s | - |
| Kokoro | Claude Code and browser | 4.46 s | 7.63 s | 1.45 s | - |

**The numbers under load are preliminary.** This run did not check that Claude and the browser stayed busy while each model was measured. The script does so since then (Codex's review), and R24a measures again. The numbers alone do not depend on this, and they settle the size.

### What it means

- **Whisper: `base.en`.** Neither size is within the limit of 1.0 s under load, so the rule below takes the faster one. Under load the two medians are practically the same, so that alone would not settle it. Two things do: alone, `base.en` is almost 3 times as fast, and it is as accurate on Larry's voice (6 wrong words of 236, against 7).
- **Kokoro under load is slower than speech:** 1.45 s of work for each second of sound. The voice would pause between sentences. Alone it is about 3 times faster than speech.
- **The response time targets are at risk.** With the medians measured alone, the first sentence would be heard about 2.6 to 3.8 s after the person stops: 0.6 to 0.8 s of silence, during which Whisper can finish, an assumed 1 to 2 s for Claude (the proposal's estimate) and 1.0 s for Kokoro. T-11 asks for 1.5 s and T-12 for 2.0 s. A short first sentence helps, because Kokoro's time grows with the length of the sentence.
- **Technical words:** both sizes missed "queue" ("cue", "Q"). `small.en` also heard "nullable" as "knowable" and "cache" as "task". Passing the content's key terms to Whisper (VOICE-3) is meant to help and was not tested here.

**Why the load costs so much was not known at this point** (R24a looks into it, below). `small.en`, measured first, hardly slowed down in the median but once took 5.54 s; `base.en`, measured next, took 2.9 times as long as alone, and Kokoro, measured last, 4.5 times. So the slowdown was uneven, and the load may not have been the same for all three. The table does not say whether Claude Code, the browser, or Windows slowing down a hot processor or a background window was the cause. The load is also harsher than an interview: there Claude is mostly idle while Whisper works. R24a has to find the cause before a fallback is chosen.

### How it was measured

`spikes/voice/bench.py` (the README says how to run it), once:

- **Whisper** `small.en` and `base.en` (faster-whisper, int8, CPU): the time to turn a whole recorded passage into text, and the share of words it gets wrong, on 10 passages that Larry reads aloud.
- **Kokoro** (ONNX, CPU): the time until the first sentence of a turn can be heard. Its sound comes all at once, so this is the time to make the whole sentence.
- Each is measured alone, and while Claude Code streams answers and a browser shows moving text.

**How the size is chosen**, fixed before the measurement: the size with the fewest word errors among those with a median of at most 1.0 s under load. Sizes within 1 point of each other count as equally accurate, and then the faster one is taken. If none is within 1.0 s, the faster one is taken and the table says so. The limit is about the 0.6 to 0.8 s of silence that ends a turn, during which Whisper can already work, plus 0.2 s.

What it does not show: people speak less evenly in an interview than when they read aloud, and the app will transcribe while the person speaks, which R25 measures.

## What slows speech down

**Result (R24a, 2026-12-27, Larry's laptop): with the browser busy, speech was 3 to 4 times faster once Windows' power saving was switched off for the program, and about as fast as alone. So the speech process switches it off. That this is the only cause is not shown.**

Whisper: median for a passage. Kokoro: seconds of work for each second of speech. Processor: average speed, where 100% is its base speed. Full speed: the script forbids Windows to save power on it.

| Load | Full speed | Whisper | Kokoro | Kokoro, 4 threads | Processor |
|---|---|---|---|---|---|
| alone | no | 0.65 s | 0.35 s | 0.52 s | 116% |
| Claude | no | 1.53 s | 1.51 s | 1.06 s | 83% |
| browser | no | 1.53 s | 1.45 s | 1.03 s | 83% |
| browser | yes | 0.58 s | 0.36 s | 0.38 s | 113% |
| Claude and browser | both | not counted | not counted | not counted | |
| alone, again | no | 1.56 s | 1.77 s | 1.14 s | 84% |

### What it means

- **Windows' power setting for the process matters a lot on this laptop.** It is the only thing the script changed between the two browser rows: 1.53 s against 0.58 s, and 1.45 s against 0.36 s.
- **A load is not needed for the slowdown.** The last row has none and is as slow as the rows with one. Whether a load adds to it is open.
- **Heat alone does not explain it:** the fast browser row came after two slow ones. It may still play a part, also in the slow last row.
- **The app switches power saving off for its speech process** (`SetProcessInformation` with `ProcessPowerThrottling`, as `spikes/voice/slowdown.py` does).
- **Kokoro stays, with its default threads.** At full speed it needs 0.36 s for each second of speech, and 4 threads do not help (0.38 s). Nothing here calls for Piper.
- **R24's numbers under load** (1.65 s and 1.45 s) are close to the slow rows here, so they may have the same cause.

### What it does not show

- **Claude and the browser together were not counted.** Whenever Claude Code started while the tab was open, the tab stopped reporting that it was in view, in all 6 attempts. Why is not known. The voice loop (R25) measures a normal conversation, where Claude is mostly idle during speech, and not this case.
- Claude alone was not measured at full speed.
- Which window was in front was not recorded. Windows is known to save power on programs in the background, which would explain why the first row was fast and the later ones slow, but this run does not prove it.
- The rows were measured once and in one order, not repeated or reversed.

### How it was measured

`spikes/voice/slowdown.py` (the README says how to run it), once, in 9 minutes: each passage of R24 once and 5 sentences twice for each row, with the laptop left alone. An earlier run the same day gave no results: it stopped with an error in its sixth step, and lost the others.

## Voice loop

**Result (R25, 2026-12-27, Larry's laptop): the voice loop works, but both targets for the response time are missed.** This is an early read; the app is measured in R65.

| Target | Measured | Result |
|---|---|---|
| T-11, end of speech to first sound: median at most 1.5 s | 2.51 s | Missed |
| T-12, end of speech to the question: median at most 2.0 s, p90 at most 3.0 s | 4.31 s and 5.09 s | Missed |

These are from the third conversation below, the only one with the corrected clock.

Medians of the stages, in seconds, for three conversations with Claude. The first two used Haiku 5.5; the model of the third was not checked:

| Full speed | Turns | Silence | Whisper | Claude | Kokoro | Transport | First sound | Question | Work for 1 s of speech | Gaps |
|---|---|---|---|---|---|---|---|---|---|---|
| yes | 8 | 0.70 | 0.10 | 1.15 | 0.56 | 0.07 | 2.56 | 4.87 | 0.29 | 0.00 |
| no | 13 | 0.71 | 1.12 | 1.06 | 2.91 | 0.09 | 5.98 | 10.71 | 1.66 | 3.07 |
| yes, corrected clock | 7 | 0.70 | 0.09 | 1.18 | 0.54 | 0.07 | 2.51 | 4.31 | 0.30 | 0.00 |

### What it means

- **Kokoro keeps up in a conversation at full speed:** 0.29 s of work for each second of speech, and gaps of at most 0.15 s in a turn. Piper (VOICE-4) is not needed. Without full speed it falls behind, with about 3 s of silence between sentences, which agrees with R24a.
- **Whisper is nearly free:** it works during the silence that ends the turn, and adds 0.10 s.
- **The silence and Claude alone take about 1.9 s, more than T-11 allows.** Faster speech models cannot meet the target. Claude has to start before the turn ends, which is what speculative questions (ASK-7, R63) are for, or the silence has to be shorter, which cuts people off more often.
- **The question comes about 2 s after the first sound**, because the interviewer first reacts in a few words. Asking directly would bring T-12 closer and T-11 further away.
- **One turn of the first conversation took 6.79 s**, because Whisper needed 4.07 s. Why is not known. R57 should limit how long Whisper may try.

### What it does not show

- There are only 8 and 7 turns at full speed, so the p90 rests on one or two slow turns.
- The first two conversations used the first version of the script. It timed the end of speech when the sound was processed, not when it was recorded, so the real times are somewhat longer. It also took the first sentence with a question mark as the question. The third one, later the same day, has both corrected (Codex's review) and gives the same picture.
- How these conversations felt to Larry is not recorded. His rating of a later one is under [Interrupting the interviewer](#interrupting-the-interviewer).

### How it was measured

`spikes/voice/loop.py` (the README says how to run it): Larry answered questions about a program he knows, in the browser, with his own microphone. The numbers come from the tables the script saved on the laptop.

## Interrupting the interviewer

**Early result (R25a, 2026-12-27, Larry's laptop): T-13 and T-14 are met.** Larry interrupted 3 times and all 3 were noticed. He finds the prototype comparable to Chakra, for the response speed and for interrupting.

| Target | Measured | Result |
|---|---|---|
| T-13, interruption to silence: at most 0.3 s | 0.18 s, 0.24 s and 0.19 s | Met in all 3 |
| T-14, Chakra parity: Larry rates responsiveness and interruption comparable | Comparable for both | Met |

### What it means

- **The interviewer was silent 0.19 s (median) after the voice began.** Two of the three stopped it. The third was noticed only after the speech had ended by itself, so its time says when the speech ended, not how fast the script reacts.
- **The response times stay the same with interrupting built in:** first sound after 2.47 s, question after 3.95 s (medians of 7 turns, p90 4.97 s for the question). T-11 and T-12 are still missed.
- **The response speed feels comparable to Chakra although T-11 and T-12 are missed.** Both targets stay as they are (Larry, 2026-12-28).
- No noise or echo without words interrupted the interviewer.

### What it does not show

- Three interruptions in one conversation are few.
- The rating is Larry's impression after this conversation. Chakra was not timed. R65 rates the real app.
- When the voice began is an estimate. In a trial in Claude's container with a synthetic voice, it was within 0.03 s of the true time, and one word that began softly took 0.38 s.

### How it was measured

`spikes/voice/loop.py` (the README says how to run it), in one conversation, at full speed and with the default settings.
