"""Exercise the studio's own queue and verify the resulting local media."""

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime

import httpx
import psutil
from services import STUDIO

API = "http://127.0.0.1:8003/api/studio/"
TITLE = "Before words \u00b7 Drawn Origins"
PROMPT = (
    "Two simple ink figures in red and teal scarves. One points to a lion beside an acacia tree. "
    "The other looks surprised. Warm paper background, clear silhouettes, no lettering."
)
MODELS = {
    "flux2_klein_4b": "images", "z_image": "images", "z_image_base": "images", "kokoro": "narrate",
    "ltx2_22B_distilled_gguf_q4_k_m": "video", "ltx2_22B_distilled_1_1": "video",
}


def memory():
    # Whole-machine values include other applications. A missing GPU counter
    # is left unset rather than reported as zero.
    used = psutil.virtual_memory().used // 2**20
    try:
        output = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True, timeout=3, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return used, int(output.splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return used, None


def submit(client, project, action, sample=None, target=""):
    pid = project["id"]
    start = time.monotonic()
    job = client.post(f"projects/{pid}/jobs", json={
        "revision": project["revision"], "action": action, "target": target,
    }).raise_for_status().json()
    print(f"{action} job {job['id']}", flush=True)
    if sample is not None:
        sample["job"] = job["id"]
    while job["status"] in {"queued", "running"}:
        if time.monotonic() - start > 3600:
            raise RuntimeError(f"Check job {job['id']} in Studio. It may still be running.")
        if sample is not None and job["status"] == "running":
            ram, gpu = memory()
            sample["peak_system_ram_mib"] = max(sample.get("peak_system_ram_mib", 0), ram)
            if gpu is not None:
                sample["peak_gpu_used_mib"] = max(sample.get("peak_gpu_used_mib", 0), gpu)
        time.sleep(1)
        job = client.get(f"jobs/{job['id']}").raise_for_status().json()
    if job["status"] != "completed":
        raise RuntimeError(f"{job['status']}: {job['message']}")
    if sample is not None:
        sample["elapsed_including_queue_s"] = round(time.monotonic() - start, 2)
    return job["result"]


def demo(client, args):
    pid = args.project
    if not pid:
        projects = client.get("projects").raise_for_status().json()
        matches = [p["id"] for p in projects if p["title"] == TITLE]
        if len(matches) != 1:
            raise ValueError("Select one existing demo with -ProjectId.")
        pid = matches[0]
    if not re.fullmatch("[0-9a-f]{32}", pid):
        raise ValueError("Invalid project ID")
    project = client.get(f"projects/{pid}").raise_for_status().json()
    shots = project["cut"]["shots"]
    seconds = sum(s["duration"] for s in shots)
    if not 30 <= seconds <= 60 or any(not s["visual"] or not s["audio"] for s in shots):
        raise ValueError("Choose a 30-60 second project with narration and visuals for every shot.")
    warnings = client.get(f"projects/{pid}/qc").raise_for_status().json()
    print(f"Project {pid}, revision {project['revision']}, {len(shots)} shots, {seconds:.2f} seconds.")
    for warning in warnings:
        print(f"QC: {warning}")
    if not args.run:
        print("Pass -Run to render a new export from the saved assets.")
        return
    key = submit(client, project, "export")
    path = f"projects/{pid}/exports/{key}/"
    info = client.get(path + "ffprobe.json").raise_for_status().json()
    if (
        abs(float(info["format"]["duration"]) - seconds) > 0.12
        or not any(s["codec_name"] == "aac" for s in info["streams"])
        or not any(s["codec_name"] == "h264" and {s["width"], s["height"]} == {1920, 1080}
                   for s in info["streams"])
    ):
        raise RuntimeError("Export did not pass duration or codec checks")
    print(API + path + "film.mp4")


def measure(client, args):
    print(f"{args.repeats} run(s) per model: {', '.join(args.models)}. Seed 42.")
    if not args.run:
        print("Pass -Run to create isolated local projects and generate media.")
        return
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    report = STUDIO / "inventory" / f"benchmark-{stamp}.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    print(report)
    rows = []
    for model in args.models:
        action = MODELS[model]
        data = {
            "title": f"Benchmark {model} {stamp}", "mode": "manual",
            "shots": [{"prompt": PROMPT, "seed": 42, "provider": "local", "duration": 3,
                       "line": "A single gesture can warn a friend.", "clip": action == "video"}
                      for _ in range(args.repeats)],
        }
        if action != "narrate":
            data["video_model" if action == "video" else "image_model"] = model
        project = client.post("projects", json=data).raise_for_status().json()
        pid = project["id"]
        times = []
        for index in range(args.repeats):
            row = {"model": model, "trial": index + 1, "prompt": PROMPT, "seed": 42}
            rows.append(row)
            try:
                row["project"] = pid
                target = project["cut"]["shots"][index]["id"]
                submit(client, project, action, row, target)
                updated = client.get(f"projects/{pid}").raise_for_status().json()
                if updated["revision"] != project["revision"] + 1:
                    raise RuntimeError("Unexpected edit during benchmark. Check the project before retrying.")
                project = updated
                shot = project["cut"]["shots"][index]
                asset = shot["audio" if action == "narrate" else "visual"]
                receipt = client.get(f"projects/{pid}/receipts/{asset}").raise_for_status().json()
                source = receipt["source"]
                if source.get("model", source.get("provider")) != ("Kokoro-82M" if model == "kokoro" else model):
                    raise ValueError("Generated asset has unexpected provenance")
                row.update(asset=asset, receipt=receipt, status="verified")
                times.append(row["elapsed_including_queue_s"])
            except Exception as exc:
                row.update(status="error", error=str(exc))
                raise
            finally:
                report.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"{model} mean time including queue {statistics.mean(times):.2f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("demo", "measure"))
    parser.add_argument("--models", nargs="+", choices=list(MODELS), default=["z_image"])
    parser.add_argument("--repeats", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--project")
    parser.add_argument("--run", action="store_true")
    options = parser.parse_args()
    try:
        with httpx.Client(base_url=API, trust_env=False, timeout=30) as session:
            (demo if options.action == "demo" else measure)(session, options)
    except (OSError, RuntimeError, httpx.HTTPError, ValueError) as error:
        sys.exit(f"VideoForge: {error}")
