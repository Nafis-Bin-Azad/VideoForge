"""Launcher checks that never look at or touch the real services. Run with pytest."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import services


def test_a_reused_process_number_is_not_ours(monkeypatch, tmp_path):
    monkeypatch.setattr(services, "RUNTIME", tmp_path)
    own = psutil.Process()
    record = services.identity(own)
    services.record_path("backend").write_text(json.dumps(record))
    assert services.managed("backend") == own

    def denied(proc):
        raise psutil.AccessDenied(proc.pid)

    monkeypatch.setattr(services, "identity", denied)
    services.record_path("backend").write_text(json.dumps(record | {"created": record["created"] - 60}))
    assert services.managed("backend") is None
    # The same start time means it is ours, for example started as administrator. Say so instead of hiding it.
    services.record_path("backend").write_text(json.dumps(record))
    with pytest.raises(psutil.AccessDenied):
        services.managed("backend")


@pytest.mark.parametrize("name", ["Start_VideoForge.bat", "Stop_VideoForge.bat"])
@pytest.mark.parametrize("code,args,waits", [(1, [], True), (0, [], False), (1, ["-NoBrowser"], False)])
def test_a_failed_double_click_keeps_its_message(tmp_path, name, code, args, waits):
    shutil.copy(services.ROOT / name, tmp_path)
    scripts = tmp_path / "backend/.venv/Scripts"
    scripts.mkdir(parents=True)
    venv = Path(sys.executable).parents[1]
    shutil.copy(sys.executable, scripts / "python.exe")
    shutil.copy(venv / "pyvenv.cfg", scripts.parent)
    (tmp_path / "scripts/windows").mkdir(parents=True)
    (tmp_path / "scripts/windows/services.py").write_text(f"import sys; print('reason'); sys.exit({code})")
    done = subprocess.run(["cmd", "/c", str(tmp_path / name), *args], input="\n", capture_output=True, text=True,
                          timeout=30, env=os.environ | {"PROMPT": "$G"})
    assert done.returncode == code and "reason" in done.stdout
    assert ("Press any key" in done.stdout) is waits
