# Planning: how to plan a project from goal to first PR

This file describes the planning process used in this repository, so that a future project can follow it from an empty repository to its first code PR. It covers the five planning documents in `planning/`: what each is for, how each is made, and the rules that govern it. The rules are written as they stand in this project. A new project starts from them and changes them only when its owner decides to.

| File | Purpose | Written by | Changes after it is merged? |
|---|---|---|---|
| [pr_policy.md](pr_policy.md) | The rules every PR must meet, and the **project profile** (who the owner, assistant and reviewer are, where things run, the check command) | Copied in at the start, profile filled in with the owner | Only when the owner changes a rule or the profile |
| [Goal.md](Goal.md) | What the project is trying to do, in the owner's terms | The owner with the assistant | Only when the owner changes the goal |
| [proposal.md](proposal.md) | The researched, recommended way to meet the goal, as a set of features and milestones | The assistant, reviewed by the reviewer and the owner | No. Frozen at merge; only a dated supersession note may be added (section 4.4) |
| [features.md](features.md) | The inventory of features. Starts as an exact match of the proposal, then lives | The assistant | Yes. The living list of what will be built |
| [roadmap.md](roadmap.md) | Every PR needed to build `features.md`, in build order, grouped into milestones, with progress | The assistant | Yes. Updated by every PR |

The goal file is named `Goal.md`, with a capital G, and links between the documents use that name.

## 1. The order of work

Each step ends with its own merged PR, so that the next step builds on a reviewed document. A document is not started until the one before it is merged, because each is derived from the one before.

| Step | Document | Made as in |
|---|---|---|
| 1 | Copy `planning.md` and `pr_policy.md` in, fill in the project profile with the owner, and write the goal with the owner. One planning PR, so the PR policy applies from the first PR. | Section 3, and the profile in `pr_policy.md` |
| 2 | Research and write the proposal; revise it through review and the owner's answers | Section 4 |
| 3 | Turn the proposal into the feature inventory | Section 5 |
| 4 | Turn the features into the roadmap of PRs | Section 6 |
| 5 | Build: one PR per roadmap item, in roadmap order | `pr_policy.md` |

Changes can still flow back. A feature change updates `features.md` and `roadmap.md` together. A change to the goal is made in `Goal.md`, and a change to a rule in `pr_policy.md`; each is recorded in its own document, and any downstream document it affects (features, roadmap) is updated in the same PR. A goal or policy change does not need a matching feature change unless it actually changes a feature.

## 2. Roles and decisions

The roles, the GitHub rules (labels on every post, never resolving, only the owner merging), branches, sizes, proof and the PR template are in [pr_policy.md](pr_policy.md), which is the single authority for them. This section adds only the rules for decisions across the planning documents.

- **Who decides.** The owner makes product decisions: what the owner sees or does, what the app measures, or what it costs. Technical choices are delegated to the assistant and made in the PR that needs them, except where a choice changes a constraint, a cost, security or privacy, compatibility, or needs an irreversible action ([pr_policy.md](pr_policy.md) section 6).
- **How to ask.** One decision at a time, with a recommendation. Never mark a question settled on the owner's behalf; write a recommendation and wait.
- **How to record.** A decision is recorded first in `features.md` (the affected rows and a change log line), then in the roadmap's decisions table: **one decision per row, and every row starts with "Decided"**, then the date and who decided, what was picked, and what was rejected and why. Undecided questions do not go in the table.
- **Plain language.** The documents are written to be read by the owner without the conversation they came from: short sentences, tables where items are compared, and the owner's own words for the owner's ideas.

## 3. Goal.md

### 3.1 Purpose

`Goal.md` says what the project is trying to do and why, in terms the owner recognizes as their own. Every later document answers to it: the proposal explains how to meet it, `features.md` maps every requirement in it to the features that deliver it, and the finished app is judged against it.

### 3.2 How it is made

It is written **in collaboration with the owner**, as a conversation:

1. The owner describes the idea, the motivation and any hard constraints.
2. The assistant drafts the goal and asks clarifying questions about anything that is ambiguous, contradictory or missing (for example, how a score should behave at its extremes, or what counts as out of scope).
3. The owner answers, and the assistant revises. This repeats until the owner agrees the file says what they mean.
4. The assistant records anything the goal cannot settle yet as **feasibility notes and open questions** for the proposal to answer, rather than inventing answers.

### 3.3 What it contains

The sections used here, which a new project can reuse:

- **Why this project exists**: the motivation, and the first and longer term deliverables.
- **What the application does**: the interaction, the inputs, and how the core judgment is made.
- **Defaults as a baseline**: the owner's own default methods, stated precisely (with worked examples where numbers are involved), so the proposal can compare better ideas against them.
- **Outputs**: what the app produces (here the two scores, the transcript, the audit).
- **Non-functional requirements**: responsiveness, time, determinism, auditability.
- **Constraints**: where it runs, what it may use and what it may cost.
- **Out of scope for now.**
- **Feasibility notes and open questions** for the proposal.

### 3.4 Rules

- It is the **owner's** document. The assistant writes it down but adds no design of its own; designs go in the proposal.
- It changes only when the owner changes the goal, recorded in the PR that changes it, with any affected features and roadmap entries updated in the same PR. A decision that only changes how the goal is met goes in `features.md` and the roadmap, not here.
- Defaults in the goal are **baselines**: the proposal may recommend something better, but must say where it departs from the goal (section 4.3).
- Requirements are stated so they can be checked: each one later appears in the Goal coverage table of `features.md`.

## 4. proposal.md

### 4.1 Purpose

`proposal.md` is the **state of the art analysis** the goal asks for: the recommended way to build the project, how complex it is, how well it will meet the goal, where it will fall short, and what has to be settled first. It proposes the set of features and the milestones that will support `Goal.md`.

### 4.2 How it is made

1. **Research.** The assistant searches for current work (products, papers, vendor documentation and terms), because the facts change and training data goes stale. Every claim from a source is cited inline (`[S1]`), with the source list at the end.
2. **Draft.** The proposal answers each open question in the goal and recommends one approach per area, each with its reasons.
3. **Review and revise.** The reviewer reviews the PR. The owner answers the open issues one at a time. Each round is a new **revision**, and the opening paragraph lists what each revision changed.
4. **Merge.** Once merged, the proposal is frozen: later changes go in `features.md` (section 4.4).

### 4.3 What it contains

The sections used here:

1. **Summary**: whether the goal is achievable, the recommendations one paragraph each, and the complexity.
2. **What has been achieved elsewhere**: a table of comparable systems, what each shows and does not show, and the takeaways.
3. **Feasibility findings**: the risky questions (here subscription use, voice on the owner's laptop, content formats, large content), with **feasibility gates** to check first when a question can't be settled on paper.
4. **High level design**: the components, why the work is split that way, technology choices, and the non-functional design.
5. **Detailed design** of the core method (here interview and scoring).
6. **Calibration and evaluation plan**: how the app will be shown to work.
7. **Quality and performance expectations**: targets, how well the design meets the goal, where it will not, and a **Deviations from Goal.md** table.
8. **Open issues to settle**, each with a recommendation.
9. **Risks.**
10. **Plan and complexity**: milestones with scope, exit criteria and rough effort. These become the `M` column of `features.md`.

### 4.4 Rules

- Every departure from the goal is listed in the deviations table, with a recommendation; the owner decides.
- Facts that could have changed are researched, not taken from memory, and cited.
- Numbers that are guesses are marked *estimate* and are measured early (here in milestone M0).
- The proposal is **frozen at merge**. It is the record of what was recommended and why, and is never rewritten to match later decisions.
- When a later decision replaces part of it, a short, dated **supersession note** may be added at the top of the affected section, naming what is superseded and pointing to `features.md`, where the replacement is recorded. That note is the only edit allowed.

## 5. features.md

### 5.1 Purpose

`features.md` is the **inventory of everything that will be built**. It starts as an exact match of the merged proposal and then becomes the **living document**: when the owner adds, changes or drops a feature, or a feature is finished, it changes here. If every feature in it is done and its acceptance targets are met, the app should satisfy `Goal.md`.

### 5.2 How it is made

1. Walk the proposal section by section and list every feature it recommends, one row each, grouped into numbered sections by area (here gates and spikes, platform and model access, ingest, topic modeler, interview flow, and so on).
2. Give each feature a stable ID, its milestone and the proposal section it comes from.
3. Copy the proposal's quality and performance targets into an **acceptance targets** table.
4. Build the **Goal coverage** table: each requirement in `Goal.md` and the features that deliver it. A requirement with no feature is a gap to fix before merging.
5. List what is deliberately **not planned for now**, so the scope is explicit.
6. Start the change log with "Created from proposal.md revision N".

### 5.3 Structure

- An introduction saying it started from the proposal and is the living list.
- **How to read and update this list**: the rules in 5.4.
- Feature sections, each a table with columns **ID | Feature | M | Ref | Status**.
- **Acceptance targets** (`T-1`, `T-2`, …): measure and target.
- **Goal coverage**: goal requirement and features.
- **Not planned for now.**
- **Change log**: date and change, newest first.

### 5.4 Rules

- **IDs are stable.** An ID is an area prefix and a number (`SCORE-6`, `MODEL-11`). Never reuse or renumber an ID. A dropped feature keeps its row with status Dropped.
- **M** is the proposal's milestone (here M0 to M5). **Ref** is the proposal section, or the owner and date for a feature the owner added later.
- **Status** is one of: Planned, In progress, Done, Changed, Dropped (the row says why), Conditional (built only if the stated condition holds).
- **Changed** records history, not progress: it means "Planned, as changed", and the row says how, who decided and when, for example "Changed (Larry, 2026-12-14): ...". A changed feature then moves to In progress and Done like any other, keeping its change note.
- **In progress** once a PR for it has merged. **Done** only when all the roadmap work it needs is merged and the acceptance targets that apply to it pass; while a measurement is still pending, the feature stays In progress.
- Status changes are made in the same PR as the work, like roadmap counts: on the PR branch they show the state **once that PR merges**, and they become actual only on merge. An open PR changes nothing on `main`.
- Every active feature (not Dropped, not Conditional, not deferred by the owner) must map to planned roadmap PRs. Only Conditional or owner-deferred features may sit under the roadmap's Optional, not counted.
- **Every change gets a line in the change log**, with the date and what changed. A change that affects many rows lists the IDs.
- A feature change and the roadmap change that follows from it go in the **same PR**.
- Moving something from "Not planned for now" into the list is a feature change and goes in the change log.
- The proposal is never edited to match, apart from a supersession note (section 4.4); `features.md` records how the plan moved on from it.

## 6. roadmap.md

These rules follow the owner's Roadmap Setup Instructions, with this project's adaptations: features are referred to by their stable IDs (`SCORE-6`) instead of item numbers, the project profile in `pr_policy.md` sets the CI policy and check command (here no CI and `scripts\check.bat`), and decisions are recorded as "Decided" rows.

### 6.1 Purpose

| File | Answers | Changes when |
|---|---|---|
| `features.md` | **What** the finished product does, as features with stable IDs. | The owner adds, changes or drops a feature, or a decision settles an open question. |
| `roadmap.md` | **How and in what order** it is built: every PR needed, grouped into milestones, with progress counts. | A PR is planned, split, moved, started or finished. |

- Both live in `planning/`.
- A decision is recorded in `features.md` first, then the roadmap is planned from it.
- A PR never builds something `features.md` doesn't describe. If the roadmap needs something that isn't there, add it to `features.md` first (with who asked and the date). Groundwork every feature needs (skeleton, configuration, logging) and bug fixes may have no feature ID, but never add scope the owner hasn't approved.
- Roadmap entries refer to features by their stable IDs, which never change once given (section 5.4).

### 6.2 First-time setup: turning features.md into a roadmap

Do this as one planning-only PR. Open its description with: "Planning only: roadmap.md (and features.md if changed), no code."

**Step 1: Read features.md and list the work.**

- Read every feature. For each one, write down the pieces of work needed to build it: data and server pieces, the screens that use them, setup and tooling, tests that need fakes.
- Add the groundwork no feature names but every feature needs: the project skeleton (build, test, lint, format, type check, and the check command from the project profile), configuration, and logging.
- Note every open question and the first piece of work that needs its answer. Technical questions are answered in that PR. Only product questions go to the owner, one at a time.

**Step 2: Cut the work into PRs.**

- Each PR does **one job** and is planned **Simple or Medium**, using the size table in [pr_policy.md](pr_policy.md) section 3. Large and Very large are never planned.
- A server piece and the screen that uses it are separate PRs when together they would pass Medium.
- Each PR must leave something new that a person can see working (a command, a screen, a log line, a test result). That becomes its proof.
- A feature that needs several PRs is split across them, marked "(part 1)", "(part 2)" or "(partial)".

**Step 3: Group the PRs into milestones.**

- A milestone is a group of PRs that ends with something **demonstrable**. Name it for what a person can see working at the end.
- Order the milestones so the riskiest or most important thing is proven as early as possible, then build outward (here the feasibility gates came first). Order PRs within a milestone by dependency.
- Aim for milestones of about 1 to 10 PRs.

**Step 4: Number the PRs.**

- Give each PR an id `R1`, `R2`, `R3`, … in build order. These are **not** GitHub PR numbers.
- On first creation the ids run in order through the file. Later additions use letters (section 6.5), so no existing id ever changes.
- Milestones are numbered `1`, `2`, `3`, … in build order.

**Step 5: Write the file** using the layout in section 6.3, in that order.

**Step 6: Set the initial counts.**

- Each milestone row: **Count** = its number of PRs; **Done** = `0 of n`; **% completed** = `0%`; **% of PRs** = Count ÷ Total × 100, one decimal.
- **Total row:** Count = the sum of all Counts; Done = `0 of Total`; % completed = `0%`; % of PRs = `100%`.
- **Sizes line:** count the PRs of each size, for example "Sizes: 31 Simple, 59 Medium, no Large or Very large."
- If roadmap work was already merged before the file existed, mark those entries done with their PR links and count them.
- Add every planning PR merged before the roadmap existed (the first planning PR, the proposal, the features) to **Other merged PRs**, so every merged PR is accounted for.

**Step 7: Check the arithmetic**, and say in the PR description that you checked:

- the number of `### R` entries equals the Total count;
- the Count column sums to the Total;
- the number of entries marked "Done in" equals the Total done;
- the % of PRs column sums to about 100% (rounding may leave it 0.1 off);
- every active `features.md` feature is covered by at least one entry, or is listed under Optional, not counted, with a reason. Dropped and not planned features are left out.

### 6.3 The layout of roadmap.md

**Sections, in order:**

1. **Title and a short intro.** The file lists every PR needed to build `features.md`, in build order. Explain the ordering in a sentence or two, and say that ids like R12 are not GitHub numbers and that items such as `SCORE-6` are feature IDs in `features.md`.
2. **Milestones table**, one row per milestone, in build order:

   ```
   | # | Milestone (what can be demonstrated) | PRs | Count | % completed | Done | % of PRs |
   |---|---|---|---|---|---|---|
   | 1 | **[Name](#milestone-1-name).** What a person can see working at the end of it. | R1 to R4 | 4 | 0% | 0 of 4 | 10.0% |
   | | **Total** | | **40** | **0%** | **0 of 40** | **100%** |
   ```

   - *Count* is the milestone's number of PRs. *Done* is "k of n". *% completed* is k ÷ n. *% of PRs* is the milestone's share of all PRs.
   - The Total row sums Count and Done; its % completed is the share of all PRs done.
   - Below the table, one line gives the sizes, that percentages are rounded to one decimal, and that a PR counts as done when it is merged into `main`.
3. **How sizes were judged.** The review time sizes and the changed lines yardstick, and which items are sized up because their logic is tricky.
4. **Assumptions and decisions needed.**
   - The stack, when paid services are used (here: automated tests never use the Claude subscription; checks run by the owner may, within the model gate and caps), and how testing works without them (fakes, fixtures, `manual` tests, and the check command from the project profile).
   - A decisions table with columns **Before | Decision**, where *Before* is the first PR that needs the decision. In this project it lists only decisions that change what the owner sees or does, **one decision per row, and every row starts with "Decided"**, the date and the owner, then what was picked and what was rejected and why. Technical details are decided in the PR that needs them and marked *(default)* in the entry. A decision is recorded in `features.md` too.
5. **One section per milestone**, headed `## Milestone N: Name`. Each opens with a sentence on why it exists and, if it was added or moved later, who asked and when. This project also gives each milestone a **Milestone test** that exercises its PRs together on the owner's laptop. Then one entry per PR (format below).
6. **Optional, not counted.** Work that would be nice but isn't needed for the product to be complete, and Conditional features with their condition. These are not in any count.
7. **Other merged PRs.** A table of every merged PR that isn't a roadmap item (planning documents, docs, small fixes), so every merged PR is accounted for somewhere:

   ```
   | PR | What it did |
   |---|---|
   | [#4](https://github.com/larry94555/ai-interviewer/pull/4) | Planning only: first `planning/roadmap.md` |
   ```

8. **About this plan.** The reasoning behind the order, and the numbering rules: ids are not GitHub numbers, later additions get letters, removed ids are never reused, and PRs are built in the order they appear in the file, not in id order.

**PR entry format:**

```
### R12. Short name (Medium) · items SCORE-6, SCORE-7 (part 1)
- What the PR does, in a few bullets. Choices made on the owner's behalf are marked *(default)*.
- Log lines: `area.event`, `area.other_event`.
- **Can show:** what a person can do or see to know it works (this becomes the PR's proof and manual test).
```

- The heading has the id, a short name, the size in brackets, and the `features.md` IDs it covers (`· item MODEL-2`, `· items SCORE-1, SCORE-2`, `· item INGEST-4 (part 1)`, `· item GATE-2 (partial)`). A bug fix adds `· Bug`. Groundwork with no feature may leave the items out.
- An entry the owner added later says so in its first bullet ("Added by Larry, 2026-12-14.").
- Once done, the heading gains ` · Done in [PR #N](https://github.com/larry94555/ai-interviewer/pull/N)` and the entry gains a **Built:** bullet:

```
### R12. Short name (Medium) · items SCORE-6, SCORE-7 (part 1) · Done in [PR #24](https://github.com/larry94555/ai-interviewer/pull/24)
- …
- **Can show:** …
- **Built:** what was actually built, and anything that differs from the plan and why.
```

### 6.4 Keeping the roadmap current

**Every PR that completes or advances a roadmap item updates the roadmap in the same PR:** mark the item done (with the PR number) or record its progress, and update the milestone and total counts.

- **Completed:** add ` · Done in [PR #N](link)` to the entry's heading and a **Built:** bullet. The PR number is known only after the PR is opened, so push one more commit right after opening it.
- **Advanced but not finished:** record the progress in the entry: what is done, what is left, and the PR that did it, for example "- **Progress:** part 1 done in [PR #30](link): the server side. Left: the settings screen."
- **Counts:** raise the milestone's Done and % completed, and the Total row's Done and % completed. A PR counts as done only when merged into `main`: the counts on a PR branch are the state once it merges, and become actual only then. A PR that only advances an item records Progress and does not raise Done.
- **Stacked PRs:** count only what is merged on `main` plus the PR's own item; never count an unmerged base PR as done. After the base merges, update the branch from `main` and recount.
- **Not a roadmap item:** add the PR to the Other merged PRs table.
- **Check the arithmetic** before pushing (the checks in Step 7), and say in the PR that it was checked.
- **Merges from main:** if a merge from `main` changes the counts, recount and say so in the PR, for example: "With #17 merged in, the milestone is 3 of 8 and the total 21 of 90 (23.3%)."
- **Description:** the PR description names the item ("Roadmap R12 (Milestone 3)") and gives the new counts.
- **Features:** a change to a feature goes in `features.md` in the same PR (section 5.4).

### 6.5 Adding, splitting or moving items

- **New item beside an existing one:** give it a letter (`R12a`, `R12b`; a later one beside R12a is `R12a2`), so no other id changes. Place it in the file where it will be built.
- **Too big:** split it into lettered PRs before any of it is opened. The 20 minute review limit is checked when each PR is written, not only by its size label.
- **Removed:** the id is never reused, and the numbering rules in About this plan say when and why it was removed.
- **Moved:** move the entry to where it will now be built, and say in the milestone's opening (or the intro) who asked and when. Update the intro's note on build order if it no longer runs in id order.
- **New milestone:** add a table row and a section in build order, with who asked and the date.
- **After any addition, removal or move:** update that milestone's PRs range and Count, the Total, the Sizes line, recompute **every** row's % of PRs, and recompute the affected milestones' % completed.
- A planning-only PR (roadmap or features changes, no code) says so at the top of its description: "Planning only: roadmap.md and features.md, no code."

### 6.6 Checklist

First-time setup:

- [ ] Every active `features.md` feature is covered by a roadmap entry, or listed under Optional, not counted
- [ ] Every PR is planned Simple or Medium, and does one job
- [ ] Every milestone ends with something demonstrable, with a Milestone test
- [ ] Ids R1, R2, … in build order; milestones 1, 2, … in build order
- [ ] All eight sections present, in order
- [ ] Initial counts set (Done 0 of n, 0%, % of PRs per milestone), Sizes line filled in
- [ ] Decisions table: one decision per row, each starting with "Decided"
- [ ] Arithmetic checked and stated in the PR
- [ ] PR description starts with "Planning only"

Every later PR:

- [ ] Entry heading has ` · Done in [PR #N](link)` and a **Built:** bullet, or its progress recorded
- [ ] Milestone and Total Done and % completed updated
- [ ] If items were added or moved: PRs range, Count, Total, Sizes line and every % of PRs recomputed
- [ ] Not a roadmap item: added to Other merged PRs
- [ ] Arithmetic checked and stated in the PR; recounted after any merge from main

## 7. pr_policy.md

[pr_policy.md](pr_policy.md) is the single authority for PR rules: roles, readiness and done, branches and stacking, size and scope, code quality, security and privacy, decisions, tests and proof, manual test steps, Action Required, roadmap updates, review on GitHub, the PR template and the checklist. Its **project profile** holds everything specific to a project (names, post prefixes, OS and shells, CI policy, check command, live service rules), so a new project changes the profile rather than the rules.

It is copied in at the start of a project (section 1, step 1), so it applies from the first PR. It changes only when the owner changes a rule or the profile, in a planning-only PR.

## 8. Starting a new project

1. Create `planning/` and copy in `planning.md` and `pr_policy.md`. Copy `CLAUDE.md` to the root of the repository too, and adapt it. Until a planning document has been created, the checks that need it (links to it, feature IDs, roadmap bookkeeping) don't apply ([pr_policy.md](pr_policy.md) section 12); the roadmap backfills the earlier planning PRs when it is created (section 6.2, Step 6). Go through the project profile with the owner and confirm or change each value.
2. **Goal.md**: work with the owner as in section 3 until they agree it says what they mean. Open steps 1 and 2 together as the first planning PR, and merge it.
3. **proposal.md**: research, draft, review and revise as in section 4. Merge it.
4. **features.md**: build the inventory from the merged proposal as in section 5, with the Goal coverage table complete. Merge it.
5. **roadmap.md**: build it from `features.md` as in section 6.2, with the arithmetic checked and the owner's decisions recorded. Merge it.
6. Start building at the first roadmap item, one PR at a time, each following `pr_policy.md`.
