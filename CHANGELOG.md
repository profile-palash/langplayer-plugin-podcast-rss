# Changelog

## 1.0.6 - 2027-01-02

- Press P to open Podcasts, and P again to close it. The shortcut
  is declared by this add-on; LangPlayer's built-in keys always win.
- Your own podcast shows its real title, not link wording. The
  setting is now "Your podcast link".

## 1.0.5 - 2027-01-02

- Plain wording: the add-on name, settings labels and messages now use
  simple everyday words. No behaviour change.

## 1.0.4 - 2027-01-02

- Built-in common podcast list removed. Default channels are now
  Apple Podcasts top podcasts (by learning language), search
  still uses Apple Podcasts, no key needed.

## 1.0.3 - 2027-01-02

- Podcast search now finds podcasts through Apple Podcasts —
  no key needed. The common built-in list is still the default.

- Culips Everyday English removed from the built-in list: its
  feed shows an error.

- Opening a podcast now shows only the latest 10 episodes and
  stops reading the feed there, so channels open faster. Search
  still looks through the newest 500 episodes and returns up to
  100 matches. Episodes now include their published date.

## 1.0.2 - 2027-01-01

- Manifest-only update for LangPlayer's pluggable add-on core: this
  add-on now declares its category, capabilities, languages/hosts,
  sign-in needs, setup and settings schema version 2 in `plugin.json`.
  No behaviour change; it still works with LangPlayer 0.1.16.

## 1.0.1 - 2026-12-31

- Built-in list of common podcasts, ready with one tap: Simple
  English News Daily, Culips Everyday English, Luke's English
  Podcast, Coffee Break Spanish, Easy German, TED Talks Daily,
  Stuff You Should Know, Radiolab, The Changelog and Linux
  Unplugged. Your own RSS feed still works as **My own feed**.

- Real archive feeds open now: the feed is parsed as it downloads
  (gzip when offered) and reading stops after the newest 500
  episodes. Before, any feed over 2 MB — most long-running
  podcasts (NPR, Syntax, Huberman Lab, The Changelog, Simplecast
  shows) — was refused as "too large".
- Only timed transcripts (WebVTT/SRT) are returned as subtitles.
  An HTML/JSON transcript page (e.g. The Changelog) was previously
  handed to the player as a subtitle file and showed nothing.
- When a feed offers transcripts in several languages, the one
  matching the request's `language` (the language being learned)
  is chosen.
- Durations written as `3723.0` or `1:02:03.5` are read correctly.

## 1.0.0 - 2026-12-30

- First release: Podcast RSS add-on for LangPlayer (plugin type
  `podcast`). One source only — the single RSS feed address in the
  add-on's settings; no podcast directory and no combined services.
- Search episodes by title/description (empty search lists the
  feed), then resolve an episode to its audio address, subtitle
  (transcript) address when the feed provides one, and duration.
- Feed, audio and subtitle addresses must be HTTPS, including
  through redirects; episodes without safe HTTPS audio are skipped.
- Feed download and XML parsing are capped, XML entity
  declarations are refused, and every returned field is capped.
- Plain messages for a missing/unsafe feed address, an unreadable
  feed, and an episode that has left the feed.
