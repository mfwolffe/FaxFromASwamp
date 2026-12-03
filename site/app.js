(() => {
  "use strict";

  const status = document.getElementById("status");
  const cards = new Map();
  document.querySelectorAll(".card").forEach((card) => {
    cards.set(card.dataset.id, {
      el: card,
      upBtn: card.querySelector(".vote.up"),
      downBtn: card.querySelector(".vote.down"),
      up: 0,
      down: 0,
      mine: 0,
      busy: false,
    });
  });

  function say(text) {
    status.textContent = "";
    // let the live region notice the change even when the text repeats
    requestAnimationFrame(() => { status.textContent = text; });
  }

  // ── votes ──────────────────────────────────────────────────────────────
  function render(c) {
    c.upBtn.querySelector(".count").textContent = c.up;
    c.downBtn.querySelector(".count").textContent = c.down;
    c.upBtn.setAttribute("aria-pressed", String(c.mine === 1));
    c.downBtn.setAttribute("aria-pressed", String(c.mine === -1));
    c.upBtn.setAttribute("aria-label", "Upvote, " + c.up + " so far");
    c.downBtn.setAttribute("aria-label", "Downvote, " + c.down + " so far");
  }

  function setVotingEnabled(on) {
    cards.forEach((c) => {
      for (const b of [c.upBtn, c.downBtn]) {
        b.disabled = !on;
        b.title = on
          ? (b === c.upBtn ? "Upvote" : "Downvote")
          : "Voting is unavailable right now";
      }
    });
  }

  async function loadVotes() {
    try {
      const res = await fetch("/api/votes", { credentials: "same-origin" });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      cards.forEach((c, id) => {
        const counts = data.counts[id];
        c.up = counts ? counts[0] : 0;
        c.down = counts ? counts[1] : 0;
        c.mine = data.mine[id] || 0;
        render(c);
      });
      setVotingEnabled(true);
    } catch (err) {
      setVotingEnabled(false);
    }
  }

  async function castVote(id, clicked) {
    const c = cards.get(id);
    if (!c || c.busy) return;
    const before = { up: c.up, down: c.down, mine: c.mine };
    const value = c.mine === clicked ? 0 : clicked; // pressing again takes it back

    // show the result straight away, then confirm with the server
    if (c.mine === 1) c.up -= 1;
    if (c.mine === -1) c.down -= 1;
    if (value === 1) c.up += 1;
    if (value === -1) c.down += 1;
    c.mine = value;
    c.busy = true;
    render(c);

    try {
      const res = await fetch("/api/vote", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, value }),
      });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      c.up = data.up;
      c.down = data.down;
      c.mine = data.mine;
    } catch (err) {
      Object.assign(c, before);
      say(String(err.message) === "429"
        ? "Too many votes just now. Try again in a bit."
        : "That vote didn't go through.");
    } finally {
      c.busy = false;
      render(c);
    }
  }

  // ── copy ───────────────────────────────────────────────────────────────
  function blurbText(card) {
    return Array.from(card.querySelectorAll(".blurb p"), (p) => p.textContent).join("\n");
  }

  async function writeClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.className = "visually-hidden";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    if (!ok) throw new Error("copy failed");
  }

  const copyTimers = new WeakMap();

  async function copyBlurb(btn) {
    const use = btn.querySelector("use");
    try {
      await writeClipboard(blurbText(btn.closest(".card")));
    } catch (err) {
      say("Couldn't copy that one.");
      return;
    }
    btn.classList.add("done");
    use.setAttribute("href", "#i-check");
    say("Copied.");
    clearTimeout(copyTimers.get(btn));
    copyTimers.set(btn, setTimeout(() => {
      btn.classList.remove("done");
      use.setAttribute("href", "#i-copy");
    }, 1600));
  }

  // ── wiring ─────────────────────────────────────────────────────────────
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn || btn.disabled) return;
    if (btn.classList.contains("copy")) {
      copyBlurb(btn);
    } else if (btn.classList.contains("vote")) {
      castVote(btn.closest(".card").dataset.id, Number(btn.dataset.vote));
    }
  });

  loadVotes();
})();
