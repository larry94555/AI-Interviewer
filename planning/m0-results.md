# M0 results

What milestone M0 measured, against its exit criteria. The two feasibility gates are in [gates.md](gates.md). So far this file holds the harness exit (roadmap R23). The voice results (R24 to R25a) and the summary of the whole M0 exit (R27) are added by their own PRs.

## Harness exit

**Result (2026-12-27): fail, on one point.** The Mastery Score is good enough for six of the seven kinds of simulated candidate. For `evasive`, who mostly does not answer when unsure, it is about 11 points too high, and the target is at most 5. The confidence in each topic is calibrated over all candidates together, but not for each kind by itself.

No Milestone 6 PR starts until the method is revised and the harness passes, or Larry decides otherwise (R23). That decision is open: see [the choice](#the-choice-for-larry). R24 to R27 can go on.

| Exit criterion (HARNESS-0) | Target | Result |
|---|---|---|
| The Mastery Score is unbiased enough against M\* for every profile type | T-2: bias within 5 points either way, average error at most 8 | **Fail.** Pass for 6 of 7 profiles, fail for `evasive` |
| Each topic's confidence (P_t) is calibrated | T-3: within 10 points of how often it was right, in every band | **Pass over all profiles together**, 6 of 6 bands. Not for each profile by itself |

### How it was measured

`interviewer harness run` with its default settings: 500 interviews of up to 30 questions for each policy and profile, priors `v1`, calibration `v1`. Only the 150 held out interviews of each group count. The numbers are for `adaptive`, the policy that real interviews will use. It was run twice:

- **Seed 1**, the default. The priors and the calibration were fitted on its training interviews.
- **Seed 5**, not used before in any roadmap PR: other trees and other candidates.

Both ran in Claude's cloud container, not on Larry's laptop. The SHA-256 of `results.jsonl` starts with `b29912231b1c` for seed 1 and `2ca68f94ea8a` for seed 5.

### Mastery Score against M\*

M\* is the Mastery Score if every claim of the topics that were reached had a grade. Bias is the average difference (above 0 means the score is too high), error the average distance.

| Profile | Bias, seed 1 | Bias, seed 5 | Error, seed 1 | Error, seed 5 | T-2 |
|---|---|---|---|---|---|
| `core_only` | -0.85 | -1.07 | 1.97 | 2.05 | Pass |
| `one_branch_deep` | +0.24 | +0.57 | 1.83 | 1.79 | Pass |
| `details_without_core` | +0.13 | +0.38 | 1.17 | 1.08 | Pass |
| `uniform_partial` | -0.16 | -0.15 | 2.23 | 2.37 | Pass |
| `misconception_prone` | -1.06 | -1.07 | 3.04 | 2.78 | Pass |
| `evasive` | **+11.34** | **+10.69** | **11.79** | **10.92** | **Fail** |
| `random` | +0.11 | -0.02 | 2.33 | 2.34 | Pass |

The baseline policy `goal_default` gives the same picture: `evasive` misses with a bias of +14.00 and +13.58, and every other profile passes.

### Confidence in each topic

Over all profiles together, every band is on target with both seeds. The largest difference is 5.3 points, and the average gap 1.2.

| Stated, seed 1 | Right, seed 1 | Stated, seed 5 | Right, seed 5 |
|---|---|---|---|
| 43.6% | 38.3% | 43.6% | 48.6% |
| 59.5% | 61.2% | 59.5% | 61.7% |
| 62.8% | 62.0% | 62.7% | 64.1% |
| 77.7% | 73.3% | 77.8% | 78.7% |
| 84.7% | 83.1% | 84.3% | 84.6% |
| 94.6% | 94.7% | 94.5% | 94.5% |

For one kind of candidate the stated confidence can be well off, because the grades alone do not tell the kinds apart (R21). These are the bands of at least 100 topics that miss by more than 10 points:

| Profile | Seed | Stated | Right |
|---|---|---|---|
| `core_only` | 1 | 59.5% | 77.8% |
| `core_only` | 5 | 59.5% | 77.0% |
| `uniform_partial` | 5 | 94.6% | 84.4% |
| `misconception_prone` | 1 | 94.4% | 80.1% |
| `evasive` | 1 | 59.5% | 28.7% |
| `evasive` | 1 | 62.8% | 38.6% |
| `evasive` | 5 | 59.5% | 36.1% |
| `evasive` | 5 | 62.6% | 31.7% |
| `random` | 1 | 59.5% | 42.1% |

HARNESS-0 and T-3 do not say whether the bands are judged together or per profile. Together is the reading used here, because a real interview does not know which kind of candidate it has. The large misses of `evasive` have the same cause as its bias.

### Why `evasive` misses

A question that gets no usable answer is graded Not answered and left out of the score (SCORE-4), as [Goal.md](Goal.md) asks. `evasive` answers whenever it knows the claim and skips 70% of the others, so what is left out is mostly what it does not know. On average it skips 15 of 29 questions and gets a Mastery Score of 48.8, where M\* is 37.4 (seed 1).

- **It takes a lot of skipping.** With the same candidate skipping fewer of the claims it is unsure of, the bias is +0.9 and +0.4 (seeds 1 and 5) for 10%, +3.1 and +3.4 for 30%, +4.2 and +5.0 for 40%, and +6.1 and +6.2 for 50%. The target is missed once more than about 3 questions in 10 are skipped.
- **Skipping that has nothing to do with knowledge does no harm.** If 1 or 2 in 10 of all answers of `uniform_partial` are unusable, such as unclear ones, the bias stays within 0.5.
- **"I don't know" is not skipping.** It is graded Not met. Only silence, an answer beside the point or one too unclear to grade after a follow up counts as Not answered.

### The choice for Larry

**Open.** What should a Not answered claim count for? Each rule below was tried end to end on the same trees and candidates, held out interviews only, with the rest of the method unchanged. Bias in points, seed 1 / seed 5:

| Rule for Not answered | `evasive` | `uniform_partial`, 1 in 10 answers unusable | `core_only`, 1 in 10 answers unusable |
|---|---|---|---|
| Left out (now) | +11.3 / +10.7 | -0.2 / +0.0 | -0.6 / -0.5 |
| Counts as Not met | -14.3 / -13.9 | -4.1 / -3.7 | -7.9 / -8.6 |
| Counts as Partially met | +5.4 / +5.6 | +0.0 / -0.2 | -4.0 / -4.6 |
| Up to 3 left out, the rest Not met | -10.6 / -10.6 | -0.9 / -0.7 | -1.8 / -2.3 |

No rule meets the target for `evasive`. Counting skipped questions as wrong only turns a score that is too high into one that is too low, and it takes points from people who gave an unclear answer to something they know.

**Recommended: keep the rule and add a warning.** When many questions were skipped, the report also shows the Mastery Score with the skipped ones counted as Not met. For `evasive` that is 23.5 beside 48.8 on average (seed 1), and M\* was between the two in 94% (seed 1) and 97% (seed 5) of its interviews. This would extend the evasion flag already planned in R47 (GRADE-8). `evasive` would still miss T-2, so choosing this also means accepting that miss.

These comparisons come from a one-off script outside the app, because no rule changes before Larry decides.

### What these results do not show

- The candidates are made up, and the priors and the calibration were fitted on the same seven kinds. Real people can be harder to score.
- The simulated grader is wrong 1 time in 10. That is an assumption until R55 measures it.
- The simulator has no candidate who skips only a few questions. The numbers above for those come from the one-off script.
