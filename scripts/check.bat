@echo off
rem Runs every check: tests with coverage, lint, format check and type check.
rem Run from the repository root with the virtual environment active.
setlocal
set FAILED=0

python -c "import xdist" 2>nul
if errorlevel 1 (
    echo The package pytest-xdist is missing. Install it with this command, then run the check again:
    echo python -m pip install -r requirements.txt -e .
    echo CHECK FAILED
    exit /b 1
)

echo === Tests ===
rem First the tests that can share the computer, on several cores at once. Then, one at a time,
rem those marked "alone". The second run adds its coverage and judges that of both together.
python -m pytest --cache-clear -m "not manual and not alone" -n auto --maxprocesses 8 --dist worksteal --cov --cov-report= --cov-fail-under=0
if errorlevel 1 set FAILED=1

echo === Tests that measure time, and the coverage of all tests ===
python -m pytest -m "alone and not manual" --cov --cov-append --cov-report=term-missing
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
    echo === Failed tests of both runs, if any ===
    python -m pytest --last-failed --last-failed-no-failures none --collect-only -q
    echo CHECK FAILED
    exit /b 1
)
echo CHECK PASSED
exit /b 0
