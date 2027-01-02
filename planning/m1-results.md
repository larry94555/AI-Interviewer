# M1 results

What milestone M1, the typed interview, shows against its exit criteria in [proposal.md](proposal.md) section 10 (roadmap R56). M0 is in [m0-results.md](m0-results.md).

## M1 exit

**Result: not passed yet.** Milestone 11 closes with these gaps, as Larry decided on 2027-01-01. Measured with the real Claude, on Larry's laptop: the models of the roles, and one Tier 1 interview. The typed interview by Larry is R69a in the [roadmap](roadmap.md), on a topic that he wants to learn, and its six criteria stay open until then.

| Exit item | Target | Measured | Result |
|---|---|---|---|
| A typed 30 minute interview on content that the app reads gives both scores | Not provisional | Not yet | **Open**, R69a |
| It gives a transcript, a report and the audit files | All there | Not yet | **Open**, R69a |
| The scores follow from the grades (`interviewer audit verify`) | Identical | Not yet | **Open**, R69a |
| The two formulas give the reported scores in a spreadsheet, from the audit files (T-5) | The same | Not yet | **Open**, R69a |
| Answers in 30 minutes, the exchanges of T-15 | 25 to 40 | Not yet | **Open**, R69a |
| Results after the interview (T-17) | At most 3 minutes | Not yet | **Open**, R69a |
| Tier 1: Mastery Score against M\* (T-2) | Bias within 5 points, average error at most 8, for every profile | One interview, not fully checked: bias +4.46, error 4.46. Covered: 0 of 7 profiles | **Gap:** not judged, R72b |
| Tier 1: confidence in each topic (T-3) | Within 10 points in every band, over all profiles together | No topics in any band | **Gap:** not judged, R72b |
| Each checked role has a model that is good enough in the role check (MODEL-4) | 90% right grades, or 75% usable answers for the topic modeler | `grader` 90.0%, `interviewer` 90.0%, `topic_modeler` 69.2% | **Gap:** not met for the topic modeler, R72c |

## Models of the roles

From `interviewer harness models` (R55b). A model that falls short loses its place as the default only if the check chose another one. **Not settled** is a gap, not a confirmed default.

Larry's runs of 2027-01-01, on this project's own code (23 parts, 20 topics, 268 claims), with 30 answers to grade, all usable:

| Role | Model | Good | Asked again | Calls | Input tokens | From cache | Output | Result |
|---|---|---|---|---|---|---|---|---|
| `interviewer` | `claude-haiku-5-5` (default) | 27 of 30 (90.0%) | 0 | 30 | 41,952 | 204,172 | 12,637 | **Chosen** |
| | `claude-sonnet-5-6` | 27 of 30 (90.0%) | 0 | 30 | 38,650 | 185,552 | 8,901 | |
| `grader` | `claude-sonnet-5-6` (default) | 27 of 30 (90.0%) | 0 | 30 | 24,151 | 150,466 | 6,191 | **Chosen** |
| | `claude-opus-5-6` | 26 of 30 (86.7%) | 0 | 30 | 23,327 | 147,020 | 5,310 | |
| `topic_modeler` | `claude-sonnet-5-6` (default) | 9 of 13 (69.2%) | 4 | 30 | 408,410 | 632,060 | 49,677 | **Not settled** |
| | `claude-opus-5-6` | 8 of 12 (66.7%) | 4 | 20 | 344,548 | 404,654 | 48,678 | |

- **No default changes.**
- **The interviewer and the grader are just good enough at grading**, at exactly the 90% that is needed. The check does not judge how good the interviewer's questions are; the Tier 1 interview below found 5 unfair ones of 25. With 30 answers, one more wrong grade would have been too few, so this is no proof that they stay above 90%.
- **Gap: the topic modeler.** Neither model reached 75% usable answers, and the stronger one was no better. Both did finish a topic tree that passes the shape checks, because an unusable answer is asked for again, which costs calls and time. Whether its topics and claims are right was not checked. `claude-sonnet-5-6` stays as the default without being confirmed, until R72c.

This came first: with another model, the interviews below would have to be held again. `chunk_summarizer` and `tier1_answerer` are not checked, as planned.

## The typed interview

From `interviewer measure interview`, run after the interview. T-15 counts what the person answered, also to a follow up; silences are shown beside it and do not count. It is only judged for an interview that was set to 30 minutes and ended because they were over. T-17 is the time from the end of the interview until the app had made all results by itself; a retry that the user asked for is no measurement.

The command also adds up the audit files itself. That is only a cross check of their numbers: T-5 is judged by the two formulas in a real spreadsheet, whose results are recorded here.

Not measured yet.

## Tier 1 interviews

From `interviewer harness interview`, with Claude as a candidate whose knowledge is known. Only fully checked interviews count. T-2 needs every one of the 7 profiles, on a topic tree of at most 60 topics, and T-3 at least 100 topics in each band. One interview takes several hundred calls, so with a single one both targets stay **open**: it is a first look and never a pass. What is recorded here is the bias and the error, how many profiles and interviews they cover, the size of the tree, and the bands with their number of topics. The Tier 0 harness covers all 7 profiles with 150 interviews each, but with a simulated grader ([m0-results.md](m0-results.md#mastery-score-against-m)).

Larry's run of 2027-01-01, on this project's own code (20 topics, 268 claims), with the profile `uniform_partial`, seed 1, and the default models. The whole path worked with the real Claude: interviewer, policy, final grading, scoring gate and the comparison.

| | Result |
|---|---|
| Claims asked | 25, in 7 of the 20 topics |
| Mastery Score | 50.00 |
| M\*, if every claim of the topics reached had been asked | 45.54 |
| True mastery, over all topics | 51.46 |
| Accuracy Score | 70.75 |
| Bias and error against M\* | +4.46 and 4.46 |
| Covered for the targets | 0 of 7 profiles, 0 fully checked interviews, no topics in the bands of T-3 |

**Gap: T-2 and T-3 are not judged.** The bias and the error of this interview are inside the limits of T-2, but it is one interview with one profile, and it was not fully checked, so it is no evidence:

- **7 of the 25 answers did not pass the check** in 3 tries, but were given all the same. In each, Claude should have been partly correct, and mostly gave a fully correct answer.
- **5 of the 25 claims had a question that was not fair**: it gave the answer away or did not test the claim. One of them is also among the 7.
- **1 claim that was not asked** has the right grade in place of the grader's, because no answer to it passed the check.
- The leak check named 4 claims that the interviewer had given away.

With this many, hardly any interview would be fully checked. So, once the topic modeler is settled (R72c), R72a makes the candidate's partly correct answers and the interviewer's questions better, and R72b then runs more interviews for T-2 and T-3, all before the comparisons of Milestone 14.

**The grader in this run:** for the other 53 claims of the topics reached, 52 answers passed the check, and the grader was right about 45 of them (86.5%). All 7 mistakes were about partly correct answers: 4 were graded Met and 3 Not met. That is a little under the 90% of the model check above, which was met exactly.
