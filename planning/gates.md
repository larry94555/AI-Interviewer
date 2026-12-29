# Feasibility gates

This file records the two feasibility gates from [features.md](features.md) section 1: may the app run on Larry's own Claude plan (Gate 1, GATE-1), and does a full interview fit that plan (Gate 2, GATE-2). It also records what happens if a gate fails (GATE-3).

Gate 1 was read for roadmap R1. Gate 2 is measured with the command from roadmap R7, and its result is recorded here.

## Gate 1: permitted use

**Result (2026-12-14): passed, with the conditions below.** Nothing in the terms read on this date clearly rules out the app. Building continues.

No question was sent to Anthropic. The app is for Larry alone, on his own laptop and his own plan, so a dated reading of the terms is enough (decision row R1 in [roadmap.md](roadmap.md)). The reading is re-checked before each release (GATE-1).

### What the app does, for this reading

- A personal tool that Larry runs on his own Windows laptop. Nobody else uses it, and it is not sold, hosted or offered to anyone.
- It calls Claude through the Claude Agent SDK, which runs the Claude Code binary as published.
- It signs in with Larry's own Claude Max plan through Claude Code's own sign-in flow. It never asks for, reads or stores Claude.ai credentials or tokens, and it has no API key path (decision row R1, GATE-3).
- Its usage is one person's interviews, kept small by the model gate and usage caps (MODEL-10 to MODEL-12).

### Terms read

All read on 2026-12-14.

| Source | What it says that matters here |
|---|---|
| [Claude Code: Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance), Usage policy | Claude Code is under the Consumer Terms for Free, Pro, Max and Ultra users. "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK." |
| Same page, Authentication and credential use | OAuth sign-in is "intended exclusively for purchasers of Claude Free, Pro, Max, Ultra, Team, and Enterprise subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications." Developers building products or services, including with the Agent SDK, "should use API key authentication". Anthropic "does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users", and developers "may not collect, store, or intermediate Claude.ai credentials or session tokens". It "does not ... prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription". |
| [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview) | "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK." Use of the SDK is governed by the Commercial Terms, "including when you use it to power products and services that you make available to your own customers and end users". |
| [Claude Code: Authentication](https://code.claude.com/docs/en/authentication) | Pro, Max and Ultra users sign in with their claude.ai account. Agent SDK sign-ins are listed among the login paths. `claude setup-token` makes a token "for CI pipelines, scripts, or other environments where interactive browser login isn't available" that "authenticates with your Claude subscription". |
| [Consumer Terms of Service](https://www.anthropic.com/legal/consumer-terms), effective 8 October 2025 | Section 3 forbids accessing the Services "through automated or non-human means" except "via an Anthropic API Key or where we otherwise explicitly permit it", and forbids developing products or services that compete with Anthropic's. The terms cover products "for individuals". |
| [Usage Policy](https://www.anthropic.com/legal/aup) | Applies to all use. An app that interviews its own user about content he chose raises nothing under it. |

### Reading

1. **Automated access is explicitly permitted for this path.** The Consumer Terms allow automated access "where we otherwise explicitly permit it". Anthropic's own documentation names the Agent SDK as a use that subscription limits cover ("ordinary, individual usage of Claude Code and the Agent SDK") and documents subscription sign-in for the SDK and for scripts.
2. **The prohibited cases are about other people's credentials.** The restrictions are on third-party developers who offer Claude.ai login to *their users*, route requests through plan credentials *on behalf of their users*, or collect, store or intermediate credentials. Here the developer and the only user are the same person, using his own plan, signed in through Anthropic's own flow, and the app never touches the credentials.
3. **Not a product for others.** The API key guidance is for developers "building products or services", and the Commercial Terms point covers SDK use to power products made available to customers. This app is not made available to anyone. It does not compete with Anthropic's services.
4. **Ordinary, individual usage.** One person running his own interviews is individual use. The caps (MODEL-12) and the capacity measurement (Gate 2, R7) keep it within what the plan advertises.

**Gray area, stated plainly.** The Agent SDK note and the authentication section are written for developers, and a strict reading could say any app built on the SDK should use an API key. The reading above rests on the same pages explicitly naming the Agent SDK as ordinary individual subscription use, and on every prohibition being framed around other people's credentials or products. Larry has decided never to use an API key (decision row R1), so if Anthropic ever says this use is not allowed, the app follows the failure path below rather than switching to a key.

### Conditions that keep this reading true

These hold for as long as the app runs on the subscription. A change that breaks one needs a new Gate 1 reading and Larry's decision first.

- Larry is the only user. The app is not shared, hosted, sold or offered to anyone else.
- Sign-in is only through Claude Code's own flow (the unmodified Claude Code binary that the Agent SDK runs). The app never reads, stores, copies or forwards Claude.ai credentials or tokens.
- No API key path, and no other person's plan.
- Usage stays within the model gate and caps (MODEL-10 to MODEL-12).
- The app's name and screens do not present it as an Anthropic product (Agent SDK branding guidelines).

### When to read the terms again

- Before each release (GATE-1).
- When any condition above would change.
- If Anthropic contacts Larry about this use, or a plan limit or sign-in starts refusing the app.

## Gate failure path

From GATE-3 and decision row R1 in [roadmap.md](roadmap.md):

1. **If Gate 2 fails** (a topic build plus a full interview does not fit the plan), shrink usage first: cheaper models, fewer grader runs, smaller contexts and tighter caps (MODEL-10, MODEL-12).
2. **If that is not enough, or Gate 1 fails** (the terms clearly rule this use out), building past M0 stops and Larry decides: stop, or change his plan.
3. **Never an API key.**

## Gate 2: plan capacity

**Result (2026-12-25): passed, as a preliminary measurement.** A topic build plus a full interview fits Larry's Max plan (T-19). The plan answered all 173 calls in 8.9 minutes. Right after the run both meters stood at 3%, which is about 6% at normal limits (see the report).

### How it is measured

`interviewer spike capacity <repo>` makes the Claude calls of one topic build and one full interview, through the model gate and the caps. The prompts have the size and shape planned for the real ones, which are built later.

| Phase | Role | Calls | What is sent |
|---|---|---|---|
| Summaries | `chunk_summarizer` | 1 for each part of 40,000 characters, at most 25 parts (about 20,000 lines, the size in T-16) | The part. 3 sessions side by side. |
| Topic tree | `topic_modeler` | 1 for the tree, then 1 for each main topic (3 to 8) | All summaries, then each topic to write its pools of claims for |
| Interview | `interviewer` | 35, in one session | The last answer, the claim to test next and 4,000 characters of the content (the real turn can hold more, see below) |
| Final grading | `grader` | 105: 35 answers, k = 3 | The claim, question, answer and 4,000 characters of the content. 3 sessions side by side, one for each run. |

The person's answers are put together from the claims, so no calls are made to play the person.

**Not included**, because they were not built yet: lookups in other files during the summaries (R30a: up to 15 calls for a part instead of 1; at a cap, up to 3 more calls in each run can start if Claude asks for a tool that does not exist), retries, speculative questions (ASK-7) and the voice path. **Changed since (R38):** a real interviewer turn holds the lines of the claim that was asked and of a claim for each grade that leads to another one, up to 4,000 characters each. So its limit is 20,000 characters of the content, not 4,000, and with one session the earlier turns stay in the conversation. The usual claim leads to a few lines, but this is not measured. GATE-2 is measured again with the real parts before release.

### When it passes

- The run finishes, so the plan answered every call, **and**
- the plan's five hour meter rises by less than 100 points from start to end, so that a topic build plus one interview fits in one five hour window.

The rise of the weekly meter shows how many such runs fit in a week. That is recorded too, but it does not decide the gate. The meter covers everything done on the plan, so nothing else should use Claude during the run, and the run should not cross the time at which the five hour meter resets. If the gate fails, the path above applies.

### Report

| Meter | Before | After |
|---|---|---|
| Five hour | not noted | 3%, 19 minutes into the window |
| Weekly (all models) | not noted | 3%, on day 5 of 7 |

The readings before the run were not saved, so 3% is the most the run can have used, not its exact share:

- **The weekly meter** covers everything Larry did on the plan that week, this run included. So the run used at most 3% of a week.
- **The five hour meter** shows the same 3%, if the whole run fell in the window that was open at the reading. That is likely, as the run took 8.9 minutes, but its start time was not noted. The gate does not depend on it: usage credits were off, so the plan would have refused calls at a full meter, and it refused none.
- **Double usage was on.** Until 2027-01-03 usage counts half toward both meters ([Anthropic's terms](https://support.claude.com/en/articles/19096155-holiday-2026-usage-promotion)). At normal limits the figures are about 6%, or roughly 15 such runs in a week or in one window. An interview on content that already has its topic tree uses less.

Run by Larry on his Windows laptop, 2026-12-25, on his `ImageSkinForLLM` repository. It is larger than the measurement needs, so only the first 25 of its 118 parts were used: 16,531 lines.

| Phase | Model | Calls | Minutes | Input tokens | Cache write | Cache read | Output |
|---|---|---|---|---|---|---|---|
| Summaries | claude-haiku-5-5 | 25 | 2.5 | 50 | 407,616 | 0 | 94,115 |
| Topic tree | claude-sonnet-5-6 | 8 | 4.2 | 28 | 106,898 | 314,148 | 49,194 |
| Interview | claude-haiku-5-5 | 35 | 1.1 | 138 | 70,657 | 1,184,236 | 10,832 |
| Final grading | claude-sonnet-5-6 | 105 | 1.1 | 414 | 209,886 | 3,497,255 | 19,918 |
| Total | | 173 | 8.9 | 630 | 795,057 | 4,995,639 | 174,059 |

- Topic build: 6.7 minutes for 16,531 lines. T-16 asks for 10 or less for 20,000 lines, and is checked with the real topic builder.
- Final grading: 1.1 minutes, within the 3 of T-17. The scoring gate and the audit files, which T-17 also covers, are not built yet.
- The interview's 1.1 minutes are Claude's time only: nobody spoke or listened.
