import { exec } from "child_process";
import { promisify } from "util";

import { NextResponse } from "next/server";

const execAsync = promisify(exec);
const BACKEND_PORT = 8003;
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;

export async function POST() {
  try {
    if (!(await checkHealth())) {
      return NextResponse.json({ status: "not_running", port: BACKEND_PORT });
    }

    // Try the HTTP endpoint first (graceful; works if the backend has the route)
    const graceful = await tryGracefulShutdown();

    if (graceful) {
      // Wait for the process to actually exit (up to 8 s)
      const died = await waitForDown(8_000);
      if (died) {
        return NextResponse.json({ status: "shutdown_ok", port: BACKEND_PORT });
      }
    }

    // Graceful either failed or timed out -- force kill by port
    await killPortProcess(BACKEND_PORT);
    const killed = await waitForDown(5_000);

    return NextResponse.json({
      status: killed ? "killed" : "timeout",
      port: BACKEND_PORT,
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ status: "error", message }, { status: 500 });
  }
}

export async function GET() {
  const up = await checkHealth();
  return NextResponse.json({ running: up, port: BACKEND_PORT });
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
