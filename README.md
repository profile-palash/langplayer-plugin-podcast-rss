# Podcast (RSS feed) add-on for LangPlayer

Pick a podcast in LangPlayer and play an episode (plugin type
`podcast`). **Top podcasts** from Apple Podcasts are ready with one
tap — there is no built-in list to go stale — or use **My own
feed** with any RSS feed address from this add-on's settings.
Episodes play with subtitles when the feed provides them.

One feed is opened at a time; audio streams from the publisher.
Podcast search uses Apple Podcasts search — no key needed. A found podcast plays straight from its RSS feed.

It is installed from inside LangPlayer under **Settings → Add-ons**;
there is nothing to install by hand. Podcast entries only appear
while this add-on is installed and switched on.

## Settings

- **Podcast feed address** — your own podcast's RSS feed address,
  starting with `https://`, used by **My own feed**. Stored on your
  computer only. Top podcasts and search need no setting.

## Privacy and safety

Top podcasts and podcast search ask Apple Podcasts only for the chart/search words. Only the feed you pick is opened, to list and resolve its
episodes; the episode audio and subtitles then load from the
addresses in that feed. The feed, audio and subtitle addresses must
all be `https://` — plain-HTTP or password-carrying addresses are
refused, including through redirects. The feed download and parsed
XML are capped, and feeds declaring XML entities are refused. This
program runs only when you search or open an episode, then exits;
it uses no memory while you listen.

## For developers

LangPlayer sends one JSON request on stdin and reads one JSON reply
on stdout:

```json
{"action": "setup"}
{"action": "feeds"}
{"action": "search", "query": "history", "language": "en", "feedId": "found", "settings": {"feedUrl": "https://example.com/podcast.xml"}}
{"action": "search", "query": "", "feedId": "custom", "settings": {"feedUrl": "https://example.com/podcast.xml"}}
{"action": "resolve", "id": "episode-42", "feedId": "found", "settings": {"feedUrl": "https://example.com/podcast.xml"}}
```

Feeds replies `{"ok": true, "feeds": [{id, name, description,
language, category, feedUrl}, ...]}` — Apple top podcasts for the
learning language's storefront, cached 6 hours.
Search replies `{"ok": true, "episodes": [episode, ...]}` — an
empty query lists only the latest 10 episodes, otherwise episodes
whose title or description contain the query (searched across the
newest 500, up to 100 matches). Resolve
replies `{"ok": true, "episode": episode}`. An episode is
`{"id", "title", "description", "audioUrl", "subtitleUrl",
"duration", "published"}` with `duration` in seconds (0 when the
feed omits it), `published` as a `YYYY-MM-DD` date (empty when omitted)
and `subtitleUrl` empty when the feed has no transcript. Failures
reply `{"ok": false, "error": "<plain text>", "message": "<same>"}`.

The feed is parsed as it downloads (gzip when the server offers
it) and reading stops once enough episodes are in hand (10 for a
plain listing) and never past the newest 500 items, so a
long-running podcast's multi-megabyte archive feed still opens
quickly. Caps: 32 MB read, 500 items scanned, 10 episodes listed /
100 search matches returned, every field capped. Episodes without a safe HTTPS audio
address are skipped. Only timed transcripts (WebVTT/SRT) become
subtitles — an HTML/JSON transcript page is not handed to the
player — and when a feed offers several languages, the one
matching the request's `language` (the language being learned)
wins.

Run the tests (they use a fake feed, no network):

```sh
python3 -m unittest test_plugin -v
```

Build the release zip and `latest.json`:

```sh
python3 make_release.py
```

## Licence

MIT — see `LICENSE`. Episodes and subtitles belong to their
publishers; this add-on only reads the feed you pick.

## Add-on contract

`plugin.json` declares this add-on's category, capabilities,
languages/hosts, sign-in needs, setup and settings schema version 2
for LangPlayer's pluggable add-on core. The older fields stay, so
LangPlayer 0.1.16 keeps working with it.
