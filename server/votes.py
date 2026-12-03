#!/usr/bin/env python3
"""Vote service for Fax from a Swamp.

Standard library only. Listens on localhost; nginx proxies /api/ to it.

  GET  /api/votes   -> {"counts": {id: [up, down]}, "mine": {id: 1|-1}}
  POST /api/vote    <- {"id": "...", "value": 1|-1|0}
                    -> {"id": "...", "up": n, "down": n, "mine": 1|-1|0}
  GET  /api/health  -> {"ok": true}

A visitor is identified by a random cookie; one vote per visitor per blurb,
changeable. Nothing here stops someone determined from clearing cookies, so
there is also a cap on live votes per blurb from one network address.

Environment:
  FAX_DB      path to the SQLite file          (default ./votes.db)
  FAX_BLURBS  path to blurbs.json from build   (default ../blurbs.json)
  FAX_HOST    bind address                     (default 127.0.0.1)
  FAX_PORT    bind port                        (default 8377)
"""
import hashlib
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("FAX_DB", "votes.db")
BLURBS_PATH = os.environ.get("FAX_BLURBS", os.path.join(HERE, "..", "blurbs.json"))
HOST = os.environ.get("FAX_HOST", "127.0.0.1")
PORT = int(os.environ.get("FAX_PORT", "8377"))

COOKIE = "voter"
COOKIE_MAX_AGE = 5 * 365 * 24 * 3600
VOTER_RE = re.compile(r"^[A-Za-z0-9_-]{22}$")
MAX_BODY = 1024
MAX_VOTES_PER_ADDR = 25  # live votes on one blurb from one address

SCHEMA = """
CREATE TABLE IF NOT EXISTS votes (
    blurb_id   TEXT NOT NULL,
    voter      TEXT NOT NULL,
    value      INTEGER NOT NULL CHECK (value IN (1, -1)),
    addr_hash  TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (blurb_id, voter)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS votes_voter ON votes (voter);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.db.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES ('salt', ?)",
            (secrets.token_hex(16),),
        )
        self.salt = self.db.execute("SELECT value FROM meta WHERE key='salt'").fetchone()[0]

    def addr_hash(self, addr):
        """Salted hash of the client address (IPv6 reduced to its /64)."""
        try:
            ip = ipaddress.ip_address(addr)
            if ip.version == 6:
                ip = ipaddress.ip_network("%s/64" % ip, strict=False).network_address
            addr = str(ip)
        except ValueError:
            pass
        return hashlib.sha256((self.salt + addr).encode()).hexdigest()[:16]

    def snapshot(self, voter):
        with self.lock:
            counts = {
                bid: [up, down]
                for bid, up, down in self.db.execute(
                    "SELECT blurb_id, SUM(value = 1), SUM(value = -1) FROM votes GROUP BY blurb_id"
                )
            }
            mine = {}
            if voter:
                mine = dict(
                    self.db.execute("SELECT blurb_id, value FROM votes WHERE voter = ?", (voter,))
                )
        return {"counts": counts, "mine": mine}

    def vote(self, blurb_id, voter, value, addr):
        """Record a vote (0 clears it). Returns the blurb's new totals, or None if capped."""
        ah = self.addr_hash(addr)
        with self.lock:
            if value == 0:
                self.db.execute(
                    "DELETE FROM votes WHERE blurb_id = ? AND voter = ?", (blurb_id, voter)
                )
            else:
                existing = self.db.execute(
                    "SELECT 1 FROM votes WHERE blurb_id = ? AND voter = ?", (blurb_id, voter)
                ).fetchone()
                if not existing:
                    n = self.db.execute(
                        "SELECT COUNT(*) FROM votes WHERE blurb_id = ? AND addr_hash = ?",
                        (blurb_id, ah),
                    ).fetchone()[0]
                    if n >= MAX_VOTES_PER_ADDR:
                        return None
                self.db.execute(
                    "INSERT INTO votes (blurb_id, voter, value, addr_hash, updated_at)"
                    " VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT (blurb_id, voter) DO UPDATE SET"
                    " value = excluded.value, addr_hash = excluded.addr_hash,"
                    " updated_at = excluded.updated_at",
                    (blurb_id, voter, value, ah, int(time.time())),
                )
            up, down = self.db.execute(
                "SELECT COALESCE(SUM(value = 1), 0), COALESCE(SUM(value = -1), 0)"
                " FROM votes WHERE blurb_id = ?",
                (blurb_id,),
            ).fetchone()
        return {"id": blurb_id, "up": up, "down": down, "mine": value}


class Handler(BaseHTTPRequestHandler):
    server_version = "faxswamp"
    store = None
    valid_ids = frozenset()

    def log_message(self, format, *args):  # nginx already keeps an access log
        pass

    # -- helpers ---------------------------------------------------------
    def voter(self):
        """Return (voter_id, is_new)."""
        try:
            jar = SimpleCookie(self.headers.get("Cookie", ""))
            token = jar[COOKIE].value if COOKIE in jar else ""
        except Exception:
            token = ""
        if VOTER_RE.match(token):
            return token, False
        return secrets.token_urlsafe(16), True

    def client_addr(self):
        return self.headers.get("X-Real-IP") or self.client_address[0]

    def reply(self, status, payload, new_voter=None):
        body = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if new_voter:
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            self.send_header(
                "Set-Cookie",
                "%s=%s; Max-Age=%d; Path=/; HttpOnly; SameSite=Lax%s"
                % (COOKIE, new_voter, COOKIE_MAX_AGE, secure),
            )
        self.end_headers()
        self.wfile.write(body)

    # -- routes ----------------------------------------------------------
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            return self.reply(200, {"ok": True, "blurbs": len(self.valid_ids)})
        if path == "/api/votes":
            voter, is_new = self.voter()
            return self.reply(
                200,
                self.store.snapshot(None if is_new else voter),
                new_voter=voter if is_new else None,
            )
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/vote":
            return self.reply(404, {"error": "not found"})
        # Requiring JSON keeps other sites from casting votes with a plain form post.
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.reply(415, {"error": "expected application/json"})
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.reply(411, {"error": "length required"})
        if length < 0 or length > MAX_BODY:
            return self.reply(413, {"error": "too large"})
        try:
            data = json.loads(self.rfile.read(length))
            blurb_id = data["id"]
            value = data["value"]
        except Exception:
            return self.reply(400, {"error": "bad request"})
        if isinstance(value, bool) or value not in (1, -1, 0):
            return self.reply(400, {"error": "value must be 1, -1 or 0"})
        if not isinstance(blurb_id, str) or blurb_id not in self.valid_ids:
            return self.reply(404, {"error": "unknown blurb"})

        voter, is_new = self.voter()
        result = self.store.vote(blurb_id, voter, value, self.client_addr())
        if result is None:
            return self.reply(429, {"error": "too many votes from this address"})
        self.reply(200, result, new_voter=voter if is_new else None)


def main():
    with open(BLURBS_PATH, encoding="utf-8") as f:
        Handler.valid_ids = frozenset(json.load(f))
    Handler.store = Store(DB_PATH)
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.daemon_threads = True
    print(
        "faxswamp votes: %d blurbs, db %s, listening on %s:%d"
        % (len(Handler.valid_ids), DB_PATH, HOST, PORT),
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
