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
```

## Checks

With the virtual environment active, run every check (tests with coverage, lint, format check and type check):

```
scripts\check.bat
```

It ends with `CHECK PASSED` or `CHECK FAILED`. Tests marked `manual` (they need Claude or a microphone) are left out; they are run by hand.
