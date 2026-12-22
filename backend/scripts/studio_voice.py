"""Render a JSON array of English narration lines with offline Kokoro on CPU.

Next to each NNN.wav, NNN.words.json holds [[word, start, end], ...] in the spelling of the input line.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

RATE = 24_000
REPO = "hexgrad/Kokoro-82M"
DEFAULT_VOICE = "am_michael"


def cache_roots():
    """Hugging Face hub folders that may hold the offline Kokoro snapshot."""
    roots = []
    for key in ("HUGGINGFACE_HUB_CACHE", "HF_HUB_CACHE"):
        if os.environ.get(key):
            roots.append(Path(os.environ[key]))
    if os.environ.get("HF_HOME"):
        roots.append(Path(os.environ["HF_HOME"]) / "hub")
    roots.append(Path.home() / ".cache" / "huggingface" / "hub")
    seen, unique = set(), []
    for root in roots:
        resolved = root.expanduser()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def cached_voices():
    """Map each cached English voice ID to its local .pt file."""
    found = {}
    for root in cache_roots():
        snapshots = root / "models--hexgrad--Kokoro-82M" / "snapshots"
        if not snapshots.is_dir():
            continue
        for snapshot in snapshots.iterdir():
            folder = snapshot / "voices"
            if not folder.is_dir():
                continue
            for pack in folder.glob("[ab][fm]_*.pt"):
                found[pack.stem] = pack
    return found


def pick_voice(requested, available):
    """Use the requested cached voice, or the nearest cached narrator."""
    if requested in available:
        return requested
    if not available:
        raise FileNotFoundError("No cached Kokoro voices are installed")
    names = list(available)

    def score(name):
        return (name[1] == requested[1], name[0] == requested[0], name == DEFAULT_VOICE)

    return max(names, key=score)


def respell(line, pronunciations):
    """Return the spoken text and, for each of its characters, the position it came from in the line."""
    table = {k.strip().lower(): v.strip() for k, v in pronunciations.items() if k.strip() and v.strip()}
    if not table:
        return line, list(range(len(line)))
    keys = "|".join(re.escape(k) for k in sorted(table, key=len, reverse=True))
    text, origin, last = "", [], 0
    for match in re.finditer(rf"(?<!\w)(?:{keys})(?!\w)", line, re.I):
        spoken = table[match[0].lower()]
        text += line[last:match.start()] + spoken
        origin += range(last, match.start())
        origin += [match.start() + i * len(match[0]) // len(spoken) for i in range(len(spoken))]
        last = match.end()
    return text + line[last:], origin + list(range(last, len(line)))


def time_words(line, spoken, origin, tokens, total):
    """Map Kokoro tokens (text, start, end) back to the words of the original line."""
    spans = [(m.start(), m.end()) for m in re.finditer(r"\S+", line)]
    times = [None] * len(spans)
    cursor = 0
    for text, start, end in tokens:
        at = spoken.find(text, cursor) if text else -1
        if at < 0:
            continue
        cursor = at + len(text)
        if start is None or end is None:
            continue
        for i, (a, b) in enumerate(spans):
            if any(a <= origin[c] < b for c in range(at, cursor)):
                old = times[i] or (start, end)
                times[i] = (min(old[0], start), max(old[1], end))
    # Kokoro leaves some tokens untimed. Share the gap between the timed neighbours by word length.
    i = 0
    while i < len(times):
        if times[i]:
            i += 1
            continue
        j = i
        while j < len(times) and not times[j]:
            j += 1
        left = times[i - 1][1] if i else 0
        right = max(left, times[j][0] if j < len(times) else total)
        size = sum(b - a for a, b in spans[i:j])
        for k in range(i, j):
            step = (right - left) * (spans[k][1] - spans[k][0]) / size
            times[k] = (left, left + step)
            left += step
            size -= spans[k][1] - spans[k][0]
        i = j
    out, last = [], 0
    for (a, b), (start, end) in zip(spans, times):
        start = min(max(start, last), total)
        last = min(max(end, start), total)
        out.append([line[a:b], round(start, 3), round(last, 3)])
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="JSON file, or - for stdin")
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--voice", default="am_michael", help="Cached English voice ID")
    parser.add_argument("--speed", type=float, default=1, help="Speech speed, 0.5 to 2")
    parser.add_argument("--pronunciations", type=Path, help='JSON file such as {"Homo": "hoe moe"}. Changes speech only')
    args = parser.parse_args()
    if not re.fullmatch(r"[ab][fm]_[a-z0-9_]+", args.voice):
        parser.error("Expected an American or British Kokoro voice ID, e.g. am_michael")
    if not .5 <= args.speed <= 2:
        parser.error("Speed must be between 0.5 and 2")
    raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
    lines = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(lines, list) or not lines or not all(isinstance(s, str) and s.strip() for s in lines):
        parser.error("Expected a nonempty JSON array of nonblank strings")
    said = json.loads(args.pronunciations.read_text(encoding="utf-8-sig")) if args.pronunciations else {}
    if not isinstance(said, dict) or not all(isinstance(v, str) for v in said.values()):
        parser.error("Expected pronunciations as a JSON object of strings")
    paths = [args.output_directory / f"{index:03d}.wav" for index in range(len(lines))]
    for path in paths:
        if path.exists():
            parser.error(f"Choose a fresh output directory to preserve {path}")

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    import soundfile as sf
    import spacy
    import torch
    from kokoro import KPipeline

    # Misaki otherwise tries to install the language model automatically.
    if not spacy.util.is_package("en_core_web_sm"):
        parser.error("This environment lacks the en_core_web_sm package")
    voices = cached_voices()
    try:
        chosen = pick_voice(args.voice, voices)
    except FileNotFoundError as exc:
        parser.error(str(exc))
    if chosen != args.voice:
        print(f"Voice {args.voice} is not cached. Using {chosen}.", file=sys.stderr, flush=True)
    torch.set_num_threads(min(4, torch.get_num_threads()))
    pipeline = KPipeline(lang_code=chosen[0], repo_id=REPO, device="cpu")
    voice = pipeline.load_voice(str(voices[chosen]))
    with torch.inference_mode():
        for line, path in zip(lines, paths):
            spoken, origin = respell(line, said)
            chunks, tokens, start = [], [], 0
            for result in pipeline(spoken, voice=voice, speed=args.speed):
                for t in result.tokens or []:
                    timed = t.start_ts is not None and t.end_ts is not None
                    tokens.append((t.text, *((start + t.start_ts, start + t.end_ts) if timed else (None, None))))
                chunks.append(result.audio)
                start += len(result.audio) / RATE
            if not chunks:
                raise ValueError(f"No speech generated for {path.name}")
            samples = torch.cat(chunks).flatten()
            if not torch.isfinite(samples).all() or not samples.any():
                raise ValueError(f"Invalid audio for {path.name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as file:
                sf.write(file, samples.numpy(), RATE, format="WAV", subtype="PCM_16")
            words = time_words(line, spoken, origin, tokens, len(samples) / RATE)
            path.with_suffix(".words.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf8")
            print(json.dumps({"file": str(path), "seconds": len(samples) / RATE}), flush=True)


if __name__ == "__main__":
    main()
