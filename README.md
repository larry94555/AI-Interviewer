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

## Use

With the virtual environment active, in either shell:

```
interviewer --version
interviewer config show
```

## Settings

Every setting has a default, so no settings file is needed. To change one, create `interviewer.toml` in the folder you run `interviewer` from (git ignores it), or set the environment variable, which wins over the file. `interviewer config show` prints the settings in effect and where each came from. A wrong value or a misspelled name stops the app with the reason.

| In `interviewer.toml` | Environment variable | Default | Meaning |
|---|---|---|---|
| `data_dir` | `INTERVIEWER_DATA_DIR` | `~/ai-interviewer-data` | Folder for everything the app saves. A full path, or one starting with `~` (your user folder). |
| `console_log_level` | `INTERVIEWER_CONSOLE_LOG_LEVEL` | `WARNING` | Least serious log lines shown on the console: `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `file_log_level` | `INTERVIEWER_FILE_LOG_LEVEL` | `INFO` | The same, for the log file. |

Example (single quotes, so the backslashes in Windows paths are kept):

```toml
data_dir = 'D:\interviewer-data'
console_log_level = 'INFO'
```

To use a settings file somewhere else, set `INTERVIEWER_CONFIG` to its path. The log is `logs\interviewer.log` in the data folder, one JSON object per line; it rolls over at 5 MB and keeps the last 5 files.

## Checks

With the virtual environment active, run every check (tests with coverage, lint, format check and type check):

```
scripts\check.bat
```

It ends with `CHECK PASSED` or `CHECK FAILED`. Tests marked `manual` (they need Claude or a microphone) are left out; they are run by hand.
