import { spawn } from "child_process";
import { existsSync } from "fs";
import { join, resolve } from "path";

import { NextResponse } from "next/server";

const BACKEND_PORT = 8003;
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
const PYTHON = process.platform === "win32" ? "python" : "python3";

export async function POST() {
  try {
    const backendDir = resolve(process.cwd(), "..", "backend");

    if (!existsSync(backendDir)) {
      return NextResponse.json(
        { status: "error", message: `Backend directory not found: ${backendDir}` },
        { status: 500 },
      );
    }

    if (await checkHealth()) {
      return NextResponse.json({ status: "already_running", port: BACKEND_PORT });
    }

    spawnBackend(backendDir);

    return NextResponse.json({ status: "started", port: BACKEND_PORT });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return NextResponse.json({ status: "error", message }, { status: 500 });
  }
}

export async function GET() {
  const up = await checkHealth();
  return NextResponse.json({ running: up, port: BACKEND_PORT });
}

function spawnBackend(cwd: string) {
  const uvicornCmd = `${PYTHON} -m uvicorn video_forge.app:create_app --factory --host 127.0.0.1 --port ${BACKEND_PORT} --reload`;

  let child;
  const env = { ...process.env, PYTHONPATH: join(cwd, "src") };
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
