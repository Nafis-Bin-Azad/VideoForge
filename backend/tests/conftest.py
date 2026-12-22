"""Tests never touch the owner's studio folder. This has to run before any studio module is imported."""
import os
import tempfile

os.environ["VIDEOFORGE_STUDIO"]=tempfile.mkdtemp(prefix="videoforge-tests-")
