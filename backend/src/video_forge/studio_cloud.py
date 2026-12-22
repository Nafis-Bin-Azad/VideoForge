"""Official Higgsfield CLI adapter for a single explicitly authorized text prompt."""

import json
import os
import re
import shutil
import subprocess
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from PIL import Image

_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
_CREATE_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LIMIT = {"image": 64 << 20, "video": 512 << 20}


def _binary() -> Path:
    # The npm .cmd shim forwards %* through cmd.exe. Bypass both the shell
    # and the JS shim. Never resolve a bare "hf" (also used by Hugging Face).
    if os.name == "nt" and os.environ.get("APPDATA"):
        vendor = Path(os.environ["APPDATA"]) / "npm/node_modules/@higgsfield/cli/vendor/hf.exe"
        if vendor.is_file() and vendor.resolve().suffix.lower() == ".exe":
            return vendor.resolve()
    native = shutil.which("higgsfield.exe" if os.name == "nt" else "higgsfield")
    if native:
        path = Path(native).resolve()
        if path.suffix.lower() not in {".cmd", ".bat", ".ps1"} and (os.name != "nt" or path.suffix.lower() == ".exe"):
            return path
    raise RuntimeError("Official Higgsfield CLI executable unavailable")


def _cli(binary: Path, args: list[str], timeout: int = 60):
    # Do not log stdout, stderr, argv, or TimeoutExpired. These can contain
    # signed URLs or the full private prompt.
    result = subprocess.run(
        [str(binary), *args, "--json", "--no-color"],
        shell=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        creationflags=_CREATE_FLAGS,
        check=True,
    )
    return json.loads(result.stdout, parse_float=Decimal)


def _quote(payload: dict) -> Decimal:
    amounts = []
    if not isinstance(payload, dict) or payload.get("error"):
        raise ValueError("Invalid quote")
    for key in ("credits_exact", "credits"):
        if key in payload:
            amount = Decimal(str(payload[key]))
            if not amount.is_finite() or amount < 0:
                raise ValueError("Invalid quote")
            amounts.append(amount)
    if not amounts:
        raise ValueError("Missing quote")
    return max(amounts)


def _result(payload) -> dict:
    jobs = payload.get("jobs", [payload]) if isinstance(payload, dict) else payload
    if not isinstance(jobs, list) or len(jobs) != 1 or not isinstance(jobs[0], dict):
        raise ValueError("Expected one job")
    job = jobs[0]
    if str(job.get("status")).lower() not in {"completed", "succeeded", "success"}:
        raise ValueError("Job incomplete")
    return job


def _download(url: str, target: Path, kind: str) -> None:
    parsed = httpx.URL(url)
    host = parsed.host
    # The exact CloudFront distribution was observed in existing VideoForge2 jobs.
    trusted = host in {"higgsfield.ai", "d8j0ntlcm91z4.cloudfront.net"} or host.endswith(".higgsfield.ai")
    if not trusted or parsed.scheme != "https" or parsed.userinfo or parsed.port not in (443, None):
        raise ValueError("Unsupported result URL")
    # A direct transport neither follows redirects nor logs the signed URL
    # at INFO level like the standard client. Never retry a failed request.
    request = httpx.Request("GET", parsed, extensions={"timeout": httpx.Timeout(120).as_dict()})
    with httpx.HTTPTransport(retries=0) as transport, closing(transport.handle_request(request)) as response:
        if response.status_code != 200:
            raise ValueError("Result unavailable")
        with target.open("xb") as stream:
            for chunk in response.iter_bytes(chunk_size=65536):
                if stream.tell() + len(chunk) > _LIMIT[kind]:
                    raise ValueError("Result too large")
                stream.write(chunk)


def _verify(source: Path, kind: str) -> Path:
    if kind == "image":
        image_path = source.with_suffix(".png")
        with Image.open(source, formats=("JPEG", "WEBP", "PNG")) as image:
            if image.width * image.height > 64_000_000 or getattr(image, "is_animated", False):
                raise ValueError("Unsupported image")
            image.convert("RGBA" if image.has_transparency_data else "RGB").save(image_path)
        return image_path
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-select_streams",
            "V:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            str(source),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=30,
        creationflags=_CREATE_FLAGS,
    )
    data = json.loads(result.stdout)
    stream = data["streams"][0]
    if min(stream["width"], stream["height"]) <= 0 or not 0 < float(data["format"]["duration"]) <= 1200:
        raise ValueError("Invalid video")
    return source


def generate(prompt: str, kind: str, destination: Path, model: str, max_credits: float) -> dict:
    """Submit once. The caller must authorize this exact prompt, model and cap before calling."""
    if kind not in ("image", "video") or not isinstance(model, str) or not _MODEL.fullmatch(model):
        raise ValueError("Expected an image or video and an exact Higgsfield job_set_type")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 10000 or "\0" in prompt:
        raise ValueError("Invalid prompt")
    if prompt.lstrip().startswith(("-", "@")):
        raise ValueError("Use literal text without a leading option or file reference")
    if type(max_credits) not in (int, float) or not 0 <= max_credits < float("inf"):
        raise ValueError("A finite nonnegative credit cap is required")
    destination = Path(destination).absolute()
    expected = ".png" if kind == "image" else ".mp4"
    if destination.suffix.lower() != expected or destination.exists() or destination.is_symlink():
        raise ValueError(f"Choose a new {expected} file")
    marker = destination.with_suffix(expected + ".submitted")
    if marker.exists():
        raise RuntimeError("This destination has already been submitted. Check Higgsfield history.")
    if kind == "video" and not shutil.which("ffprobe"):
        raise RuntimeError("FFprobe is required before requesting a video")
    destination.parent.mkdir(exist_ok=True, parents=True)
    binary = _binary()
    # Use identical parameters for both requests. No aliases, free-tier overrides,
    # automatic model fallbacks or extra parameters after pricing.
    args = [model, "--prompt", prompt]
    try:
        models = _cli(binary, ["model", "list"])
        if not isinstance(models, list) or not any(
            isinstance(m, dict) and m.get("job_set_type") == model and m.get("type") == kind for m in models
        ):
            raise ValueError("Unknown model or type")
        quote = _quote(_cli(binary, ["generate", "cost", *args]))
    except Exception:
        raise RuntimeError("Could not verify Higgsfield model and cost. No generation submitted.") from None
    if quote > Decimal(str(max_credits)):
        raise RuntimeError("Higgsfield quote exceeds the approved credit cap. No generation submitted.")

    # Persist the attempt before launching create, including across timeouts and
    # process restarts. A new job requires a new approval and destination.
    with marker.open("x", encoding="utf-8") as handle:
        handle.write("Check Higgsfield history before any new submission.\n")
        handle.flush()
        os.fsync(handle.fileno())
    try:
        job = _result(_cli(binary, ["generate", "create", *args, "--wait", "--wait-timeout", "30m"], 1900))
        with TemporaryDirectory(dir=destination.parent) as tmp:
            source = Path(tmp) / "download"
            _download(job.get("result_url") or job.get("url"), source, kind)
            os.link(_verify(source, kind), destination)
    except Exception:
        raise RuntimeError("Higgsfield may have charged this job. Check its history before resubmitting.") from None
    job_id = job.get("id")
    return {
        "provider": "higgsfield",
        "model": model,
        "kind": kind,
        "quoted_credits": float(quote),
        "generation_id": job_id if isinstance(job_id, str) and _MODEL.fullmatch(job_id) else None,
        "path": str(destination),
    }
