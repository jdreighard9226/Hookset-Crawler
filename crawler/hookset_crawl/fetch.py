"""Polite fetching with a cache.

Rules from the plan:
- every raw page is saved, so parsing can be rerun without hitting the site again
- one request every few seconds per host
- robots.txt is read first, and a disallowed URL is never fetched
- a clear user agent

Every request (cached or not) is written to fetch_log.csv so the report can
count pages fetched, cache hits, refusals and rate limits.
"""
from __future__ import annotations

import csv
import hashlib
import os
import time
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

# Sites like to know who is crawling them. Set HOOKSET_CONTACT to an email or URL before a real run.
USER_AGENT = ("HooksetSeedBot/0.1 (fly pattern catalog prototype; facts only; contact: "
              + os.environ.get("HOOKSET_CONTACT", "not set") + ")")


class HostBlocked(Exception):
    """The host refused us often enough that we stop asking it."""


class Fetcher:
    def __init__(self, cache_dir: Path, log_path: Path, delay_seconds: float = 3.0,
                 max_failures_per_host: int = 3, user_agent: str = USER_AGENT):
        self.cache_dir = cache_dir
        self.delay = delay_seconds
        self.max_failures = max_failures_per_host
        self.session = requests.Session()
        self.session.headers["User-Agent"] = user_agent
        self.user_agent = user_agent
        self._last_hit: dict[str, float] = {}
        self._failures: dict[str, int] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        log_path.parent.mkdir(parents=True, exist_ok=True)
        new_log = not log_path.exists()
        self._log_file = log_path.open("a", newline="", encoding="utf-8")
        self._log = csv.writer(self._log_file)
        if new_log:
            self._log.writerow(["time", "url", "result", "status", "bytes", "cache_file"])

    # ---------- public ----------

    def get(self, url: str, source: str) -> str:
        """Return the body of url, from cache when we have it. Raises HostBlocked."""
        path = self._cache_path(url, source)
        if path.exists():
            body = path.read_text(encoding="utf-8")
            self._write_log(url, "cache", "", len(body), path)
            return body

        host = urlparse(url).netloc
        if self._failures.get(host, 0) >= self.max_failures:
            raise HostBlocked(f"{host}: stopped after {self.max_failures} failures")
        if not self._robots_allows(url, source):
            self._write_log(url, "robots_disallow", "", 0, None)
            raise PermissionError(f"robots.txt disallows {url}")

        body = self._fetch_live(url, host)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        self._write_log(url, "fetched", 200, len(body), path)
        return body

    def close(self):
        self._log_file.close()

    # ---------- internals ----------

    def _fetch_live(self, url: str, host: str) -> str:
        for attempt in range(3):
            self._wait_turn(host)
            try:
                resp = self.session.get(url, timeout=30)
            except requests.RequestException as exc:
                # A proxy or firewall refusal lands here as a connection error.
                self._fail(host, url, "network_error", type(exc).__name__)
                raise HostBlocked(f"{host}: {exc.__class__.__name__}") if self._is_blocked(host) else exc

            if resp.status_code == 429:
                # Discourse sends Retry-After when we go too fast. Back off and count it.
                wait = int(resp.headers.get("Retry-After", "30"))
                self._write_log(url, "rate_limited", 429, 0, None)
                time.sleep(min(wait, 120))
                continue
            if resp.status_code in (401, 403):
                self._fail(host, url, "refused", resp.status_code)
                raise HostBlocked(f"{host}: HTTP {resp.status_code}") if self._is_blocked(host) else \
                    PermissionError(f"{url}: HTTP {resp.status_code}")
            if resp.status_code >= 400:
                self._write_log(url, "http_error", resp.status_code, 0, None)
                resp.raise_for_status()
            self._failures[host] = 0
            return resp.text
        raise RuntimeError(f"{url}: still rate limited after 3 tries")

    def _robots_allows(self, url: str, source: str) -> bool:
        parts = urlparse(url)
        host = parts.netloc
        if host not in self._robots:
            robots_url = f"{parts.scheme}://{host}/robots.txt"
            rp = urllib.robotparser.RobotFileParser()
            try:
                text = self.get_robots(robots_url, host, source)
                rp.parse(text.splitlines())
                self._robots[host] = rp
            except requests.HTTPError:
                self._robots[host] = None      # no robots.txt: allowed
        rp = self._robots[host]
        return rp is None or rp.can_fetch(self.user_agent, url)

    def get_robots(self, robots_url: str, host: str, source: str) -> str:
        path = self._cache_path(robots_url, source)
        if path.exists():
            return path.read_text(encoding="utf-8")
        body = self._fetch_live(robots_url, host)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        self._write_log(robots_url, "fetched", 200, len(body), path)
        return body

    def crawl_delay(self, host: str) -> float:
        rp = self._robots.get(host)
        asked = rp.crawl_delay(self.user_agent) if rp else None
        return max(self.delay, float(asked or 0))

    def _wait_turn(self, host: str):
        last = self._last_hit.get(host)
        if last is not None:
            gap = self.crawl_delay(host) - (time.monotonic() - last)
            if gap > 0:
                time.sleep(gap)
        self._last_hit[host] = time.monotonic()

    def _fail(self, host, url, result, status):
        self._failures[host] = self._failures.get(host, 0) + 1
        self._write_log(url, result, status, 0, None)

    def _is_blocked(self, host) -> bool:
        return self._failures.get(host, 0) >= self.max_failures

    def _cache_path(self, url: str, source: str) -> Path:
        digest = hashlib.sha1(url.encode()).hexdigest()[:16]
        return self.cache_dir / source / f"{digest}.txt"

    def _write_log(self, url, result, status, size, path):
        self._log.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            url, result, status, size, str(path or "")])
        self._log_file.flush()
