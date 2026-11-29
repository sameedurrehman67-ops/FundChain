"""Comprehensive pytest suite for Pure-Python FundChain."""

import hashlib
import pytest
from fundchain import CampaignFactory, MockStablecoin

DAY = 86400


def _setup(goal=1000, milestones=(("M1", 40), ("M2", 60))):
    token = MockStablecoin()
    for u in ("creator", "alice", "bob", "carol"):
        token.faucet(u)
    factory = CampaignFactory(token)
    c = factory.create_campaign("creator", "Solar Grid", "Clean power", goal, 10 * DAY, list(milestones), now=0)
    return token, factory, c


def _pledge(token, c, user, amount, now=1):
    token.approve(user, c.address, amount)
    c.pledge(user, amount, now)


def test_token_faucet_and_transfer():
    token = MockStablecoin()
    token.faucet("alice")
    assert token.balance_of("alice") == 10_000
    token.transfer("alice", "bob", 2500)
    assert token.balance_of("alice") == 7500
    assert token.balance_of("bob") == 2500


def test_token_approve_and_transfer_from_errors():
    token = MockStablecoin()
    token.faucet("alice")
    with pytest.raises(ValueError):
        token.transfer_from("bob", "alice", "bob", 100)
    token.approve("alice", "bob", 500)
    token.transfer_from("bob", "alice", "carol", 300)
    assert token.allowance("alice", "bob") == 200
    assert token.balance_of("carol") == 300


@pytest.mark.parametrize("title,goal,deadline", [("", 100, 10), ("Ok", 0, 10), ("Ok", 100, 5)])
def test_factory_validation_basic(title, goal, deadline):
    factory = CampaignFactory(MockStablecoin())
    with pytest.raises(ValueError):
        factory.create_campaign("creator", title, "d", goal, deadline, [("A", 50), ("B", 50)], now=5)


@pytest.mark.parametrize("ms", [[("A", 100)], [("A", 20)] * 6, [("A", 0), ("B", 100)], [("A", 40), ("B", 40)]])
def test_factory_validation_milestones(ms):
    factory = CampaignFactory(MockStablecoin())
    with pytest.raises(ValueError):
        factory.create_campaign("creator", "T", "d", 100, 20, ms, now=0)


def test_multiple_isolated_campaigns():
    token, factory, c1 = _setup(goal=500)
    c2 = factory.create_campaign("bob", "Water Pump", "Clean water", 800, 10 * DAY, [("A", 50), ("B", 50)], now=0)
    _pledge(token, c1, "alice", 500)
    _pledge(token, c2, "carol", 300)
    assert c1.state == "Active" and c2.state == "Funding"
    assert token.balance_of(c1.address) == 500
    assert token.balance_of(c2.address) == 300


def test_pledge_deadline_cutoff():
    token, _, c = _setup(goal=1000)
    with pytest.raises(ValueError):
        _pledge(token, c, "alice", 500, now=10 * DAY + 1)
    assert c.state == "Failed"


def test_pledge_freezes_when_active():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 1000)
    assert c.state == "Active"
    with pytest.raises(ValueError):
        _pledge(token, c, "bob", 100)


def test_failed_campaign_full_refund():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 400)
    refund = c.claim_refund("alice", now=10 * DAY + 1)
    assert refund == 400
    assert c.state == "Failed"
    assert token.balance_of("alice") == 10_000


def test_submit_milestone_creator_only_and_hash():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 1000)
    with pytest.raises(PermissionError):
        c.submit_milestone("alice", "ipfs://abc", now=10)
    c.submit_milestone("creator", "ipfs://abc", now=10)
    assert c.milestones[0].proof_hash == hashlib.sha256(b"ipfs://abc").hexdigest()


def test_vote_contributors_only_and_single_vote():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 1000)
    c.submit_milestone("creator", "proof", now=10)
    with pytest.raises(PermissionError):
        c.vote("bob", True, now=20)
    c.vote("alice", True, now=20)
    with pytest.raises(ValueError):
        c.vote("alice", True, now=21)


def test_weighted_voting():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 700)
    _pledge(token, c, "bob", 300)
    c.submit_milestone("creator", "proof", now=10)
    c.vote("alice", True, now=20)
    c.vote("bob", False, now=20)
    c.finalize_milestone(now=10 + 7 * DAY + 1)
    assert c.milestones[0].approved is True


def test_extend_voting_once_below_quorum():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 400)
    _pledge(token, c, "bob", 600)
    c.submit_milestone("creator", "proof", now=10)
    c.vote("alice", True, now=20)
    c.extend_voting(now=10 + 7 * DAY + 1)
    with pytest.raises(ValueError):
        c.extend_voting(now=10 + 14 * DAY + 2)
    c.vote("bob", True, now=10 + 8 * DAY)
    c.finalize_milestone(now=10 + 14 * DAY + 2)
    assert c.milestones[0].approved is True


def test_extend_voting_blocked_if_quorum_met():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 600)
    _pledge(token, c, "bob", 400)
    c.submit_milestone("creator", "proof", now=10)
    c.vote("alice", True, now=20)
    with pytest.raises(ValueError):
        c.extend_voting(now=10 + 7 * DAY + 1)


def test_finalize_milestone_majority_rejection_cancels():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 400)
    _pledge(token, c, "bob", 600)
    c.submit_milestone("creator", "proof", now=10)
    c.vote("alice", True, now=20)
    c.vote("bob", False, now=20)
    c.finalize_milestone(now=10 + 7 * DAY + 1)
    assert c.state == "Cancelled"
    assert c.unreleased_at_cancel == 1000


def test_finalize_milestone_missed_quorum_after_extension_cancels():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 400)
    _pledge(token, c, "bob", 600)
    c.submit_milestone("creator", "proof", now=10)
    c.vote("alice", True, now=20)
    c.extend_voting(now=10 + 7 * DAY + 1)
    c.finalize_milestone(now=10 + 14 * DAY + 2)
    assert c.state == "Cancelled"


def test_withdraw_creator_only_and_double_withdraw_blocked():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 1000)
    c.submit_milestone("creator", "proof", now=10)
    c.vote("alice", True, now=20)
    c.finalize_milestone(now=10 + 7 * DAY + 1)
    with pytest.raises(PermissionError):
        c.withdraw_milestone("alice")
    assert c.withdraw_milestone("creator") == 400
    with pytest.raises(ValueError):
        c.withdraw_milestone("creator")


def test_full_completion_and_rounding_dust():
    token, _, c = _setup(goal=101, milestones=(("A", 33), ("B", 33), ("C", 34)))
    _pledge(token, c, "alice", 101)
    t = 10
    payouts = []
    for _ in range(3):
        c.submit_milestone("creator", "proof", now=t)
        c.vote("alice", True, now=t + 1)
        t += 7 * DAY + 2
        c.finalize_milestone(now=t)
        payouts.append(c.withdraw_milestone("creator", now=t))
    assert payouts == [33, 33, 35]
    assert c.state == "Completed"
    assert token.balance_of("creator") == 10_101


def test_proportional_cancel_refund_and_double_refund_blocked():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 600)
    _pledge(token, c, "bob", 400)
    c.submit_milestone("creator", "p1", now=10)
    c.vote("alice", True, now=20)
    c.finalize_milestone(now=10 + 7 * DAY + 1)
    c.withdraw_milestone("creator")  # 400 released, 600 remains
    c.submit_milestone("creator", "p2", now=20 + 7 * DAY)
    c.vote("alice", False, now=21 + 7 * DAY)
    c.finalize_milestone(now=20 + 14 * DAY + 2)
    assert c.state == "Cancelled"
    assert c.claim_refund("alice", now=30 * DAY) == 360
    assert c.claim_refund("bob", now=30 * DAY) == 240
    with pytest.raises(ValueError):
        c.claim_refund("alice", now=30 * DAY)


def test_hash_chained_events_integrity():
    _, _, c = _setup(goal=500)
    assert c.events[0]["prev_hash"] == "0" * 64
    for i in range(1, len(c.events)):
        assert c.events[i]["prev_hash"] == c.events[i - 1]["tx_hash"]


def test_reentrancy_attack_on_withdraw_milestone():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 1000)
    c.submit_milestone("creator", "p1", now=10)
    c.vote("alice", True, now=20)
    c.finalize_milestone(now=10 + 7 * DAY + 1)
    token.on_transfer = lambda _s, _t, _a: c.withdraw_milestone("creator")
    with pytest.raises(RuntimeError, match="Reentrancy blocked"):
        c.withdraw_milestone("creator")


def test_reentrancy_attack_on_claim_refund():
    token, _, c = _setup(goal=1000)
    _pledge(token, c, "alice", 400)
    token.on_transfer = lambda _s, _t, _a: c.claim_refund("alice", now=10 * DAY + 1)
    with pytest.raises(RuntimeError, match="Reentrancy blocked"):
        c.claim_refund("alice", now=10 * DAY + 1)
