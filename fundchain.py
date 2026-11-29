"""Pure-Python FundChain: milestone-based crowdfunding with weighted voting."""

from dataclasses import dataclass, field
from functools import wraps
import hashlib
from typing import Callable


def _non_reentrant(fn):
    """Guard state-changing token methods against reentrant calls."""
    @wraps(fn)
    def wrapper(self, *args, **kwargs):
        if self._locked:
            raise RuntimeError("Reentrancy blocked")
        self._locked = True
        try:
            return fn(self, *args, **kwargs)
        finally:
            self._locked = False
    return wrapper


class MockStablecoin:
    """Minimal FUSD stablecoin with faucet and optional transfer hook for tests."""

    def __init__(self, on_transfer: Callable[[str, str, int], None] | None = None):
        self.balances: dict[str, int] = {}
        self.allowances: dict[tuple[str, str], int] = {}
        self.on_transfer = on_transfer

    def balance_of(self, user: str) -> int:
        return self.balances.get(user, 0)

    def allowance(self, owner: str, spender: str) -> int:
        return self.allowances.get((owner, spender), 0)

    def mint(self, to: str, amount: int) -> None:
        if amount <= 0:
            raise ValueError("Mint amount must be positive")
        self.balances[to] = self.balance_of(to) + amount

    def faucet(self, user: str) -> None:
        self.mint(user, 10_000)

    def approve(self, owner: str, spender: str, amount: int) -> None:
        if amount < 0:
            raise ValueError("Allowance cannot be negative")
        self.allowances[(owner, spender)] = amount

    def transfer(self, sender: str, to: str, amount: int) -> None:
        if amount <= 0:
            raise ValueError("Transfer amount must be positive")
        if self.balance_of(sender) < amount:
            raise ValueError("Insufficient balance")
        self.balances[sender] = self.balance_of(sender) - amount
        self.balances[to] = self.balance_of(to) + amount
        if self.on_transfer is not None:
            self.on_transfer(sender, to, amount)

    def transfer_from(self, spender: str, owner: str, to: str, amount: int) -> None:
        allowed = self.allowance(owner, spender)
        if allowed < amount:
            raise ValueError("Insufficient allowance")
        self.allowances[(owner, spender)] = allowed - amount
        self.transfer(owner, to, amount)


@dataclass
class Milestone:
    title: str
    percentage: int
    proof: str = ""
    proof_hash: str = ""
    vote_deadline: int = 0
    extended: bool = False
    votes_for: int = 0
    votes_against: int = 0
    voters: set[str] = field(default_factory=set)
    approved: bool = False
    withdrawn: bool = False


class Campaign:
    """Escrows FUSD pledges and releases funds one approved milestone at a time."""

    VOTE_WINDOW = 7 * 86400

    def __init__(
        self,
        address: str,
        token: MockStablecoin,
        creator: str,
        title: str,
        description: str,
        goal: int,
        deadline: int,
        milestones: list[tuple[str, int]],
        now: int = 0,
    ):
        self.address = address
        self.token = token
        self.creator = creator
        self.title = title
        self.description = description
        self.goal = goal
        self.deadline = deadline
        self.milestones = [Milestone(t, pct) for t, pct in milestones]
        self.state = "Funding"
        self.total_pledged = 0
        self.total_released = 0
        self.unreleased_at_cancel = 0
        self.current_milestone = 0
        self.pledges: dict[str, int] = {}
        self.refunded: set[str] = set()
        self.events: list[dict] = []
        self._locked = False
        self._log("CampaignCreated", creator, goal, now)

    def _log(self, event_type: str, actor: str, amount: int, timestamp: int) -> None:
        prev = self.events[-1]["tx_hash"] if self.events else "0" * 64
        raw = f"{prev}|{event_type}|{actor}|{amount}|{timestamp}|{len(self.events)}"
        tx_hash = hashlib.sha256(raw.encode()).hexdigest()
        self.events.append({
            "prev_hash": prev,
            "tx_hash": tx_hash,
            "type": event_type,
            "actor": actor,
            "amount": amount,
            "timestamp": timestamp,
        })

    def _sync_failed(self, now: int) -> None:
        if self.state == "Funding" and now > self.deadline and self.total_pledged < self.goal:
            self.state = "Failed"
            self._log("CampaignFailed", self.creator, self.total_pledged, now)

    @_non_reentrant
    def pledge(self, caller: str, amount: int, now: int) -> None:
        self._sync_failed(now)
        if self.state != "Funding":
            raise ValueError(f"Cannot pledge in state {self.state}")
        if now > self.deadline:
            raise ValueError("Funding deadline passed")
        if amount <= 0:
            raise ValueError("Pledge must be positive")
        self.token.transfer_from(self.address, caller, self.address, amount)
        self.pledges[caller] = self.pledges.get(caller, 0) + amount
        self.total_pledged += amount
        self._log("Pledged", caller, amount, now)
        if self.total_pledged >= self.goal:
            self.state = "Active"
            self._log("GoalReached", caller, self.total_pledged, now)

    def submit_milestone(self, caller: str, proof: str, now: int) -> None:
        if caller != self.creator:
            raise PermissionError("Only creator can submit milestone proof")
        if self.state != "Active":
            raise ValueError(f"Cannot submit milestone in state {self.state}")
        if not proof.strip():
            raise ValueError("Proof cannot be empty")
        m = self.milestones[self.current_milestone]
        if m.vote_deadline != 0 or m.approved:
            raise ValueError("Milestone already submitted")
        m.proof = proof.strip()
        m.proof_hash = hashlib.sha256(m.proof.encode()).hexdigest()
        m.vote_deadline = now + self.VOTE_WINDOW
        self._log("MilestoneSubmitted", caller, self.current_milestone, now)

    def vote(self, caller: str, approve: bool, now: int) -> None:
        if self.state != "Active":
            raise ValueError(f"Cannot vote in state {self.state}")
        weight = self.pledges.get(caller, 0)
        if weight <= 0:
            raise PermissionError("Only contributors can vote")
        m = self.milestones[self.current_milestone]
        if m.vote_deadline == 0 or now > m.vote_deadline:
            raise ValueError("Voting window is not open")
        if caller in m.voters:
            raise ValueError("Already voted on this milestone")
        m.voters.add(caller)
        if approve:
            m.votes_for += weight
        else:
            m.votes_against += weight
        self._log("Voted", caller, weight if approve else -weight, now)

    def extend_voting(self, now: int) -> None:
        if self.state != "Active":
            raise ValueError(f"Cannot extend voting in state {self.state}")
        m = self.milestones[self.current_milestone]
        if m.vote_deadline == 0 or now <= m.vote_deadline:
            raise ValueError("Voting window has not ended")
        if m.extended:
            raise ValueError("Voting already extended once")
        if (m.votes_for + m.votes_against) * 2 >= self.total_pledged:
            raise ValueError("Quorum already reached")
        m.extended = True
        m.vote_deadline = now + self.VOTE_WINDOW
        self._log("VotingExtended", self.creator, self.current_milestone, now)

    def finalize_milestone(self, now: int) -> None:
        if self.state != "Active":
            raise ValueError(f"Cannot finalize in state {self.state}")
        m = self.milestones[self.current_milestone]
        if m.vote_deadline == 0 or now <= m.vote_deadline:
            raise ValueError("Voting window has not ended")
        if m.approved:
            raise ValueError("Milestone already finalized")
        quorum_met = (m.votes_for + m.votes_against) * 2 >= self.total_pledged
        if quorum_met and m.votes_for > m.votes_against:
            m.approved = True
            self._log("MilestoneApproved", self.creator, self.current_milestone, now)
        else:
            self.state = "Cancelled"
            self.unreleased_at_cancel = self.total_pledged - self.total_released
            self._log("CampaignCancelled", self.creator, self.unreleased_at_cancel, now)

    @_non_reentrant
    def withdraw_milestone(self, caller: str, now: int = 0) -> int:
        if caller != self.creator:
            raise PermissionError("Only creator can withdraw")
        if self.state != "Active":
            raise ValueError(f"Cannot withdraw in state {self.state}")
        m = self.milestones[self.current_milestone]
        if not m.approved or m.withdrawn:
            raise ValueError("Milestone not available for withdrawal")
        is_last = self.current_milestone == len(self.milestones) - 1
        amount = (self.total_pledged - self.total_released) if is_last else (self.total_pledged * m.percentage) // 100
        m.withdrawn = True
        self.total_released += amount
        if is_last:
            self.state = "Completed"
        else:
            self.current_milestone += 1
        self._log("MilestoneWithdrawn", caller, amount, now)
        self.token.transfer(self.address, caller, amount)
        return amount

    @_non_reentrant
    def claim_refund(self, caller: str, now: int) -> int:
        self._sync_failed(now)
        if self.state not in ("Failed", "Cancelled"):
            raise ValueError(f"Refunds unavailable in state {self.state}")
        pledged = self.pledges.get(caller, 0)
        if pledged <= 0:
            raise ValueError("No pledge to refund")
        if caller in self.refunded:
            raise ValueError("Refund already claimed")
        refund = pledged if self.state == "Failed" else (pledged * self.unreleased_at_cancel) // self.total_pledged
        self.refunded.add(caller)
        self._log("RefundClaimed", caller, refund, now)
        self.token.transfer(self.address, caller, refund)
        return refund


class CampaignFactory:
    """Validates parameters and deploys isolated Campaign instances."""

    def __init__(self, token: MockStablecoin):
        self.token = token
        self.campaigns: list[Campaign] = []

    def create_campaign(
        self,
        creator: str,
        title: str,
        description: str,
        goal: int,
        deadline: int,
        milestones: list[tuple[str, int]],
        now: int,
    ) -> Campaign:
        if not title.strip():
            raise ValueError("Title cannot be empty")
        if goal <= 0:
            raise ValueError("Goal must be positive")
        if deadline <= now:
            raise ValueError("Deadline must be in the future")
        if not (2 <= len(milestones) <= 5):
            raise ValueError("Campaign must have 2 to 5 milestones")
        if any(not name.strip() or pct <= 0 for name, pct in milestones):
            raise ValueError("Each milestone needs a name and positive percentage")
        if sum(pct for _, pct in milestones) != 100:
            raise ValueError("Milestone percentages must sum to 100")
        addr = f"campaign:{len(self.campaigns) + 1}"
        campaign = Campaign(addr, self.token, creator, title.strip(), description.strip(), goal, deadline, milestones, now)
        self.campaigns.append(campaign)
        return campaign
