from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
STATUS_DIR = REPO_ROOT / "openclaw" / "video-forge" / "status"
STATUS_DIR.mkdir(parents=True, exist_ok=True)


def run_git_status() -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "status", "--short"],
            check=False,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()
    except Exception as exc:
        return f"git status unavailable: {exc}"


now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
git_status = run_git_status()
summary = {
    "timestamp": now,
    "repo": str(REPO_ROOT),
    "git_status": git_status.splitlines()[:40],
    "next_action": "Continue highest-priority VideoForge core pipeline task per AGENTS.md",
}

(STATUS_DIR / "agent-loop.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
(STATUS_DIR / "last-dev-cycle.md").write_text(
    "\n".join([
        f"# VideoForge dev cycle",
        f"",
        f"- Time: {now}",
        f"- Repo: `{REPO_ROOT}`",
        f"- Git changes:",
        *( [f"  - {line}" for line in git_status.splitlines()[:20]] or ["  - clean or unavailable"] ),
        f"- Next action: Continue highest-priority VideoForge core pipeline task per AGENTS.md",
    ]),
    encoding="utf-8",
)
print(json.dumps(summary, indent=2))
