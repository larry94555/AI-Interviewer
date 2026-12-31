# M1 results

What milestone M1, the typed interview, shows against its exit criteria in [proposal.md](proposal.md) section 10 (roadmap R56). M0 is in [m0-results.md](m0-results.md).

## M1 exit

**Result: open. Nothing on this page has been measured with the real Claude yet.** All parts are built and tested with scripted answers in place of Claude, which says nothing about how good or how fast the real models are. The figures come from Larry's runs on his laptop, and until then no criterion counts as passed.

| Exit item | Target | Measured | Result |
|---|---|---|---|
| A typed 30 minute interview on a repository gives both scores | Not provisional | Not yet | **Open** |
| It gives a transcript, a report and the audit files | All there | Not yet | **Open** |
| The scores follow from the grades (`interviewer audit verify`) | Identical | Not yet | **Open** |
| The two formulas give the reported scores in a spreadsheet, from the audit files (T-5) | The same | Not yet | **Open** |
| Answers in 30 minutes, the exchanges of T-15 | 25 to 40 | Not yet | **Open** |
| Results after the interview (T-17) | At most 3 minutes | Not yet | **Open** |
| Tier 1: Mastery Score against M\* (T-2) | Bias within 5 points, average error at most 8, for every profile | Not yet: 0 of 7 profiles, 0 interviews | **Open** |
| Tier 1: confidence in each topic (T-3) | Within 10 points in every band, over all profiles together | Not yet: no topics in any band | **Open** |
| Each checked role has a model that is good enough (MODEL-4) | 90% right grades, or 75% usable answers for the topic modeler | Not yet, for none of the 3 roles | **Open** |

## Models of the roles

From `interviewer harness models` (R55b). A model that falls short loses its place as the default only if the check chose another one. **Not settled** is a gap, not a confirmed default.

| Role | Default now | Checked against | Result |
|---|---|---|---|
| `grader` | `claude-sonnet-5-6` | `claude-opus-5-6` | **Open** |
| `interviewer` | `claude-haiku-5-5` | `claude-sonnet-5-6` | **Open** |
| `topic_modeler` | `claude-sonnet-5-6` | `claude-opus-5-6` | **Open** |

This comes first: with another model, the interviews below would have to be held again. `chunk_summarizer` and `tier1_answerer` are not checked, as planned.

## The typed interview

From `interviewer measure interview`, run after the interview. T-15 counts what the person answered, also to a follow up; silences are shown beside it and do not count. It is only judged for an interview that was set to 30 minutes and ended because they were over. T-17 is the time from the end of the interview until the app had made all results by itself; a retry that the user asked for is no measurement.

The command also adds up the audit files itself. That is only a cross check of their numbers: T-5 is judged by the two formulas in a real spreadsheet, whose results are recorded here.

Not measured yet.

## Tier 1 interviews

From `interviewer harness interview`, with Claude as a candidate whose knowledge is known. Only fully checked interviews count. T-2 needs every one of the 7 profiles, on a topic tree of at most 60 topics, and T-3 at least 100 topics in each band. One interview takes several hundred calls, so with a single one both targets stay **open**: it is a first look and never a pass. What is recorded here is the bias and the error, how many profiles and interviews they cover, the size of the tree, and the bands with their number of topics. The Tier 0 harness covers all 7 profiles with 150 interviews each, but with a simulated grader ([m0-results.md](m0-results.md#mastery-score-against-m)).

Not measured yet.
