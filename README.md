# FundChain (`py-pure`)

A 100% pure-Python implementation of **FundChain**, a milestone-based crowdfunding escrow platform. Contributors pledge test FUSD tokens into an isolated campaign escrow; funds are released one milestone at a time only after contributors vote to approve the creator's submitted proof.

## How It Works

- **`MockStablecoin`** (`fundchain.py`): In-memory FUSD token with `faucet()` (10,000 FUSD), `approve()`, `transfer()`, `transfer_from()`, and an optional `on_transfer` hook for reentrancy testing.
- **`CampaignFactory` & `Campaign`** (`fundchain.py`): Enforces campaign rules (`2–5` milestones summing to `100%`), locks pledges until the goal is met (`Active`) or the deadline expires (`Failed`), runs 7-day pledge-weighted milestone votes (`>= 50%` quorum, one 7-day extension if below quorum, majority `Yes > No`), and records an append-only SHA-256 hash-chained `events` log.
- **Web UI** (`app.py`): Zero-dependency `http.server` web interface on `http://127.0.0.1:8000` for switching test wallets, minting FUSD, creating campaigns, pledging, voting, withdrawing, claiming refunds, and inspecting the event ledger.

## Running

```bash
# Run the test suite
python -m pytest -v

# Start the local web app (http://127.0.0.1:8000)
python app.py
```
