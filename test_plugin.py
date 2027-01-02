"""Tests for the Podcast RSS add-on.

A fake feed stands in for the real one (the fetch step is stubbed),
so the tests need no network. Address validation is also exercised
through the real program on stdin/stdout.
"""

import hashlib
import io
import urllib.error
import json
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import main as plugin  # noqa: E402

FEED_URL = "https://example.com/podcast.xml"
FAKE_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
     xmlns:podcast="https://podcastindex.org/namespace/1.0">
  <channel>
    <title>Example Podcast</title>
    <item>
      <title>History of Tea</title>
      <description>&lt;p&gt;All about &lt;b&gt;tea&lt;/b&gt;.&lt;/p&gt;</description>
      <guid>episode-42</guid>
      <pubDate>Fri, 01 Jan 2027 10:00:00 +0600</pubDate>
      <enclosure url="https://cdn.example.com/tea.mp3" type="audio/mpeg"/>
      <podcast:transcript url="https://cdn.example.com/tea/transcript" type="text/html"/>
      <podcast:transcript url="https://cdn.example.com/tea.srt" type="application/srt"/>
      <itunes:duration>1:02:03</itunes:duration>
    </item>
    <item>
      <title>Coffee Basics</title>
      <description>Beans and brewing.</description>
      <enclosure url="https://cdn.example.com/coffee.mp3" type="audio/mpeg"/>
      <podcast:transcript url="https://cdn.example.com/coffee-es.vtt" type="text/vtt" language="es"/>
      <podcast:transcript url="https://cdn.example.com/coffee-en.vtt" type="text/vtt" language="en-us"/>
      <itunes:duration>12:30</itunes:duration>
    </item>
    <item>
      <title>Unsafe Audio</title>
      <description>Plain HTTP audio must be skipped.</description>
      <guid>episode-unsafe</guid>
      <enclosure url="http://cdn.example.com/unsafe.mp3" type="audio/mpeg"/>
    </item>
    <item>
      <title>History of Tea (again)</title>
      <description>Duplicate id must be skipped.</description>
      <guid>episode-42</guid>
      <pubDate>Fri, 01 Jan 2027 10:00:00 +0600</pubDate>
      <enclosure url="https://cdn.example.com/tea2.mp3" type="audio/mpeg"/>
    </item>
  </channel>
</rss>
"""


def run_plugin(request):
    done = subprocess.run(
        [sys.executable, str(ROOT / "main.py")],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


class PodcastRssPluginTest(unittest.TestCase):
    def search(self, query="", language=""):
        with mock.patch.object(
            plugin, "_open_feed", side_effect=lambda url: io.BytesIO(FAKE_FEED)
        ) as fetch:
            reply = plugin.search(
                {"query": query, "language": language,
                 "settings": {"feedUrl": FEED_URL}}
            )
        fetch.assert_called_once_with(FEED_URL)  # one source only
        return reply

    def test_setup(self):
        self.assertEqual(run_plugin({"action": "setup"}), {"ok": True})

    def test_search_lists_safe_episodes(self):
        reply = self.search()
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["sourceTitle"], "Example Podcast")
        self.assertEqual(
            [e["title"] for e in reply["episodes"]],
            ["History of Tea", "Coffee Basics"],
        )
        tea = reply["episodes"][0]
        self.assertEqual(tea["id"], "episode-42")
        self.assertEqual(tea["description"], "All about tea .")
        self.assertEqual(tea["audioUrl"], "https://cdn.example.com/tea.mp3")
        self.assertEqual(tea["subtitleUrl"], "https://cdn.example.com/tea.srt")
        self.assertEqual(tea["duration"], 3723)
        self.assertEqual(tea["published"], "2027-01-01")
        self.assertEqual(reply["episodes"][1]["published"], "")
        coffee = reply["episodes"][1]
        self.assertEqual(coffee["id"], coffee["audioUrl"])  # no guid
        self.assertEqual(coffee["subtitleUrl"],
                         "https://cdn.example.com/coffee-es.vtt")
        self.assertEqual(coffee["duration"], 750)

    def test_search_filters_by_query(self):
        reply = self.search("TEA")
        self.assertEqual([e["id"] for e in reply["episodes"]], ["episode-42"])
        self.assertEqual(self.search("no such topic")["episodes"], [])

    def test_resolve(self):
        with mock.patch.object(plugin, "_open_feed", side_effect=lambda url: io.BytesIO(FAKE_FEED)):
            reply = plugin.resolve(
                {"id": "episode-42", "settings": {"feedUrl": FEED_URL}}
            )
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["episode"]["title"], "History of Tea")
        with mock.patch.object(plugin, "_open_feed", side_effect=lambda url: io.BytesIO(FAKE_FEED)):
            with self.assertRaises(plugin.PodcastError):
                plugin.resolve({"id": "gone", "settings": {"feedUrl": FEED_URL}})

    def test_feed_address_must_be_https(self):
        for feed_url in (
            "",
            "http://example.com/podcast.xml",
            "https://user:pass@example.com/podcast.xml",
            "not a url",
            "ftp://example.com/podcast.xml",
        ):
            reply = run_plugin(
                {"action": "search", "query": "", "settings": {"feedUrl": feed_url}}
            )
            self.assertFalse(reply["ok"], feed_url)
        reply = run_plugin(
            {
                "action": "search",
                "query": "",
                "settings": {"feedUrl": "http://example.com/x.xml"},
            }
        )
        self.assertIn("https://", reply["message"])

    def test_xml_entity_feed_refused(self):
        evil = (
            b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x "boom">]>'
            b"<rss><channel></channel></rss>"
        )
        with mock.patch.object(plugin, "_open_feed", side_effect=lambda url: io.BytesIO(evil)):
            with self.assertRaises(plugin.PodcastError):
                plugin.search({"query": "", "settings": {"feedUrl": FEED_URL}})

    def test_bad_xml_and_caps(self):
        with mock.patch.object(plugin, "_open_feed", side_effect=lambda url: io.BytesIO(b"not xml")):
            with self.assertRaises(plugin.PodcastError):
                plugin.search({"query": "", "settings": {"feedUrl": FEED_URL}})
        items = "".join(
            "<item><title>Ep %d</title><guid>g%d</guid>"
            '<enclosure url="https://cdn.example.com/%d.mp3" '
            'type="audio/mpeg"/></item>' % (i, i, i)
            for i in range(600)
        )
        big = ("<rss><channel>%s</channel></rss>" % items).encode()
        with mock.patch.object(plugin, "_open_feed", side_effect=lambda url: io.BytesIO(big)):
            reply = plugin.search(
                {"query": "", "settings": {"feedUrl": FEED_URL}}
            )
        self.assertEqual(len(reply["episodes"]), plugin.LATEST_EPISODES)
        self.assertEqual(reply["episodes"][0]["title"], "Ep 0")
        self.assertEqual(reply["episodes"][-1]["title"], "Ep 9")
        # Search still goes deep: an old episode is findable.
        with mock.patch.object(plugin, "_open_feed", side_effect=lambda url: io.BytesIO(big)):
            reply = plugin.search(
                {"query": "Ep 499", "settings": {"feedUrl": FEED_URL}}
            )
        self.assertEqual([e["title"] for e in reply["episodes"]], ["Ep 499"])
        # Search matches are capped at MAX_EPISODES.
        with mock.patch.object(plugin, "_open_feed", side_effect=lambda url: io.BytesIO(big)):
            reply = plugin.search(
                {"query": "Ep ", "settings": {"feedUrl": FEED_URL}}
            )
        self.assertEqual(len(reply["episodes"]), plugin.MAX_EPISODES)

    def test_transcript_language_and_html_refused(self):
        # HTML transcript (no timings) is never a subtitle; the SRT
        # after it is. With a learning language, its VTT wins.
        tea = self.search()["episodes"][0]
        self.assertEqual(tea["subtitleUrl"], "https://cdn.example.com/tea.srt")
        coffee = self.search(language="en")["episodes"][1]
        self.assertEqual(coffee["subtitleUrl"],
                         "https://cdn.example.com/coffee-en.vtt")

    def test_large_archive_feed_stops_early(self):
        # A decade-long archive feed is many megabytes: listing must
        # stop after the newest items, not refuse or read it all.
        items = "".join(
            "<item><title>Ep %d</title><guid>g%d</guid>"
            "<description>%s</description>"
            '<enclosure url="https://cdn.example.com/%d.mp3" '
            'type="audio/mpeg"/></item>' % (i, i, "notes " * 400, i)
            for i in range(3000)
        )
        big = ("<rss><channel>%s</channel></rss>" % items).encode()
        self.assertGreater(len(big), 2 * 1024 * 1024)  # old cap refused this
        read = []
        inner = io.BytesIO(big)

        class Tracking:
            def read(self, n=-1):
                chunk = inner.read(n)
                read.append(len(chunk))
                return chunk

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with mock.patch.object(plugin, "_open_feed", return_value=Tracking()):
            reply = plugin.search(
                {"query": "", "settings": {"feedUrl": FEED_URL}}
            )
        self.assertEqual(len(reply["episodes"]), plugin.LATEST_EPISODES)
        self.assertEqual(reply["episodes"][0]["title"], "Ep 0")
        self.assertLess(sum(read), len(big))  # archive not downloaded

    def test_duration_forms(self):
        for raw, want in (("3723", 3723), ("3723.9", 3723),
                          ("62:03", 3723), ("1:02:03.5", 3723), ("", 0)):
            feed = (
                "<rss xmlns:itunes=\"http://www.itunes.com/dtds/podcast-1.0.dtd\">"
                "<channel><item><title>T</title>"
                '<enclosure url="https://cdn.example.com/a.mp3" type="audio/mpeg"/>'
                "<itunes:duration>%s</itunes:duration>"
                "</item></channel></rss>" % raw
            ).encode()
            with mock.patch.object(
                plugin, "_open_feed", side_effect=lambda url, f=feed: io.BytesIO(f)
            ):
                reply = plugin.search(
                    {"query": "", "settings": {"feedUrl": FEED_URL}}
                )
            self.assertEqual(reply["episodes"][0]["duration"], want, raw)

    def test_top_podcasts_default_no_builtin(self):
        self.assertFalse(hasattr(plugin, "BUILTIN_FEEDS"))
        chart = {"feed": {"entry": [
            {"id": {"attributes": {"im:id": "111"}}},
            {"id": {"attributes": {"im:id": "222"}}},
        ]}}
        lookup = {"results": [
            {"collectionId": 222, "collectionName": "Second",
             "feedUrl": "https://example.com/2.xml", "artistName": "B",
             "primaryGenreName": "News"},
            {"collectionId": 111, "collectionName": "First",
             "feedUrl": "https://example.com/1.xml", "artistName": "A",
             "primaryGenreName": "Comedy"},
        ]}
        urls = []
        def fake_json(url):
            urls.append(url)
            return chart if "toppodcasts" in url else lookup
        with mock.patch.object(plugin, "_top_cache_path",
                               return_value=Path(tempfile.mkdtemp()) / "top.json"), \
             mock.patch.object(plugin, "_apple_json", fake_json):
            reply = plugin.feeds({"language": "en"})
        # Chart order kept, feedUrl resolved for RSS playback.
        self.assertEqual([f["name"] for f in reply["feeds"]],
                         ["First", "Second"])
        self.assertEqual(reply["feeds"][0]["feedUrl"],
                         "https://example.com/1.xml")
        self.assertIn("/us/rss/toppodcasts/", urls[0])
        self.assertIn("lookup?id=111,222", urls[1])
        # Apple down: empty list, no crash (search/own feed remain).
        with mock.patch.object(plugin, "_top_cache_path",
                               return_value=Path(tempfile.mkdtemp()) / "top.json"), \
             mock.patch.object(plugin, "_apple_json",
                               side_effect=OSError("down")):
            self.assertEqual(plugin.feeds({})["feeds"], [])

    def test_found_and_custom_feed_search(self):
        for request in (
            {"query": "", "feedId": "found",
             "settings": {"feedUrl": FEED_URL}},
            {"query": "", "feedId": "custom",
             "settings": {"feedUrl": FEED_URL}},
            {"query": "", "settings": {"feedUrl": FEED_URL}},
        ):
            with mock.patch.object(
                plugin, "_open_feed", side_effect=lambda url: io.BytesIO(FAKE_FEED)
            ) as fetch:
                reply = plugin.search(request)
            fetch.assert_called_once_with(FEED_URL)
            self.assertTrue(reply["episodes"])
        # Old built-in id is a plain error, never a guessed address.
        reply = run_plugin({"action": "search", "query": "", "feedId": "send7"})
        self.assertFalse(reply["ok"])

    def test_channel_search_apple_no_key(self):
        seen = {}
        class Reply:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def read(self, limit=-1):
                return json.dumps({"results": [
                    {"collectionName": "Tea Talk",
                     "feedUrl": "https://example.com/tea.xml",
                     "artistName": "Tea Team",
                     "primaryGenreName": "Food"},
                    {"collectionName": "Unsafe",
                     "feedUrl": "http://example.com/x.xml"},
                ]}).encode()
        def fake_open(req, timeout=0):
            seen["url"] = req.full_url
            return Reply()
        with mock.patch.object(plugin, "_search_cache_path",
                               return_value=Path(tempfile.mkdtemp()) / "cache.json"), \
             mock.patch.object(plugin.urllib.request, "urlopen", fake_open):
            reply = plugin.search_feeds({"query": "tea"})
        self.assertEqual([f["name"] for f in reply["feeds"]], ["Tea Talk"])
        self.assertTrue(reply["feeds"][0]["id"].startswith("found-"))
        self.assertEqual(reply["feeds"][0]["feedUrl"],
                         "https://example.com/tea.xml")
        self.assertIn("itunes.apple.com/search", seen["url"])
        self.assertIn("media=podcast", seen["url"])

    def test_channel_search_busy_plain_error(self):
        def denied(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 429, "no", {}, None)
        with mock.patch.object(plugin, "_search_cache_path",
                               return_value=Path(tempfile.mkdtemp()) / "cache.json"), \
             mock.patch.object(plugin.urllib.request, "urlopen", denied):
            with self.assertRaises(plugin.PodcastError) as caught:
                plugin.search_feeds({"query": "tea"})
        self.assertIn("busy", str(caught.exception))
        # Empty query = Apple top podcasts default.
        with mock.patch.object(plugin, "feeds",
                               return_value={"ok": True, "feeds": []}):
            reply = plugin.search_feeds({"query": ""})
        self.assertTrue(reply["ok"])

    def test_unknown_action(self):
        self.assertFalse(run_plugin({"action": "explode"})["ok"])

    def test_manifest(self):
        manifest = json.loads((ROOT / "plugin.json").read_text())
        self.assertEqual(manifest["id"], "org.langplayer.podcast.rss")
        self.assertEqual(manifest["type"], "podcast")
        self.assertEqual(manifest["hosts"], [])
        self.assertEqual([s["key"] for s in manifest["settings"]], ["feedUrl"])


if __name__ == "__main__":
    unittest.main()
