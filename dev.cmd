@echo off
rem The development commands: dev --help (scripts/dev.py)
uv run --quiet "%~dp0scripts\dev.py" %*
