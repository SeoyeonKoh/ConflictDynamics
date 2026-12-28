import json
from pathlib import Path

import pytest

from conflict_sim.agent import Agent
from conflict_sim.conversation import TALK, WIKI
from conflict_sim.models import (
    Action,
    AgentSpec,
    BlockedTask,
    Config,
    DayPlan,
    Decision,
    HelpWanted,
    Message,
    Outcome,
    PlanItem,
    Received,
    Rejected,
    TaskView,
    Thread,
    Utterance,
    View,
)

ROOT = Path(__file__).resolve().parents[1]


class FakeLLM:
    def __init__(self, response):
        self.response = response
        self.requests = []

    def complete(self, **request):
        self.requests.append(request)
        return self.response

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def seed():
    return Thread(
        [
            Utterance(
                id="root", speaker="A", text="Please check this source.", reply_to=None, timestamp=0
            )
        ]
    )


def config(**overrides):
    fields = dict(
        n_agents=3,
        agents=[AgentSpec(name=n, persona="Works.") for n in "ABC"],
        model_decide="small",
        model_speak="large",
        persona_placement="payload",
    )
    return Config(**(fields | overrides))


def make_agent(llm, **overrides):
    spec = AgentSpec(
        name="B", persona="Prefers independent sources. Writes concise replies.", availability=0.8
    )
    return Agent(spec, config(**overrides), llm)


def view(**fields):
    fields = {
        "agent": "B",
        "day": 0,
        "tick": 5,
        "phase": "morning",
        "place": "dev-office",
        "places": {"lobby": "lobby", "dev-office": "office", "cafeteria": "cafeteria"},
        "tasks": [TaskView(id="api", description="Ship it", owner="B", progress=0.2, due=28)],
        "stress": 0.1,
        "mood": 0.0,
    } | fields
    if "workable" not in fields:  # what the environment would let me work on
        waiting = {b.task for b in fields.get("blocked", [])}
        fields["workable"] = [
            t.id
            for t in sorted(fields["tasks"], key=lambda t: t.due)
            if t.progress < 1 and t.lifecycle != "review" and t.id not in waiting
            if t.role in ("owner", "contributor", "helper")
        ]
    return View(**fields)


def action_json(**fields):
    return json.dumps(
        {
            "kind": "rest",
            "expression": "tired",
            "reflection": "Waiting on the spec.",
            "importance": 4,
            "valence": -0.3,
            "arousal": 0.3,
        }
        | fields
    )


def decision_json(**fields):
    return json.dumps(
        {
            "urge": 0,
            "reply_to": None,
            "reflection": "Nothing new.",
            "expression": "neutral",
            "importance": 3,
            "valence": 0,
            "arousal": 0,
        }
        | fields
    )


def test_decide_parses_valid_json_and_uses_only_the_decision_model():
    llm = FakeLLM(decision_json(urge=0.6, reply_to="root", reflection="I need a citation."))
    agent = make_agent(llm)
    decision = agent.decide(seed(), WIKI.decide, seen=0, tick=1)
    assert (decision.urge, decision.reply_to) == (0.6, "root")
    assert agent.reflections == ["I need a citation."]
    assert len(llm.requests) == 1
    assert llm.requests[0]["model"] == "small"
    assert llm.requests[0]["json_mode"] is True
    payload = json.loads(llm.requests[0]["prompt"])
    assert payload["utterances"][0]["text"] == "Please check this source."


@pytest.mark.parametrize(
    "response",
    [
        "not json",
        "[]",
        "{}",
        '{"urge": true, "reply_to": null, "reflection": "Still unsure."}',
        '{"urge": -0.1, "reply_to": null, "reflection": "Still unsure."}',
        '{"urge": 1.1, "reply_to": null, "reflection": "Still unsure."}',
        '{"urge": NaN, "reply_to": null, "reflection": "Still unsure."}',
        '{"urge": "0.5", "reply_to": null, "reflection": "Still unsure."}',
        '{"urge": 0.5, "reply_to": 12, "reflection": "Still unsure."}',
        '{"urge": 0.5, "reply_to": "missing", "reflection": "Still unsure."}',
        '{"urge": 0.5, "reply_to": null}',
        '{"urge": 0.5, "reply_to": null, "reflection": " "}',
        '{"urge": 0.5, "reply_to": null, "reflection": "Still unsure."}',
        decision_json(expression="furious"),
        decision_json(importance=0),
    ],
)
def test_invalid_decisions_fail_instead_of_becoming_silence(response):
    agent = make_agent(FakeLLM(response))
    agent.observe("An earlier concern.", tick=0, type="reflection")
    with pytest.raises(ValueError):
        agent.decide(seed(), WIKI.decide, seen=0, tick=1)
    assert agent.reflections == ["An earlier concern."]


def test_speak_includes_target_outside_recent_context_and_uses_generation_model():
    thread = seed()
    for index in range(12):
        thread.add(
            Utterance(id=str(index), speaker="A", text="Later text", reply_to="root", timestamp=1)
        )
    llm = FakeLLM("  Could you provide the original citation?  ")
    text = make_agent(llm).speak(thread, "root", WIKI.speak, seen=0)
    assert text == "Could you provide the original citation?"
    assert llm.requests[0]["model"] == "large"
    payload = json.loads(llm.requests[0]["prompt"])
    assert payload["target"]["text"] == "Please check this source."


def test_empty_speech_is_an_error():
    with pytest.raises(ValueError):
        make_agent(FakeLLM(" ")).speak(seed(), "root", WIKI.speak, seen=0)


def test_small_context_keeps_unread_text_until_it_has_been_seen():
    thread = seed()
    thread.add(
        Utterance(
            id="reply",
            speaker="C",
            text="An independent source is available.",
            reply_to="root",
            timestamp=0,
        )
    )
    llm = FakeLLM(decision_json(urge=0.5, reply_to="reply", reflection="I see a new source."))
    agent = make_agent(llm, context_size=1)
    agent_seen = 0
    agent.decide(thread, WIKI.decide, seen=agent_seen, tick=1)
    payload = json.loads(llm.requests[-1]["prompt"])
    assert [u["id"] for u in payload["utterances"]] == ["root", "reply"]
    assert payload["utterances"][0]["text"] == "Please check this source."

    agent_seen = 2
    thread.add(
        Utterance(
            id="new", speaker="C", text="Here is the citation.", reply_to="reply", timestamp=1
        )
    )
    agent.decide(thread, WIKI.decide, seen=agent_seen, tick=1)
    payload = json.loads(llm.requests[-1]["prompt"])
    assert [u["id"] for u in payload["utterances"]] == ["new"]


@pytest.mark.parametrize("mode", ["summary", "full"])
def test_private_memory_is_updated_even_when_silent_and_passed_to_speech(mode):
    llm = FakeLLM("")
    agent = make_agent(llm, memory_mode=mode)
    reflections = [
        "I doubt the source.",
        "The source helps, but wording remains disputed.",
        "I accept the revised wording and have nothing to add.",
    ]
    for index, reflection in enumerate(reflections):
        llm.response = decision_json(reflection=reflection)
        agent.decide(seed(), WIKI.decide, seen=0, tick=1)
        payload = json.loads(llm.requests[-1]["prompt"])
        previous = reflections[:index]
        assert payload["private_memory"] == (previous[-1:] if mode == "summary" else previous)
    assert agent.reflections == reflections

    llm.response = "The wording now matches the source."
    agent.speak(seed(), "root", WIKI.speak, seen=0)
    payload = json.loads(llm.requests[-1]["prompt"])
    assert payload["private_memory"] == (reflections[-1:] if mode == "summary" else reflections)
    assert agent.reflections == reflections

    other = make_agent(llm)
    other.speak(seed(), "root", WIKI.speak, seen=0)
    assert json.loads(llm.requests[-1]["prompt"])["private_memory"] == []
    assert len(llm.requests) == 5  # Three decisions, two speeches; no separate memory call.


def test_memory_mode_none_records_reflections_without_feeding_them_back():
    llm = FakeLLM("")
    agent = make_agent(llm, memory_mode="none")
    for reflection in ["I doubt the source.", "The wording still misreads it."]:
        llm.response = decision_json(reflection=reflection)
        agent.decide(seed(), WIKI.decide, seen=0, tick=1)
        assert json.loads(llm.requests[-1]["prompt"])["private_memory"] == []
    llm.response = "Comment."
    agent.speak(seed(), "root", WIKI.speak, seen=0)
    assert json.loads(llm.requests[-1]["prompt"])["private_memory"] == []
    # The log still gets every reflection, so the ablation keeps the same decision schema.
    assert agent.reflections == ["I doubt the source.", "The wording still misreads it."]


def test_payload_placement_keeps_the_persona_in_the_payload():
    llm = FakeLLM(decision_json(urge=0.2))
    agent = make_agent(llm)
    agent.decide(seed(), WIKI.decide, seen=0, tick=1)
    llm.response = "Comment."
    agent.speak(seed(), "root", WIKI.speak, seen=0)
    for request in llm.requests:
        assert "Prefers independent sources" not in request["system"]
        assert json.loads(request["prompt"])["persona"] == agent.persona


def test_system_placement_moves_the_persona_out_of_the_payload():
    llm = FakeLLM(decision_json(urge=0.2))
    agent = make_agent(llm, persona_placement="system")
    agent.decide(seed(), WIKI.decide, seen=0, tick=1)
    llm.response = "Comment."
    agent.speak(seed(), "root", WIKI.speak, seen=0)
    assert len(llm.requests) == 2
    for request in llm.requests:
        assert request["system"].endswith(f"You are B. {agent.persona}")
        payload = json.loads(request["prompt"])
        assert "persona" not in payload
        assert payload["speaker"] == "B"
    assert "Return only a JSON object" in llm.requests[0]["system"]
    assert "Return only the comment text" in llm.requests[1]["system"]


def test_decide_prompt_asks_for_the_session_fields_and_keeps_impressions():
    from conflict_sim import agent
    from conflict_sim.conversation import MESSAGE

    assert agent.PROMPT_VERSION == "21"
    for kind in [WIKI, TALK, MESSAGE]:
        for name in ["expression", "importance", "valence", "arousal"]:
            assert f'"{name}"' in kind.decide
        assert "revise earlier impressions" not in kind.decide
        assert "Prior impressions can be mistaken" not in kind.decide
    source = (ROOT / "src/conflict_sim/agent/agent.py").read_text()
    assert "Wikipedia" not in source and "editor" not in source


def test_action_prompts_say_task_is_an_id_and_explain_every_kind():
    """The first real-API day put task descriptions in "task" and never chose `talk`."""
    from conflict_sim.agent.agent import ACT_INSTRUCTIONS, PLAN_INSTRUCTIONS

    kinds = "move work rest eat talk message chat assign request approve reject report".split()
    for text in (ACT_INSTRUCTIONS, PLAN_INSTRUCTIONS):
        assert '"task" is always a task "id"' in text and "never its description" in text
        assert "talk (targets, text)" in text  # only the people named join
        assert "today's message thread" in text  # chat continues a DM, it does not open one
        assert "manager's name" in text  # report goes to reports_to, not "team"
        assert all(f"\n{kind} " in text for kind in kinds)
    assert "four ticks from mid-day" in PLAN_INSTRUCTIONS  # when "eat during lunch" is
    assert "eating is silent" in PLAN_INSTRUCTIONS  # a talk block is how lunch company happens
    assert "it is what you say" in PLAN_INSTRUCTIONS  # a spoken block's text is the opener
    # gpt-6-luna planned task-less `work` for the manager, who owns no task (real-day6, tick 0).
    for text in (ACT_INSTRUCTIONS, PLAN_INSTRUCTIONS):
        assert 'an id from my own "tasks"' in text
    assert 'no "tasks", plan no work blocks' in PLAN_INSTRUCTIONS


def test_the_session_supplies_the_instructions_the_agent_sends():
    llm = FakeLLM(decision_json())
    agent = make_agent(llm)
    agent.decide(seed(), TALK.decide, seen=0, tick=1)
    llm.response = "Sure."
    agent.speak(seed(), "root", TALK.speak, seen=0)
    assert llm.requests[0]["system"] == TALK.decide
    assert llm.requests[1]["system"] == TALK.speak


def test_a_decision_becomes_a_reflection_record_about_the_speakers_read():
    thread = seed()
    thread.add(Utterance(id="r", speaker="C", text="No.", reply_to="root", timestamp=2))
    agent = make_agent(
        FakeLLM(decision_json(reflection="C is blunt.", valence=-0.5, expression="annoyed"))
    )
    agent.decide(thread, WIKI.decide, seen=0, tick=3)
    record = agent.memory.records[-1]
    assert (record.type, record.subjects, record.valence, record.created_tick) == (
        "reflection",
        ["A", "C"],
        -0.5,
        3,
    )
    assert agent.state.expression == "annoyed"


def test_plan_day_asks_once_and_stores_the_blocks_and_a_plan_record():
    llm = FakeLLM(
        json.dumps(
            {
                "plan": [
                    {"kind": "move", "place": "dev-office", "until": 1, "text": "Settle in."},
                    {"kind": "work", "task": "api", "until": 16, "text": "Build the API."},
                    {"kind": "eat", "place": "cafeteria", "until": 20, "text": "Lunch."},
                    {"kind": "work", "task": "api", "until": 32, "text": "Finish the API."},
                ]
            }
        )
    )
    agent = make_agent(llm)
    agent.spec = agent.spec.model_copy(update={"reports_to": "Erin"})
    items = agent.plan_day(view(tick=0, phase="arrival", place="lobby"), tick=0)
    assert [i.kind for i in items] == ["move", "work", "eat", "work"] and agent.plan == items
    payload = json.loads(llm.requests[0]["prompt"])
    assert (
        "tasks" in payload and "view" not in payload and payload["places"]["dev-office"] == "office"
    )
    assert payload["manager"] == "Erin"  # so a planned report or message can name them
    assert (
        agent.memory.records[-1].type == "plan"
        and "Build the API." in agent.memory.records[-1].description
    )


def test_every_json_call_names_its_schema_and_speech_has_none():
    plan = json.dumps(
        {"plan": [{"kind": "work", "task": "api", "until": 32, "text": "Build the API."}]}
    )
    agent = make_agent(FakeLLM(plan))
    agent.plan_day(view(tick=0, phase="arrival", place="lobby"), tick=0)
    agent.llm.response = action_json()
    agent.act(view(tick=1, rejected=Rejected(action=Action(kind="rest", expression="neutral",
        reflection="x", importance=1, valence=0, arousal=0), reason="no")), tick=1)  # fmt: skip
    agent.llm.response = decision_json()
    agent.decide(seed(), WIKI.decide, seen=0, tick=1)
    agent.llm.response = "Fine."
    agent.speak(seed(), None, WIKI.speak, seen=0)
    assert [r.get("schema") for r in agent.llm.requests] == [DayPlan, Action, Decision, None]
    assert [r["json_mode"] for r in agent.llm.requests] == [True, True, True, False]


class ScriptedLLM(FakeLLM):
    """One reply per call, in order."""

    def __init__(self, *responses):
        super().__init__(None)
        self.responses = list(responses)

    def complete(self, **request):
        self.requests.append(request)
        return self.responses.pop(0)


def test_an_invalid_reply_is_asked_again_once_with_the_validators_complaint():
    """A sampled plan for the manager, real-day3 t0: `work` with no task. The schema cannot say
    which kinds need which arguments, so the validator's message goes back once."""
    bad = json.dumps({"plan": [{"kind": "work", "task": None, "until": 16, "text": "Lead."}]})
    good = json.dumps({"plan": [{"kind": "rest", "until": 16, "text": "Stay available."}]})
    llm = ScriptedLLM(bad, good)
    agent = make_agent(llm)
    items = agent.plan_day(view(tick=0, phase="arrival", place="lobby"), tick=0)
    assert [i.kind for i in items] == ["rest"] and len(llm.requests) == 2
    retry = json.loads(llm.requests[1]["prompt"])
    assert "work needs task" in retry["previous_reply_error"]
    assert "previous_reply_error" not in json.loads(llm.requests[0]["prompt"])


def test_a_second_invalid_reply_is_an_error():
    bad = json.dumps({"plan": [{"kind": "work", "task": None, "until": 16, "text": "Lead."}]})
    agent = make_agent(ScriptedLLM(bad, bad))
    with pytest.raises(ValueError, match="Invalid plan from B"):
        agent.plan_day(view(tick=0, phase="arrival", place="lobby"), tick=0)
    assert len(agent.llm.requests) == 2


def test_a_planned_talk_names_its_company_or_asks_who_is_there():
    # A planned line is judged when its time comes, the plan's words in view (r10_midweek v2:
    # sent as planned, "마무리했어요" went out while the work was unfinished).
    said = action_json(kind="talk", task=None, targets=["Casey"], text="Casey, got a minute?")
    named = make_agent(FakeLLM(said))
    named.plan = [PlanItem(kind="talk", targets=["Casey"], until=20, text="Casey, got a minute?")]
    action = named.act(view(tick=17, present={"Casey": "neutral", "Drew": "tired"}), tick=17)
    assert (action.kind, action.targets, action.text) == ("talk", ["Casey"], "Casey, got a minute?")
    assert len(named.llm.requests) == 1
    assert "Casey, got a minute?" in named.llm.requests[0]["prompt"]

    llm = FakeLLM(action_json(kind="talk", task=None, targets=["Drew"], text="Drew, a word?"))
    open_ = make_agent(llm)
    open_.plan = [PlanItem(kind="talk", until=20, text="Catch up over lunch.")]
    action = open_.act(view(tick=17, present={"Casey": "neutral", "Drew": "tired"}), tick=17)
    assert action.targets == ["Drew"] and len(llm.requests) == 1  # who is here is a judgement


def test_act_follows_the_plan_without_calling_the_llm():
    llm = FakeLLM(action_json())
    agent = make_agent(llm)
    agent.plan = [
        PlanItem(kind="move", place="dev-office", until=1, text="Settle in."),
        PlanItem(kind="work", task="api", until=16, text="Build the API."),
    ]
    action = agent.act(view(tick=5), tick=5)
    assert (action.kind, action.task, action.reflection, action.expression) == (
        "work",
        "api",
        "Build the API.",
        "neutral",
    )
    assert llm.requests == []  # no LLM call; only the work itself is remembered
    assert [r.description for r in agent.memory.records] == ["I worked on api."]


@pytest.mark.parametrize(
    "trigger",
    [
        {"inbox": [Message(sender="A", text="Any update?", tick=4, session_id="dm:A:B:0")]},
        {"blocked": [BlockedTask(task="api", waiting_on="spec", owner="A", since_tick=3, due=28)]},
        {
            "rejected": Rejected(
                action=json.loads(action_json(kind="work", task="api")),
                reason="cannot work in lobby",
            )
        },
        {"tasks": []},  # plan exhausted: nothing left to follow
    ],
)
def test_act_reacts_through_the_llm_when_the_view_is_not_in_the_plan(trigger):
    llm = FakeLLM(action_json(kind="message", target="A", text="Any news on the spec?"))
    agent = make_agent(llm)
    agent.plan = (
        []
        if "tasks" in trigger
        else [PlanItem(kind="work", task="api", until=16, text="Build the API.")]
    )
    action = agent.act(view(**trigger), tick=5)
    assert (action.kind, action.target) == ("message", "A")
    payload = json.loads(llm.requests[0]["prompt"])
    assert payload["view"]["tick"] == 5 and payload["manager"] is None
    assert agent.state.expression == "tired"
    assert agent.memory.records[-1].type == "action" and agent.memory.records[-1].valence == -0.3


def test_perceive_records_faces_and_messages_without_an_llm_call():
    llm = FakeLLM("")
    agent = make_agent(llm)
    records = agent.perceive(
        view(
            present={"A": "annoyed", "C": "neutral"},
            inbox=[Message(sender="C", text="Lunch?", tick=4, session_id="dm:B:C:0")],
        ),
        tick=5,
    )
    assert [r.description for r in records] == [
        "A looks annoyed in the dev-office.",
        "C wrote to me: Lunch?",
    ]
    assert (
        records[0].valence == -0.6 and records[0].importance == 3 and records[0].subjects == ["A"]
    )
    assert records[1].subjects == ["C", "B"] and records[1].session_id == "dm:B:C:0"
    assert llm.requests == []


def test_apply_outcome_updates_state_and_files_a_grievance_record():
    agent = make_agent(FakeLLM(""))
    outcome = Outcome(
        session_id="talk:3",
        public=True,
        received=[Received(speaker="A", valence=-1, arousal=0.5)],
        refused=["A"],
    )
    events = agent.apply_outcome(outcome, tick=7)
    link = agent.state.relations["A"]
    assert link.relation == pytest.approx((0.1 * -1 - 0.15) * 1.5)
    assert len(link.grievances) == 1 and agent.memory.records[-1].id == link.grievances[0]
    assert "refused my request in front of others" in agent.memory.records[-1].description
    assert events == [
        {
            "a": "B",
            "b": "A",
            "relation_delta": pytest.approx(-0.375),
            "grievance": link.grievances[0],
        }
    ]


def test_end_tick_recomputes_mood_from_the_window_and_reflects_when_due():
    llm = FakeLLM(
        json.dumps(
            {
                "insights": [
                    {
                        "text": "A blocks me.",
                        "evidence": [],
                        "importance": 6,
                        "valence": -0.6,
                        "arousal": 0.4,
                        "subjects": ["A"],
                    }
                ]
            }
        )
    )
    agent = make_agent(llm, memory={"relation_reflect_threshold": -1})
    agent.observe("A refused.", tick=2, valence=-0.7, subjects=["A"])
    agent.observe("A ignored me.", tick=3, valence=-0.5, subjects=["A"])
    new = agent.end_tick(tick=3)
    assert agent.state.mood == pytest.approx(-0.6)
    assert [r.description for r in new] == ["A blocks me."]
    assert agent.state.relations["A"].summary == "A blocks me."
    assert agent.snapshot()["state"]["relations"]["A"]["summary"] == "A blocks me."


def test_a_block_whose_task_is_not_blocked_is_followed_even_while_another_task_waits():
    llm = FakeLLM(action_json())
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="move", place="dev-office", until=1, text="Settle in.")]
    blocked = [BlockedTask(task="api", waiting_on="spec", owner="A", since_tick=0, due=28)]
    action = agent.act(view(tick=0, blocked=blocked), tick=0)
    assert (action.kind, action.place) == ("move", "dev-office") and llm.requests == []


def test_a_block_refused_only_because_its_task_waits_is_kept_and_resumes_when_unblocked():
    """Blake, real-day2: `work api` refused at t20 (blocked by spec), block dropped, api freed at
    t23, nobody ever worked it. A wait is not a verdict on the block."""
    llm = FakeLLM(action_json(kind="message", target="A", text="Any update?"))
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="work", task="api", until=30, text="Build the API.")]
    waiting = [BlockedTask(task="api", waiting_on="spec", owner="A", since_tick=3, due=24)]
    refused = Rejected(
        action=json.loads(action_json(kind="work", task="api")), reason="api is blocked by spec"
    )
    agent.act(view(tick=21, blocked=waiting, rejected=refused), tick=21)  # reacts via the LLM
    assert [i.task for i in agent.plan] == ["api"]
    agent.notice_done("api", "spec", 22)  # spec's team says it is done
    action = agent.act(view(tick=23), tick=23)  # nothing blocked, nothing rejected
    assert action.kind == "work" and action.task == "api" and len(llm.requests) == 1


def test_a_refused_block_is_dropped_so_the_plan_moves_on():
    llm = FakeLLM(action_json())
    agent = make_agent(llm)
    agent.plan = [
        PlanItem(kind="work", task="api", until=16, text="Build the API."),
        PlanItem(kind="rest", until=32, text="Wind down."),
    ]
    refused = Rejected(
        action=json.loads(action_json(kind="work", task="api")), reason="api is already done"
    )
    agent.act(view(tick=5, rejected=refused), tick=5)  # reacts once through the LLM
    assert [i.kind for i in agent.plan] == ["rest"]
    action = agent.act(view(tick=6), tick=6)
    assert action.kind == "rest" and len(llm.requests) == 1


def test_a_spoken_block_speaks_once_and_its_remaining_ticks_go_to_free_work():
    """real-day8: a long check-in talk block opened a talk every tick (Erin talked t1-t11).
    real-day9: resting out the rest of that block cost Alex spec ticks, so free work comes first."""
    llm = FakeLLM(action_json())
    lines = iter([action_json(kind="talk", targets=["Alex"], text="Where is the spec?"),
                  action_json(kind="report", target="Erin", text="API is blocked.")])  # fmt: skip
    llm.complete = lambda **request: llm.requests.append(request) or next(lines)
    agent = make_agent(llm)
    agent.plan = [
        PlanItem(kind="talk", targets=["Alex"], until=6, text="Where is the spec?"),
        PlanItem(kind="report", target="Erin", until=9, text="API is blocked."),
        PlanItem(kind="rest", until=12, text="Wait."),
    ]
    acts = [agent.act(view(tick=t), tick=t) for t in range(3, 11)]
    assert [(a.kind, a.task) for a in acts] == [("talk", None)] + [("work", "api")] * 2 + [
        ("report", None)] + [("work", "api")] * 2 + [("rest", None)] * 2  # fmt: skip
    assert len(llm.requests) == 2  # each planned line is judged once, then the block is spent


def test_with_nothing_to_work_on_a_spent_block_rests():
    llm = FakeLLM(action_json())
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="report", target="Erin", until=6, text="All done.")]
    done = [TaskView(id="api", description="Ship it", owner="B", progress=1.0, due=28)]
    kinds = [agent.act(view(tick=t, tasks=done), tick=t).kind for t in range(3, 6)]
    # The planned "All done." is judged once (the fake answers rest), then the block is spent.
    assert kinds == ["rest", "rest", "rest"] and len(llm.requests) == 1


def test_while_working_a_free_task_messages_wait_their_turn():
    """real-day9: Alex answered Erin's checkpoint demands every tick and spec sat at 1/3."""
    llm = FakeLLM(action_json(kind="message", target="Erin", text="On it."))
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="work", task="api", until=20, text="Build the API.")]

    def inbox(t):
        return [Message(sender="Erin", text=f"Status at {t}?", tick=t, session_id="dm")] * (t < 7)

    kinds = [agent.act(view(tick=t, inbox=inbox(t)), tick=t).kind for t in range(5, 10)]
    assert kinds == ["message", "work", "work", "work", "message"]
    held = json.loads(llm.requests[-1]["prompt"])["view"]["inbox"]
    assert [m["text"] for m in held] == ["Status at 6?"]


def test_a_plan_that_eats_outside_lunch_is_asked_for_again():
    """real-day9: blocks run back to back, so an eat block after work until 7 ate t7-t16."""
    early = {
        "plan": [
            {"kind": "work", "task": "api", "until": 7, "text": "Build."},
            {"kind": "eat", "place": "cafeteria", "until": 17, "text": "Lunch."},
        ]
    }
    good = {
        "plan": [
            {"kind": "work", "task": "api", "until": 16, "text": "Build."},
            {"kind": "eat", "place": "cafeteria", "until": 20, "text": "Lunch."},
        ]
    }
    llm = FakeLLM(json.dumps(early))
    replies = iter([json.dumps(early), json.dumps(good)])
    llm.complete = lambda **request: (llm.requests.append(request), next(replies))[1]
    agent = make_agent(llm)
    items = agent.plan_day(view(tick=0, phase="arrival", place="lobby"), tick=0)
    assert [i.until for i in items] == [16, 20] and len(llm.requests) == 2
    first, retry = (json.loads(r["prompt"]) for r in llm.requests)
    assert first["lunch"] == [16, 19]
    assert "lunch" in retry["previous_reply_error"] and "7" in retry["previous_reply_error"]


def test_an_eat_block_a_tick_off_lunch_is_snapped_onto_it_without_asking_again():
    """Regression: lunch t49-53 for t50-53, twice, paused a 20-agent run."""
    early = {
        "plan": [
            {"kind": "work", "task": "api", "until": 15, "text": "Build."},
            {"kind": "eat", "place": "cafeteria", "until": 21, "text": "Lunch."},
            {"kind": "work", "task": "api", "until": 32, "text": "Build."},
        ]
    }
    llm = FakeLLM(json.dumps(early))
    agent = make_agent(llm)
    items = agent.plan_day(view(tick=0, phase="arrival", place="lobby"), tick=0)
    assert [i.until for i in items] == [16, 20, 32] and len(llm.requests) == 1


def test_a_work_block_on_a_finished_task_is_skipped():
    """real-day8: Alex was refused three times for working on a spec already done."""
    llm = FakeLLM(action_json())
    agent = make_agent(llm)
    agent.plan = [
        PlanItem(kind="work", task="spec", until=8, text="Polish the spec."),
        PlanItem(kind="work", task="api", until=12, text="Build the API."),
    ]
    tasks = [
        TaskView(id="spec", description="Spec", owner="B", progress=1.0, due=8),
        TaskView(id="api", description="API", owner="B", progress=0.2, due=28),
    ]
    action = agent.act(view(tick=5, tasks=tasks), tick=5)
    assert (action.kind, action.task) == ("work", "api") and llm.requests == []


def test_a_finished_work_block_keeps_its_ticks_so_lunch_stays_at_lunch():
    """real-day10: spec finished at t8, its block was dropped, and Alex ate from t9 to t19."""
    llm = FakeLLM(action_json())
    agent = make_agent(llm)
    agent.plan = [
        PlanItem(kind="work", task="spec", until=16, text="Write the spec."),
        PlanItem(kind="eat", place="cafeteria", until=20, text="Lunch."),
    ]
    done = [TaskView(id="spec", description="Spec", owner="B", progress=1.0, due=8)]
    assert agent.act(view(tick=9, tasks=done), tick=9).kind == "rest"
    assert agent.act(view(tick=16, tasks=done, place="cafeteria"), tick=16).kind == "eat"
    free = done + [TaskView(id="docs", description="Docs", owner="B", progress=0.0, due=30)]
    assert (agent.act(view(tick=10, tasks=free), tick=10).task) == "docs"
    assert llm.requests == []


def test_a_work_block_away_from_a_desk_walks_there_first():
    """real-day10: plans had no move back after lunch; work in the cafeteria was refused 7 times."""
    llm = FakeLLM(action_json())
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="work", task="api", until=30, text="Build the API.")]
    action = agent.act(view(tick=20, place="cafeteria"), tick=20)
    assert (action.kind, action.place) == ("move", "dev-office")
    assert agent.act(view(tick=21), tick=21).kind == "work" and llm.requests == []


def test_planned_work_is_remembered():
    """real-2day: Casey worked on ui for 7 ticks from her plan, left no record of it, and her
    day review said ui was still blocked at 0% (it was done at t30)."""
    agent = make_agent(FakeLLM(action_json()))
    agent.plan = [PlanItem(kind="work", task="api", until=20, text="Build the API.")]
    agent.act(view(tick=5), tick=5)
    record = agent.memory.records[-1]
    assert (record.type, record.description, record.self_relevance) == (
        "action", "I worked on api.", 1.0)  # fmt: skip


def test_a_move_block_moves_once_and_an_eat_block_walks_to_its_food():
    """real-2day: a "go to lunch" move block ran t37-t47, so Casey moved every tick for 10."""
    agent = make_agent(FakeLLM(action_json()))
    agent.plan = [
        PlanItem(kind="move", place="cafeteria", until=16, text="Head to lunch."),
        PlanItem(kind="eat", place="cafeteria", until=20, text="Lunch."),
    ]
    first = agent.act(view(tick=10), tick=10)
    assert (first.kind, first.place) == ("move", "cafeteria")
    spare = agent.act(view(tick=11, place="cafeteria"), tick=11)  # spare ticks: free api work
    assert (spare.kind, spare.place) == ("move", "dev-office")
    lunch = agent.act(view(tick=16), tick=16)  # back at the desk when lunch comes
    assert (lunch.kind, lunch.place) == ("move", "cafeteria")
    assert agent.act(view(tick=17, place="cafeteria"), tick=17).kind == "eat"


def test_the_day_review_gets_each_task_from_morning_to_now():
    llm = FakeLLM(json.dumps({"insights": []}))
    agent = make_agent(llm)
    agent._morning = {"api": 0.2}  # what plan_day saw
    done = [TaskView(id="api", description="Ship it", owner="B", progress=1.0, due=28)]
    agent.end_day(31, view(tick=31, tasks=done))
    status = json.loads(llm.requests[-1]["prompt"])["task_status"]
    assert status == [
        {"id": "api", "description": "Ship it", "due": 28, "progress_this_morning": 0.2,
         "progress_now": 1.0, "done": True, "worked_by": {}}
    ]  # fmt: skip


def test_appraise_judges_each_other_speaker_once_and_remembers_why():
    """How did each person treat me in this conversation — the agent's own read, with a reason."""
    thread = Thread([
        Utterance(id="u0", speaker="Erin", text="Where is the spec?", reply_to=None, timestamp=4),
        Utterance(id="u1", speaker="B", text="Blocked on Alex.", reply_to="u0", timestamp=4),
        Utterance(id="u2", speaker="Alex", text="Tonight, promise.", reply_to="u1", timestamp=4),
    ])  # fmt: skip
    missing = {"appraisals": [{"person": "Erin", "valence": -0.4, "arousal": 0.5,
                               "reason": "She pressed me for a date."}]}  # fmt: skip
    full = {"appraisals": missing["appraisals"] + [{"person": "Alex", "valence": 0.3,
            "arousal": 0.1, "reason": "He owned the delay."}]}  # fmt: skip
    llm = FakeLLM("")
    replies = iter([json.dumps(missing), json.dumps(full)])
    llm.complete = lambda **request: (llm.requests.append(request), next(replies))[1]
    agent = make_agent(llm)
    outcome = Outcome(session_id="talk:4:Erin", public=True, received=[])
    judged = agent.appraise(thread, outcome, tick=4)
    assert len(llm.requests) == 2  # Alex was left out, so it asked again
    payload = json.loads(llm.requests[0]["prompt"])
    assert payload["appraise"] == ["Alex", "Erin"] and len(payload["conversation"]) == 3
    assert [(r.speaker, r.valence, r.arousal) for r in judged.received] == [
        ("Erin", -0.4, 0.5), ("Alex", 0.3, 0.1)]  # fmt: skip
    assert judged.session_id == "talk:4:Erin" and judged.public
    notes = [(r.description, r.valence, r.subjects) for r in agent.memory.records]
    note = ("After talk:4:Erin, about Erin: She pressed me for a date.", -0.4, ["Erin", "B"])
    assert note in notes


def test_a_conversation_nobody_else_spoke_in_needs_no_appraisal():
    llm = FakeLLM("")
    agent = make_agent(llm)
    thread = Thread([Utterance(id="u0", speaker="B", text="Hi?", reply_to=None, timestamp=1)])
    outcome = Outcome(session_id="s", public=False, received=[])
    assert agent.appraise(thread, outcome, tick=1) == outcome and llm.requests == []


def test_an_overdue_task_waiting_for_my_review_still_asks_for_a_judgement():
    """Regression: T03 went overdue in review; status "overdue" hid it and nobody ever approved."""
    llm = FakeLLM(action_json(kind="approve", task="spec"))
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="work", task="api", until=20, text="Build.")]
    late = TaskView(
        id="spec", description="Spec", owner="A", progress=1.0, due=4, status="overdue",
        lifecycle="review", overdue=True, role="reviewer", can_approve=True,
    )  # fmt: skip
    action = agent.act(view(tasks=[view().tasks[0], late]), tick=5)
    assert (action.kind, action.task) == ("approve", "spec") and len(llm.requests) == 1
    assert "even when it is overdue" in llm.requests[0]["system"]


def test_spare_ticks_go_to_my_own_work_never_to_a_task_i_only_review():
    """Regression: "Back to T03" by a reviewer was refused 18 times and then believed done."""
    agent = make_agent(FakeLLM(action_json()))
    agent.plan = [PlanItem(kind="talk", targets=["A"], until=20, text="Sync.")]
    agent._spent = [agent.plan[0]]
    tasks = [
        TaskView(id="spec", description="Spec", owner="A", progress=0.3, due=4, role="reviewer"),
        TaskView(id="api", description="API", owner="B", progress=0.2, due=28),
    ]
    action = agent.act(view(tasks=tasks), tick=5)
    assert (action.kind, action.task) == ("work", "api")


def test_a_request_for_help_is_judged_once_by_someone_with_nothing_to_do():
    llm = FakeLLM(action_json(kind="help", task="spec"))
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="rest", until=20, text="Wait.")]
    wanted = [HelpWanted(task="spec", description="Spec", owner="A", free_slots=2, due=8)]
    idle = view(tasks=[], help_wanted=wanted)
    assert agent.act(idle, tick=5).kind == "help"
    assert agent.act(idle, tick=6).kind == "rest" and len(llm.requests) == 1


def test_a_blocked_plan_block_is_judged_only_every_stall_recheck_ticks():
    """Regression: 234 judged rests while plan blocks waited on prerequisites."""
    llm = FakeLLM(action_json())
    agent = make_agent(llm, stall_recheck_ticks=4)
    agent.plan = [PlanItem(kind="work", task="api", until=20, text="Build.")]
    blocked = [BlockedTask(task="api", waiting_on="spec", owner="A", since_tick=5, due=28)]
    kinds = [agent.act(view(tick=t, blocked=blocked), tick=t).kind for t in range(5, 10)]
    assert kinds == ["rest"] * 5 and len(llm.requests) == 2  # judged at 5 and 9


def test_a_question_is_remembered_with_its_reply_and_shown_back():
    """Regression: finished work was questioned ~300 times; asked_before shows past questions."""
    llm = FakeLLM(action_json(kind="message", target="A", text="Any evidence for api?"))
    agent = make_agent(llm)
    agent.plan = []
    agent.act(view(tick=5), tick=5)
    reply = Message(sender="A", text="No record exists for api.", tick=6, session_id="dm:A:B:0")
    agent.act(view(tick=6, inbox=[reply]), tick=6)
    asked = json.loads(llm.requests[-1]["prompt"])["asked_before"]
    assert asked[0] | {"said": ""} == {
        "to": "A", "about": ["api"], "tick": 5, "said": "", "reply": "No record exists for api."
    }  # fmt: skip


def test_home_early_the_rest_of_the_day_needs_no_judgement():
    llm = FakeLLM(action_json(kind="leave"))
    agent = make_agent(llm)
    agent.plan = []
    done = [
        TaskView(id="api", description="API", owner="B", progress=1.0, due=28, lifecycle="done")
    ]
    note = Message(sender="A", text="One more thing?", tick=7, session_id="dm:A:B:0")
    assert agent.act(view(tick=6, tasks=done), tick=6).kind == "leave"
    assert agent.act(view(tick=7, tasks=done, inbox=[note]), tick=7).kind == "leave"
    assert len(llm.requests) == 1 and agent._held == [note]  # read tomorrow


def test_a_rest_in_a_break_place_recovers_extra_stress():
    agent = make_agent(FakeLLM(action_json(kind="rest", place="cafeteria")), break_recovery=0.06)
    agent.plan = []
    agent.state.stress = 0.5
    agent.act(view(tick=5, tasks=[]), tick=5)
    agent.end_tick(5)
    assert agent.state.stress == pytest.approx(0.5 - 0.02 - 0.06)


def test_a_tick_of_work_wears_even_with_no_deadline_near():
    agent = make_agent(FakeLLM(action_json()))
    agent.state.stress = 0.5
    agent.end_tick(5, worked=True)
    assert agent.state.stress == pytest.approx(0.5 + agent.config.p_work * 0.5)
    agent.end_tick(6)  # a tick without work recovers as before
    assert agent.state.stress == pytest.approx(0.5 + agent.config.p_work * 0.5 - 0.02)


def test_a_late_task_presses_its_reviewer_only_while_it_waits_for_review():
    agent = make_agent(FakeLLM(action_json()))
    late = dict(description="Ship it", owner="A", due=3, status="overdue", role="reviewer")
    elsewhere = TaskView(id="api", progress=0.5, lifecycle="in_progress", **late)
    waiting = TaskView(id="api", progress=1.0, lifecycle="review", **late)
    agent.state.stress = 0.5
    agent.end_tick(5, view(tick=5, tasks=[elsewhere]))
    assert agent.state.stress == pytest.approx(0.5 - agent.config.stress_decay)
    agent.end_tick(6, view(tick=6, tasks=[waiting]))
    assert agent.state.stress > 0.5 - agent.config.stress_decay


@pytest.mark.parametrize("stress,band", [(0.2, None), (0.5, "medium"), (0.8, "high")])
def test_stress_shows_in_conversation_only_once_it_is_felt(stress, band):
    agent = make_agent(FakeLLM(""))
    agent.state.stress = stress
    assert agent._thread_payload(seed(), seen=0).get("stress") == band


def test_recent_actions_merge_repeats_mark_refusals_and_reach_the_judgement():
    llm = FakeLLM(action_json(kind="rest"))
    agent = make_agent(llm)
    agent.plan = [PlanItem(kind="work", task="api", until=20, text="Build.")]
    for tick in (5, 6, 7):
        agent.act(view(tick=tick), tick)  # followed from the plan: no LLM call
    assert llm.requests == []
    assert agent._recent == [{"tick": "5-7", "kind": "work", "task": "api"}]
    work = Action(kind="work", task="api", expression="neutral", reflection="On it.",
                  importance=1, valence=0, arousal=0)  # fmt: skip
    refused = Rejected(action=work, reason="no desk")
    agent.act(view(tick=8, rejected=refused), 8)
    payload = json.loads(llm.requests[-1]["prompt"])
    assert payload["recent_actions"] == [
        {"tick": "5-7", "kind": "work", "task": "api", "refused": "no desk"}
    ]
    assert agent._recent[-1] == {"tick": "8", "kind": "rest"}


def test_the_rest_of_the_day_is_replanned_after_lunch_and_when_my_work_changes():
    morning = {"plan": [{"kind": "work", "task": "api", "until": 32, "text": "Build the API."}]}
    llm = FakeLLM(json.dumps(morning))
    agent = make_agent(llm)
    agent.plan_day(view(tick=0, phase="arrival", place="lobby"), tick=0)
    assert agent.replan_reason(view(tick=6), 6) is None  # nothing changed
    spec = TaskView(id="spec", description="Write it", owner="B", progress=0, due=20)
    api = TaskView(id="api", description="Ship it", owner="B", progress=0.2, due=28)
    changed = view(tick=2, tasks=[api, spec])
    assert agent.replan_reason(changed, 2) is None  # too soon after the last plan
    assert agent.replan_reason(changed.model_copy(update={"tick": 6}), 6) == "spec newly mine"

    llm.response = json.dumps(
        {"plan": [{"kind": "work", "task": "spec", "until": 32, "text": "Spec."}]}
    )
    afternoon = view(tick=20, phase="afternoon", tasks=[api, spec])
    reason = agent.replan_reason(afternoon, 20)
    assert reason == "the afternoon starts"
    agent.plan_day(afternoon, 20, reason)
    payload = json.loads(llm.requests[-1]["prompt"])
    assert payload["replan"] == reason and "lunch" not in payload  # lunch is over
    assert payload["plan_so_far"] == [{"kind": "work", "until": 32, "text": "Build the API."}]
    assert agent.replan_reason(afternoon.model_copy(update={"tick": 26}), 26) is None  # once a day
    assert "Re-planned the rest of today" in agent.memory.records[-1].description


def test_the_act_prompt_shows_my_notes_and_relations_not_the_offices_lists():
    llm = FakeLLM(action_json(kind="rest"))
    agent = make_agent(llm)
    agent.state.relation("A").relation = -0.4
    agent.state.relation("C").relation = 0.05  # nothing particular: left out
    agent.plan = [PlanItem(kind="work", task="api", until=20, text="Build.")]
    waiting = [BlockedTask(task="api", waiting_on="spec", owner="A", since_tick=3, due=24)]
    inbox = [Message(sender="A", text="Spec slips.", tick=4, session_id="dm")]
    agent.act(view(tick=5, blocked=waiting, inbox=inbox, present={"C": "neutral"}), 5)
    payload = json.loads(llm.requests[-1]["prompt"])
    assert payload["task_notes"] == [
        {"task": "api", "can_work": "no", "waits_on": [{"task": "spec", "owner": "A"}],
         "since": 3, "noted_tick": 5, "how": "assigned"}
    ]  # fmt: skip
    assert payload["relations"] == {"A": {"relation": -0.4}}
    assert not {"task_board", "blocked", "workable"} & set(payload["view"])
    assert "status" not in payload["view"]["tasks"][0]


def test_task_notes_learn_from_refusals_notices_and_work():
    llm = FakeLLM(action_json(kind="rest"))
    agent = make_agent(llm)
    work = Action(kind="work", task="api", expression="neutral", reflection="x",
                  importance=1, valence=0, arousal=0)  # fmt: skip
    agent.act(
        view(tick=5, rejected=Rejected(action=work, reason="api is blocked by spec, docs")), 5
    )
    note = agent._notes["api"]
    assert (note["can_work"], [w["task"] for w in note["waits_on"]]) == ("no", ["spec", "docs"])
    assert note["how"] == "refused" and note["why"] == "api is blocked by spec, docs"
    agent.notice_done("api", "spec", 6)
    assert agent._notes["api"]["can_work"] == "no"  # docs still to come
    agent.notice_done("api", "docs", 7)
    assert agent._notes["api"] | {} == {
        "task": "api", "can_work": "yes", "waits_on": [], "since": 7, "noted_tick": 7,
        "how": "notice",
    }  # fmt: skip


def test_the_plan_shows_its_ends_the_current_block_and_what_a_blocked_one_waits_on():
    llm = FakeLLM(action_json(kind="rest"))
    agent = make_agent(llm)
    agent.plan = [
        PlanItem(kind="work", task="api", until=12, text="Build."),
        PlanItem(kind="eat", place="cafeteria", until=20, text="Lunch."),
    ]
    waiting = [BlockedTask(task="api", waiting_on="spec", owner="A", since_tick=3, due=24)]
    inbox = [Message(sender="A", text="Status?", tick=4, session_id="dm")]
    agent.act(view(tick=5, blocked=waiting, inbox=inbox), 5)
    payload = json.loads(llm.requests[-1]["prompt"])
    assert payload["plan"] == [
        {"until": 12, "text": "Build.", "now": True, "task": "api", "waits": ["spec"]},
        {"until": 20, "text": "Lunch."},
    ]
    assert payload["can_work_now"] == []


def test_a_refusal_is_remembered_beside_the_decision_it_undid():
    agent = make_agent(FakeLLM(action_json(kind="rest")))
    work = Action(kind="work", task="api", expression="neutral", reflection="x",
                  importance=1, valence=0, arousal=0)  # fmt: skip
    agent.act(view(tick=5, rejected=Rejected(action=work, reason="api is blocked by spec")), 5)
    refusal = next(r for r in agent.memory.records if "was refused" in r.description)
    assert refusal.description == "My work api was refused: api is blocked by spec."
    assert refusal.importance == 6


def test_engine_prompts_put_what_every_agent_shares_first_and_what_moves_last():
    """The office norms open the system text (the same for every agent), the instructions follow,
    the persona comes last; the payload's fixed fields come before the private memory and no
    norms ride in it."""
    from conflict_sim.models import WeeklyOperations

    ops = WeeklyOperations(norms="Lunch is at noon.")
    llm = FakeLLM(decision_json(urge=0.2))
    agents = [
        Agent(AgentSpec(name=n, persona=f"{n} persona.", availability=0.8),
              config(persona_placement="system", weekly_operations=ops), llm)
        for n in ("B", "C")
    ]  # fmt: skip
    for tick, agent in enumerate(agents * 2):
        agent.decide(seed(), WIKI.decide, seen=0, tick=tick + 1)
    shared = "Office norms:\nLunch is at noon.\n\n" + WIKI.decide
    for request in llm.requests:
        assert request["system"].startswith(shared)
        payload = json.loads(request["prompt"])
        assert "office_norms" not in payload
        assert list(payload)[:3] == ["speaker", "language", "private_memory"]
    assert {r["system"][len(shared):] for r in llm.requests} == {
        "\n\nYou are B. B persona.", "\n\nYou are C. C persona."
    }
