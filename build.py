#!/usr/bin/env python3
"""Build the site: content/blurbs.md + site/ -> dist/

dist/public/      everything nginx serves
dist/blurbs.json  the list of valid blurb ids, read by server/votes.py
dist/server/      the vote service

Standard library only (works on the system Python 3.9).
"""
import hashlib
import html
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content" / "blurbs.md"
SITE = ROOT / "site"
DIST = ROOT / "dist"

MARKER = "Big time"


def parse_blurbs(text):
    """Split the raw file into blurbs, each a list of lines.

    A blurb starts wherever "Big time" (capital B) appears: normally at the
    start of a line, but two blurbs occasionally end up glued together on one
    line, so a mid-line marker starts a new blurb too. Lowercase "big time"
    inside a sentence is left alone. Any other line continues the blurb above.
    """
    blurbs = []
    glued = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        pieces = [p.strip() for p in re.split(r"(?=%s)" % re.escape(MARKER), line)]
        pieces = [p for p in pieces if p]
        if len([p for p in pieces if p.startswith(MARKER)]) > 1 or (
            len(pieces) > 1 and not pieces[0].startswith(MARKER)
        ):
            glued.append(lineno)
        for piece in pieces:
            if piece.startswith(MARKER):
                blurbs.append([piece])
            elif blurbs:
                blurbs[-1].append(piece)
            else:
                sys.exit("line %d: text before the first '%s' blurb" % (lineno, MARKER))
    return blurbs, glued


def assign_ids(blurbs):
    """Give each blurb an id derived from its text.

    Votes are keyed on this id, so they follow a blurb when cards are
    reordered or new ones are added. Editing a blurb's text gives it a new id
    (and a fresh count).
    """
    seen = {}
    out = []
    for lines in blurbs:
        text = "\n".join(lines)
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
        seen[digest] = seen.get(digest, 0) + 1
        if seen[digest] > 1:  # identical text appearing twice
            digest = "%s-%d" % (digest, seen[digest])
        out.append({"id": digest, "lines": lines})
    return out


def icon(name):
    return '<svg class="icon" aria-hidden="true" focusable="false"><use href="#i-%s"/></svg>' % name


def render_card(n, total, blurb):
    width = max(3, len(str(total)))
    paras = []
    for i, line in enumerate(blurb["lines"]):
        body = html.escape(line, quote=False)
        if i == 0:
            rest = body[len(MARKER):]
            body = "<strong>%s</strong>%s" % (MARKER, rest)
        paras.append("      <p>%s</p>" % body)
    bid = blurb["id"]
    return """  <article class="card" id="b-{bid}" data-id="{bid}">
    <a class="no" href="#b-{bid}" aria-label="Link to blurb {n}">No. {num}</a>
    <div class="blurb">
{paras}
    </div>
    <div class="actions">
      <button type="button" class="vote up" data-vote="1" aria-pressed="false" aria-label="Upvote" title="Upvote" disabled>{up}<span class="count">0</span></button>
      <button type="button" class="vote down" data-vote="-1" aria-pressed="false" aria-label="Downvote" title="Downvote" disabled>{down}<span class="count">0</span></button>
      <button type="button" class="copy" aria-label="Copy text" title="Copy text">{copy}</button>
    </div>
  </article>""".format(
        bid=bid,
        n=n,
        num=str(n).zfill(width),
        paras="\n".join(paras),
        up=icon("up"),
        down=icon("down"),
        copy=icon("copy"),
    )


def main():
    blurbs, glued = parse_blurbs(CONTENT.read_text(encoding="utf-8"))
    if not blurbs:
        sys.exit("no blurbs found in %s" % CONTENT)
    blurbs = assign_ids(blurbs)

    if DIST.exists():
        shutil.rmtree(DIST)
    public = DIST / "public"
    shutil.copytree(SITE, public, ignore=shutil.ignore_patterns("index.template.html"))
    shutil.copytree(ROOT / "server", DIST / "server", ignore=shutil.ignore_patterns("__pycache__"))

    # Cache-busting tag for css/js, derived from their contents.
    h = hashlib.sha1()
    for name in ("style.css", "app.js"):
        h.update((SITE / name).read_bytes())
    version = h.hexdigest()[:8]

    cards = "\n".join(render_card(i, len(blurbs), b) for i, b in enumerate(blurbs, 1))
    page = (SITE / "index.template.html").read_text(encoding="utf-8")
    page = page.replace("{{cards}}", cards).replace("{{v}}", version)
    (public / "index.html").write_text(page, encoding="utf-8")

    (DIST / "blurbs.json").write_text(
        json.dumps([b["id"] for b in blurbs]), encoding="utf-8"
    )

    multi = sum(1 for b in blurbs if len(b["lines"]) > 1)
    print("built %d blurbs (%d multi-line) -> %s" % (len(blurbs), multi, DIST))
    if glued:
        print("note: split blurbs that were glued together on line(s): %s"
              % ", ".join(map(str, glued)))


if __name__ == "__main__":
    main()
