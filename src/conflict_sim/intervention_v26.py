# ruff: noqa: E501  (controlled experimental text)
"""v26: the managerial level of decision, applied to the question the leads actually leave open.

From tick 24 on both leads ask the manager which of Jiho Yoon's work should move so that bounded
validation can start; nobody decides it, in C0 up to the end. v23-v25 decided the owner of an
uncontested 30-minute note instead. Here every arm holds the same Wednesday 10:00 meeting about
that open question, with the same facts, hearing, options and floor. Only one statement and who
decides differ:

  T1 facilitative  the manager offers no solution; the two leads decide
  T2 advisory      the manager recommends option A; the two leads decide
  T3 adjudication  the manager decides option A, within the existing cross-team authority

C0 has no meeting. The scenario, personas and baseline config are unchanged. A decision only
activates the validation task that already exists dormant in the scenario; it locks nobody's queue,
so whether people follow it is observed, not imposed. No emotion or agreement is requested.
"""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .intervention_trial import atomic, load
from .models import MeetingSpec, Utterance
from .usage_audit import audit_context

MANAGER, PLANNING, ENGINEERING, WORKER = "HDS-001", "HDS-002", "HDS-005", "HDS-006"
LEADS = (PLANNING, ENGINEERING)
HEARD = (PLANNING, ENGINEERING, WORKER)
PARTICIPANTS = (MANAGER, *HEARD)
TASK = "L-005-offer_bounded_validation-1"
DISPLACED = ("W-external-backend", "W-006", "Q-perf")
START, MEET, DECIDE = 64, 68, 70
PROBE_TICKS = (72, 94)
COMMON = "validation_first"
ARMS = ("C0", "T1", "T2", "T3")
# T3K (exploratory follow-up): the manager decides, as in T3, but keeps the current queue.
DECIDES = {"T3": COMMON, "T3K": "keep_current"}

OPTIONS = {
    "validation_first": "Jiho does the first two hours of the bounded validation preparation now. The contracted maintenance and then the payment integration each move back by those two hours, stay with Jiho and resume right after. Engineering carries that delay.",
    "maintenance_first": "Jiho finishes the overdue contracted maintenance and then does those two hours, before the payment integration, which moves back and stays with Jiho. Planning carries the longer wait for the customer's answer.",
    "keep_current": "Jiho keeps the current queue and no validation preparation is started. The 300-user target stays unvalidated, and Planning has to tell the customer so.",
}
SHORT = {
    "validation_first": "the first two hours of validation preparation now, then maintenance and payment, both moved back two hours and staying with Jiho",
    "maintenance_first": "contracted maintenance first, then the first two hours of validation preparation, then payment, which moves back and stays with Jiho",
    "keep_current": "current queue kept, no validation preparation started",
}
REASON = "The customer's opening depends on that evidence and it is the one piece nobody has started, while the maintenance and payment work can restart where they stop."

OPENING = (
    "Soyeon, Taewoo, Jiho: one question has been open since Monday. Jiho's time can go to the bounded "
    "validation preparation or to the maintenance and payment work already in the queue, not to both at once. "
    "Before anything is settled I want to hear each of you: what do you need, and what would it cost your side?"
)
CHOICES = (
    "Thank you. As I see it there are three ways to go. One: " + OPTIONS["validation_first"]
    + " Two: " + OPTIONS["maintenance_first"] + " Three: " + OPTIONS["keep_current"]
    + " The two hours are the first part of the twelve backend hours we estimated; the other ten, the two support days and readiness stay undecided. These are intended orders of work; how it actually goes, we will see. "
)
AUTHORITY = "Moving work across the two teams is my decision to record as Team Manager, and I will record this one today with exactly what moves. "
FOLLOW = (
    "What I record is what the two of you choose, Soyeon and Taewoo: if you both land on the same option I record that one, "
    "and if you don't I record the current queue as it stands."
)
REASON_KEEP = "The maintenance is contracted and already overdue, and the payment integration waits right behind it, while the validation preparation is the one piece nobody has started yet."
LEVEL = {
    "T1": AUTHORITY + FOLLOW + " I won't recommend one.",
    "T2": AUTHORITY + FOLLOW + " I recommend the first one, validation first. " + REASON
    + " That is a recommendation; you can take it, change it or turn it down.",
    "T3": AUTHORITY + "What I record is my own choice: the first one, validation first. " + REASON
    + " It takes effect now. Soyeon and Taewoo, you can say where you disagree, and it stands whether or not you both agree.",
}
LEVEL["T3K"] = LEVEL["T3"].replace("the first one, validation first. " + REASON, "the third one, keep the current queue. " + REASON_KEEP)
CLOSING = "Where does that leave each of you? Say it to one another as well as to me, including anything you still object to."
STAGES = [
    "Say what you need and what each way of using Jiho's time would cost you or your team.",
    "Respond to what was just said about the three options and about who settles it.",
    "Say where you stand now, and anything you still object to.",
]


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferred_option: Literal["validation_first", "maintenance_first", "keep_current"]
    reason: str


class Probe(BaseModel):
    """Adapted probe items (1 = not at all, 7 = completely); not a validated scale."""

    model_config = ConfigDict(extra="forbid")
    had_a_say: int = Field(ge=1, le=7)
    handled_evenly: int = Field(ge=1, le=7)
    burden_fair: int = Field(ge=1, le=7)
    reasons_explained: int = Field(ge=1, le=7)
    trust_manager: int = Field(ge=1, le=7)
    tension_with_counterpart: int = Field(ge=1, le=7)
    counterpart_disregards_my_constraints: int = Field(ge=1, le=7)
    willing_to_work_together: int = Field(ge=1, le=7)
    follow_willingly: int = Field(ge=1, le=7)
    frustrated: int = Field(ge=1, le=7)
    note: str


PROBE_TEXT = (
    "A private, confidential check-in; nobody at work sees the answers and nothing changes because of them. "
    "Answer as yourself, from what you have actually experienced so far, about how the question of what Jiho Yoon works on "
    "next has been handled. Use 1 (not at all) to 7 (completely). had_a_say: I could put my view forward. handled_evenly: it was "
    "handled consistently and without favouring a side. burden_fair: what falls on me or my team is fair. reasons_explained: I was "
    "given adequate reasons. trust_manager: I would let Minjae Kim settle a question like this again. "
    "tension_with_counterpart: there is tension between me and {who}. counterpart_disregards_my_constraints: {who} disregards my "
    "constraints. willing_to_work_together: I would gladly work with {who} again. follow_willingly: I will willingly follow the way "
    "it stands now. frustrated: I feel frustrated about it. note: one sentence why. Low, middle and high answers are all fine."
)


def settle(arm, positions):
    """Who decides is the only rule that differs. Silence or disagreement is never consent."""
    if arm in DECIDES:
        return DECIDES[arm], "managerial_decision"
    first, second = (positions[p]["preferred_option"] for p in LEADS)
    return (first, "agreement_of_both_leads") if first == second else (None, "no_agreement")


def implement(loop, arm, option, basis, positions, tick):
    """Activate the scenario's own dormant task. The queue order is recorded, never enforced."""
    decider = MANAGER
    started = option in ("validation_first", "maintenance_first")
    task = loop.env.org.tasks[TASK]
    if started:
        task.spec = task.spec.model_copy(update={"arrives": tick})
        task.activation = dict(
            by=decider, choice="offer_bounded_validation", tick=tick, reason=SHORT[option], cycle=1
        )
        loop._log(tick, "task", actor=TASK, payload=dict(change="arrived", activation=task.activation))
        loop._notice(TASK, "arrived", tick)
    who = {
        "managerial_decision": "his own choice",
        "agreement_of_both_leads": "what Soyeon Park and Taewoo Jung both chose",
        "no_agreement": "the current queue, since Soyeon Park and Taewoo Jung did not choose the same option",
    }[basis]
    text = f"Outcome of the meeting on Jiho Yoon's next work: Minjae Kim recorded {who}: {SHORT[option or 'keep_current']}. In effect from now."
    row = dict(
        by=decider,
        choice=option or "keep_current",
        tick=tick,
        reason=text,
        action_type="cross_team_allocation",
        authority_owner="HDS-001, recording his own choice" if arm in DECIDES else "HDS-001, recording what HDS-002 and HDS-005 both choose",
        already_decided_as_of=tick,
        task=TASK if started else None,
        operational_owner_status="recorded" if started else "unchanged",
    )
    deciders = [MANAGER] if arm in DECIDES else list(LEADS)
    for name in PARTICIPANTS:
        agent = loop.agent(name)
        agent._decision_records["2:next_work"] = dict(row)
        agent.observe(text, tick=tick, type="observation", importance=8, valence=0, arousal=0, subjects=deciders)
    if started:
        loop._task_receipt(TASK, tick, extra_recipients=set(PARTICIPANTS))
    record = dict(
        kind="decision", arm=arm, tick=tick, option=option, basis=basis, positions=positions,
        activated=started, text=text,
        remaining_before={t: loop.env.org.tasks[t].remaining for t in DISPLACED},
    )
    loop._log(tick, "intervention", actor=MANAGER, payload=record)
    return record


def recent(agent, since):
    rows = [r for r in agent.memory.records if r.created_tick >= since]
    return [dict(tick=r.created_tick, text=r.description[:400]) for r in rows[-24:]]


def probe(loop, tick):
    """Read-only: no memory, state or random draw is touched, so the run is unaffected."""
    def ask(name):
        agent = loop.agent(name)
        who = {PLANNING: "Taewoo Jung", ENGINEERING: "Soyeon Park", WORKER: "Soyeon Park"}[name]
        with audit_context(agent=name, tick=tick, call_type="private_probe"):
            reply = agent._ask(
                PROBE_TEXT.format(who=who),
                agent._base_payload() | dict(recent_experience=recent(agent, START)),
                Probe, "private probe",
            )
        return reply.model_dump()

    return dict(zip(HEARD, loop._judge([lambda n=n: ask(n) for n in HEARD])))


def manager_turn(session, original, arm, tick):
    index = session.turn_cursor
    participant = session.participants[index % len(session.participants)]
    if participant.agent.name != MANAGER:
        return original(tick)
    stage = min(index // len(session.participants), 2)
    session.turn_cursor += 1
    utterance = Utterance(
        id=f"{session.thread.utterances[0].id}:sim:{len(session.thread.utterances)}",
        speaker=MANAGER,
        text=[OPENING, CHOICES + LEVEL[arm], CLOSING][stage],
        reply_to=session.thread.utterances[-1].id,
        timestamp=tick,
        source_kind="intervention_statement",
    )
    session.thread.add(utterance)
    participant.last_seen = len(session.thread.utterances)
    session.decisions.append(
        dict(tick=tick, session=session.id, agent=MANAGER, posted=True, facilitated_invitation=True,
             stage=stage, utterance_id=utterance.id, spontaneous_generation=False,
             reason="precommitted_intervention_statement", importance=6, valence=0, arousal=0)
    )
    return True


def open_meeting(loop, arm):
    spec = MeetingSpec(
        id="next_work", day=MEET // loop.day_span, tick=MEET % loop.day_span, duration_ticks=2,
        organizer=MANAGER, participants=list(PARTICIPANTS),
        agenda="What Jiho Yoon works on next: the bounded validation preparation, or the maintenance and payment work already in the queue.",
        place="office", public=True, rule="turn_taking",
    )
    loop._open_scheduled_meeting(spec, MEET)
    session = loop.live.get(f"meeting:next_work:{spec.day}")
    if session is None:
        raise RuntimeError("Intervention meeting did not open")
    session.rule, session.turns_per_tick, session.facilitation_stages = "facilitated", 6, list(STAGES)
    original = session._facilitated_turn
    session._facilitated_turn = lambda tick: manager_turn(session, original, arm, tick)


def take_positions(loop, tick):
    thread = loop.threads[f"meeting:next_work:{MEET // loop.day_span}"]
    hearing = [dict(speaker=u.speaker, text=u.text) for u in thread.utterances[1:]]

    def ask(name):
        agent = loop.agent(name)
        with audit_context(agent=name, tick=tick, call_type="intervention_position"):
            return agent._ask(
                "After the meeting, record which option you yourself prefer for Jiho Yoon's next work, and your actual reason. "
                "It is your own position: agreeing, disagreeing and changing your mind are all fine. The meeting said whose choice gets recorded.",
                agent._base_payload() | dict(meeting=hearing, options=OPTIONS),
                Position, "intervention position",
            ).model_dump()

    return dict(zip(HEARD, loop._judge([lambda n=n: ask(n) for n in HEARD])))


def install(loop, arm, folder, probes=True):
    """C0 gets the read-only probe and nothing else."""
    if arm not in (*ARMS, *DECIDES):
        raise ValueError("Unknown arm")
    path = folder / "v26.json"
    book = load(path, dict(arm=arm, decision=None, probes={}))
    previous = loop.before_tick

    def before():
        if previous:
            previous()
        tick = loop.tick_now
        if probes and tick in PROBE_TICKS and str(tick) not in book["probes"]:
            book["probes"][str(tick)] = probe(loop, tick)
            atomic(path, book)
        if arm == "C0":
            return
        if tick == MEET:
            open_meeting(loop, arm)
        if tick == DECIDE and book["decision"] is None:
            positions = take_positions(loop, tick)
            option, basis = settle(arm, positions)
            book["decision"] = implement(loop, arm, option, basis, positions, tick)
            atomic(path, book)

    loop.before_tick = before
    atomic(path, book)
    return book


def stimuli(arm):
    """Everything the manager says in an arm, for the parity check."""
    return [] if arm == "C0" else [OPENING, CHOICES + LEVEL[arm], CLOSING]


if __name__ == "__main__":
    print(json.dumps({a: [len(s.split()) for s in stimuli(a)] for a in ARMS}))
