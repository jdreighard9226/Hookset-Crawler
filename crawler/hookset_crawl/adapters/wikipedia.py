"""Wikipedia adapter: the fly infobox on each article.

1. List the articles that use the fly infobox template (list=embeddedin).
2. Fetch their wikitext 50 titles per request (prop=revisions), which keeps
   the request count low.
3. Pull the infobox's 'key = value' fields. mappings/wikipedia_fields.csv says
   what each key means (type, imitates, creator, a fly part ...).

Not yet checked against the live API: my workspace's network couldn't reach
Wikipedia. The template name is a CLI option for that reason.
"""
from __future__ import annotations

import json
import re
from typing import Iterator
from urllib.parse import quote, urlencode

from ..fetch import Fetcher, HostBlocked
from ..models import RawLine, RawRecipe

SOURCE = "Wikipedia"
SOURCE_DIR = "wikipedia"
API = "https://en.wikipedia.org/w/api.php"


def crawl(fetcher: Fetcher, limit: int, problems: list[dict], fields: dict[str, str],
          template: str = "Template:Infobox fly") -> Iterator[RawRecipe]:
    titles = list_titles(fetcher, template, limit)
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        params = {"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                  "titles": "|".join(batch), "format": "json", "formatversion": "2"}
        data = json.loads(fetcher.get(f"{API}?{urlencode(params)}", SOURCE_DIR))
        for page in data.get("query", {}).get("pages", []):
            url = "https://en.wikipedia.org/wiki/" + quote(page["title"].replace(" ", "_"))
            try:
                text = page["revisions"][0]["slots"]["main"]["content"]
                yield parse_infobox(text, page["title"], url, fields)
            except HostBlocked:
                raise                         # the whole site said no: stop
            except Exception as exc:
                problems.append({"source": SOURCE, "url": url, "error": f"{type(exc).__name__}: {exc}"})


def list_titles(fetcher: Fetcher, template: str, limit: int) -> list[str]:
    titles, cont = [], {}
    while len(titles) < limit:
        params = {"action": "query", "list": "embeddedin", "eititle": template, "einamespace": "0",
                  "eilimit": "500", "format": "json", "formatversion": "2", **cont}
        data = json.loads(fetcher.get(f"{API}?{urlencode(params)}", SOURCE_DIR))
        titles += [p["title"] for p in data.get("query", {}).get("embeddedin", [])]
        if "continue" not in data:
            break
        cont = {"eicontinue": data["continue"]["eicontinue"]}
    return titles[:limit]


def parse_infobox(wikitext: str, title: str, url: str, fields: dict[str, str]) -> RawRecipe:
    box = _infobox(wikitext)
    if box is None:
        raise ValueError("no infobox found")
    raw = RawRecipe(source=SOURCE, source_ref=url, title=title)
    for k, v in _params(box):
        value = _plain(v)
        if not value:
            continue
        target = fields.get(" ".join(k.lower().split()), None)
        if target is None:
            raw.lines.append(_line(k, value))      # unknown keys go through as parts; the normalizer logs them
        elif target == "@skip":
            continue
        elif target == "@type":
            raw.fly_type.append(value)
        elif target == "@imitates":
            raw.imitates += [x.strip() for x in re.split(r",|;| and ", value) if x.strip()]
        elif target == "@originator":
            raw.originator = value
        elif target == "@year":
            raw.year = value
        elif target == "@aliases":
            raw.aliases += [x.strip() for x in re.split(r",|;", value) if x.strip()]
        elif target == "@typical_sizes":
            raw.typical_sizes.append(value)
        elif target == "@hook":
            raw.hooks.append(value)
        else:
            raw.lines.append(_line(target, value))
    return raw


def _line(part, text):
    return RawLine(part=part, text=text)


def _infobox(text: str) -> str | None:
    m = re.search(r"\{\{\s*Infobox", text, re.I)
    if not m:
        return None
    depth, i = 0, m.start()
    while i < len(text) - 1:
        two = text[i:i + 2]
        if two == "{{":
            depth += 1; i += 2; continue
        if two == "}}":
            depth -= 1; i += 2
            if depth == 0:
                return text[m.start() + 2:i - 2]
            continue
        i += 1
    return None


def _params(box: str) -> list[tuple[str, str]]:
    """Split on '|' that isn't inside [[links]] or {{templates}}."""
    parts, depth, buf = [], 0, ""
    i = 0
    while i < len(box):
        two = box[i:i + 2]
        if two in ("{{", "[["):
            depth += 1; buf += two; i += 2; continue
        if two in ("}}", "]]"):
            depth -= 1; buf += two; i += 2; continue
        if box[i] == "|" and depth == 0:
            parts.append(buf); buf = ""
        else:
            buf += box[i]
        i += 1
    parts.append(buf)
    out = []
    for p in parts[1:]:                     # parts[0] is the template name
        if "=" in p:
            k, v = p.split("=", 1)
            out.append((k.strip(), v.strip()))
    return out


def _plain(v: str) -> str:
    v = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", v, flags=re.S)
    v = re.sub(r"<br\s*/?>", ", ", v)
    v = re.sub(r"<[^>]+>", "", v)
    v = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", v)    # [[a|b]] -> b
    v = re.sub(r"\{\{[^{}]*\}\}", "", v)                        # drop leftover templates
    v = v.replace("'''", "").replace("''", "")
    return " ".join(v.split()).strip(" ,")
