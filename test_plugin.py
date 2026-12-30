"""Tests for the Podcast RSS add-on.

A fake feed stands in for the real one (the fetch step is stubbed),
so the tests need no network. Address validation is also exercised
through the real program on stdin/stdout.
"""

import json
import subprocess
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
      <enclosure url="https://cdn.example.com/tea.mp3" type="audio/mpeg"/>
      <podcast:transcript url="https://cdn.example.com/tea.srt" type="application/srt"/>
      <itunes:duration>1:02:03</itunes:duration>
    </item>
    <item>
      <title>Coffee Basics</title>
      <description>Beans and brewing.</description>
      <enclosure url="https://cdn.example.com/coffee.mp3" type="audio/mpeg"/>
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
    def search(self, query=""):
        with mock.patch.object(plugin, "_fetch", return_value=FAKE_FEED) as fetch:
            reply = plugin.search(
                {"query": query, "settings": {"feedUrl": FEED_URL}}
            )
        fetch.assert_called_once_with(FEED_URL)  # one source only
        return reply

    def test_setup(self):
        self.assertEqual(run_plugin({"action": "setup"}), {"ok": True})

    def test_search_lists_safe_episodes(self):
        reply = self.search()
        self.assertTrue(reply["ok"])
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
        coffee = reply["episodes"][1]
        self.assertEqual(coffee["id"], coffee["audioUrl"])  # no guid
        self.assertEqual(coffee["subtitleUrl"], "")
        self.assertEqual(coffee["duration"], 750)

    def test_search_filters_by_query(self):
        reply = self.search("TEA")
        self.assertEqual([e["id"] for e in reply["episodes"]], ["episode-42"])
        self.assertEqual(self.search("no such topic")["episodes"], [])

    def test_resolve(self):
        with mock.patch.object(plugin, "_fetch", return_value=FAKE_FEED):
            reply = plugin.resolve(
                {"id": "episode-42", "settings": {"feedUrl": FEED_URL}}
            )
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["episode"]["title"], "History of Tea")
        with mock.patch.object(plugin, "_fetch", return_value=FAKE_FEED):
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
        with mock.patch.object(plugin, "_fetch", return_value=evil):
            with self.assertRaises(plugin.PodcastError):
                plugin.search({"query": "", "settings": {"feedUrl": FEED_URL}})

    def test_bad_xml_and_caps(self):
        with mock.patch.object(plugin, "_fetch", return_value=b"not xml"):
            with self.assertRaises(plugin.PodcastError):
                plugin.search({"query": "", "settings": {"feedUrl": FEED_URL}})
        items = "".join(
            "<item><title>Ep %d</title><guid>g%d</guid>"
            '<enclosure url="https://cdn.example.com/%d.mp3" '
            'type="audio/mpeg"/></item>' % (i, i, i)
            for i in range(600)
        )
        big = ("<rss><channel>%s</channel></rss>" % items).encode()
        with mock.patch.object(plugin, "_fetch", return_value=big):
            reply = plugin.search(
                {"query": "", "settings": {"feedUrl": FEED_URL}}
            )
        self.assertEqual(len(reply["episodes"]), plugin.MAX_EPISODES)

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
