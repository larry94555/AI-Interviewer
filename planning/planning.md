# Planning: how this project was planned, and how to plan the next one

This file describes the planning process used for the AI Interviewer, so that a future project can follow it from an empty repository to its first code PR. It covers the five planning documents in `planning/`, what each is for, how each is made, and the rules that govern each one **as they stand in this project**. A new project starts from these rules and changes them only when its owner decides to.

The documents are:

| File | Purpose | Written by | Changes after it is merged? |
|---|---|---|---|
| [Goal.md](Goal.md) | What the project is trying to do, in the owner's terms | The owner with the assistant | Only when the owner changes the goal |
| [proposal.md](proposal.md) | The researched, recommended way to meet the goal, as a set of features and milestones | The assistant, reviewed by the reviewer and the owner | No. Frozen once `features.md` exists |
| [features.md](features.md) | The inventory of features. Starts as an exact match of the proposal, then lives | The assistant | Yes. The living list of what will be built |
| [roadmap.md](roadmap.md) | Every PR needed to build `features.md`, in build order, grouped into milestones, with progress | The assistant | Yes. Updated by every PR |
| [pr_policy.md](pr_policy.md) | The rules every PR must meet | The assistant, from the owner's rules | Only when the owner changes a rule |

Note on names: the goal file is `Goal.md`, with a capital G. Links between the documents use that name.

## 1. The order of work

Each step ends with its own merged PR, so that the next step builds on a reviewed document. In this project:

| Step | Document | PR |
|---|---|---|
| 1 | Write the goal with the owner | #1 `planning/Goal.md` |
| 2 | Research and write the proposal; revise it through review and the owner's answers | #2 `planning/proposal.md` |
| 3 | Turn the proposal into the feature inventory | #3 `planning/features.md` |
| 4 | Turn the features into the roadmap of PRs; record the owner's decisions | #4 `planning/roadmap.md` |
| 5 | Write down the PR rules and this process | `planning/pr_policy.md` and `planning/planning.md` |
| 6 | Build: one PR per roadmap item, in roadmap order, each following `pr_policy.md` | |

A document is not started until the one before it is merged, because each is derived from the one before. Later decisions can still flow back: when the owner changes a feature, `features.md` and `roadmap.md` change together, and `Goal.md` changes only if the goal itself changed.

## 2. Roles and standing rules

| Role | In this project | Does |
|---|---|---|
| **Owner** | Larry | Sets the goal, makes every product decision, tests each milestone by hand, and is the **only one who merges**. |
| **Assistant** | Claude | Researches, writes the planning documents, code, tests and docs, opens the PRs, keeps `features.md` and `roadmap.md` current. |
| **Reviewer** | Codex | Reviews each PR, opens review comments, and resolves them once satisfied. |

These rules apply to every planning step and every PR:

- **Only the owner merges.** The assistant never merges.
- **Only the reviewer or the owner resolves.** The assistant never resolves a review thread, never closes an issue, and never marks an issue settled or resolved, in GitHub or in a planning document. Where it thinks a point is settled, it writes a recommendation and leaves the call to the reviewer or the owner.
- **Label every GitHub post.** Every comment, review and reply by the assistant starts with `[claude]`; the reviewer's start with `[codex]`.
- **Ask the owner only for decisions that change the product**: what the owner sees or does, what the app measures, or what it costs. Ask **one decision at a time**, with a recommendation. Technical choices (libraries, formats, internal settings, run counts) are made in the PR that needs them and explained there; they are never raised as decisions for the owner.
- **Record decisions one per row.** A decisions table holds one decision per row, and every row starts with "**Decided**", the date and who decided, then what was picked and what was rejected. Undecided questions do not go in the table.
- **Everything runs locally on the owner's laptop** (here Larry's Windows 11 laptop). GitHub is used only for version control: no CI. One local check script, `scripts\check.bat`, runs the tests, lint and type checks and produces the proof for each PR.
- **Automated tests never use the Claude subscription.** They use fakes and recorded fixtures. Checks that need Claude are run by hand by the owner, within the model gate and usage caps.
- **Every planning document goes in by PR**, marked "Planning only" at the top of the description, and is reviewed like code.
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

The goal grew in several commits in this project (depth first flow, breadth first scoring, default strategy and scoring, accuracy hypothesis, audit and deterministic scoring), each an addition the owner asked for.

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
- It changes only when the owner changes the goal, and then in its own commit or PR. A decision that only changes how the goal is met goes in `features.md` and the roadmap, not here.
- Defaults in the goal are **baselines**: the proposal may recommend something better, but must say where it departs from the goal (section 4.3).
- Requirements are stated so they can be checked: each one later appears in the Goal coverage table of `features.md`.

## 4. proposal.md

### 4.1 Purpose

`proposal.md` is the **state of the art analysis** the goal asks for: the recommended way to build the project, how complex it is, how well it will meet the goal, where it will fall short, and what has to be settled first. It proposes the set of features and the milestones that will support `Goal.md`.

### 4.2 How it is made

1. **Research.** The assistant searches for current work (products, papers, vendor documentation and terms), because the facts change and training data goes stale. Every claim from a source is cited inline (`[S1]`), with the source list at the end.
2. **Draft.** The proposal answers each open question in the goal and recommends one approach per area, each with its reasons.
3. **Review and revise.** The reviewer reviews the PR. The owner answers the open issues one at a time. Each round is a new **revision**, and the opening paragraph lists what each revision changed (this proposal reached revision 6).
4. **Merge.** Once merged, the proposal is frozen: later changes go in `features.md`.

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
- After merge the proposal **stays as written**. It is the record of what was recommended and why.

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
- **Status** is one of: Planned, In progress, Done, Changed (the row says how), Dropped (the row says why), Conditional (built only if the stated condition holds).
- A change made by an owner's decision names the owner and the date in the row, for example "Changed (Larry, 2026-12-14): ...".
- **Every change gets a line in the change log**, with the date and what changed. A change that affects many rows lists the IDs.
- A feature change and the roadmap change that follows from it go in the **same PR**.
- Moving something from "Not planned for now" into the list is a feature change and goes in the change log.
- The proposal is never edited to match; `features.md` records how the plan moved on from it.

## 6. roadmap.md

### 6.1 Purpose

`roadmap.md` lists **every PR needed to build `features.md`**, in build order, grouped into milestones that each end with something the owner can see working. It is the build plan and the progress tracker.

### 6.2 How it is created from features.md

1. **Order by risk.** Follow the proposal's milestones, putting the riskiest questions first (here: may the app run on the subscription, does a full interview fit the plan, can the scores mean what they claim, can the voice loop be fast enough) and routine plumbing after.
2. **Group into milestones** that each end in a demonstrable result. A milestone has a one sentence description of what can be demonstrated and a **Milestone test** that exercises its PRs together on the owner's laptop.
3. **Split features into PRs.** Each roadmap item is one PR that does one job and is rated **Simple or Medium** (pr_policy.md section 4). A feature too big for one PR is split across items, marked "(part 1)", "(part 2)" or "(partial)". Several small features can share an item.
4. **Map every feature.** Every active feature ID in `features.md` appears in at least one item. Dropped and not planned features are left out and say so; Conditional features go under **Optional, not counted**.
5. **Count.** Fill the milestones table and check that the counts and percentages add up.
6. **Record assumptions and decisions**: the stack, when paid services are used, how testing works without them, and the owner's decisions.
7. Open it as a planning-only PR. Review checks the feature mapping, the milestone boundaries, the sizes and the arithmetic.

### 6.3 Structure and rules

**Opening.** One paragraph on what the file is, one on the build order, and one on the ids (roadmap ids are not GitHub PR numbers; items are feature IDs; targets are `T-` ids).

**Milestones table**, one row per milestone and a total row:

| Column | Meaning |
|---|---|
| # | Milestone number |
| Milestone | Linked title and what can be demonstrated |
| PRs | The range of roadmap ids |
| Count | Number of PRs in the milestone |
| % completed | Done ÷ Count for this milestone |
| Done | "N of Count" |
| % of PRs | Count ÷ total PRs, the milestone's share of the whole roadmap |

The total row sums Count and Done, and its % completed is total done ÷ total PRs. Below the table: the number of Simple, Medium, Large and Very large items, that percentages are rounded to one decimal, and that **a PR counts as done when it is merged into `main`**.

**How sizes were judged**: the size table from pr_policy.md section 4, and which items are sized up because their logic is tricky.

**Assumptions and decisions needed**:

- **Stack**: the platform and main technologies.
- **When paid services are used**: here, automated tests never use the subscription; checks run by the owner may, within the model gate and caps.
- **Testing without paid services or special hardware**: fakes, fixtures, `manual` tests, and the local check script with no CI.
- **Decisions table** with columns **Before | Decision**. *Before* is the first roadmap item that needs the decision. It lists only decisions that change what the owner sees or does; **one decision per row, and every row starts with "Decided"**, the date and the owner, what was picked and what was rejected. Technical details are decided in the PR that needs them, and the item text marks such a choice *(default)*. A new decision is added once made, and recorded in `features.md` too.

**One section per milestone**: a short paragraph on why it comes here, the **Milestone test**, then its items. Each item is:

```markdown
### R12. Short title (Simple|Medium) · items FEATURE-1, FEATURE-2 (part 1)
- What the PR adds, one bullet per part.
- Log lines: `area.event`, `area.other_event`.
- **Can show:** what the owner runs and what they see, which is the manual test for the PR.
```

An item the owner added later says so in its first bullet ("Added by Larry, 2026-12-14.").

**Optional, not counted**: Conditional items, with the condition that would add them. These are in no count.

**Other merged PRs**: a table of PR number (linked) and what it did, for every merged PR that is not a roadmap item, such as the planning PRs.

**About this plan**: why this order, code reuse between milestones, how milestone testing works, and the numbering rules:

- Ids `R1`, `R2`, … are roadmap ids, not GitHub PR numbers.
- Items refer to the stable feature IDs in `features.md`.
- A PR added later beside an existing one gets a letter (`R12a`, `R12b`; one beside `R12a` is `R12a2`), so no other id changes. An item that grows past the 20 minute review limit is split this way before it is opened.
- A removed item's id is never reused, and the numbering rules say when and why it was removed.
- PRs are built in the order they appear in the file, not in id order.

### 6.4 Keeping it current

- **Every PR that completes or advances a roadmap item updates `roadmap.md` in the same PR.** It adds a bullet to the item, "**Done** in [PR #N](link)." (or "**Progress** in [PR #N](link): what is done"), and updates that milestone's Done and % completed and the total row.
- The PR number is known only after the PR is opened, so the assistant pushes one more commit right after opening it.
- The arithmetic is checked before pushing and the PR description says so. If a merge from `main` changes the counts, recount and say so.
- A merged PR that is not a roadmap item goes in **Other merged PRs**.
- A new item, a split or a removal changes Count, % of PRs and the totals for every milestone, so all of them are recomputed, and the size counts too.
- A change to a feature goes in `features.md` in the same PR (section 5.4).

## 7. pr_policy.md

[pr_policy.md](pr_policy.md) holds the rules every PR in the build must meet, including the PRs that change these planning documents. In short:

- Roles, branches and merging: never push to `main`; only the owner merges; stack dependent PRs.
- Where things run: locally, no CI, `scripts\check.bat` as the proof; automated tests never use the subscription.
- Size and scope: one job per PR, Simple or Medium, files beyond the job justified.
- Decisions: technical choices in the PR under **Choices made**; product decisions asked of the owner one at a time and recorded as "Decided" rows.
- Tests, coverage, logging and proof for code changes, and manual test steps for Windows Command Prompt and PowerShell.
- **Action Needed** when the owner must do something outside the code.
- Roadmap and features updates (section 6.4 of this file).
- Review on GitHub: `[claude]` on every post, answer every comment, never resolve.
- The PR description template and the checklist before a PR is reported done.

It is written from the owner's PR rules, adapted to the project's own rules. It changes only when the owner changes a rule, and that change goes in its own planning-only PR.

## 8. Starting a new project

1. Create `planning/` in the new repository.
2. **Goal.md**: work with the owner as in section 3 until they agree it says what they mean. Merge it.
3. **proposal.md**: research, draft, review and revise as in section 4. Merge it.
4. **features.md**: build the inventory from the merged proposal as in section 5, with the Goal coverage table complete. Merge it.
5. **roadmap.md**: build it from `features.md` as in section 6, with the arithmetic checked and the owner's decisions recorded. Merge it.
6. **pr_policy.md** and **planning.md**: copy these two files, then change the names, the platform, the check script and any rule the new owner sets differently. Merge them.
7. Start building at the first roadmap item, one PR at a time, each following `pr_policy.md`.
