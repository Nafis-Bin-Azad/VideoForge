@echo off
rem VideoForge command line. Works from any folder, also without activating Python.
"%~dp0backend\.venv\Scripts\python.exe" -m video_forge.studio_cli %*
