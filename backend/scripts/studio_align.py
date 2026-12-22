"""Find when each word of a known text is spoken. Runs in the Wan2GP Python, on the processor only.

usage: python studio_align.py path/to/wav2vec
Reads one JSON object per line, {"file": wav, "words": [spoken word, ...]}, and answers each with one line:
{"words": [[start, end, score], ...], "match": 0..1, "heard": "what the model understood"}
"""

import difflib
import json
import os
import re
import sys
from pathlib import Path

RATE = 16_000
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
IRREGULAR = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
SIGNS = {"%": "percent", "&": "and", "+": "plus", "=": "equals", "°": "degrees", "@": "at"}
MONEY = {"$": "dollars", "€": "euros", "£": "pounds"}
SHORT = {"mr": "mister", "mrs": "missus", "dr": "doctor", "st": "saint", "vs": "versus", "etc": "et cetera", "km": "kilometers",
         "kg": "kilograms", "cm": "centimeters", "mm": "millimeters", "bc": "b c", "bce": "b c e", "ad": "a d", "ce": "c e"}


def cardinal(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    if n < 1000:
        return ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + cardinal(n % 100))
    for size, name in ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            return cardinal(n // size) + " " + name + ("" if n % size == 0 else " " + cardinal(n % size))
    return ""


def year(n):
    """1492 as fourteen ninety two, 1900 as nineteen hundred, 1905 as nineteen oh five."""
    high, low = divmod(n, 100)
    if low == 0:
        return cardinal(high) + " hundred"
    return cardinal(high) + (" oh " if low < 10 else " ") + cardinal(low)


def ordinal(n):
    words = cardinal(n).split()
    last = words[-1]
    words[-1] = IRREGULAR.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return " ".join(words)


def spell(word, years=False):
    """How a written word is said, in letters only."""
    def number(match):
        digits, fraction, tail = match[1].replace(",", ""), match[2], (match[3] or "").lower()
        n = int(digits)
        if tail in ("st", "nd", "rd", "th"):
            return f" {ordinal(n)} "
        decade = tail == "s"
        if fraction:
            text = cardinal(n) + " point " + " ".join(ONES[int(d)] for d in fraction[1:])
        elif years and "," not in match[1] and 1100 <= n <= 2099 and not 2000 <= n < 2010:
            text = year(n)
        else:
            text = cardinal(n) if n < 10 ** 15 else " ".join(ONES[int(d)] for d in digits)
        if decade:
            text = text[:-1] + "ies" if text.endswith("y") else text + "s"
            tail = ""
        unit = {"k": "thousand", "m": "million", "bn": "billion"}.get(tail)
        return f" {text} {unit or tail} "

    text = word.lower().replace("’", "'")
    text = re.sub(r"(\d)(?=(?!st|nd|rd|th|bn)[a-z]{2})", r"\1 ", text)     # 10kg
    after = next((name for sign, name in MONEY.items() if sign in text), "")
    text = re.sub(r"(\d[\d,]*)(\.\d+)?(st|nd|rd|th|bn|[a-z])?(?![a-z\d])", number, text)
    for sign, name in SIGNS.items():
        text = text.replace(sign, f" {name} ")
    text = re.sub(r"[^a-z' ]+", " ", text)
    parts = [SHORT.get(p.strip("'"), p.strip("'")) for p in text.split()]
    return " ".join(p for p in [*parts, after] if p)


def tokens(words, letters, years):
    """Model symbols for the text, and the word each one belongs to. Words are separated by a bar."""
    ids, owner = [], []
    for i, word in enumerate(words):
        said = spell(word, years).upper()
        if not said:
            continue
        if ids:
            ids.append(letters["|"])
            owner.append(-1)
        for c in said:
            ids.append(letters["|"] if c == " " else letters.get(c, letters["<unk>"]))
            owner.append(i if c != " " else -1)
    return ids, owner


def fill(times, total):
    """Words without letters, such as a dash, take the gap between their neighbours."""
    out = []
    for i, span in enumerate(times):
        if span is None:
            left = out[-1][1] if out else 0.0
            right = next((t[0] for t in times[i + 1:] if t), left)
            span = (left, max(left, min(right, left + 0.05)), 0.0)
        out.append([round(max(0.0, min(total, span[0])), 3), round(max(0.0, min(total, span[1])), 3), round(span[2], 3)])
    return out


def main():
    os.environ.update(CUDA_VISIBLE_DEVICES="", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    folder = Path(sys.argv[1])
    answers = sys.stdout
    sys.stdout = sys.stderr     # libraries that print must not disturb the answers
    import soundfile
    import torch
    import torchaudio
    from transformers import Wav2Vec2ForCTC

    torch.set_num_threads(min(6, torch.get_num_threads()))
    letters = json.loads((folder / "vocab.json").read_text(encoding="utf8"))
    names = {v: k for k, v in letters.items()}
    model = Wav2Vec2ForCTC.from_pretrained(folder, local_files_only=True).eval()

    def align(job):
        audio, rate = soundfile.read(job["file"], dtype="float32", always_2d=True)
        sound = torch.from_numpy(audio.T).mean(0)
        if rate != RATE:
            sound = torchaudio.functional.resample(sound, rate, RATE)
        total = len(sound) / RATE
        sound = (sound - sound.mean()) / (sound.std() + 1e-6)
        # Long recordings are read in overlapping pieces, because attention memory grows with the square of the length.
        piece, edge, pieces = 30 * RATE, 2 * RATE, []
        with torch.inference_mode():
            for at in range(0, max(1, len(sound)), piece):
                a, b = max(0, at - edge), min(len(sound), at + piece + edge)
                part = torch.nn.functional.pad(sound[a:b], (0, max(0, 800 - (b - a))))
                scores = model(part[None]).logits[0].log_softmax(-1)
                pieces.append(scores[(at - a) // 320:(at - a) // 320 + min(piece, max(1, len(sound) - at)) // 320 + (at + piece >= len(sound))])
        scores = torch.cat(pieces)
        heard_scores = scores.clone()
        step = 320 / RATE
        # No word starts in silence. Without this a weak first word can be placed long before anybody speaks.
        padded = torch.nn.functional.pad(sound, (0, max(0, len(scores) * 320 - len(sound))))[:len(scores) * 320]
        loud = padded.reshape(-1, 320).square().mean(1).sqrt()
        near = torch.nn.functional.max_pool1d(loud[None, None], 5, 1, 2)[0, 0]
        scores[near < 0.02 * loud.quantile(0.95), 1:] -= 12
        best = None
        variants = [False, True] if any(re.search(r"\d{4}", w) for w in job["words"]) else [False]
        for years in variants:
            ids, owner = tokens(job["words"], letters, years)
            repeats = sum(a == b for a, b in zip(ids, ids[1:]))
            if not ids or len(ids) + repeats > len(scores):
                continue
            path, value = torchaudio.functional.forced_align(scores[None], torch.tensor([ids]))
            score = value.mean().item()
            if best is None or score > best[0]:
                best = (score, ids, owner, torchaudio.functional.merge_tokens(path[0], value[0].exp()))
        if best is None:
            raise ValueError("The recording is too short for its text")
        _, ids, owner, spans = best
        found = {}
        for word, span in zip(owner, spans):
            if word >= 0:
                old = found.get(word)
                found[word] = (min(old[0], span.start) if old else span.start, span.end, (old[2] if old else []) + [span.score])
        # The model reacts a little after a sound begins. Measured against 484 words with known times it was 0.07 s.
        times = [(max(0, found[i][0] * step - 0.06), found[i][1] * step, sum(found[i][2]) / len(found[i][2])) if i in found else None
                 for i in range(len(job["words"]))]
        # A symbol marks the middle of a sound. Words really last until the next one starts, or a moment longer.
        for i, t in enumerate(times):
            after = next((x[0] for x in times[i + 1:] if x), total)
            if t:
                times[i] = (t[0], min(after, t[1] + 0.09) if after - t[1] > 0.09 else after, t[2])
        guess = torch.unique_consecutive(heard_scores.argmax(-1)).tolist()
        heard = "".join(names[g] for g in guess if g > 3).replace("|", " ").strip().lower()
        wanted = "".join(names[i] for i in ids if i > 3).replace("|", " ").lower()
        match = difflib.SequenceMatcher(None, wanted.replace(" ", ""), heard.replace(" ", ""), autojunk=False).ratio()
        return dict(words=fill(times, total), match=round(match, 4), heard=heard[:2000])

    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            row = align(json.loads(line))
        except Exception as exc:  # noqa: BLE001 one bad file must not end the batch
            row = dict(error=f"{type(exc).__name__}: {exc}"[:200])
        print(json.dumps(row), file=answers, flush=True)


if __name__ == "__main__":
    main()
