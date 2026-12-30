# Changelog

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
