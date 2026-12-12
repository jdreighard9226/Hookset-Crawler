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
from typing import Iterator

from bs4 import BeautifulSoup

from ..fetch import Fetcher, HostBlocked
from ..models import RawLine, RawRecipe
from ..text import label_lines

SOURCE = "Fly Anglers Online"
SOURCE_DIR = "faol"
BASE = "https://www.flyanglersonline.com"
CATEGORY = "/c/fly-patterns/5"
VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com")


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

    # <br> and block tags become line breaks, so 'Hook: ...' lands on its own line
    text = soup.get_text("\n")
    pairs = label_lines(text)
    if not pairs:
        raise ValueError("no 'Label: value' recipe lines found")

    tags = [t["name"] if isinstance(t, dict) else str(t) for t in topic.get("tags", [])]
    return RawRecipe(
        source=SOURCE,
        source_ref=url,
        title=topic.get("title", "").strip(),
        fly_type=tags,               # the normalizer sorts tags into type, water and imitation
        lines=[RawLine(part=label, text=value) for label, value in pairs],
        tutorial_url=video,
    )
