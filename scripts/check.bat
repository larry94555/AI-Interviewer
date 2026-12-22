@echo off
rem Runs every check: tests with coverage, lint, format check and type check.
rem Run from the repository root with the virtual environment active.
setlocal
set FAILED=0

echo === Tests and coverage ===
python -m pytest -m "not manual" --cov --cov-report=term-missing
if errorlevel 1 set FAILED=1

echo === Lint (ruff check) ===
python -m ruff check .
if errorlevel 1 set FAILED=1

echo === Format check (ruff format --check) ===
python -m ruff format --check .
if errorlevel 1 set FAILED=1

echo === Type check (mypy) ===
python -m mypy
if errorlevel 1 set FAILED=1

if "%FAILED%"=="1" (
    echo CHECK FAILED
    exit /b 1
)
echo CHECK PASSED
exit /b 0
