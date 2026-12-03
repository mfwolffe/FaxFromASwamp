# Fax from a Swamp

Source for https://ulcer.musicsian.com/ — one card per blurb, with up/down
votes and a copy button.

## Layout

    content/blurbs.md     the blurbs, in display order
    site/                 page template, css, js, favicon, fonts
    server/votes.py       vote service (Python standard library + SQLite)
    build.py              content + site -> dist/
    deploy/               nginx config and systemd unit
    setup.sh              one-time server setup (also does the first deploy)
    deploy.sh             build and publish a release

Nothing to install: the build and the vote service run on the system
Python 3.9 with no packages.

## Going live

1. Point a DNS A record for `ulcer.musicsian.com` at this server.
2. `./setup.sh`

After that, `./deploy.sh` publishes any change. Re-run `./setup.sh` only
after editing something in `deploy/`.

## Editing blurbs

Each blurb starts with `Big time` (capital B). Lines that don't start with
it belong to the blurb above. Cards appear in file order.

Votes are tied to a blurb's text, not its position, so reordering or adding
blurbs keeps existing counts. Changing a blurb's wording starts it at zero.

## Votes

- Stored in `/var/lib/faxswamp/votes.db`, outside the release directories.
- One vote per visitor per blurb, tracked by a cookie; pressing the same
  button again takes the vote back.
- This is not tamper-proof. Clearing cookies allows another vote; nginx
  rate-limits `/api/` and the service caps live votes per blurb from one
  address at 25.

Backup: `sudo sqlite3 /var/lib/faxswamp/votes.db ".backup votes-backup.db"`

Logs: `sudo journalctl -u faxswamp`, `/var/log/nginx/ulcer.*.log`

## Local preview

    python3 build.py
    python3 -m http.server -d dist/public 8000

That shows the page with voting switched off; votes need nginx in front of
`server/votes.py`, as in `deploy/nginx.conf`.

## Fonts

Courier Prime, SIL Open Font License 1.1 (latin subset, via Fontsource).
