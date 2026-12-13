"""Fly Anglers Online adapter.

FAOL runs on Discourse, which serves a JSON version of every page:
  category listing:  /c/fly-patterns/5.json?page=N   -> topic_list.topics[]
  one topic:         /t/<slug>/<id>.json             -> post_stream.posts[0].cooked (HTML)

Facts only: from the first post we keep the 'Label: value' recipe lines,
the topic title, its tags and a video link if there is one. The write-up,
tying steps and photos are never kept (they stay in the local raw cache only).

Not yet checked against real FAOL posts: my workspace's network couldn't reach
the site. The JSON shape is Discourse's standard one; how members format their
recipe lines is the part most likely to need changes once you run it.
"""
from __future__ import annotations

import json
import re
from typing import Iterator

from bs4 import BeautifulSoup

from ..fetch import Fetcher, HostBlocked
from ..models import RawLine, RawRecipe
from ..text import label_lines, title_case

SOURCE = "Fly Anglers Online"
SOURCE_DIR = "faol"
BASE = "https://www.flyanglersonline.com"
CATEGORY = "/c/fly-patterns/5"
VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com")
BLOCK_TAGS = ["p", "div", "li", "ul", "ol", "tr", "table", "blockquote", "pre",
              "h1", "h2", "h3", "h4", "h5", "h6"]
BY_SEGMENT = re.compile(r"(?i)^by\s+(.+)$")
BY_TRAILING = re.compile(r"^(.*\S)\s+(?:by|BY|By)\s+([A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,3})$")


def crawl(fetcher: Fetcher, limit: int, problems: list[dict]) -> Iterator[RawRecipe]:
    seen = 0
    page = 0
    while seen < limit:
        listing = json.loads(fetcher.get(f"{BASE}{CATEGORY}.json?page={page}", SOURCE_DIR))
        topics = listing.get("topic_list", {}).get("topics", [])
        if not topics:
            return
        for t in topics:
            if t.get("pinned") or t.get("title", "").lower().startswith("about the"):
                continue                      # category 'About' posts aren't patterns
            if seen >= limit:
                return
            seen += 1
            url = f"{BASE}/t/{t['slug']}/{t['id']}"
            try:
                topic = json.loads(fetcher.get(url + ".json", SOURCE_DIR))
                yield parse_topic(topic, url)
            except HostBlocked:
                raise                         # the whole site said no: stop
            except Exception as exc:          # one bad page shouldn't stop the crawl
                problems.append({"source": SOURCE, "url": url, "error": f"{type(exc).__name__}: {exc}"})
        page += 1


def parse_topic(topic: dict, url: str) -> RawRecipe:
    posts = topic.get("post_stream", {}).get("posts", [])
    if not posts:
        raise ValueError("topic has no posts")
    soup = BeautifulSoup(posts[0].get("cooked", ""), "html.parser")

    video = next((a["href"] for a in soup.find_all("a", href=True)
                  if any(h in a["href"] for h in VIDEO_HOSTS)), None)
    if video is None:   # Discourse turns bare video links into 'onebox' embeds
        box = soup.find(attrs={"data-youtube-id": True})
        if box:
            video = f"https://www.youtube.com/watch?v={box['data-youtube-id']}"

    pairs = label_lines(post_text(soup))
    if not pairs:
        raise ValueError("no 'Label: value' recipe lines found")

    name, aliases, originator = split_title(topic.get("title", ""))
    tags = [t["name"] if isinstance(t, dict) else str(t) for t in topic.get("tags", [])]
    return RawRecipe(
        source=SOURCE,
        source_ref=url,
        title=name,
        aliases=aliases,
        originator=originator,
        fly_type=tags,               # the normalizer sorts tags into type, water and imitation
        lines=[RawLine(part=label, text=value) for label, value in pairs],
        tutorial_url=video,
    )


def post_text(soup: BeautifulSoup) -> str:
    """The post as plain text, one line per line break or block.

    Only <br> and block tags break lines. Inline tags don't, so
    '<strong>Hook:</strong> TMC 100' stays one line ('Hook: TMC 100').
    Quotes of other posts and link previews (Discourse <aside>) are left out.
    """
    for aside in soup.find_all("aside"):
        aside.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    return soup.get_text("")


def split_title(title: str) -> tuple[str, list[str], str | None]:
    """'TAN CADDIS | BROOMSTICK CADDIS | BEARSTICK CADDIS | by JOHN WILSON'
    -> ('TAN CADDIS', ['Broomstick Caddis', 'Bearstick Caddis'], 'John Wilson').

    The first name in the title is the fly's name; the other names are aliases.
    A 'by <name>' part is the originator.
    """
    parts = [p.strip() for p in re.split(r"\s+\|\s+|\s*\|\s*", title.strip()) if p.strip()]
    names, originator = [], None
    for part in parts:
        by = BY_SEGMENT.match(part)
        if by:
            originator = originator or title_case(by.group(1).strip())
            continue
        trailing = BY_TRAILING.match(part)
        if trailing and not names:
            part = trailing.group(1)
            originator = originator or title_case(trailing.group(2).strip())
        names.append(part)
    if not names:
        return title.strip(), [], originator
    return names[0], [title_case(n) for n in names[1:]], originator
