#!/usr/bin/env python3
"""Podcast RSS add-on for LangPlayer (plugin type "podcast").

A small built-in list of common podcasts (language learning first,
then popular shows) that play with one tap, plus the user's own RSS
feed from this add-on's settings. Channel search uses Apple
Podcasts search -- no key for the user, no LangPlayer server key.

LangPlayer sends one JSON request on stdin and reads one JSON reply
on stdout, then this program exits -- nothing stays running:

    {"action": "setup"}
    {"action": "feeds"}
    {"action": "search", "query": "history", "language": "en",
     "feedId": "send7"}
    {"action": "search", "query": "", "feedId": "custom",
     "settings": {"feedUrl": "https://example.com/podcast.xml"}}
    {"action": "resolve", "id": "episode-42", "feedId": "send7"}

"feeds" replies {"ok": true, "feeds": [{id, name, description,
language, category}, ...]} -- the built-in list, no addresses.
Search/resolve with a built-in "feedId" open that feed; "custom"
(or no feedId, for older LangPlayer) opens the settings feed.

Search replies {"ok": true, "episodes": [episode, ...]}. An empty
query lists only the latest 10 episodes (reading stops there, so a
channel opens fast); a query searches the newest 500 episodes and
returns up to 100 matches.
Resolve replies {"ok": true, "episode": episode}. An episode is:

    {"id": "...", "title": "...", "description": "...",
     "audioUrl": "https://...", "subtitleUrl": "https://..." or "",
     "duration": 1234,           # seconds, 0 when the feed omits it
     "published": "2027-01-01"}  # date, "" when the feed omits it

"language" (optional) is the language the user is learning; when a
feed offers timed transcripts (WebVTT/SRT) in several languages, the
matching one is chosen. HTML/JSON/plain-text transcripts are not
timed subtitles, so they are never handed to the player as such.

Safety: the feed address and every audio/subtitle address must be
HTTPS (no plain HTTP, no embedded passwords). The feed is parsed as
it downloads and reading stops after the newest episodes, so a
long-running podcast's multi-megabyte archive feed still opens
quickly; the bytes read and every returned field stay capped, and
feeds declaring XML entities are refused. LangPlayer still
validates the episode again before playing it.
"""

import email.utils
import gzip
import hashlib
import html
import json
import pathlib
import re
import sys
import urllib.error
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

USER_AGENT = "LangPlayer Podcast RSS add-on v1.0.2"
TIMEOUT_SECONDS = 20
# Real archive feeds run to many megabytes (a decade of episodes with
# show notes), so the cap is on bytes read while looking for the
# newest MAX_ITEMS_SCANNED episodes -- reading stops there, it does
# not download the whole archive. 32 MB only bites a feed whose first
# 500 episodes alone are that large.
MAX_FEED_BYTES = 32 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
HEAD_BYTES = 64 * 1024
MAX_ITEMS_SCANNED = 500
MAX_EPISODES = 100
LATEST_EPISODES = 10
MAX_ID_CHARS = 200
MAX_TITLE_CHARS = 300
MAX_DESCRIPTION_CHARS = 2000
MAX_URL_CHARS = 2000
MAX_QUERY_CHARS = 200
MAX_DURATION_SECONDS = 24 * 60 * 60

ITUNES_NS = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
PODCAST_NS = "{https://podcastindex.org/namespace/1.0}"
_TAG_RE = re.compile(r"<[^>]*>")
# Timed-subtitle transcript types the player can actually show.
_SUBTITLE_TYPES = {
    "text/vtt": "vtt",
    "application/vtt": "vtt",
    "application/srt": "srt",
    "application/x-subrip": "srt",
    "text/srt": "srt",
    "text/x-srt": "srt",
}

# Built-in common podcasts: language learning first, then popular
# shows. Every address was checked live (episodes list and play)
# when added; a feed that stops answering just shows the plain
# "could not open" message and the user can pick another. Audio is
# streamed from the publisher, never copied or re-hosted.
BUILTIN_FEEDS = [
    {"id": "send7", "name": "Simple English News Daily",
     "description": "Today's news in clear, simple English, 7 minutes.",
     "language": "en", "category": "Learn English",
     "feedUrl": "https://www.spreaker.com/show/4907677/episodes/feed"},
    {"id": "lukes-english", "name": "Luke's English Podcast",
     "description": "Fun British English lessons and stories.",
     "language": "en", "category": "Learn English",
     "feedUrl": "https://feeds.acast.com/public/shows/62b0ada25c7ea10012f541cb"},
    {"id": "coffee-break-spanish", "name": "Coffee Break Spanish",
     "description": "Short Spanish lessons, beginner to advanced.",
     "language": "es", "category": "Learn Spanish",
     "feedUrl": "https://feeds.acast.com/public/shows/985e7c00-8945-4e0d-a4da-b93049180ce1"},
    {"id": "easy-german", "name": "Easy German",
     "description": "German conversations with native speakers.",
     "language": "de", "category": "Learn German",
     "feedUrl": "https://proxyfeed.svmaudio.com/feeds/easygerman/feed.xml"},
    {"id": "ted-talks-daily", "name": "TED Talks Daily",
     "description": "Short talks on ideas, science and culture.",
     "language": "en", "category": "Popular",
     "feedUrl": "https://feeds.acast.com/public/shows/67587e77c705e441797aff96"},
    {"id": "stuff-you-should-know", "name": "Stuff You Should Know",
     "description": "How everyday things work, explained simply.",
     "language": "en", "category": "Popular",
     "feedUrl": "https://www.omnycontent.com/d/playlist/e73c998e-6e60-432f-8610-ae210140c5b1/a91018a4-ea4f-4130-bf55-ae270180c327/44710ecc-10bb-48d1-93c7-ae270180c33e/podcast.rss"},
    {"id": "radiolab", "name": "Radiolab",
     "description": "Science and curiosity stories.",
     "language": "en", "category": "Popular",
     "feedUrl": "https://feeds.simplecast.com/EmVW7VGp"},
    {"id": "the-changelog", "name": "The Changelog",
     "description": "Conversations with people who build software.",
     "language": "en", "category": "Popular",
     "feedUrl": "https://changelog.com/podcast/feed"},
    {"id": "linux-unplugged", "name": "Linux Unplugged",
     "description": "Linux news and discussion every week.",
     "language": "en", "category": "Popular",
     "feedUrl": "https://feeds.jupiterbroadcasting.com/lup"},
]
CUSTOM_FEED_ID = "custom"


class PodcastError(Exception):
    """A failure whose text is plain language and safe to show the user."""


def _settings(request):
    settings = request.get("settings")
    return settings if isinstance(settings, dict) else {}


def _language(request):
    raw = request.get("language")
    if not isinstance(raw, str):
        return ""
    return raw.strip().lower().replace("_", "-").split("-")[0][:8]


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


def _builtin_feed(feed_id):
    for feed in BUILTIN_FEEDS:
        if feed["id"] == feed_id:
            return feed
    return None


def _feed_url(settings, feed_id=""):
    if feed_id and feed_id not in (CUSTOM_FEED_ID, "found"):
        feed = _builtin_feed(feed_id)
        if feed is None:
            raise PodcastError("That podcast is no longer in the list. Pick another.")
        return feed["feedUrl"]
    raw = settings.get("feedUrl")
    if not isinstance(raw, str) or not raw.strip():
        raise PodcastError(
            "Pick a podcast above, or add your own feed address in "
            "this add-on's settings."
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


def _open_feed(url):
    """Open the feed and return a binary stream of its (decoded) bytes.

    The caller reads only as far as it needs and closes the stream.
    """
    opener = urllib.request.build_opener(_HttpsOnlyRedirects())
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml",
            # Archive feeds compress ~10x; asking for gzip is the
            # difference between a 1 MB and a 10 MB download.
            "Accept-Encoding": "gzip",
        },
    )
    try:
        reply = opener.open(request, timeout=TIMEOUT_SECONDS)
    except PodcastError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise PodcastError(
            "Could not open that podcast feed. Check the address and "
            "your internet, then try again."
        ) from error
    if not _https_url(reply.geturl()):
        reply.close()
        raise PodcastError(
            "The podcast feed sent LangPlayer to an unsafe "
            "address, so it was not opened."
        )
    encoding = (reply.headers.get("Content-Encoding") or "").lower()
    if "gzip" in encoding:
        return gzip.GzipFile(fileobj=reply)
    return reply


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
        # Feeds write 3723, 3723.0, 62:03 and 1:02:03.5 alike.
        parts = [float(part) for part in raw.split(":")]
    except ValueError:
        return 0
    if not 1 <= len(parts) <= 3 or any(part < 0 for part in parts):
        return 0
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + part
    return min(int(seconds), MAX_DURATION_SECONDS)


def _subtitle_url(item, language=""):
    """The episode's timed-subtitle (WebVTT/SRT) transcript address.

    Podcast-namespace transcripts are often an HTML or JSON page
    with no timings (e.g. The Changelog); those are not subtitles
    and must not reach the player. A transcript with no declared
    type counts only when its address ends in .vtt/.srt.
    """
    best_url = ""
    best_rank = None
    for transcript in item.findall(PODCAST_NS + "transcript"):
        url = _https_url(transcript.get("url") or "")
        if not url:
            continue
        kind = (transcript.get("type") or "").split(";")[0].strip().lower()
        fmt = _SUBTITLE_TYPES.get(kind, "")
        if not fmt and not kind:
            path = urllib.parse.urlsplit(url).path.lower()
            if path.endswith((".vtt", ".srt")):
                fmt = path.rsplit(".", 1)[-1]
        if not fmt:
            continue
        lang = (transcript.get("language") or "").strip().lower()
        lang = lang.replace("_", "-").split("-")[0]
        # Prefer the language being learned, then WebVTT over SRT,
        # then feed order.
        rank = (0 if language and lang == language else 1,
                0 if fmt == "vtt" else 1)
        if best_rank is None or rank < best_rank:
            best_url, best_rank = url, rank
    return best_url


def _published(item):
    raw = _text(item.find("pubDate"), 100)
    if not raw:
        return ""
    try:
        when = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return ""
    return when.date().isoformat() if when else ""


def _episode(item, language=""):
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
        "subtitleUrl": _subtitle_url(item, language),
        "duration": _duration(item),
        "published": _published(item),
    }


def _episodes(settings, language="", feed_id="", want=LATEST_EPISODES,
              query=""):
    """Episodes from the feed, parsed as it downloads.

    Reading stops as soon as `want` matching playable episodes are
    in hand (latest 10 for a plain listing, up to 100 matches for a
    search), and never scans past the newest MAX_ITEMS_SCANNED
    items, instead of downloading a whole multi-megabyte archive.
    Skipped items (no safe audio, duplicate id, no query match) do
    not count towards `want`.
    """
    needle = query.lower()
    parser = ET.XMLPullParser(events=("start", "end"))
    episodes = []
    seen = set()
    scanned = 0
    saw_channel = False

    def drain():
        nonlocal scanned, saw_channel
        for event, element in parser.read_events():
            if event == "start" and element.tag == "channel":
                saw_channel = True
            elif event == "end" and element.tag == "item":
                scanned += 1
                episode = _episode(element, language)
                element.clear()
                if episode is not None and episode["id"] not in seen:
                    seen.add(episode["id"])
                    if not needle or needle in episode["title"].lower() \
                            or needle in episode["description"].lower():
                        episodes.append(episode)
                if scanned >= MAX_ITEMS_SCANNED or len(episodes) >= want:
                    return

    total = 0
    try:
        with _open_feed(_feed_url(settings, feed_id)) as stream:
            # Buffer the head first: entity declarations are refused
            # before any of the feed reaches the XML parser (a
            # podcast feed never needs them, and they are how XML
            # expansion attacks start). A DOCTYPE must precede the
            # root element, so the first 64 KB always contain it.
            pending = []
            head = b""
            while len(head) < HEAD_BYTES:
                chunk = stream.read(CHUNK_BYTES)
                if not chunk:
                    break
                pending.append(chunk)
                head += chunk
            lowered = head[:HEAD_BYTES].lower()
            if b"<!doctype" in lowered or b"<!entity" in lowered:
                raise PodcastError("That podcast feed could not be read safely.")
            for chunk in pending:
                total += len(chunk)
                if total > MAX_FEED_BYTES:
                    raise PodcastError("That podcast feed is too large.")
                parser.feed(chunk)
                drain()
                if scanned >= MAX_ITEMS_SCANNED or len(episodes) >= want:
                    break
            while scanned < MAX_ITEMS_SCANNED and len(episodes) < want:
                chunk = stream.read(CHUNK_BYTES)
                if not chunk:
                    parser.close()
                    drain()
                    break
                total += len(chunk)
                if total > MAX_FEED_BYTES:
                    raise PodcastError("That podcast feed is too large.")
                parser.feed(chunk)
                drain()
    except PodcastError:
        raise
    except ET.ParseError as error:
        raise PodcastError(
            "That address did not return a podcast feed LangPlayer can read."
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError, EOFError) as error:
        raise PodcastError(
            "Could not open that podcast feed. Check the address and "
            "your internet, then try again."
        ) from error
    if not saw_channel:
        raise PodcastError(
            "That address did not return a podcast feed LangPlayer can read."
        )
    return episodes


def _feed_id(request):
    raw = request.get("feedId")
    return raw.strip()[:64] if isinstance(raw, str) else ""


def feeds(request):
    return {"ok": True, "feeds": [
        {key: feed[key] for key in ("id", "name", "description", "language", "category")}
        for feed in BUILTIN_FEEDS
    ]}


def _search_cache_path():
    return pathlib.Path(tempfile.gettempdir()) / "langplayer-podcast-search.json"


def search_feeds(request):
    """Search podcast channels through Apple Podcasts (iTunes Search).

    No key for the user and no LangPlayer server key. Apple asks
    for about 20 searches a minute at most: LangPlayer only
    searches when the user presses Search/Enter (never per
    keystroke), and results are cached on this computer for
    5 minutes, so repeating a search does not call Apple again.
    A found channel plays straight from its RSS feed address.
    """
    query = request.get("query")
    query = query.strip()[:MAX_QUERY_CHARS] if isinstance(query, str) else ""
    if not query:
        return feeds(request)
    cache_key = query.lower()
    try:
        cached = json.loads(_search_cache_path().read_text(encoding="utf-8"))
        if cached.get("query") == cache_key and \
                time.time() - float(cached.get("at", 0)) < 300:
            return {"ok": True, "feeds": cached.get("feeds") or []}
    except Exception:
        pass
    url = ("https://itunes.apple.com/search?"
           + urllib.parse.urlencode({"term": query, "media": "podcast",
                                     "entity": "podcast", "limit": 24}))
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as reply:
            data = json.loads(reply.read(1024 * 1024))
    except urllib.error.HTTPError as error:
        if error.code == 429:
            raise PodcastError(
                "Podcast search is busy right now. Wait a moment "
                "and try again.") from error
        raise PodcastError(
            "Podcast search could not be reached. Try again in a "
            "moment.") from error
    except Exception as error:
        raise PodcastError(
            "Podcast search could not be reached. Check your "
            "internet and try again.") from error
    out = []
    seen = set()
    for feed in (data.get("results") or [])[:24]:
        if not isinstance(feed, dict):
            continue
        feed_url = _https_url(feed.get("feedUrl") or "")
        name = str(feed.get("collectionName")
                   or feed.get("trackName") or "").strip()[:80]
        if not feed_url or not name or feed_url in seen:
            continue
        seen.add(feed_url)
        artist = str(feed.get("artistName") or "").strip()[:80]
        genre = str(feed.get("primaryGenreName") or "").strip()[:40]
        out.append({"id": "found-" + hashlib.sha256(
                        feed_url.encode()).hexdigest()[:16],
                    "name": name,
                    "description": artist,
                    "language": "",
                    "category": genre,
                    "feedUrl": feed_url})
    try:
        _search_cache_path().write_text(json.dumps(
            {"query": cache_key, "at": time.time(), "feeds": out}),
            encoding="utf-8")
    except Exception:
        pass
    return {"ok": True, "feeds": out}

def search(request):
    query = request.get("query")
    query = query.strip()[:MAX_QUERY_CHARS] if isinstance(query, str) else ""
    want = MAX_EPISODES if query else LATEST_EPISODES
    episodes = _episodes(_settings(request), _language(request),
                         _feed_id(request), want=want, query=query)
    return {"ok": True, "episodes": episodes[:want]}


def resolve(request):
    episode_id = request.get("id")
    episode_id = episode_id.strip() if isinstance(episode_id, str) else ""
    if not episode_id or len(episode_id) > MAX_ID_CHARS:
        raise PodcastError("That episode is no longer available. Search again.")
    for episode in _episodes(_settings(request), _language(request),
                             _feed_id(request), want=MAX_ITEMS_SCANNED):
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
        elif action == "feeds":
            reply = feeds(request)
        elif action == "searchFeeds":
            reply = search_feeds(request)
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
