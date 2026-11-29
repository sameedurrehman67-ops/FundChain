"""Zero-dependency stdlib HTTP web UI for Pure-Python FundChain."""

from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import time
from urllib.parse import parse_qs, quote_plus

from fundchain import CampaignFactory, MockStablecoin

WALLETS = ["creator", "alice", "bob", "carol"]
TOKEN = MockStablecoin()
FACTORY = CampaignFactory(TOKEN)
STATE = {"wallet": "alice", "offset": 0, "msg": ""}
for w in WALLETS:
    TOKEN.faucet(w)


def sim_now() -> int:
    return int(time.time()) + STATE["offset"]


def _parse_milestones(raw: str) -> list[tuple[str, int]]:
    items = []
    for part in raw.split(","):
        name, pct = part.split(":", 1)
        items.append((name.strip(), int(pct.strip())))
    return items


def _render_campaign(idx: int, c) -> str:
    m = c.milestones[c.current_milestone]
    pct = min(100, (c.total_pledged * 100) // c.goal) if c.goal else 0
    rows = "".join(
        f"<tr><td>{escape(e['type'])}</td><td>{escape(e['actor'])}</td>"
        f"<td>{e['amount']}</td><td><code>{e['prev_hash'][:10]}..</code></td>"
        f"<td><code>{e['tx_hash'][:10]}..</code></td></tr>"
        for e in c.events
    )
    return f"""
    <div class="card">
      <div class="row"><h3>#{idx+1} {escape(c.title)}</h3><span class="badge">{c.state}</span></div>
      <p>{escape(c.description)} | Creator: <b>{escape(c.creator)}</b> | Goal: <b>{c.total_pledged}/{c.goal} FUSD</b> ({pct}%)</p>
      <p>Milestone {c.current_milestone+1}/{len(c.milestones)}: <b>{escape(m.title)}</b> ({m.percentage}%) |
         Votes: +{m.votes_for} / -{m.votes_against} | Proof: <code>{escape(m.proof_hash[:12] or 'none')}</code></p>
      <div class="actions">
        <form method="post" action="/action"><input type="hidden" name="op" value="pledge"><input type="hidden" name="cid" value="{idx}">
          <input name="amount" type="number" value="500" style="width:80px"><button>Pledge</button></form>
        <form method="post" action="/action"><input type="hidden" name="op" value="submit"><input type="hidden" name="cid" value="{idx}">
          <input name="proof" placeholder="ipfs://proof"><button>Submit Proof</button></form>
        <form method="post" action="/action"><input type="hidden" name="op" value="vote"><input type="hidden" name="cid" value="{idx}">
          <button name="approve" value="1">Vote Yes</button><button name="approve" value="0" class="sec">Vote No</button></form>
        <form method="post" action="/action"><input type="hidden" name="op" value="extend"><input type="hidden" name="cid" value="{idx}"><button class="sec">Extend</button></form>
        <form method="post" action="/action"><input type="hidden" name="op" value="finalize"><input type="hidden" name="cid" value="{idx}"><button>Finalize</button></form>
        <form method="post" action="/action"><input type="hidden" name="op" value="withdraw"><input type="hidden" name="cid" value="{idx}"><button>Withdraw</button></form>
        <form method="post" action="/action"><input type="hidden" name="op" value="refund"><input type="hidden" name="cid" value="{idx}"><button class="sec">Claim Refund</button></form>
      </div>
      <details><summary>Event Ledger ({len(c.events)})</summary>
        <table><tr><th>Type</th><th>Actor</th><th>Amount</th><th>Prev Hash</th><th>Tx Hash</th></tr>{rows}</table>
      </details>
    </div>"""


def render_page(msg: str = "") -> str:
    w = STATE["wallet"]
    opts = "".join(f"<option value='{x}' {'selected' if x == w else ''}>{x} ({TOKEN.balance_of(x)} FUSD)</option>" for x in WALLETS)
    cards = "".join(_render_campaign(i, c) for i, c in enumerate(FACTORY.campaigns)) or "<p>No campaigns yet. Create one below.</p>"
    banner = f"<div class='msg'>{escape(msg)}</div>" if msg else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>FundChain Py-Pure</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0f172a;color:#f8fafc;margin:0;padding:24px}}
.wrap{{max-width:960px;margin:auto}}.top,.card{{background:#1e293b;border:1px solid #334155;border-radius:10px;padding:16px;margin-bottom:16px}}
.row,.actions{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:space-between}}
.actions{{justify-content:flex-start;margin:10px 0}}
button{{background:#7c3aed;color:#fff;border:0;padding:7px 12px;border-radius:6px;cursor:pointer}}
button.sec{{background:#334155}}input,select{{padding:6px;border-radius:6px;border:1px solid #475569;background:#0f172a;color:#fff}}
.badge{{background:#7c3aed;padding:3px 10px;border-radius:999px;font-size:12px}}
.msg{{background:#312e81;border:1px solid #7c3aed;padding:10px;border-radius:8px;margin-bottom:16px}}
table{{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}}th,td{{border-bottom:1px solid #334155;padding:4px;text-align:left}}
</style></head><body><div class="wrap">
<div class="top row"><h2>FundChain <small>(Pure Python)</small></h2>
  <form method="post" action="/action" class="row"><input type="hidden" name="op" value="wallet">
    <select name="wallet" onchange="this.form.submit()">{opts}</select></form>
  <form method="post" action="/action"><input type="hidden" name="op" value="faucet"><button>Faucet +10,000 FUSD</button></form>
  <form method="post" action="/action"><input type="hidden" name="op" value="warp"><button class="sec">+8 Days (Sim)</button></form>
</div>{banner}
<div class="card"><h3>Create Campaign</h3>
  <form method="post" action="/action" class="actions"><input type="hidden" name="op" value="create">
    <input name="title" placeholder="Title" required><input name="desc" placeholder="Description">
    <input name="goal" type="number" value="1000" style="width:90px">
    <input name="days" type="number" value="14" style="width:65px">
    <input name="milestones" value="Prototype:40,Launch:60" style="width:200px"><button>Launch</button>
  </form></div>{cards}</div></body></html>"""


def handle_action(form: dict[str, list[str]]) -> str:
    op = form.get("op", [""])[0]
    w, now = STATE["wallet"], sim_now()
    if op == "wallet":
        STATE["wallet"] = form.get("wallet", [w])[0]
        return f"Switched wallet to {STATE['wallet']}"
    if op == "faucet":
        TOKEN.faucet(w)
        return f"Minted 10,000 FUSD to {w}"
    if op == "warp":
        STATE["offset"] += 8 * 86400
        return "Advanced simulated clock by 8 days"
    if op == "create":
        ms = _parse_milestones(form.get("milestones", [""])[0])
        days = int(form.get("days", ["14"])[0])
        c = FACTORY.create_campaign(w, form.get("title", [""])[0], form.get("desc", [""])[0], int(form.get("goal", ["0"])[0]), now + days * 86400, ms, now)
        return f"Created campaign '{c.title}'"
    c = FACTORY.campaigns[int(form["cid"][0])]
    if op == "pledge":
        amt = int(form["amount"][0])
        TOKEN.approve(w, c.address, amt)
        c.pledge(w, amt, now)
        return f"{w} pledged {amt} FUSD"
    if op == "submit":
        c.submit_milestone(w, form.get("proof", [""])[0], now)
        return "Submitted milestone proof"
    if op == "vote":
        c.vote(w, form.get("approve", ["1"])[0] == "1", now)
        return f"{w} voted"
    if op == "extend":
        c.extend_voting(now)
        return "Extended voting by 7 days"
    if op == "finalize":
        c.finalize_milestone(now)
        return f"Finalized milestone (state: {c.state})"
    if op == "withdraw":
        return f"Creator withdrew {c.withdraw_milestone(w, now)} FUSD"
    if op == "refund":
        return f"{w} claimed {c.claim_refund(w, now)} FUSD refund"
    return "Unknown action"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        msg = parse_qs(self.path.split("?", 1)[1]).get("msg", [""])[0] if "?" in self.path else ""
        body = render_page(msg).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode())
        try:
            msg = handle_action(form)
        except Exception as exc:
            msg = f"Error: {exc}"
        self.send_response(303)
        self.send_header("Location", f"/?msg={quote_plus(msg)}")
        self.end_headers()

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    print("FundChain running at http://127.0.0.1:8000")
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
