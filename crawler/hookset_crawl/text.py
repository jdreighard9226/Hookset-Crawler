"""Small text helpers shared by adapters and the normalizer. No mapping decisions here."""
from __future__ import annotations

import re
import unicodedata

LABEL_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z /&()'-]{1,30}?)\s*[:–—-]\s+(.+?)\s*$")


def slugify(text: str) -> str:
    """"Dave's Hopper" -> "daves-hopper". Strips anything that isn't a letter or digit."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower().replace("&", " and ").replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def label_lines(text: str) -> list[tuple[str, str]]:
    """Find 'Label: value' lines in plain text.

    Most recipes are written this way:
        Hook: TMC 100, sizes 12-18
        Thread: Tan 8/0
    Returns [('Hook', 'TMC 100, sizes 12-18'), ('Thread', 'Tan 8/0')].
    """
    found = []
    for line in text.splitlines():
        m = LABEL_LINE.match(line)
        if m:
            found.append((m.group(1).strip(), m.group(2).strip()))
    return found


SIZE_TOKEN = re.compile(r"(\d{1,2}/0|\d{1,2})")


def parse_sizes(text: str) -> list[str] | None:
    """Turn size text into hook size labels, only what the text states.

    '#14'        -> ['14']
    '12, 14, 16' -> ['12', '14', '16']
    '12-16'      -> ['12', '14', '16']   (a range of even sizes, as tiers write them)
    '2/0 - 2'    -> ['2/0', '1/0', '1', '2']
    Returns None when the text has no size in it, so the caller can log it.
    """
    text = text.replace("–", "-").replace(" to ", "-")
    tokens = SIZE_TOKEN.findall(text)
    if not tokens:
        return None
    is_range = bool(re.search(r"\d\s*-\s*#?\d", text)) and len(tokens) == 2
    if not is_range:
        return list(dict.fromkeys(tokens))
    a, b = (_size_rank(t) for t in tokens)
    lo, hi = sorted((a, b))
    labels = [_rank_label(r) for r in range(lo, hi + 1)]
    # Ranges of plain numbers step by 2 (12-16 means 12, 14, 16). Aught sizes step by 1.
    out = [l for l in labels if "/" in l or int(l) % 2 == 0 or l in ("1",) or l in tokens]
    return out


def _size_rank(label: str) -> int:
    """Same idea as hook_size.sort_order: bigger number = bigger hook."""
    if "/0" in label:
        return 32 + int(label.split("/")[0])
    return 33 - int(label)


def _rank_label(rank: int) -> str:
    return f"{rank - 32}/0" if rank > 32 else str(33 - rank)


SPEC = re.compile(r"\b(\d{1,2}/0|\d{2,3}\s?(?:denier|d)|fine|small|medium|large|x-?small|ultra|extra small|\d/\d{1,2}\"?|\d\.\d mm|\d mm)\b", re.I)


def split_material(text: str) -> tuple[str, str | None, str | None]:
    """Split 'Tan 8/0, or 6/0' into (core text, spec, notes).

    Notes are whatever follows the first comma or parenthesis. The spec is a
    thread size, denier or wire/bead size pulled out of the core text.
    """
    notes = None
    m = re.search(r"[,(;]", text)
    if m:
        notes = text[m.start():].strip(" ,;()") or None
        text = text[:m.start()]
    spec = None
    s = SPEC.search(text)
    if s:
        spec = s.group(1)
        text = (text[:s.start()] + text[s.end():])
    return re.sub(r"\s+", " ", text).strip(), spec, notes
