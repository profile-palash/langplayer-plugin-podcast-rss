#!/usr/bin/env python3
"""Podcast RSS add-on for LangPlayer (plugin type "podcast").

One source only: the single RSS feed whose address the user puts in
this add-on's settings. It never combines podcast services, never
searches a podcast directory, and knows about no other feed.

LangPlayer sends one JSON request on stdin and reads one JSON reply
on stdout, then this program exits -- nothing stays running:

    {"action": "setup"}
    {"action": "search", "query": "history",
     "settings": {"feedUrl": "https://example.com/podcast.xml"}}
    {"action": "resolve", "id": "episode-42",
     "settings": {"feedUrl": "https://example.com/podcast.xml"}}

Search replies {"ok": true, "episodes": [episode, ...]} (an empty
query lists the feed's episodes, newest first as published).
Resolve replies {"ok": true, "episode": episode}. An episode is:

    {"id": "...", "title": "...", "description": "...",
     "audioUrl": "https://...", "subtitleUrl": "https://..." or "",
     "duration": 1234}          # seconds, 0 when the feed omits it

Safety: the feed address and every audio/subtitle address must be
HTTPS (no plain HTTP, no embedded passwords). The feed download and
the parsed XML are capped, feeds declaring XML entities are refused,
and every returned field is capped. LangPlayer still validates the
episode again before playing it.
"""

import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

USER_AGENT = "LangPlayer Podcast RSS add-on v1.0.0"
TIMEOUT_SECONDS = 20
MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_ITEMS_SCANNED = 500
MAX_EPISODES = 100
MAX_ID_CHARS = 200
MAX_TITLE_CHARS = 300
MAX_DESCRIPTION_CHARS = 2000
MAX_URL_CHARS = 2000
MAX_QUERY_CHARS = 200
MAX_DURATION_SECONDS = 24 * 60 * 60

ITUNES_NS = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
PODCAST_NS = "{https://podcastindex.org/namespace/1.0}"
_TAG_RE = re.compile(r"<[^>]*>")


class PodcastError(Exception):
    """A failure whose text is plain language and safe to show the user."""


def _settings(request):
    settings = request.get("settings")
    return settings if isinstance(settings, dict) else {}


def _https_url(value):
    """Return the address if it is a plain HTTPS address, else ''."""
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or len(url) > MAX_URL_CHARS or any(c.isspace() for c in url):
        return ""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme != "https" or not parts.hostname:
        return ""
    if parts.username or parts.password:
        return ""
    return url


def _feed_url(settings):
    raw = settings.get("feedUrl")
    if not isinstance(raw, str) or not raw.strip():
        raise PodcastError(
            "Add your podcast feed address in this add-on's settings."
        )
    url = _https_url(raw)
    if not url:
        raise PodcastError(
            "The podcast feed address must be an https:// address. "
            "Check it in this add-on's settings."
        )
    return url


class _HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects only while they stay on HTTPS."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _https_url(newurl):
            raise PodcastError(
                "The podcast feed tried to send LangPlayer to an "
                "unsafe address, so it was not opened."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url):
    opener = urllib.request.build_opener(_HttpsOnlyRedirects())
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml",
        },
    )
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as reply:
            if not _https_url(reply.geturl()):
                raise PodcastError(
                    "The podcast feed sent LangPlayer to an unsafe "
                    "address, so it was not opened."
                )
            body = reply.read(MAX_FEED_BYTES + 1)
    except PodcastError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise PodcastError(
            "Could not open that podcast feed. Check the address and "
            "your internet, then try again."
        ) from error
    if len(body) > MAX_FEED_BYTES:
        raise PodcastError("That podcast feed is too large.")
    return body


def _text(element, limit):
    if element is None:
        return ""
    raw = "".join(element.itertext())
    plain = html.unescape(_TAG_RE.sub(" ", raw))
    return " ".join(plain.split())[:limit]


def _duration(item):
    raw = _text(item.find(ITUNES_NS + "duration"), 32)
    if not raw:
        return 0
    try:
        parts = [int(part) for part in raw.split(":")]
    except ValueError:
        return 0
    if not 1 <= len(parts) <= 3 or any(part < 0 for part in parts):
        return 0
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + part
    return min(seconds, MAX_DURATION_SECONDS)


def _subtitle_url(item):
    for transcript in item.findall(PODCAST_NS + "transcript"):
        url = _https_url(transcript.get("url") or "")
        if url:
            return url
    return ""


def _episode(item):
    audio_url = ""
    for enclosure in item.findall("enclosure"):
        kind = (enclosure.get("type") or "").lower()
        if kind and not kind.startswith("audio/"):
            continue
        audio_url = _https_url(enclosure.get("url") or "")
        if audio_url:
            break
    if not audio_url:
        return None  # no safe audio address: not a playable episode
    title = _text(item.find("title"), MAX_TITLE_CHARS)
    if not title:
        return None
    guid = _text(item.find("guid"), 1000)
    episode_id = guid or audio_url
    if len(episode_id) > MAX_ID_CHARS:
        episode_id = hashlib.sha256(episode_id.encode("utf-8")).hexdigest()
    description = _text(item.find("description"), MAX_DESCRIPTION_CHARS)
    if not description:
        description = _text(item.find(ITUNES_NS + "summary"), MAX_DESCRIPTION_CHARS)
    return {
        "id": episode_id,
        "title": title,
        "description": description,
        "audioUrl": audio_url,
        "subtitleUrl": _subtitle_url(item),
        "duration": _duration(item),
    }


def _episodes(settings):
    body = _fetch(_feed_url(settings))
    # Refuse entity declarations outright: a podcast feed never needs
    # them, and they are how XML expansion attacks start.
    lowered = body[:65536].lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise PodcastError("That podcast feed could not be read safely.")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as error:
        raise PodcastError(
            "That address did not return a podcast feed LangPlayer can read."
        ) from error
    channel = root.find("channel")
    if channel is None:
        raise PodcastError(
            "That address did not return a podcast feed LangPlayer can read."
        )
    episodes = []
    seen = set()
    for item in channel.findall("item")[:MAX_ITEMS_SCANNED]:
        episode = _episode(item)
        if episode is None or episode["id"] in seen:
            continue
        seen.add(episode["id"])
        episodes.append(episode)
    return episodes


def search(request):
    query = request.get("query")
    query = query.strip()[:MAX_QUERY_CHARS] if isinstance(query, str) else ""
    episodes = _episodes(_settings(request))
    if query:
        needle = query.lower()
        episodes = [
            episode
            for episode in episodes
            if needle in episode["title"].lower()
            or needle in episode["description"].lower()
        ]
    return {"ok": True, "episodes": episodes[:MAX_EPISODES]}


def resolve(request):
    episode_id = request.get("id")
    episode_id = episode_id.strip() if isinstance(episode_id, str) else ""
    if not episode_id or len(episode_id) > MAX_ID_CHARS:
        raise PodcastError("That episode is no longer available. Search again.")
    for episode in _episodes(_settings(request)):
        if episode["id"] == episode_id:
            return {"ok": True, "episode": episode}
    raise PodcastError("That episode is no longer in the feed. Search again.")


def main():
    try:
        request = json.load(sys.stdin)
    except ValueError:
        request = {}
    action = request.get("action") if isinstance(request, dict) else None
    try:
        if action == "setup":
            reply = {"ok": True}
        elif action == "search":
            reply = search(request)
        elif action == "resolve":
            reply = resolve(request)
        else:
            raise PodcastError("Unknown request.")
    except PodcastError as error:
        reply = {"ok": False, "error": str(error), "message": str(error)}
    sys.stdout.write(json.dumps(reply) + "\n")


if __name__ == "__main__":
    main()
