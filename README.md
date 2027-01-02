# AI-Interviewer

A personal tool that interviews you about a body of content (a repository, documents, a talk) and scores how well you understand it. The plan is in [planning/](planning/): start with [roadmap.md](planning/roadmap.md).

## Setup on Windows 11

Needs Python 3.12 (`py -3.12 --version` should print it). Run from the repository root.

Command Prompt:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt -e .
```

PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -e .
```

If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again.

### Sign in to Claude

The app uses your own Claude plan, through the sign-in of Claude Code. If you already use Claude Code on this computer, there is nothing to do. If not, [install it](https://code.claude.com/docs/en/setup), then run this in any folder and follow the browser:

```
claude auth login
```

`claude auth status --text` shows which account is signed in. The app itself never reads or stores the sign-in. It never uses an API key: if Claude Code would use one, or anything other than a plan, the app stops before it sends anything and says why. It also stops when the environment variable `ANTHROPIC_BASE_URL` or `ANTHROPIC_UNIX_SOCKET` is set, because Claude Code would then send your questions to another address.

## Use

With the virtual environment active, in either shell:

```
interviewer --version
interviewer config show
interviewer config models
interviewer serve
interviewer ask "Explain a hash map in one sentence"
interviewer spike session
interviewer spike capacity C:\path\to\a\repository
interviewer spike questions C:\path\to\the\workspace
interviewer ingest C:\path\to\a\repository
interviewer topics summarize C:\path\to\the\workspace
interviewer topics plan C:\path\to\the\workspace
interviewer topics build C:\path\to\the\workspace
interviewer tree check topics.json
interviewer tree weights topics.json
interviewer score topics.json grades.json
interviewer grade C:\path\to\the\interview
interviewer gate C:\path\to\the\interview
interviewer audit verify C:\path\to\the\interview
interviewer measure interview
interviewer transcribe tests\fixtures\spoken_answer.wav
interviewer end C:\path\to\the\interview
interviewer harness simulate --profile core_only --runs 1000
interviewer harness replay --policy adaptive --profile one_branch_deep
interviewer harness run
interviewer harness answers C:\path\to\the\workspace --profile uniform_partial
interviewer harness reference C:\path\to\the\workspace --profile uniform_partial
interviewer harness interview C:\path\to\the\workspace --profile uniform_partial
interviewer harness models C:\path\to\the\workspace
interviewer harness fit
interviewer harness calibrate
```

`serve` starts the app and opens it in your browser, at `http://127.0.0.1:8760`. The links at its top lead to your topic trees, where you can change them and have Claude write a part of one again (see below), to the interview, to the results (see `gate` below), and to the settings (see Settings). The app runs until you press Ctrl+C in the console, which then says `The app has stopped.` Start it again and an open page connects by itself. Only this computer can reach it: it refuses other computers, and other web sites that are open in your browser. If another program uses the port, change `port` (see Settings).

**Interview** on that page interviews you about your content. You type your answers, or speak them (see below). Pick the content: it needs a topic tree (see `topics build` below) that you have looked over, with that box ticked on the page Topic tree. Please do not look at the content during the interview; the app does not check it. Press Enter to send an answer, or Shift+Enter for a new line. If an answer is too vague, Claude asks one follow up. If a question is not clear, say so, and Claude asks it in other words. If you stay silent for 20 seconds there is a gentle prompt, and after another 20 the question comes in other words; while there is text in the box, or you are speaking, the app waits.

Tick **Speak the questions aloud** on that page to hear the interviewer. The first time, the app downloads the Kokoro voice, about 350 MB, or uses the one of the voice benchmark below if it is there; wait until the page says `The voice is on.` The voice begins with the first sentence while Claude still writes the rest. **To interrupt it, just begin to speak, with the microphone on (see below), or to type:** it is silent at once. If the whole question is on the page by then, which is usual, what you say is your answer to it. If Claude is still writing, it is stopped, and what you say is added to your last answer; if you say nothing more within 10 seconds, Claude goes on. Only the first question of an interview is still written to its end. Interrupting Claude while it writes costs one more call. Taking the tick away switches the voice off. You have your full 20 seconds after it is done. Your browser remembers the tick. The sound is made on your computer and is not saved. If the voice fails, the page says why, and the interview goes on as text. The log has `tts.load`, `tts.sentence.start` and `tts.sentence.end` for each sentence, `tts.first_audio` with the seconds since Claude's first word, and `tts.failed`. An interruption has `bargein.detected`, with `speech`, the seconds that you had been speaking by then, and `bargein.silent`, with the seconds from there to silence. None has what was said.

To speak, press **Turn on the microphone** during the interview, and allow it if the browser asks. What you say appears above the box while you speak. Once you are silent for 2.5 seconds, the text goes into the box: correct it if needed, and press Enter to send it. If you go on speaking first, that is added. Meanwhile, these keys work:

| Key | What it does |
|---|---|
| Ctrl, held down | Your silence ends nothing, however long you think. |
| Esc | What you say is over at once, and the text goes into the box. |
| Enter | The same, and it is sent as soon as the text is complete. |

You can also say one of these, and nothing else with it. It acts once you are silent for 2.5 seconds, or at once with Esc:

| Say | What happens |
|---|---|
| "Wait", "Hold on", "Let me think" | No silence counts until you answer this question. The time of the interview runs on. |
| "Repeat that", "Say that again" | The question is spoken once more, if **Speak the questions aloud** is ticked. |
| "Can you rephrase?" | It is sent at once, and Claude asks the question in other words, once for each question. |
| "Skip", "Next question" | It is sent at once, and Claude goes on. **The question counts as not known.** |

The first two make no call to Claude. With any other word, such as in "Wait, it locks the file first", it is an answer. The last two are only text if there is something in the box already. This works in English only. The log has `control.spoken` with which one it was.

With **Send what I say as soon as I stop** ticked, an answer is sent without waiting for you. That does not happen if some of the text can be missing, if there was text in the box already, or if you began to speak before there was a question, unless that interrupted the voice. While the voice speaks, you must be heard a little more clearly than otherwise, so that the microphone does not take the voice for you. If the interviewer still interrupts itself, use headphones. The microphone stays on, also while Claude thinks, until you turn it off or the interview ends. The sound goes only to the app on your computer, where Whisper turns it into text, and it is not saved; Claude gets only text. The first time, Whisper is downloaded, about 150 MB. The log has `mic.on` and `mic.off`, and `mic.failed` if it did not work.

**Claude prepares its reply while you are silent.** When you have spoken and are then silent for 1 second, or for half of `turn_pause_ms` if that is less, Claude gets what you have said so far, with what is in the box before it, and begins its reply. If you send just that, the next question is there sooner. If you go on or correct the text, nobody ever sees that reply: it is not in the transcript and its grade does not count. **So Claude can get words that you correct afterwards, and each reply that is not used costs one more call**, at most 3 for each question. None is prepared for an answer that you only type, while you hold Ctrl, for "wait" and "repeat that", or while you add to an answer after you interrupted Claude. The log has `speculate.prepared` when such a reply is complete, `speculate.hit` when it is used, with `ready`, which says whether it was complete by then, and `speculate.miss` with the reason when it is not.

The interview ends when its time is up, 30 minutes by default: no new question comes, and you have 2 more minutes to send your last answer. It ends earlier when every topic that it can still reach is covered, or when you press **End the interview**. Closing or reloading the page and stopping the app end it too, and you cannot go on with it later. Then the app grades it by itself and works out the scores, as `grade` and `gate` do (see below). If you leave the page **Interview** open meanwhile, the report opens there as soon as it is done. Else pick the interview on the page **Results**.

The grading goes on in the background, also while you close the page or start another interview, but the app must go on running. **It uses your Claude plan** too: the calls that `grade` and `gate` below name, as a run of its own for the usage caps. One interview is graded at a time, and the others wait. The page **Results** shows how far it is. If something fails, such as at a usage cap, or the app is stopped, it says what is missing, such as `Grading failed` or `The scores are provisional`, and has a button to go on: all grades so far are saved, and only the rest is asked for. The same button grades an interview from before the app did so by itself. Rejected grades are made again only once, and only if the model, the prompts and the content are still the same. If that does not help, the page says why, and how to have the whole interview graded anew. If the last thing said could not be saved, such as because the disk was full, nothing is graded until you ask for it there, and the report says that the transcript is incomplete. A report that does not fit the grades as they are now is not shown. After a crash of the app, `interviewer end` must first confirm that the interview is over. The log has `pipeline.step` for each step, and `pipeline.done` or `pipeline.failed` with the seconds it took, and with `automatic`, which is false if you asked for it with the button.

**This uses your Claude plan:** one call to the `interviewer` role's model for each answer and one to start, one or two more when an answer of Claude cannot be used, and up to 3 more for each question that you answer by voice with pauses (see above). Each interview is a run of its own for the usage caps below. If Claude cannot answer, the page says why, the clock stops, and you can try again.

Each interview is a folder in `interviews` in the data folder: `transcript.jsonl` has all that was said, `policy.jsonl` what was asked about and why, with the grade of the answer before and the scores so far, `end.json` how it ended and whether something said could not be saved (`incomplete`), with the last grade and scores if nothing was asked after them, `topics.json` the topic tree as it was, and `interview.json` the settings. These grades and scores are provisional: they only decide what is asked next. The log has `interview.start`, `interview.turn` for each turn, `live.update` with the scores after each graded answer, and `interview.end`, never what was said.

`ask` sends one question to Claude and prints the answer as it arrives. It uses the model of the `interviewer` role, and it counts as one call for the usage caps below. The log holds the time to the first word and the tokens used, never the question or the answer.

`spike session` measures how fast Claude answers on this computer. It opens one session, asks for 10 short questions in it, interrupts an 11th answer, and prints the start up time, the time of each turn and the time from the interrupt until the answer stops arriving. If a turn gives no complete answer, or the interrupt does not take effect, it stops and says that the measurement failed. It makes 11 calls to the `interviewer` role's model.

`spike capacity` measures how much of your Claude plan a full interview uses. **It uses a real part of your plan:** about 150 to 175 calls, as many as a topic build, a 35 question interview and its final grading (each answer graded 3 times) would make. Give it the folder of a git repository. It sends Claude the text files that git tracks there, up to about 20,000 lines, never the files git ignores, and never through a link. You answer nothing: the answers are made from the statements Claude wrote. Note the plan's usage meter before and after (run `claude`, then type `/usage`). The command ends with a table of completed calls, time and tokens per phase. If it stops early, such as at a plan limit or a cap, the table leaves out the calls that failed or were stopped. What it is for and how to read it: [planning/gates.md](planning/gates.md).

`spike questions` shows how Claude asks and grades, which an interview does not tell you. Give it a workspace that has a topic tree (see `topics build` below). Claude asks about its claims, one question at a time, and you type each answer on one line. If an answer is too vague to grade, Claude asks one follow up. If there is no answer (press only Enter) or it is about something else, Claude asks the question in other words, then asks one follow up if that does not help, and then goes on. After each answer it prints what an interview will keep to itself: the grade, or `Rephrase` or `Follow up` if there is none yet, and the claim that the question was about. The grade only decides what is asked next; it is not a score. It ends after 5 questions, not counting those asked again, or as many as you give with `--questions`, or when you type `stop`. It makes one call to the `interviewer` role's model for each answer and one to start, and one or two more when an answer of Claude cannot be used. Claude gets your answers and the lines of the claims in question, not the rest of the content. Nothing is saved, and the log never holds what was said.

`ingest` reads a folder with its subfolders, such as a repository or a folder of documents, or a `.zip` file of one, or a single file, and copies what it reads into a workspace of its own. It reads code (Python, TypeScript, JavaScript and most other common languages) and Markdown and text files (`.md`, `.markdown`, `.txt`). It does not call Claude and does not change the originals. It prints each file with its lines and its size in bytes, then what it skipped and why, such as an empty file. Other formats come later: files of other types, settings files such as JSON among them, are only counted.

These are left out:

- files and folders whose name starts with a dot, such as `.git`, without a message;
- what git ignores, when the folder is in a git repository or holds one. This does not apply to what you name yourself: a file that git ignores is read when you give that file, and so is a folder that git ignores when you give that folder. A zip has no such rules, so do not put files in it that should not be read;
- folders of build output: `node_modules`, `__pycache__`, `site-packages`, `venv`, `bower_components`, `build`, `dist`, `target`, `obj`, `htmlcov` and `*.egg-info`;
- links, which are never followed. A link given as the folder or file is refused;
- files whose name is not valid text;
- files not saved as UTF-8, or as UTF-16 with a byte order mark, which Windows PowerShell writes;
- in a zip: files with a password, with a path that is not safe to use, or with the path of another file or folder in it. A zip with more than 200 MB of text and code is refused.

The workspace is a folder in `content` in the data folder, named after the source with a code that belongs to its full path. `source\files` in it holds the copies, with the same paths and line numbers, and `source\manifest.json` lists them. Run the command again after the originals change: it replaces the copies and the manifest, and a file that is gone from the source goes from the workspace too. If that fails, the earlier copies stay: close any program that has a copy open and run it again.

If there is code, `source\code_map.md` lists each file of code with its classes, functions and the like, each with its line. Python, TypeScript and JavaScript are read by a parser of the language, so methods are there too. In other languages a line counts when it starts like a definition, such as `func` or `public class`, so methods in Java and functions in C are missing.

`topics summarize` has Claude sum up content that `ingest` has read, as the first step to a topic tree. Give it the workspace folder that `ingest` prints last, in quotes if there is a space in it. **It sends the text of all files in the workspace to Claude**, and makes one call to the `chunk_summarizer` role's model for each part of up to 40,000 characters, line numbers included. It prints the number of parts to sum up before it starts, about 30 for 17,000 lines; looking things up (below) adds calls. Small files share a part, and a long file is cut into several.

Each part gets a summary and a list of points worth asking about, each with its file and lines. They are saved in `summaries` in the workspace, one JSON file for each part. If none of the points leads to lines of its part, or the summary is empty, Claude is told why and asked again, up to 3 times in all (`topic.chunk.retry` in the log). Run it again after a new `ingest`: only parts that changed go to Claude, or all of them after a change of the model. If it stops halfway, such as at a usage cap, run it again for the rest. At a cap, or when an answer cannot be used, it first finishes and saves the calls that are already running. Press Ctrl+C to stop at once.

To understand a part, Claude may look things up in the other files, with tools that can only read. It gets a copy of the workspace to look in, which is deleted at the end, and the app refuses everything outside it. A summary for which it looked something up is made again when any file changes, because the app cannot tell which change matters.

Each time Claude goes on after looking something up is another call for the usage caps. After 10 calls for a part it is told to answer, and at 15 it is stopped; a part that is asked for again can take as many once more. A part that is stopped at a cap starts over in the next run, so **set a cap that applies here to at least 15**: then a run finishes at least one part, as long as 15 calls are left when it starts (other runs share a cap per day) and Claude's first answer can be used. With 45 or more, three parts are summed up at the same time, else fewer. If Claude asks for a tool that does not exist, one more call can start before the app can stop it, at most one for each part that is running. It is counted, so one run can end up to 3 above the cap. Several runs at the same time that share a cap per day can each do so.

An `ingest` while it runs does not change what it sums up: run `topics summarize` again after it. It refuses a workspace in which a file was changed by anything but `ingest`.

`topics plan` has Claude plan the topics of an interview about the content, from the core ideas down to details: 3 to 8 main topics with their subtopics, on at most 4 levels and at most 60 in all (both can be changed, see Settings). It first sums up the parts that have no summary yet, as `topics summarize` does, so this one command is enough. Then the `topic_modeler` role's model gets all summaries and points, and may look things up in the same way. It prints each topic with what belongs to it, and then each part of the content that is in no topic, with its files and lines and Claude's reason for leaving it out. Check those: the interview will not ask about them. The topics have no claims yet: `topics build` below writes those.

The app checks the plan. If it breaks a rule, Claude is told which one and asked again, at most twice. That makes one call, or up to three, and more for lookups: at most 15 for each time it is asked. The plan is saved in `topic_answers` in the workspace, and a second run prints it without a call to Claude. A new one is made after any change to the content, the summaries, the model or these limits; to have one made without a change, delete that folder. Very large content, of more than roughly 50 parts, goes to this step without the points, and if the summaries alone are still too long, the command says so and stops: then `ingest` a part of it. That is at roughly 150 parts, or 80,000 lines, unless you change `max_summary_chars` (see Settings).

`topics build` has Claude write the topic tree, `topics.json` in the workspace, which the commands below read. It first makes the summaries and the plan that are missing, as the two commands above do, so this one command is enough. Then the `topic_modeler` role's model writes 5 to 15 claims for every topic, each a short statement that a question can be about, with the file and lines that show it is true and how hard it is. That is one call for each main topic, so 3 to 8, and more for lookups and corrections, as for the plan. Up to three run at the same time. It ends with the parts of the content that are in no topic, the number of claims, the points of each level (see `tree weights` below), and the path of the file.

The app leaves out a claim when its lines are empty, do not exist or belong to a part of the content that is in no topic, or when it says the same, word for word, as another claim. If a topic then has fewer than 5 claims or more than 15, Claude is told why and asked again, at most twice. The main topics are compared with each other at the end, so a main topic that repeats too many claims of the others is asked for once more. The app cannot check that a claim is true: open some of the lines to see. If the command stops halfway, such as at a usage cap, run it again for the rest: the claims of each main topic are saved in `topic_answers` as soon as they are written.

A `topics.json` that is there already is never replaced, because you may have changed it. If `ingest` has read other content since, `topics build` says that the tree no longer fits and stops, because its claims could lead to the wrong lines. (`content_hash` in the file tells it which content the tree was made from: leave that as it is.) Then, or after a change of the models or limits, move the file away and run `topics build` again. If `ingest` replaces the content during the build, no tree is saved: run it again. If nothing changed, that makes the same tree without a call to Claude; to have another one written, delete the folder `topic_answers` too.

To look a topic tree over, run `interviewer serve` and pick the content, if you have more than one. The page shows every topic with its claims and its points. Click a topic to open it:

- **Change** its title, and the text, difficulty and source of its claims: the file and lines that show the claim is true. For a main topic, also its importance: 2 counts twice as much as 1.
- **Add or remove** claims, and remove topics. A removed topic takes all topics below it with it.
- **Write again with Claude** gives it new claims and new topics below it. This uses your Claude plan, and the page asks first. Save or discard your changes before. While Claude writes, you can read the tree but not change it; you can close the page meanwhile, but not the app.

Above the topics are the points of each level, which must add to 100, and whether you have looked the tree over (`needs_review`, see below). Nothing is saved until you press **Save**, which also updates the points of the topics. If the change breaks a rule, the page says which one, and what you typed stays.

The page uses these addresses of the app:

- `GET /api/trees` lists the workspaces that have a tree. A workspace that is a link to another folder is left out.
- `GET /api/trees/<name>` gives the tree, the points of each topic (`weights`), the rules it breaks (`problems`, normally none) and its `version`.
- `PUT /api/trees/<name>` saves a changed tree, sent whole as `{"version": ..., "tree": ...}`. Only the app's own page may do this.
- `POST /api/trees/<name>/regeneration` has Claude write one topic again, with all that is below it. It gets `{"version": ..., "topic": "A.1"}` and goes on in the background. Only the app's own page may do this.
- `GET /api/trees/<name>/regeneration` says how far that is: `step` is `reading`, `summarizing`, `writing`, `saving`, `done` or `failed`, with the reason as `error`. It is `null` if there was none since the app was started.

A change is saved only if the tree keeps the rules of `tree check`, each claim leads to lines that exist and are not empty, and no two claims say the same, word for word; otherwise the answer names what is wrong. It is also refused when the tree was changed elsewhere after it was read, or when `ingest` has read other content since. If the number of levels changes and the level shares do not, the default shares for the new number are filled in. Each earlier tree is kept in the folder `topic_versions` in the workspace, as `0001.json` and so on: to go back to one, copy it over `topics.json`. `"needs_review"` in the tree says whether you still want to look it over before an interview. It is `true` for a new tree, and nothing uses it until interviews are built.

No new claim is about lines that `topics build` left out of the interview; it lists them as `left_out` in `topics.json`. A tree that was built before the app did so has no such list. Then a new claim can only be about parts of the content that some claim in the tree is about already.

When a topic is written again, its title, its id and its importance stay, and Claude writes new claims for it and chooses the topics below it anew. To have it cover something else, change its title first. The rest of the tree stays as it is. If the tree is changed meanwhile, such as in another tab, that change is kept; but if it was to the topic itself, the new version of the topic is not saved. The result is checked like any other change, the tree as it was is kept in `topic_versions`, and `needs_review` is `true` again. If the tree then has another number of levels, the default shares for that number are filled in, also in place of your own.

This uses the `topic_modeler` role's model: one call, up to three if the answer breaks a rule, and more for lookups, as for `topics build`. Parts of the content that the topic is about and that have no summary, such as after a change of the model, are summed up first. Each time counts as a run of its own for the usage caps. Only one topic of a tree is written at a time. Stopping the app stops it too, and nothing is saved, unless it was at the last step, `saving`. The app reads `models.toml` when it starts, so start it again after you raise a cap.

`tree check` reads a topic tree and names each topic that breaks a shape rule: 3 to 8 main topics, 2 to 8 subtopics for a topic that has any, 5 to 15 claims for every topic, and no topic id or claim id used twice. It also reports level shares that do not fit the tree (see below). A topic id looks like `A` or `A.1.2`, and a claim id like `A.1.2-c3`. It does not call Claude.

`tree weights` prints how many of the 100 points of the Mastery Score each topic counts for. Each level of the tree has a share of the points, by default 100, 80 / 20, 62 / 31 / 7 or 56 / 28 / 13 / 3 for 1 to 4 levels. The main topics split each level's share equally, and subtopics split their parent's part equally. A topic with no subtopics also gets the shares of the levels below it. It does not call Claude. `topics build` writes the default shares into `topics.json` as its proposal; it does not ask Claude for them. Two settings in the file change the weights, and `tree weights` then shows the result:

- `"level_shares": [75, 25]`, beside `"topics"`: this content's own shares, one for each level, adding to 100. If you add or remove a level of the tree by hand, change these too, or remove the line for the default. A tree with more than 4 levels needs them, because it has no default.
- `"importance": 2`, in a main topic: it counts twice as much as a main topic with the default of 1. Any number above 0, up to 100.

`score` prints the score of each topic, the Mastery Score and the Accuracy Score. `grades.json` holds the grade of each claim that was asked, by its id:

```json
{"A-c1": "Met", "A-c2": "Partially met", "A.1-c1": "Not met", "A.1-c2": "Not answered"}
```

A topic's score is the average grade of its own claims: `Met` counts 100, `Partially met` 50 and `Not met` 0. A claim that is `Not answered` counts 0 too: a question that got no usable answer counts as wrong. A claim that is not in the file is left out of the average. A topic with no graded claim scores 0, so only an interview that reaches every topic can give 100. A score just below that is shown as 99.99, never rounded up to 100. The Mastery Score adds up each topic's points times its score.

The `Asked` column shows how much of a topic was asked, such as `4 of 12` of its claims, or `not reached`. One that is `Not answered` was asked, so it counts. The `Weight reached` line shows the points of all the topics that were reached, whatever they scored. It is the highest Mastery Score those topics could give.

The `Accuracy` column shows how sure it is that the claims asked stand for the whole topic. It is the chance, in percent, that the topic's score would change by at most 10 points if all its claims were asked. The Accuracy Score is the average of that column over the topics that were reached, by their points. With no answers it is 0; a score just above that is shown as 0.01. It is 100 only when the claims still open can no longer move any reached topic by more than 10 points, which is always so when every claim of those topics has a grade. It says nothing about topics that were not reached: `Weight reached` shows those. `Scoring rule` names the rule for the grades, such as that a skipped question counts as wrong. The last line names the settings behind the Accuracy Score: what it expects of a topic before the first answer (`priors v2`, fitted on test interviews, one for each level of the tree; `harness fit` below), and how the chances are corrected to how often such chances turned out right in test interviews (`calibration v2`; `harness calibrate` below). The correction works in steps, so one more answer can leave the number of a topic the same. A tree with more than 15 claims in one topic is refused.

`score` does not call Claude, and you write the grades by hand. The scores of an interview come from `gate` (below).

`grade` has Claude give the final grades of an interview that is over. The app does this by itself after an interview, and then what `gate` does (see above); the two commands are there to do it by hand. Give it the folder of the interview, which the page names at its end, in quotes if there is a space in it. The `grader` role's model grades each claim that was asked three times, each time by all that you said about it: `Met`, `Partially met`, `Not met` or `Not answered`. **This uses your Claude plan:** three calls for each claim with an answer and two at the end, so about 77 for 25 questions, and up to two more for each answer that cannot be used. It prints the number before it starts. Claude gets the claim, its lines of the content, the questions about it and your answers. If the content was changed or removed since the interview, it grades without the lines and says so.

Every grade must quote your own words. The app looks each quote up in your answer, and asks again if it is not there. An answer that only pretends to know, and "I don't know", are `Not met`. If you said nothing about a claim, the app itself writes `Not answered`. If the interview ended before you could answer the last question, that claim is left out.

It writes two files in the folder of the interview:

- `scoring_inputs.jsonl` has three lines for each claim, one for each time it was graded: the grade, the turns of `transcript.jsonl` with the question and your answers, and each quote with its place in the turn. `start` and `end` count characters from 0.
- `grading.json` has the model, whether Claude had the lines of the content (`sources`), and `stated`: the Mastery and Accuracy Scores that Claude believes follow from its grades. They are **not the result**, because Claude calculates less exactly than the app, though it gets the same rules and settings; `gate` works out the scores and compares them.

The last call is the **leak check**: Claude looks for places where the interviewer gave an answer away, in a question or in passing, before your last answer about that claim, or before it gave up waiting for one. `leaks` in `grading.json` has the claim, the turn and the interviewer's words for each. It changes no grade. If this call fails, the grades are still complete and `gate` can work out the scores; run `grade` again to try only the leak check (one call).

If it stops halfway, such as at a usage cap, run it again for the rest: each grade is saved at once. If the model was changed meanwhile, or the content was removed or came back, it starts over, so that all grades of an interview are made in the same way. An interview that is graded already is not graded again; for that, such as with another model, move the two files away. One interview is graded at a time. The log has `grade.start`, `grade.claim` for each grade, `grade.end` and `grade.leaks`, never what was said.

`gate` checks what `grade` wrote, and works out the Mastery Score and the Accuracy Score from it. Give it the same folder. The checks and the scores never use Claude; only a grade that is rejected is made again by Claude (see below). First the checks: each line of `scoring_inputs.jsonl` must have the right form, name a claim and a topic of the interview's topic tree, the question that asked about that claim, and exactly your answers to it. If you said nothing, the grade must be `Not answered`, without a quote. Each quote must be in your answer word for word, at the place that the line gives, and every grade of something you said needs at least one. A claim that was left open when the interview ended must have no line. It prints how many lines passed each check, and each line that did not, with the reason. A line that fails one check is not looked at by the next. Every claim that was asked must have exactly one line from each run of the grader that passed the other checks, and the points of the topics must add up to those of their levels. `The interview:` means a problem that is not in one line, such as a run that has no usable line, or when the app crashed during the interview, so that its end is not saved (see `end` below). Do not rename the folder of an interview, because its lines name it. The log has `gate.check` for each check, and `gate.failed_record` for each problem.

If only grades are rejected or missing, `gate` has them made again, once, and then checks all of them again. **This uses your Claude plan:** one call for each such grade and one for the scores that Claude states, one for the leak check if that was not made yet, and more only for answers that cannot be used. It prints the number first. The grades that passed stay, and `scoring_inputs.jsonl` as it was is kept beside it, with the date and time in its name. If that stops halfway, `scores.json` has provisional scores from the grades so far, and says that the grading is not finished. Run `grade` for the rest, then `gate` again; `gate` alone does not go on with it. Do not edit the files of an interview while `grade` or `gate` runs: `gate` makes nothing again if it sees that `scoring_inputs.jsonl` changed since its checks, but it cannot notice every such edit. Nothing is made again if the interview itself has a problem, if the folder was renamed, or if the `grader` model, the app's prompts or the content changed since the other grades were made. The log has `grade.regrade`.

If something is still wrong after that, the scores are **provisional**: `gate` says so and ends with an error, and `scores.json` has `"provisional": true` and lists each of the `problems` with its reason. A claim without a usable grade from every run is left out, as if it was not asked. To have the whole interview graded again, move `scoring_inputs.jsonl` and `grading.json` away and run `grade`.

There are no scores at all, and a `scores.json` from before is removed with its audit files, if a file that `gate` needs is missing or damaged, if the points of the topics do not add up, or if the policy log has a claim twice. `audit_checks.csv` is still written then, with the reason. `scores.json` stays only if this version of the app does not know the settings that the interview was scored with.

Each claim gets the grade that most runs of the grader gave it. If all differ, the middle one counts, and `gate` names the claim so that you can look at it yourself. The scores follow by the rules described for `score` above, with the settings that the interview started with. The same grades always give the same scores. `gate` prints them, and what Claude stated beside them, only to compare: the scores of `gate` are the result. If `grading.json` has no scores of Claude, it says so.

`gate` also flags two things that make an interview less reliable. Neither changes a score or makes it provisional:

- `Given away:` names each claim that the interviewer gave away before the talk about it was over, and the turn. A claim that you did not answer can be named too. The words are in `grading.json`, so that you can judge it yourself. `Not checked` means that the leak check failed or was never made, or that what `grading.json` has about it is damaged or does not fit the transcript any more, and then it says why. Run `grade` and then `gate` again: if the grades are complete, that makes only the leak check.
- `Often not answered:` appears if at least 3 claims, and at least a quarter of all that have a grade, have the grade `Not answered`. "I don't know" is an answer, so it does not count here.

`Grading confidence:` says how far the runs of the grader agreed: on average over the claims, the share of the runs that gave the grade that counts, and for how many claims no grade had a majority. It is not a part of the Accuracy Score, which takes the grades as right and only says whether enough was asked. Claims that you said nothing about are left out, because the app itself writes those grades. Runs that agree can still all be wrong. If no claim was graded more than once, it is `not known`.

It saves the scores and the flags in `scores.json` in the folder of the interview, with every number that the scores are made of. `mastery` and `accuracy` are the scores as shown, and `exact_mastery` and `exact_accuracy` are before rounding. `claims` has the grades of each claim, the one that counts, and `agreement`, the share of the runs that gave it; `by_grader` is `false` if you said nothing about it. `grading_confidence` has the number of `claims` that it is about, their average `agreement` and the share with `no_majority`, both from 0 to 1 (`null`: not known). `topics` has the points, the counts of the grades and the score of each topic, with its chance before and after the correction. `cross_check` has the scores that Claude stated and how much higher they are. `leaks` has the claims that were given away, each with the turn (`null`: not checked, or not usable), and `evasion` the claims that were not answered, their share, and whether that is `flagged`. `graded` is the time of the grading that the scores are from: after you have an interview graded again, run `gate` again too. The log has `gate.scores` and `gate.cross_check_diff`, and `gate.leaks` and `gate.evasion` if there is something to flag. `gate.leaks_unusable` means that the stored leaks are damaged or do not fit the transcript.

`gate` also writes four **audit files** beside `scores.json`, to check both scores by hand in Excel, Google Sheets or another spreadsheet. Every number in them has a reason:

- `audit_claims.csv` has a row for each claim of the topic tree. `asked` is 1 if it has a grade that counts, else 0, and `grade` is what that grade counts: 1, 0.5 or 0. `reason` has the grade of each run, the turns of `transcript.jsonl`, and your words that the grader quoted, shortened after 200 characters. A claim that was left open, or that has no usable grade, has `asked` 0 and the reason.
- `audit_mastery.csv` has a row for each topic: its `weight` (all of them add to 1) and how that follows from the shares of the levels, `pool_size` (all its claims), `asked`, `sum_of_grades`, and its `score` from 0 to 1.
- `audit_accuracy.csv` has the settings of the scores in its first row, then a row for each topic that was reached: its `weight`, `pool_size`, and how many of its claims count as Not met (`n_not_met`, with those not answered), Partially met (`n_partial`) and Met (`n_met`). The three `prior` columns are what was expected of the grades before any answer. `raw_p` is the chance, from 0 to 1, that all claims of the topic would score within `delta` points of those asked, and `calibrated_p` is that chance after the correction. `certain` is 1 if no grades of the open claims could move the score of the topic further than that; both chances are then 1.
- `audit_checks.csv` has a row for each check of `gate`, with what it looks at and how many `passed` and `failed`. Below it is a row for each problem that it found, with the line of `scoring_inputs.jsonl`, the claim and the run, if it is about one. If the checks could not be made at all, such as because a file is missing, it only has the check `ready`, with the reason. Text that a spreadsheet would take for a formula, such as in a damaged record, starts with an apostrophe.

In `audit_mastery.csv`, this formula in an empty cell to the right of the table gives the Mastery Score:

```
=MIN(IF(COUNTIF(H:H,1)=COUNT(H:H),100,99.99),ROUND(ROUND(100*SUMPRODUCT(C:C,H:H),8),2))
```

Its first part keeps 100 for a full score in every topic, as the app does: anything less is at most 99.99. To check a row too, such as row 2, open both files in Excel. The first formula gives its `asked`, the second its `sum_of_grades`, and `=IF(F2=0,0,G2/F2)` is its `score`:

```
=COUNTIFS([audit_claims.csv]audit_claims!$B:$B,A2,[audit_claims.csv]audit_claims!$C:$C,1)
=SUMIFS([audit_claims.csv]audit_claims!$D:$D,[audit_claims.csv]audit_claims!$B:$B,A2)
```

In `audit_accuracy.csv`, this formula in an empty cell to the right of the table gives the Accuracy Score. It is the average of `calibrated_p` by `weight`. The rest is for the ends of the scale: 100 only if every topic in it is certain, and 0 only for a true 0. The chances themselves are too long for a formula:

```
=IF(SUMPRODUCT(B:B,O:O)=0,0,MAX(0.01,MIN(IF(SUM(P:P)=COUNT(P:P),100,99.99),ROUND(ROUND(100*SUMPRODUCT(B:B,O:O)/SUM(B:B),8),2))))
```

Close the files before you run `gate` again: Excel locks a file that it has open. `gate` then says that it cannot write it, and there is no `scores.json` until you run it again. Audit files without a `scores.json` beside them are not complete, such as after `gate` was interrupted: run it again. If there can be no scores, only `audit_checks.csv` is there, and `transcript.html` and `report.md` (below) if the checks could be made. The files have your own words, so share them with care. The log has `audit.written`.

With them, `gate` writes `transcript.html`: all that was said, to read in your browser. Double-click it to open it. Each question, answer or other turn has the number that `question_turn`, `answer_turns` and the reasons in `audit_claims.csv` name, and the time since the first turn. A question that the policy chose names its claim, and a follow up, a question in other words and a silence are marked. `Interrupted here` is how far the voice was when you interrupted it, by an estimate in whole words, with the rest of a question that was complete on the page below it. It is also where the speaker was cut off, or where an answer of Claude broke off because of an error; what was not said by then is only in `transcript.jsonl`. To go to a turn, add its number to the address, such as `transcript.html#turn-5`. The page needs no internet and no other file. The log has `transcript.written`.

`gate` also writes `report.md`, the results to read: both scores beside what Claude stated, the points of the topics that were reached, the grading confidence, the claims that you should look at yourself, the score of each topic with how much of it was asked and how sure that is, the checks with each problem, and the two formulas above. If the scores are provisional, it says so at the top. If there can be no scores, it says why. The easiest way to read it is the page **Results** of the app, where you can pick any interview. The page looks for a new report every 3 seconds, so it also shows the one after a new grading. The log has `report.written`.

`audit verify` works out the scores of an interview again, to show that they still follow from its grades, such as after an update of the app. Give it the same folder, after `gate`. It starts from `scoring_inputs.jsonl` and the settings that the interview started with, so newer `priors` or a newer `calibration` change nothing. It compares every score, count and chance with `scores.json`, to the last digit, and prints `identical`. If something is different, it prints each place with the saved value and the one worked out now, and ends with an error. That can happen if a file of the interview was changed after `gate`, or if a new version of the app calculates in another way. `runtime` in `scores.json` names the Python and the kind of computer that the scores are from. If yours is another one, or the file is from before it was saved, `audit verify` says `Another runtime`, because the last digit of a number can then differ without any mistake. It does not look at the audit files (the formulas above check those), changes nothing, and does not call Claude. The log has `audit.verify`.

`measure interview` prints what a finished interview shows about the targets of the typed interview, as a table with `Pass`, `Fail` or `Not measured`: both scores, whether all files are there, whether `audit verify` finds the same scores, whether the numbers in the audit files add up to them, how many answers you gave in 30 minutes, and how long the results took. It adds up the audit files itself, so it does not test the two formulas above: try those in a spreadsheet. Silences are shown, but are no answers. It takes the newest interview, or the one whose folder you give. The number of answers is only judged if the interview was set to 30 minutes and ran until its time was up. The time of the results comes from the log, so it is `Not measured` if the app did not make them by itself, such as when you had to press the button on the page Results, or if the log no longer goes back that far. It changes nothing and does not call Claude. The log has `measure.interview`.

`end` is for an interview during which the app crashed, or the computer went off. Its answers are saved, but not that it is over, so its scores stay provisional. Give it the folder of the interview: it shows when the last turn was saved, and asks you to type `yes`. After that the interview cannot go on, so close its page first if it is still open. Then run `grade`, if you have not yet, and `gate`. It does not call Claude.

`harness simulate` makes up candidates whose true knowledge is known, to test the scores before any real interview. It does not call Claude. Each run is one candidate on the same made up topic tree: the kind of candidate decides what they truly know of every claim, and a simulated grader then grades every claim, with mistakes. The kinds are `core_only`, `one_branch_deep`, `details_without_core`, `uniform_partial`, `misconception_prone`, `evasive` and `random`. It prints the true mastery (the Mastery Score of what they truly know) and two scores from the simulated grader: if every claim were answered, and if every claim were asked. The two differ only for `evasive`, who does not answer everything and so scores lower. The simulated grader is wrong 1 time in 10, which is an assumption, not a measurement. `--seed 2` gives another tree and other candidates; the same seed always gives the same ones.

`harness replay` interviews one made up candidate and prints each question: the claim it is about, the simulated grade and why the policy asked it. It does not call Claude. `--questions` sets the length of the interview (30 by default), and the same seed always gives the same interview. The policies are:

- `goal_default`, the strategy in [planning/Goal.md](planning/Goal.md): take the main topics in random order, go down a level after each good answer, and when the answers are no longer good, or there is no level below, ask one question on each of the other subtopics there.
- `adaptive`, the policy the interview will use. It starts with one question on each main topic, using at most a quarter of the questions. Then it goes on in rounds. A round starts at the topic where one more answer is expected to add the most accuracy, counting its points (a topic with no answers counts as 0), and asks about it until its accuracy is 90 or mastery breaks down: one `Not met` or `Not answered`, or two `Partially met` in a row. After a `Not answered` the next round starts at another topic if there is one. A topic that reaches 90 and never broke down opens its subtopics, and the round goes down to one of them. When mastery breaks down in a subtopic, each subtopic beside it that has had no question yet gets one. The interview ends early only when every topic it may ask about is at 90.

`harness run` runs many such interviews and saves what each one scored. It does not call Claude. By default it runs 500 interviews of up to 30 questions for each policy with each kind of candidate, 7,000 in all, which takes a few minutes. Checking the estimated number of questions (below) takes about a third of that. `--policy` and `--profile` pick only one, and `--runs`, `--questions` and `--seed` change the rest. `--priors uniform` scores with an earlier version of the priors, and `--calibration none` without the correction of the chances. Without `--calibration`, it uses the latest version made for those priors, or none if there is none. It prints the averages of each group as soon as the group is done:

- `Mastery` and `Accuracy`: the two scores of the interview.
- `M*`: the Mastery Score if every claim of each topic that was reached had been asked. This is what the Mastery Score is checked against.
- `M_true`: the true mastery, over all topics. A short interview usually scores below it, because topics that were not reached count 0.

The results are in `harness\results.jsonl` in the data folder, one JSON object per line for each interview, about 13 MB by default. Besides the numbers above, each holds every topic that was reached: its score, its score if every claim had been asked (`pool_score`), its accuracy and the grades counted as `[Not met, Partially met, Met]`. `answered_reference` is `M*` if the candidate had also answered every one of those claims. Each run number has its own made up tree of at most 60 topics, the same one for every policy and kind of candidate (`tree_topics` is its size). Of every 10 runs, 7 are marked `training` and 3 `held_out`; later steps adjust the Accuracy Score on the first and test it only on the second. The results also name the scoring rule. Results from before a skipped question counted as wrong are refused by `harness fit` and `harness calibrate`, and `harness replay` no longer shows those interviews again, whatever `--priors` and `--calibration` it gets. For that, use the app as it was then: `git checkout f1c7ec5`, and `git checkout main` to come back. `harness replay` shows an interview again when it gets the `policy`, `profile`, `seed`, `questions`, `priors` and `calibration` of its result, such as `interviewer harness replay --policy adaptive --profile core_only --seed 1000001002 --questions 30 --priors v2 --calibration v2`. `questions_to_target` is the number of questions until the Accuracy Score first was 90, or `null` if it never was. `estimate_checks` holds the estimates made along the way, each with the number of questions until the score was next 90 (`needed`) when the interview goes on past its usual end; it is empty where they were not checked. A new `harness run` replaces the results and the report, but only once it has finished. If two run at the same time, both files are those of the last one to finish. (The empty `publishing.lock` beside them makes the two take turns.)

It also writes `harness\report.html`, beside the results. Open it in a browser to see how good the scores are, for each policy and kind of candidate, measured on the held out interviews only:

- how far the Mastery Score is from `M*`: the bias (too high or too low on average) and the error (the average distance), each marked as meeting its target or not. The target is about 30 minute interviews, so with fewer than 25 or more than 40 questions nothing is marked. `Bias if all answered` shows how much lower the score is than if the candidate had answered everything. Only `evasive` has a large one, because a skipped question counts as wrong by design;
- how many questions it takes until the Accuracy Score is 90;
- how well the app estimates the number of questions until the score is next 90, after 0, 10 and 20 questions, for the interviews below 90 at that point. (One that was at 90 can fall below it when a new topic is opened.) It plays the rest of the interview 40 times: the policy picks the questions, and the answers are drawn from what the answers so far say about each topic. The estimate is the middle one of the 40, with a range meant to hold 8 times in 10. `Needed` is how many questions it really took: these interviews go on past their usual end to find out. `never` there means that the policy ran out of questions first. As an estimate, `never` is a forecast and not a proof: at least half of the 40 ran out of questions, though others may have reached 90. This is checked only for `adaptive`, on the 60 held out interviews of the first 200 runs of each kind of candidate;
- whether the confidence in each topic can be trusted: of the topics given a 70% chance, about 70% should turn out right. Each plot compares the chance stated with how often it was right, and the gray strip is the target. A band of chances with fewer than 100 topics is not judged, and the result is `open` as long as one is left and no other band misses. `Average gap` sums a group up in one number: how far, in points, the chance stated for a topic is from how often its band was right. The two columns before it show the same for the uniform prior and for the fitted priors without the calibration, so that the three show what each step changed.

The report names the SHA-256 of the `results.jsonl` it is about. To check that the two belong together, compare it with `certutil -hashfile results.jsonl SHA256`.

`harness answers` makes the answers with which the real grader will be tested. **It calls Claude**, 3 to 9 times for each claim, so 30 to 90 times by default. Give it a workspace with a topic tree and a kind of candidate. For each claim the interviewer asks its question, and Claude, which is given the claim, answers in the way that fits what this candidate knows: `correct`, `partly correct`, `does not know` or `misconception`. Then a second conversation, which is not told that way, says what the answer reads as, and whether the question is fair. What only the question says does not count as knowledge. If the answer reads as something else, it is written again; if the question gives the answer away or does not test the claim, another one is asked. After 3 tries in all the claim is dropped. `(skips it)` marks a claim that an evasive candidate would not answer: here they say that they do not know, in place of silence. It prints each claim with its question, its answer and the check, and how many were dropped. Nothing is saved; `harness reference` (below) saves its own answers. `--claims` sets how many claims are picked at random from the whole tree (10 by default), and `--seed` picks other claims and another candidate. The same seed picks the same claims for every kind of candidate, but Claude's words differ each time.

`harness reference` tests the real grader on such answers. **It calls Claude**, 4 to 10 times for each claim, and by default it does every claim of the tree: 240 to 600 calls for 60 claims. It prints the number before it starts. For each claim it makes an answer as `harness answers` does, and the `grader` role's model grades it once, with the same instructions as after an interview and without being told what is right. The right grade is `Met` for `correct`, `Partially met` for `partly correct`, and `Not met` for the other two. At the end a table shows which grades each kind of answer got, and how many were right.

The grades are saved in the workspace, in `tier1\uniform_partial-1.json` for that kind of candidate and `--seed 1`. Each claim there has what the candidate truly knows (`truth`), how they answered (`kind`), the `right_grade` and the real `grade` side by side, with the question, the answer and the words that the grader quoted. For `evasive`, `if_answered` has skipped claims once more, answered as this candidate would if they did not skip them, for the score if nothing were skipped. They are counted in a table of their own. Skipped claims that would be answered `does not know` anyway are not repeated. `grade` is `null` for a claim that was dropped. Each claim is saved as soon as it is done, so if the run stops, the same command does the rest. It also tries the dropped claims again. To begin small, `--claims 5` does 5 claims picked at random, and a later run without it does the others. If the topic tree, a model or the app's instructions to Claude changed since, the file is not used and not replaced: move it away to make a new one.

`harness interview` tests the scores of a whole interview. **It calls Claude, and often**: several hundred times for 25 questions. The app's own interviewer, question policy, grader and scoring gate do what they do in the app, and Claude answers as a candidate of the kind you give, as in `harness answers`. Each answer is checked in the same way, together with what was said about the claim before a follow up; if none of 3 passes, the last one is given all the same, and the claim is named at the end. After `--questions` claims (25 by default, as in 30 minutes) the interview ends. Minutes do not count, because Claude answers faster than a person types. The other settings are the defaults of the app, not your own, and it does not matter whether the topic tree was looked over.

Then the claims that were not asked, in the topics that were reached, are answered and graded as in `harness reference`, whose file is used and filled. That gives `M*`, the Mastery Score if every claim of those topics had been asked. Claims that were asked keep the grade of the interview. If no answer about a claim passes the check, the right grade is taken for it, and the claim is named. The output has the Mastery Score beside `M*`, the same if nothing were skipped, and the true mastery over all topics. That one is mostly higher, because topics that a short interview does not reach count 0. Below that are the bias and the error of each kind of candidate, over all such interviews about this content with as many questions, then how many kinds of candidate that covers, the size of the topic tree, and how often the stated confidence in a topic was right, in bands (T-3). `harness\report.html` gets the same as a part of its own, marked against the target; `harness run` keeps that part. It is always about the content of the last `harness interview`, and names the settings that all its interviews have in common. Interviews from before a change of the topic tree, a model, the app's instructions, the question policy or the settings of the scores (such as new priors) are left out.

Only interviews that were fully checked are judged. If an answer did not pass the check, a question gave the answer away or did not test the claim, or a right grade was taken in place of a real one, the interview is listed apart, without marks: it is an indication, and no evidence for a target.

The interview is in the workspace, in `tier1\interviews`, with the same files as a real one, and does not show on the page Results. `uniform_partial-1-25.json` there has the result for that kind of candidate, `--seed 1` and 25 questions. If a run stops during the interview, the next one begins a new interview; if it stops later, the next one goes on from there. An interview that is done is not held again: another `--seed` gives another candidate.

`harness models` checks whether the model of a role is good enough. **It calls Claude, and often**: several hundred times by default. The roles `grader`, `interviewer` and `topic_modeler` each do the same work twice: with their own model, and with the next stronger one of the allowed models. The grader and the interviewer grade the same answers, about 30 claims picked at random. These are made first, as in `harness answers` for `uniform_partial`, but with questions from the strongest allowed model, so that a grader or an interviewer that does not work cannot stop the check. They are saved in the workspace, in `tier1\models-1.json` for `--seed 1`, and used again by later runs. A claim without a usable answer is left out for every model, and counted. If someone changed the file so that it contradicts itself, it is refused. The interviewer grades as during an interview, but without a follow up. What it asks next is not judged. The topic modeler builds a whole topic tree in a copy of the workspace, so yours stays as it is; the check counts how many of its answers passed the app's checks of the shape, and says nothing about how good the topics are.

For each role a table then shows how much was right or usable, how often Claude had to be asked again, the calls and the tokens (`From cache` counts those that Claude had read before, which cost much less), and the chosen model. That is the cheaper one that has 90% right, or 75% usable for the topic modeler and a finished tree. If neither has, it says `Not settled` and chooses none; the better one is then named for further tests only, not as a default. The grades settle nothing either with fewer than 20 usable answers, or if more than 1 in 5 of those asked for is missing: then the table is only an indication, as with a small `--claims`. The tokens include those of calls without a usable answer. With 30 answers one more or less is 3%, so for a close result run it again with `--seed 2`, or with more `--claims`. Nothing changes by itself: to use the chosen model, set it in `models.toml` (see Models below). `--role grader` checks only that role. The table is not saved, but the log has its numbers, as `tier1.models.end`, with the workspace, the version of the tree, the seed, the number of claims and the configured models. If a run stops, the roles that were done have their table already, and `--role` does the others.

`harness fit` fits new priors for the Accuracy Score on the training interviews of the last `harness run`: for each level of the tree, the starting assumption that makes the grades given there most likely. It does not call Claude. It prints them and saves them in `harness\priors.json` in the data folder, with what they were fitted on: the settings of that run, to repeat it, and the SHA-256 of its results. A level keeps the uniform prior, where every grade is equally likely, if it has fewer than 100 topics with 2 answers or more, or if its topics settle no prior. The output then gives the reason.

It does not change the app. The versions the app knows are in `src/interviewer/accuracy_priors`, and it uses the latest. To add one, copy `priors.json` there under the next number, such as `accuracy_priors_v3.json`. Never change or remove a version: scores that name it could not be worked out again. `v2` is the fit of `harness run --priors uniform` with its default settings, so those two commands give the same numbers again. `v1` cannot be fitted again: it is from when a claim that was `Not answered` was left out of the score.

`harness calibrate` fits a new correction of the chances on the training interviews of the last `harness run`. It does not call Claude. It compares the chance worked out for each topic with how often such chances were right, and finds the steps that come closest without ever turning a higher chance into a lower one. It uses only the interviews with the policy `adaptive`, which real interviews will use: how often a chance is right depends on when a policy leaves a topic, so the correction can make the chances of `goal_default` worse. It needs at least 1000 topics, about 60 `--runs` with every kind of candidate. It prints the steps and saves them in `harness\calibration.json` in the data folder, with what they were fitted on.

This does not change the app either. Its versions are in `src/interviewer/accuracy_calibration`, and a new one is added in the same way, such as `accuracy_calibration_v3.json`. A version is only used with the priors and the scoring rule it was fitted for, so new priors need a new calibration. `v2` is the fit of `harness run --calibration none` with priors `v2` and the other default settings. `v1` belongs to priors `v1` and to the rule from before a skipped question counted as wrong, so it is refused now, and priors `v1` have no calibration. The correction holds on average over all kinds of candidates together. For one kind alone the chances can still be too high or too low, as the report shows. The policy `adaptive` compares topics by the chances without the correction, because a step hides what one more answer adds, but a topic has reached 90 only when the corrected chance, the one that is shown, has.

## Speech to text

What turns spoken answers into text in an interview can also be tried on a recording:

```
interviewer transcribe tests\fixtures\spoken_answer.wav
```

The recording is one of a computer voice. The command makes no sound and does not call Claude. It takes the recording in as fast as it was spoken, and prints the text so far about once a second, each time with the seconds since the start. Then come the final text and how long it took once the answer was over. Whisper `base.en` does this on your computer, and no sound leaves it. The first time, it is downloaded from Hugging Face, about 150 MB; the voice benchmark below uses the same download. For a recording of your own, use a WAV file with 16-bit sound of one channel at 16000 Hz, such as those of the voice benchmark. With `--tree` and a `topics.json` file, Whisper is told the topics and the names from the code to expect.

Whisper may take at most 3 seconds for the end of an answer, or longer if more than 12 seconds of it are still waiting. If that is not enough, the last text before it is used, and the command says that some of the text can be missing. It says so too if Whisper reached the most words that fit into the time (`stt.capped` in the log). This limits the wait and not the work: Whisper cannot be stopped, so it finishes in the background and that text is thrown away. The command shows its result first and ends once Whisper is done, usually within seconds. The log has `stt.load`, `stt.partial` and `stt.final` with their times, never what was said. `stt.given_up` says that work was left behind, `stt.late` that it is done, and `stt.waiting` that a later answer had to wait for it.

### When an answer is over

An answer ends after 2.5 seconds of silence, so a shorter pause to think does not end it. The setting `turn_pause_ms` changes that: a lower value gives faster replies, a higher one more time to think. In an interview, a change counts from the next time you turn on the microphone. All of it, and the keys, can be tried on a recording in which the voice is silent for 2 seconds:

```
interviewer transcribe tests\fixtures\thinking_pause.wav
interviewer transcribe tests\fixtures\thinking_pause.wav --pause-ms 700
interviewer transcribe tests\fixtures\thinking_pause.wav --end-at 2
interviewer transcribe tests\fixtures\thinking_pause.wav --pause-ms 700 --hold 3 6
```

The first gives one answer. The second waits only 0.7 seconds, so the pause makes two answers of it. The third acts as if you pressed the end key at second 2, and the fourth as if you held the other key from second 3 to second 6, so that it is one answer again. After the recording, silence follows until the last answer is over.

Silero VAD, a small model that comes with the speech packages, tells speech from silence on your computer. Most of a silence is left out before Whisper gets the sound, because Whisper can hear words in it that nobody said. The log has `vad.load`, `vad.speech_start` and `vad.turn_end`, with what ended the answer (`silence` or `key`) and the longest pause in it.

## Voice benchmark

This measures how fast and how accurate the speech models are on this computer (roadmap R24). It is a test script, not part of the app. It needs a microphone and about 1 GB of downloads, and the virtual environment active. In either shell:

```
python -m pip install -r spikes/voice/requirements.txt
python spikes/voice/bench.py record
python spikes/voice/bench.py run
```

`record` shows 10 short passages and records you reading each one aloud, about 2 minutes in all. If you stop halfway, run it again to go on where you left off; `--again` replaces all recordings. They stay on this computer, in `voice\recordings` in the data folder, and are never sent to Claude.

`run` turns each recording into text 3 times with two sizes of Whisper, and compares the text with the passage. It also has the Kokoro voice speak 5 sentences 3 times. All of it is measured twice: alone, and while Claude Code writes long answers and a browser tab shows moving text. That uses about 10 to 30 calls to the `interviewer` role's model. While each model is measured, Claude must keep writing and the tab must stay in view: after 10 seconds without a sign of either, the run stops with the reason, because the numbers would not be under load. Close heavy programs and plug the laptop in first, and leave it alone while it runs.

It prints a table and the Whisper size to use, and saves both in `voice\bench.md` in the data folder, with the text that was heard wrong and the signs of the load. `Median` is the usual time to turn one whole passage into text, or until the first sentence can be heard. `Word errors` is the share of words that were changed, added or left out.

### What slows speech down

With the same setup and recordings, this finds out why speech gets slow while Claude Code and a browser are busy (roadmap R24a):

```
python spikes/voice/slowdown.py
```

It measures Whisper `base.en` and the Kokoro voice alone, with Claude Code busy, with the browser busy, and with both. With the browser it measures twice: `Full speed` is `yes` where the script forbids Windows to save power on it, which Windows may do to a program in the background. The voice runs with its default number of threads and with 4. Plug the laptop in, keep the browser tab in view when it opens, and leave the laptop alone while it runs, for roughly 10 minutes. It goes on by itself. If the tab was out of view, that step is repeated up to 2 times and then left out of the table. It uses Claude like `bench.py run` does.

The table is printed and saved in `voice\slowdown.md` in the data folder. For the voice it shows the seconds of work for each second of speech: above 1, the voice cannot keep up and pauses. `Processor` is its average speed, where 100% is its base speed; a laptop that gets hot or saves power drops. It is `unavailable` when Windows gave no valid number; the log then says why. `alone, again` is measured after the browser page has stopped. If it differs from `alone`, the laptop itself changed during the run, for example by heat, and the rows between are less comparable.

### Voice loop prototype

Talk with Claude in the browser and hear it answer (roadmap R25 and R25a). This is throwaway code that measures how long an answer takes and how fast the interviewer stops when you interrupt it. It needs a microphone. Install the packages first:

```
python -m pip install -r spikes/voice/requirements.txt
python spikes/voice/loop.py
```

A page opens at `http://127.0.0.1:8765`, in Chrome or Edge. Press Start, allow the microphone, and answer the interviewer's questions about a program you know. To interrupt it, just start to speak: it goes silent, Claude is stopped, and what you say is your next answer. If you go on before it has spoken, that works too. Your turn ends after 0.7 seconds of silence. Press Stop or close the tab when you are done. Each answer is one call to the `interviewer` role's model. What you say is turned into text on this computer, and the text is sent to Claude, but no sound is. Neither is saved.

| Option | Meaning |
|---|---|
| `--threads 4` | Threads for the voice. The default is one per core. |
| `--no-full-speed` | Lets Windows save power on the script, which makes speech much slower. To compare. |
| `--silence 1.2` | Seconds of silence that end your turn, if it cuts you off while you think. The wait grows by as much. |
| `--interrupt 0.9` | How sure the script must be that you speak before the interviewer stops, from 0 to 1. The default is 0.7. Raise it if the interviewer interrupts itself, because the microphone hears its voice; headphones help too. Lower it if you have to repeat yourself. |

The console then shows a table, also saved as `voice\loop-<date>-<time>.md` in the data folder. For each turn it has the seconds each stage took from the end of your speech to the first sound, and when the question was heard. `Transport` is what sound needs between the browser and the script, both ways. The question is what follows the sign `|` that Claude is told to write before it; a turn without exactly one sign shows `-`. `Work for 1 s of speech` above 1 means that the voice cannot keep up, and `Gaps` is the silence between sentences because of it.

Below the table are the interruptions, the greeting included: the seconds from the beginning of your voice to silence, how many were noticed, how many came while nothing was being spoken (these have no time), and how many had no words in them, such as a cough. Count how often you try to interrupt: the script cannot know about the times it missed. When your voice began is an estimate, and an echo of the interviewer's voice can make a time longer than it was. A turn in which you went on before the first sound has no row in the table, and the lines below it say how many there were.

## Settings

Every setting has a default, so no settings file is needed. To change one, run `interviewer serve` and click **Settings**. The page shows what each setting is for, its default and where its value comes from, and saves your changes in `interviewer.toml`, in the folder you ran `interviewer` from (git ignores it). Your own comments in the file stay. Commands that you run in that folder use the new values at once; the running app does so after you start it again, and the page says which ones are waiting for that. Those of the interview, the last four below, are used by the next interview you start.

You can also write the file yourself, or set the environment variable, which wins over the file: the page shows such a setting, but cannot change it. `interviewer config show` prints the settings in effect and where each came from. A wrong value or a misspelled name stops the app with the reason.

| In `interviewer.toml` | Environment variable | Default | Meaning |
|---|---|---|---|
| `data_dir` | `INTERVIEWER_DATA_DIR` | `~/ai-interviewer-data` | Folder for everything the app saves. A full path, or one starting with `~` (your user folder). |
| `console_log_level` | `INTERVIEWER_CONSOLE_LOG_LEVEL` | `WARNING` | Least serious log lines shown on the console: `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `file_log_level` | `INTERVIEWER_FILE_LOG_LEVEL` | `INFO` | The same, for the log file. |
| `max_topics` | `INTERVIEWER_MAX_TOPICS` | `60` | The most topics that `topics plan` and `topics build` may make, 3 to 500. The scores were tested on trees of up to 60. |
| `max_levels` | `INTERVIEWER_MAX_LEVELS` | `4` | The most levels of topics and subtopics, 1 to 4. |
| `max_summary_chars` | `INTERVIEWER_MAX_SUMMARY_CHARS` | `400000` | How many characters of summaries `topics plan` and `topics build` may give to Claude at once, 10000 to 10000000. 400000 is about 100,000 tokens. Content with more is refused. With a much higher value the model may not be able to take it all in, and the command then fails. |
| `port` | `INTERVIEWER_PORT` | `8760` | The port of the app's page, 1024 to 65535. |
| `language` | `INTERVIEWER_LANGUAGE` | `ENGLISH` | The language of an interview. Only English so far. |
| `interview_minutes` | `INTERVIEWER_INTERVIEW_MINUTES` | `30` | How long an interview takes, 1 to 240. |
| `target_accuracy` | `INTERVIEWER_TARGET_ACCURACY` | `90` | How sure, in percent, an interview wants to be of a topic before it leaves it, 1 to 100. Lower it if interviews reach too few topics in their time. |
| `accuracy_margin` | `INTERVIEWER_ACCURACY_MARGIN` | `10` | How many points, up or down, the score of a topic may be off and still count as right for the Accuracy Score, 1 to 50. It was tested and corrected for 10 only. |
| `turn_pause_ms` | `INTERVIEWER_TURN_PAUSE_MS` | `2500` | How long you can be silent before a spoken answer counts as finished, in milliseconds, 300 to 20000. A change counts from the next time you turn on the microphone. |

Example (single quotes, so the backslashes in Windows paths are kept):

```toml
data_dir = 'D:\interviewer-data'
console_log_level = 'INFO'
max_topics = 40
```

To use a settings file somewhere else, set `INTERVIEWER_CONFIG` to its path. The log is `logs\interviewer.log` in the data folder, one JSON object per line; it rolls over at 5 MB and keeps the last 5 files.

The page reads the settings with `GET /api/settings` and changes them with `PATCH /api/settings`, which gets only those that are changed, as `{"changes": {"max_topics": 40}}`. If one of them is wrong, none is saved.

## Models

Each job (role) uses the cheapest Claude model that should do it. To change one, create `models.toml` beside `interviewer.toml`, or in the folder you run `interviewer` from if you have no settings file (git ignores it), and list only the roles you want to change. `interviewer config models` prints the model of every role and where it came from.

| Role | Default | Job |
|---|---|---|
| `interviewer` | `claude-haiku-5-5` | Asks the questions and gives the provisional grades |
| `chunk_summarizer` | `claude-haiku-5-5` | Summarizes pieces of large content |
| `tier1_answerer` | `claude-haiku-5-5` | Plays the candidate in test interviews |
| `topic_modeler` | `claude-sonnet-5-6` | Builds the topic tree |
| `grader` | `claude-sonnet-5-6` | Final grading |

Example:

```toml
[models]
grader = "claude-opus-5-6"
```

Only allowed models can be used. By default these are `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-sonnet-5-6`, `claude-opus-5-5` and `claude-opus-5-6`. To change the list, set `allowed_models` above the `[models]` line. It replaces the default list, so name every model you want, with its full name and version (`claude-opus-latest` is refused):

```toml
allowed_models = ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"]

[models]
grader = "claude-opus-5-6"
```

If a role's model is not on the list, or the list holds a Fable model, the app refuses to start and names the line.

### Usage caps

Caps stop a run before it uses up your plan. They are optional, and none are set by default. A cap is a number of Claude calls (prompts sent, and each time Claude goes on after it looked something up) per run (one start of the app) or per day (midnight to midnight, all runs together), for one model or for `all` models together. Set any of them in `models.toml`:

```toml
[caps.run]
all = 200

[caps.day]
all = 500
claude-opus-5-6 = 50
```

When a cap is reached, the app stops before the next call and says which cap it was and how to go on. (`topics summarize`, `topics plan` and `topics build` can go over it by up to 3 calls for each run in a rare case, described there.) Every call is counted, with or without caps, in `model_calls.db` in the data folder. A call that fails or is interrupted counts too. `interviewer config models` prints the caps and today's calls.

## Checks

With the virtual environment active, run every check (tests with coverage, lint, format check and type check):

```
scripts\check.bat
```

It ends with `CHECK PASSED`, or with what failed, the names of the failed tests among it, and `CHECK FAILED`. The tests run on up to 8 cores at once. The few that depend on time are marked `alone` and run after the others, one at a time, so a busy computer does not fail them. At the end it compares the tests that ran with all tests there are, and fails if one did not run. A test that needs Claude or a microphone would be marked `manual`, left out and run by hand; there is none so far. Four tests use the real Whisper, which is downloaded the first time, about 150 MB. One of them has the real Kokoro voice speak to it, without a sound, and downloads that too if it is not in `ai-interviewer-data\voice\models` in your user folder yet, about 350 MB. The tests of the page run it in Microsoft Edge, which is part of Windows, without showing a window.

## Changing the page

The page's source is TypeScript in `web`. The app serves the bundle made from it, `src\interviewer\static\app.js`, which is in the repository, so running the app and its checks needs no Node.js. Only after a change in `web` do you need [Node.js](https://nodejs.org/) 22 or later, to make the bundle again:

```
cd web
npm ci
npm run build
```

The check fails when the bundle does not belong to the sources.
