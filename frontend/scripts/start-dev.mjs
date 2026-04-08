#!/usr/bin/env node
/**
 * Development startup script.
 * Launches the Python backend (uvicorn), Ollama, and Next.js together.
 *
 * Startup lifecycle for each service:
 *   1. Check if it is already running (probe health endpoint / port).
 *   2. If running AND passes a deep health check → reuse it.
 *   3. If running BUT deep health fails → graceful shutdown first, then restart.
 *   4. If port is in use but not responding → force-kill by port, then restart.
 *   5. If not running at all → start fresh.
 *
 * Kills all managed child processes on CTRL+C / process exit.
 *
 * Environment variables:
 *   SKIP_SERVICE_CHECK=1  Skip interactive prompts (for CI / scripts).
 *   OLLAMA_MODEL=<name>   Override the expected Ollama model (default: qwen3:14b).
 */

import { createInterface } from "readline";
import { execSync, spawn } from "child_process";
import { existsSync } from "fs";
import { createServer } from "net";
import { dirname, join, resolve } from "path";
import { fileURLToPath } from "url";

const __dirname = dirname(fileURLToPath(import.meta.url));

const ROOT = resolve(__dirname, "../..");
const BACKEND_DIR = resolve(ROOT, "backend");
const BACKEND_SRC = join(BACKEND_DIR, "src");
const backendEnv = { ...process.env, PYTHONPATH: BACKEND_SRC };

const BACKEND_PORT = 8003;
const OLLAMA_PORT = 11434;
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
const HEALTH_URL = `${BACKEND_URL}/api/health`;
const HEALTH_DETAILED_URL = `${BACKEND_URL}/api/health/detailed`;
const OLLAMA_URL = `http://127.0.0.1:${OLLAMA_PORT}/api/tags`;
const EXPECTED_OLLAMA_MODEL = process.env.OLLAMA_MODEL ?? "qwen3:14b";

const c = {
  reset: "\x1b[0m",
  bold: "\x1b[1m",
  cyan: "\x1b[36m",
  green: "\x1b[32m",
  yellow: "\x1b[33m",
  red: "\x1b[31m",
  blue: "\x1b[34m",
  magenta: "\x1b[35m",
};

function tag(label, colour) {
  return `${colour}${c.bold}[${label}]${c.reset}`;
}

function log(label, colour, ...args) {
  console.log(tag(label, colour), ...args);
}

const IS_WIN = process.platform === "win32";
const PYTHON = IS_WIN ? "python" : "python3";

// ── Utility: probe a URL ──────────────────────────────────────────────────────
async function probe(url, timeoutMs = 2_000) {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(timeoutMs) });
    return res.ok;
  } catch {
    return false;
  }
}

// ── Utility: fetch JSON from a URL ────────────────────────────────────────────
async function fetchJson(url, options = {}, timeoutMs = 8_000) {
  const res = await fetch(url, {
    ...options,
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return res.json();
}

// ── Deep health check ─────────────────────────────────────────────────────────
/**
 * Calls /api/health/detailed. Returns:
 *   { reachable: true,  status: "ok"|"degraded", db: bool, llm: bool }
 *   { reachable: false }
 */
async function probeDetailedHealth(timeoutMs = 6_000) {
  try {
    const data = await fetchJson(HEALTH_DETAILED_URL, {}, timeoutMs);
    return {
      reachable: true,
      status: data.status ?? "degraded",
      db: data.db === true,
      llm: data.llm === true,
    };
  } catch {
    return { reachable: false };
  }
}

// ── Utility: check if a binary exists on PATH ─────────────────────────────────
function whichSync(bin) {
  try {
    const cmd = IS_WIN ? `where ${bin}` : `which ${bin}`;
    execSync(cmd, { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

// ── Poll until a URL responds OK ──────────────────────────────────────────────
async function waitForUrl(url, timeoutMs = 60_000, intervalMs = 1_500) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await probe(url)) return true;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return false;
}

// ── Check if a TCP port is in use ─────────────────────────────────────────────
function isPortInUse(port) {
  return new Promise((resolve) => {
    const server = createServer();
    server.once("error", () => resolve(true));
    server.once("listening", () => {
      server.close(() => resolve(false));
    });
    server.listen(port, "127.0.0.1");
  });
}

// ── Wait until a port is free ─────────────────────────────────────────────────
async function waitPortFree(port, timeoutMs = 15_000, intervalMs = 500) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (!(await isPortInUse(port))) return true;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return false;
}

// ── Kill every process listening on a port ────────────────────────────────────
function killProcessesOnPort(port) {
  if (IS_WIN) {
    let output = "";
    try {
      output = execSync(`netstat -ano`, {
        encoding: "utf8",
        stdio: ["pipe", "pipe", "pipe"],
      });
    } catch {
      return;
    }

    // Match lines that contain the local address with the target port
    const portRe = new RegExp(`\\s+(?:127\\.0\\.0\\.1|0\\.0\\.0\\.0):${port}\\s+`);
    const pids = new Set(
      output
        .split(/\r?\n/)
        .filter((l) => portRe.test(l) && /LISTEN/.test(l))
        .map((l) => l.trim().split(/\s+/).at(-1))
        .filter((p) => p && /^\d+$/.test(p) && p !== "0")
    );

    for (const pid of pids) {
      try {
        execSync(`taskkill /F /PID ${pid}`, { stdio: "ignore" });
        log("DEV", c.yellow, `Killed stale process PID ${pid} on port ${port}`);
      } catch {
        // Process may have already exited
      }
    }
  } else {
    // POSIX: lsof -ti:<port> lists PIDs; kill -9 each
    try {
      const pids = execSync(`lsof -ti:${port}`, {
        encoding: "utf8",
        stdio: ["pipe", "pipe", "pipe"],
      })
        .trim()
        .split(/\s+/)
        .filter(Boolean);

      for (const pid of pids) {
        try {
          execSync(`kill -9 ${pid}`, { stdio: "ignore" });
          log("DEV", c.yellow, `Killed stale process PID ${pid} on port ${port}`);
        } catch { /* already gone */ }
      }
    } catch { /* lsof not found or no processes */ }
  }
}

// ── Gracefully ask the running backend to shut down ───────────────────────────
async function requestBackendShutdown(timeoutMs = 8_000) {
  try {
    await fetchJson(`${BACKEND_URL}/api/admin/shutdown`, { method: "POST" }, 4_000);
    log("DEV", c.yellow, "Sent shutdown request to existing backend — waiting for it to stop…");
    const freed = await waitPortFree(BACKEND_PORT, timeoutMs);
    if (!freed) {
      log("DEV", c.yellow, "Backend did not stop gracefully — force-killing by port.");
      killProcessesOnPort(BACKEND_PORT);
      await waitPortFree(BACKEND_PORT, 5_000);
    }
  } catch {
    // Backend may have already died; fall through to port-kill
    killProcessesOnPort(BACKEND_PORT);
    await waitPortFree(BACKEND_PORT, 5_000);
  }
}

// ── Log-line filters ──────────────────────────────────────────────────────────
const UI_SUPPRESS = [
  /^\s*(GET|POST|PUT|DELETE|PATCH|HEAD)\s+\/api\/start-backend\s+200\s/,
  /^\s*(GET|POST)\s+\/_next\/static\//,
  /^\s*(GET|POST|PUT|DELETE|PATCH|HEAD)\s+\S+\s+304\s/,
];

const API_SUPPRESS = [
  /INFO:\s+\S+\s+-\s+"(GET|POST)\s+\/api\/start-backend[^"]*"\s+200/,
  /INFO:\s+\S+\s+-\s+"(GET|POST)\s+\/api\/health[^"]*"\s+200/,
  /INFO:\s+connection open$/,
];

function shouldSuppress(label, line) {
  const patterns = label === "UI" ? UI_SUPPRESS : label === "API" ? API_SUPPRESS : [];
  return patterns.some((re) => re.test(line));
}

// ── Spawn a child process with prefixed stdio ─────────────────────────────────
function spawnWithPrefix(label, colour, cmd, args, opts = {}) {
  const child = spawn(cmd, args, {
    stdio: ["inherit", "pipe", "pipe"],
    shell: false,
    ...opts,
  });

  const prefix = tag(label, colour) + " ";

  child.stdout?.on("data", (d) =>
    d.toString().split(/\r?\n/).filter(Boolean)
      .forEach((line) => {
        if (!shouldSuppress(label, line)) {
          process.stdout.write(prefix + line + "\n");
        }
      })
  );

  child.stderr?.on("data", (d) =>
    d.toString().split(/\r?\n/).filter(Boolean)
      .forEach((line) => {
        if (!shouldSuppress(label, line)) {
          process.stderr.write(prefix + line + "\n");
        }
      })
  );

  child.on("exit", (code, signal) => {
    if (code !== 0 && code !== null) {
      log(label, colour, `exited with code ${code} (signal: ${signal})`);
    }
  });

  return child;
}

// ── Graceful shutdown ─────────────────────────────────────────────────────────
function setupShutdown(processes) {
  let shutting = false;

  function shutdown(sig) {
    if (shutting) return;
    shutting = true;
    log("DEV", c.yellow, `Received ${sig}, shutting down…`);
    for (const p of processes) {
      if (!p.killed) {
        try { p.kill("SIGTERM"); } catch { /* ignore */ }
      }
    }
    setTimeout(() => process.exit(0), 2_000);
  }

  process.on("SIGINT", () => shutdown("SIGINT"));
  process.on("SIGTERM", () => shutdown("SIGTERM"));

  if (IS_WIN) {
    process.on("exit", () => {
      for (const p of processes) {
        try { p.kill(); } catch { /* ignore */ }
      }
    });
  }
}

// ── Interactive readline prompt ───────────────────────────────────────────────
function readLineOnce(prompt) {
  return new Promise((resolve) => {
    const rl = createInterface({ input: process.stdin, output: process.stdout });
    rl.question(prompt, (answer) => {
      rl.close();
      resolve(answer);
    });
  });
}

/**
 * Ask the user whether to proceed when a service failed to start.
 * Returns true to proceed, false to abort.
 */
async function askProceed(serviceName, reason, affectedFeatures) {
  const skip = process.env.SKIP_SERVICE_CHECK === "1";

  if (skip) {
    log("DEV", c.yellow,
      `${serviceName} is not ready (${reason}). SKIP_SERVICE_CHECK=1 — proceeding anyway.`
    );
    return true;
  }

  if (!process.stdin.isTTY) {
    log("DEV", c.red,
      `${serviceName} failed to start: ${reason}. Non-interactive terminal — aborting.`
    );
    log("DEV", c.yellow, `  Affected features: ${affectedFeatures}`);
    log("DEV", c.yellow, `  Run with SKIP_SERVICE_CHECK=1 to skip this check and continue anyway.`);
    return false;
  }

  console.log("");
  console.log(`${c.yellow}${c.bold}⚠  WARNING: ${serviceName} failed to start${c.reset}`);
  console.log(`   Reason  : ${c.red}${reason}${c.reset}`);
  console.log(`   Affects : ${affectedFeatures}`);
  console.log(`   You can fix this and restart later from Settings in the UI.`);
  console.log("");

  const answer = await readLineOnce(`   Proceed without ${serviceName}? (y/N) `);
  console.log("");
  return answer.trim().toLowerCase() === "y";
}

// ── Spawn a fresh uvicorn backend ─────────────────────────────────────────────
function spawnBackend() {
  const uvicornArgs = [
    "-m", "uvicorn", "video_forge.app:create_app",
    "--factory",
    "--host", "127.0.0.1",
    "--port", String(BACKEND_PORT),
    "--reload",
    "--no-access-log",
  ];
  const uvicornCmd = `${PYTHON} ${uvicornArgs.join(" ")}`;

  if (IS_WIN) {
    return spawnWithPrefix("API", c.blue, "cmd.exe",
      ["/d", "/s", "/c", uvicornCmd],
      { cwd: BACKEND_DIR, shell: false, env: backendEnv },
    );
  }
  return spawnWithPrefix("API", c.blue, PYTHON,
    uvicornArgs,
    { cwd: BACKEND_DIR, shell: false, env: backendEnv },
  );
}

// ── Service launchers ─────────────────────────────────────────────────────────

/**
 * Ensure the backend is running and healthy.
 *
 * Returns { process, status, health } where:
 *   status: "reused" | "restarted" | "started" | "timeout"
 *   health: the result of probeDetailedHealth(), or null if not reachable yet
 */
async function ensureBackend() {
  const alive = await probe(HEALTH_URL);

  if (alive) {
    // Backend is responding — do a deep health check
    const health = await probeDetailedHealth();
    if (health.reachable && health.status === "ok") {
      log("DEV", c.green,
        `Backend already running on port ${BACKEND_PORT} and healthy — reusing.`
      );
      return { process: null, status: "reused", health };
    }

    // Backend is alive but degraded — restart it cleanly
    const reason = health.reachable
      ? `degraded (db=${health.db}, llm=${health.llm})`
      : "detailed health check unreachable";
    log("DEV", c.yellow,
      `Backend running on port ${BACKEND_PORT} but not fully healthy (${reason}) — restarting.`
    );
    await requestBackendShutdown();
  } else {
    // Not responding — check if something else is squatting on the port
    const portBusy = await isPortInUse(BACKEND_PORT);
    if (portBusy) {
      log("DEV", c.yellow,
        `Port ${BACKEND_PORT} in use but not responding — force-killing stale process.`
      );
      killProcessesOnPort(BACKEND_PORT);
      await waitPortFree(BACKEND_PORT, 5_000);
    }
  }

  // Start a fresh backend
  log("API", c.blue, "Starting Python backend…");
  const child = spawnBackend();

  log("DEV", c.cyan, "Waiting for backend to be ready…");
  const ready = await waitForUrl(HEALTH_URL, 120_000);

  if (!ready) {
    log("DEV", c.yellow, "Backend health check timed out — it may still be starting up.");
    return { process: child, status: "timeout", health: null };
  }

  const health = await probeDetailedHealth();
  const wasAlive = alive;
  return {
    process: child,
    status: wasAlive ? "restarted" : "started",
    health,
  };
}

/**
 * Ensure Ollama is running and has the expected model pulled.
 *
 * Returns one of:
 *   "running"        — already running, model present
 *   "started"        — just launched, model present
 *   "model_missing"  — running but model not pulled (warning only)
 *   "start_failed"   — ollama binary found but failed to start
 *   "not_found"      — ollama binary not on PATH
 */
async function ensureOllama() {
  const alreadyUp = await probe(OLLAMA_URL);

  if (!alreadyUp) {
    if (!whichSync("ollama")) {
      return "not_found";
    }

    log("OLLAMA", c.magenta, "Ollama found but not running — starting ollama serve…");
    const child = spawn("ollama", ["serve"], {
      stdio: "ignore",
      detached: true,
      shell: false,
    });
    child.unref();

    const ready = await waitForUrl(OLLAMA_URL, 15_000, 1_000);
    if (!ready) {
      return "start_failed";
    }
  }

  // Ollama is running — verify the expected model is present
  return await _checkOllamaModel();
}

async function _checkOllamaModel() {
  try {
    const data = await fetchJson(OLLAMA_URL, {}, 6_000);
    const models = data?.models ?? [];
    const modelPresent = models.some(
      (m) =>
        m.name === EXPECTED_OLLAMA_MODEL ||
        m.name.startsWith(`${EXPECTED_OLLAMA_MODEL}:`)
    );

    if (modelPresent) {
      return "running";
    }

    log("OLLAMA", c.yellow,
      `Model ${EXPECTED_OLLAMA_MODEL} is not pulled.`,
      `Run: ollama pull ${EXPECTED_OLLAMA_MODEL}`
    );
    return "model_missing";
  } catch {
    // Ollama is up but we couldn't read the model list — treat as running
    return "running";
  }
}

function checkFfmpeg() {
  return whichSync("ffmpeg") ? "found" : "not_found";
}

// ── Status summary ────────────────────────────────────────────────────────────

function printSummary(statuses, health) {
  console.log("");
  log("DEV", c.cyan, "Service status:");

  for (const [name, status] of Object.entries(statuses)) {
    const ok = ["running", "started", "reused", "restarted", "found"].includes(status);
    const warn = [
      "timeout", "start_failed", "launch_error", "skipped", "model_missing",
    ].includes(status);
    const colour = ok ? c.green : warn ? c.yellow : c.red;
    const icon = ok ? "OK  " : warn ? "WARN" : "MISS";
    const padded = name.padEnd(12);
    console.log(`  ${colour}${c.bold}${padded}${c.reset} : ${colour}${icon}${c.reset}  (${status})`);
  }

  if (health?.reachable) {
    const dbColour = health.db ? c.green : c.red;
    const llmColour = health.llm ? c.green : c.yellow;
    console.log(`  ${"DB".padEnd(12)} : ${health.db ? c.green + "OK  " : c.red + "FAIL"}${c.reset}  (health check)`);
    console.log(`  ${"LLM".padEnd(12)} : ${health.llm ? c.green + "OK  " : c.yellow + "WARN"}${c.reset}  (health check)`);
    void dbColour; void llmColour;
  }

  console.log("");
}

// ── Main ──────────────────────────────────────────────────────────────────────
async function main() {
  log("DEV", c.cyan, "Starting VideoForge dev environment…");
  log("DEV", c.cyan, `Backend dir : ${BACKEND_DIR}`);
  log("DEV", c.cyan, `Backend port: ${BACKEND_PORT}`);

  if (!existsSync(BACKEND_DIR)) {
    log("DEV", c.red, `Backend directory not found: ${BACKEND_DIR}`);
    process.exit(1);
  }

  // ── 1. Backend (critical) ────────────────────────────────────────────────
  const backend = await ensureBackend();
  const backendReady = ["started", "reused", "restarted"].includes(backend.status);

  if (!backendReady) {
    if (backend.status === "timeout") {
      log("DEV", c.yellow, "Backend did not confirm ready — continuing anyway (slow boot?).");
    } else {
      log("DEV", c.red, "Backend failed to start. Check logs above, then run npm run dev again.");
      process.exit(1);
    }
  }

  // ── 2. Ollama (important — prompt if missing) ─────────────────────────────
  const ollamaStatus = await ensureOllama();

  // ── 3. FFmpeg (optional — warn only) ─────────────────────────────────────
  const ffmpegStatus = checkFfmpeg();
  if (ffmpegStatus === "not_found") {
    log("DEV", c.yellow,
      "FFmpeg not found on PATH. Audio muxing and video encoding will not work."
    );
  }

  printSummary(
    { Backend: backend.status, Ollama: ollamaStatus, FFmpeg: ffmpegStatus },
    backend.health,
  );

  // ── Interactive checks for important services ─────────────────────────────
  const STATUS_MESSAGES = {
    start_failed:  "started but did not become healthy within the timeout period",
    not_found:     "installation not found on this machine",
    model_missing: `model '${EXPECTED_OLLAMA_MODEL}' is not pulled — run: ollama pull ${EXPECTED_OLLAMA_MODEL}`,
    launch_error:  "launch request could not be completed",
  };

  const importantChecks = [
    {
      name: "Ollama",
      status: ollamaStatus,
      failStatuses: ["start_failed", "not_found"],
      warnStatuses: ["model_missing"],
      affects: "local LLM (Story Lab, Ideas, Trends, Research, Reports — unless Codex is active)",
    },
  ];

  for (const svc of importantChecks) {
    if (svc.warnStatuses?.includes(svc.status)) {
      log("DEV", c.yellow,
        `${svc.name}: ${STATUS_MESSAGES[svc.status] ?? svc.status}`
      );
    } else if (svc.failStatuses.includes(svc.status)) {
      const reason = STATUS_MESSAGES[svc.status] ?? svc.status;
      const proceed = await askProceed(svc.name, reason, svc.affects);
      if (!proceed) {
        log("DEV", c.red, `Aborting startup because ${svc.name} is not running.`);
        log("DEV", c.yellow, "Fix the issue, then run npm run dev again.");
        if (backend.process && !backend.process.killed) backend.process.kill();
        process.exit(1);
      }
    }
  }

  // Warn if backend health shows DB problems
  if (backend.health?.reachable && !backend.health.db) {
    log("DEV", c.red,
      "Backend DB health check FAILED. Routes that use the database will error."
    );
    log("DEV", c.yellow,
      "To reset: delete backend/data/video_forge.db and restart."
    );
  }

  // ── 4. Next.js frontend ───────────────────────────────────────────────────
  const frontendDir = resolve(__dirname, "..");
  log("UI", c.cyan, "Starting Next.js dev server…");

  let frontend;
  if (IS_WIN) {
    frontend = spawnWithPrefix("UI", c.cyan, "cmd.exe",
      ["/d", "/s", "/c", "npx next dev"],
      { cwd: frontendDir, shell: false },
    );
  } else {
    frontend = spawnWithPrefix("UI", c.cyan, "npx", ["next", "dev"], {
      cwd: frontendDir, shell: false,
    });
  }

  const managed = backend.process ? [backend.process, frontend] : [frontend];
  setupShutdown(managed);

  if (backend.process) {
    backend.process.on("exit", (code) => {
      if (code !== 0 && code !== null) {
        log("DEV", c.red, "Backend exited unexpectedly — press CTRL+C to stop.");
      }
    });
  }

  frontend.on("exit", (code) => {
    if (code !== 0 && code !== null) {
      log("DEV", c.red, "Frontend exited unexpectedly, shutting down…");
      if (backend.process && !backend.process.killed) backend.process.kill();
      process.exit(code ?? 1);
    }
  });
}

main().catch((err) => {
  console.error("Fatal startup error:", err);
  process.exit(1);
});
