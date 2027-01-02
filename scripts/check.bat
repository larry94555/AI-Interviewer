@echo off
rem Runs every check: tests with coverage, lint, format check and type check.
rem Run from the repository root with the virtual environment active.
setlocal
set FAILED=

python -c "import xdist" 2>nul
if errorlevel 1 (
    echo The package pytest-xdist is missing. Install it with this command, then run the check again:
    echo python -m pip install -r requirements.txt -e .
    echo CHECK FAILED
    exit /b 1
)

rem The tests come last, so that the end of the output says how many ran and which ones failed.
echo === Lint (ruff check) ===
python -m ruff check .
if errorlevel 1 set FAILED=%FAILED% lint

echo === Format check (ruff format --check) ===
python -m ruff format --check .
if errorlevel 1 set FAILED=%FAILED% format

echo === Type check (mypy) ===
python -m mypy
if errorlevel 1 set FAILED=%FAILED% types

echo === Tests and coverage ===
python scripts\run_tests.py
if errorlevel 1 set FAILED=%FAILED% tests-or-coverage

if defined FAILED (
    echo Failed:%FAILED%
    echo CHECK FAILED
    exit /b 1
)
echo CHECK PASSED
exit /b 0
