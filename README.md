# Podcast (RSS feed) add-on for LangPlayer

Listen to one podcast in LangPlayer from its RSS feed address
(plugin type `podcast`). Put the feed address in this add-on's
settings, then search its episodes and play one with subtitles when
the feed provides them.

This add-on has exactly one source: the feed you choose. It never
combines podcast services, never searches a podcast directory, and
contacts no other service. A different podcast service would be its
own separate add-on.

It is installed from inside LangPlayer under **Settings → Add-ons**;
there is nothing to install by hand. Podcast entries only appear
while this add-on is installed and switched on.

## Settings

- **Podcast feed address** — the RSS feed address of the one
  podcast you want, starting with `https://`. Stored on your
  computer only.

## Privacy and safety

Only the feed address you set is opened, to list and resolve its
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
{"action": "search", "query": "history", "settings": {"feedUrl": "https://example.com/podcast.xml"}}
{"action": "resolve", "id": "episode-42", "settings": {"feedUrl": "https://example.com/podcast.xml"}}
```

Search replies `{"ok": true, "episodes": [episode, ...]}` — an
empty query lists the feed's episodes as published, otherwise
episodes whose title or description contain the query. Resolve
replies `{"ok": true, "episode": episode}`. An episode is
`{"id", "title", "description", "audioUrl", "subtitleUrl",
"duration"}` with `duration` in seconds (0 when the feed omits it)
and `subtitleUrl` empty when the feed has no transcript. Failures
reply `{"ok": false, "error": "<plain text>", "message": "<same>"}`.

Caps: feed 2 MB, 500 items scanned, 100 episodes returned, every
field capped. Episodes without a safe HTTPS audio address are
skipped.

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
publishers; this add-on only reads the feed you choose.
