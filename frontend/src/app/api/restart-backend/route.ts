import { exec, spawn } from "child_process";
import { existsSync } from "fs";
import { join, resolve } from "path";
import { promisify } from "util";

import { NextResponse } from "next/server";

const execAsync = promisify(exec);
const BACKEND_PORT = 8003;
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
const PYTHON = process.platform === "win32" ? "python" : "python3";

export async function POST() {
  try {
    // ── Step 1: shut down whatever is running ──────────────────────────
    if (await checkHealth()) {
      const graceful = await tryGracefulShutdown();
      if (!graceful) {
        await killPortProcess(BACKEND_PORT);
      }

      const died = await waitForDown(10_000);
      if (!died) {
        await killPortProcess(BACKEND_PORT);
        await waitForDown(3_000);
      }
    }

    // ── Step 2: spawn a fresh backend ──────────────────────────────────
    const backendDir = resolve(process.cwd(), "..", "backend");
    if (!existsSync(backendDir)) {
      return NextResponse.json(
        { status: "error", message: `Backend directory not found: ${backendDir}` },
        { status: 500 },
      );
    }

    spawnBackend(backendDir);

    return NextResponse.json({ status: "restarted", port: BACKEND_PORT });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ status: "error", message }, { status: 500 });
  }
}

function spawnBackend(cwd: string) {
  const uvicornCmd = `${PYTHON} -m uvicorn video_forge.app:create_app --factory --host 127.0.0.1 --port ${BACKEND_PORT} --reload`;

  const env = { ...process.env, PYTHONPATH: join(cwd, "src") };
  let child;
  if (process.platform === "win32") {
    child = spawn("cmd.exe", ["/d", "/s", "/c", uvicornCmd], {
      cwd,
      detached: true,
      stdio: "ignore",
      shell: false,
      env,
    });
  } else {
    child = spawn(PYTHON, [
      "-m", "uvicorn", "video_forge.app:create_app",
      "--factory", "--host", "127.0.0.1", "--port", String(BACKEND_PORT), "--reload",
    ], { cwd, detached: true, stdio: "ignore", shell: false, env });
  }
  child.unref();
  return child;
}

async function tryGracefulShutdown(): Promise<boolean> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/admin/shutdown`, {
      method: "POST",
      signal: AbortSignal.timeout(5_000),
    });
    return res.ok;
  } catch {
    return false;
  }
}

async function waitForDown(ms: number): Promise<boolean> {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline) {
    await sleep(500);
    if (!(await checkHealth())) return true;
  }
  return false;
}

async function killPortProcess(port: number): Promise<void> {
  try {
    if (process.platform === "win32") {
      const { stdout } = await execAsync(
        `netstat -ano | findstr ":${port} "`,
      );
      const pids = new Set<string>();
      for (const line of stdout.trim().split("\n")) {
        const parts = line.trim().split(/\s+/);
        const pid = parts[parts.length - 1];
        if (pid && /^\d+$/.test(pid) && pid !== "0") pids.add(pid);
      }
      for (const pid of pids) {
        await execAsync(`taskkill /F /PID ${pid}`).catch(() => {});
      }
    } else {
      await execAsync(`lsof -ti :${port} | xargs kill -9`).catch(() => {});
    }
  } catch {
    // Best-effort
  }
}

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

async function checkHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/health`, {
      signal: AbortSignal.timeout(2_000),
    });
    return res.ok;
  } catch {
    return false;
  }
}
