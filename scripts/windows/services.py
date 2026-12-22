"""Loopback-only Windows launcher. Never adopt or stop another service by port."""

import argparse
import http.client
import json
import msvcrt
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
BACKEND = ROOT / "backend"
RUNTIME = BACKEND / "data" / "runtime"
STUDIO = Path(os.environ.get("VIDEOFORGE_STUDIO", "C:/AI/VideoForgeStudio")).resolve()
NODE = FRONTEND / "node_modules/node/bin/node.exe"
NEXT = FRONTEND / "node_modules/next/dist/bin/next"
HOST = "127.0.0.1"
PORTS = {"backend": 8003, "frontend": 3000}
PAGE = "/studio" if (FRONTEND / "src/app/studio/page.tsx").exists() else "/"


def environment():
    env = os.environ.copy()
    env.update(
        VIDEOFORGE_STUDIO=STUDIO.as_posix(),
        ATF_WANGP__HEADLESS_BOOT="false",
        ATF_WANGP__CLI_ARGS='["--attention","sdpa","--profile","4"]',
        ATF_WANGP__IMAGE_MODEL_TYPE="z_image",
        ATF_WANGP__VIDEO_MODEL_TYPE="ltx2_22B_distilled_gguf_q4_k_m",
        NEXT_TELEMETRY_DISABLED="1",
        PYTHONUTF8="1",
    )
    config = STUDIO / "configs/wangp/wgp_config.json"
    if config.is_file():
        env["ATF_WANGP__CONFIG_PATH"] = config.as_posix()
    return env


def dependencies():
    missing = [str(path) for path in (NODE, NEXT, FRONTEND / ".next/BUILD_ID") if not path.is_file()]
    missing.extend(name for name in ("ffmpeg", "ffprobe") if not shutil.which(name))
    if missing:
        raise RuntimeError(f"Missing {', '.join(missing)}. See Repair_VideoForge.ps1.")
    subprocess.run(
        [sys.executable, "-c", "from video_forge.app import create_app; create_app()"],
        cwd=BACKEND, env=environment(), check=True, timeout=30,
    )


def listener(port):
    for connection in psutil.net_connections(kind="tcp"):
        if connection.status == psutil.CONN_LISTEN and connection.laddr.port == port:
            return connection
    return None


def request(name, path, method="GET"):
    client = http.client.HTTPConnection(HOST, PORTS[name], timeout=3)
    try:
        client.request(method, path)
        response = client.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{name} returned HTTP {response.status} for {path}")
        return response.read()
    finally:
        client.close()


def probe(name):
    if name == "frontend":
        request(name, PAGE)
    body = json.loads(request(name, "/api/health/detailed"))
    if not body.get("db"):
        raise RuntimeError(f"{name} cannot reach the VideoForge database")


def record_path(name):
    return RUNTIME / f"{name}.json"


def identity(proc):
    return {"pid": proc.pid, "created": proc.create_time(), "exe": proc.exe(), "command": proc.cmdline()}


def managed(name):
    path = record_path(name)
    if not path.exists():
        return None
    expected = json.loads(path.read_text(encoding="utf-8"))
    try:
        proc = psutil.Process(expected["pid"])
        # After a restart Windows may give the number to a protected process that identity() cannot read.
        if proc.create_time() != expected["created"]:
            return None
        if identity(proc) == expected:
            return proc
    except psutil.NoSuchProcess:
        pass
    return None


def service_status(name):
    proc = managed(name)
    sock = listener(PORTS[name])
    if sock and (not proc or sock.pid != proc.pid or sock.laddr.ip != HOST):
        raise RuntimeError(f"Port {PORTS[name]} is occupied by an unmanaged listener. Left it untouched.")
    if proc and not sock:
        raise RuntimeError(f"{name} is not responding. Check {RUNTIME} and run Stop_VideoForge.bat.")
    if proc:
        probe(name)
    return proc


def launch(name):
    port = PORTS[name]
    if name == "backend":
        cmd = [sys.executable, "-m", "uvicorn", "video_forge.app:create_app", "--factory", "--host", HOST,
               "--port", str(port)]
    else:
        cmd = [str(NODE), str(NEXT), "start", "-H", HOST, "-p", str(port)]
    logpath = RUNTIME / f"{name}.log"
    with logpath.open("ab") as log:
        child = subprocess.Popen(
            cmd, cwd=ROOT / name, env=environment(), stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    # Windows venv python.exe delegates to the base interpreter. Record the
    # actual listener only after proving it belongs to the process we started.
    root = psutil.Process(child.pid)
    deadline = time.monotonic() + 75
    try:
        while time.monotonic() < deadline and child.poll() is None:
            sock = listener(port)
            if sock:
                children = {p.pid: p for p in (root, *root.children(recursive=True))}
                if sock.pid not in children or sock.laddr.ip != HOST:
                    raise RuntimeError(f"Port {port} is already occupied.")
                proc = children[sock.pid]
                probe(name)
                state = record_path(name)
                tmp = state.with_suffix(".tmp")
                tmp.write_text(json.dumps(identity(proc)), encoding="utf-8")
                tmp.replace(state)
                print(f"Started {name} on {HOST}:{port} (PID {proc.pid}).")
                return
            time.sleep(0.35)
        raise RuntimeError(f"{name} did not start. See {logpath}.")
    except BaseException:
        if root.is_running():
            for proc in reversed([root, *root.children(recursive=True)]):
                if proc.is_running():
                    proc.terminate()
        raise


def stop(name):
    proc = managed(name)
    if not proc:
        print(f"No managed {name} to stop.")
        return
    try:
        sock = listener(PORTS[name])
        if name == "backend" and sock and sock.pid == proc.pid and sock.laddr.ip == HOST:
            request(name, "/api/admin/shutdown", "POST")
        else:
            proc.terminate()
        proc.wait(timeout=20)
    except psutil.NoSuchProcess:
        pass
    record_path(name).unlink(missing_ok=True)
    print(f"Stopped {name} (PID {proc.pid}).")


def run(args):
    if args.action in {"backend-start","backend-restart","backend-stop"}:
        proc = service_status("backend")
        if proc and args.action!="backend-start":
            stop("backend")
            proc = None
        if not proc and args.action!="backend-stop":
            launch("backend")
        return
    if args.action == "stop":
        for name in reversed(PORTS):
            stop(name)
        return
    if args.action == "stopped":
        if any(managed(name) or listener(port) for name, port in PORTS.items()):
            raise RuntimeError("Stop VideoForge and check ports 3000 and 8003 before maintenance.")
        return
    dependencies()
    states = {name: service_status(name) for name in PORTS}
    for name, proc in states.items():
        print(f"{name}: {'ready, PID ' + str(proc.pid) if proc else 'stopped'}")
    if args.action == "check":
        if args.require_running and not all(states.values()):
            raise RuntimeError("Both services must be running.")
        print(f"Runtime dependencies present. Studio root: {STUDIO}")
        return
    started = []
    try:
        for name, proc in states.items():
            if not proc:
                launch(name)
                started.append(name)
    except BaseException:
        for name in reversed(started):
            stop(name)
        raise
    url = f"http://{HOST}:{PORTS['frontend']}{PAGE}"
    print(url)
    if not args.no_browser:
        webbrowser.open(url)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "check", "stop", "stopped","backend-start","backend-stop","backend-restart"))
    parser.add_argument("-NoBrowser", "--no-browser", action="store_true")
    parser.add_argument("--require-running", action="store_true")
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with (RUNTIME / "launcher.lock").open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            run(parser.parse_args())
    except (OSError, RuntimeError, ValueError, psutil.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"VideoForge: {exc}")
