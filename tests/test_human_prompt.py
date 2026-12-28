"""The human prompt style: names and titles in, ids out, and only what a person could know."""

import json
import random
import re

import pytest

from conflict_sim.agent import Agent
from conflict_sim.agent import human as hm
from conflict_sim.company_runtime import apply_initial_relationships, build_company_config
from conflict_sim.environment import Environment
from conflict_sim.experiment import run_scenario
from conflict_sim.llm import DemoBackend
from conflict_sim.loop import Loop
from conflict_sim.models import PlanItem, Thread, Utterance

ENGINE_ID = re.compile(r"HDS-\d{3}|(?<![A-Za-z0-9])(T\d{2}|P\d{1,2}-[a-z]+)(?![A-Za-z0-9-])")


class Recorder:
    def write_tick(self, events, memory_rows, retrieval_rows):
        pass

    def write_checkpoint(self, day, data):
        pass


class Capture(DemoBackend):
    """The demo's answers, with every request kept."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.calls = []

    def complete(self, **request):
        self.calls.append(request)
        return super().complete(**request)


def world(ticks=8, scenario="r10_human"):
    cfg = build_company_config(scenario)
    llm = Capture(
        blocked_nudge_ticks=cfg.blocked_nudge_ticks,
        blocked_report_ticks=cfg.blocked_report_ticks,
    )
    agents = [Agent(spec, cfg, llm) for spec in cfg.agents]
    apply_initial_relationships(agents)
    loop = Loop(cfg, agents, Environment(cfg.environment, cfg.agents), llm,
                random.Random(cfg.random_seed), Recorder())  # fmt: skip
    for tick in range(ticks):
        loop.tick(tick)
        loop.tick_now = tick + 1
    return cfg, loop, llm


def test_ids_become_names_and_titles_with_fitting_particles():
    d = hm.Directory(build_company_config("r10_human"))
    text = d.humanize("HDS-005 wrote to me: T06은 T03이 끝나야 해요. P1-arch를 먼저 봐 주세요.")
    assert text == (
        "정태우가 내게 보냄: 'API 계약'은 '요구사항 명세'가 끝나야 해요. "
        "'결제 서비스 - 결제 아키텍처 설계'를 먼저 봐 주세요."
    )
    assert d.reason("focus_room is full") == "집중 업무실이 꽉 찼다. 일은 네 자리에서도 할 수 있다"
    assert d.reason("cafeteria is full") == "구내식당이 꽉 찼다"
    assert (
        d.reason("T10 is blocked by T07")
        == "'통합 후보 빌드'은(는) '백엔드 구현'이(가) 끝나야 할 수 있다"
    )
    assert "이미 물어봤다" in d.reason(
        "already asked HDS-008 about the blocked work at tick 3; wait"
    )
    assert d.clock(34 + 6, 34) == "10:30" and d.tick_of("10:30", 34) == 40


@pytest.mark.parametrize("language", ["English", "Korean"])
def test_plan_times_round_trip_across_the_end_of_a_workday(language):
    cfg = build_company_config("r10_human").model_copy(update={"language": language})
    directory = hm.Directory(cfg)
    now = directory.day_span
    for tick in (now - 4, now, now + 6, now + directory.day_span):
        assert directory.tick_of(directory.clock(tick, now), now) == tick


def test_a_choice_in_names_and_titles_maps_back_to_ids():
    cfg, loop, _ = world(ticks=2)
    d, view = hm.Directory(cfg), loop._view(loop.agent("HDS-001"), 2, 0, "morning")
    reply = {
        "thought": "유진님한테 물어보자.",
        "kind": "message",
        "task": None,
        "person": "오유진",
        "people": [],
        "about": None,
        "place": None,
        "say": "유진님, 빌드 언제쯤 돼요?",
        "rating": None,
        "face": "neutral",
        "importance": 4,
        "valence": 0,
        "arousal": 0.2,
    }
    action = hm.to_action(d, reply, view)
    assert (action.kind, action.target, action.text) == (
        "message",
        "HDS-008",
        "유진님, 빌드 언제쯤 돼요?",
    )
    assign = hm.to_action(d, reply | {"kind": "assign", "task": "API 계약", "person": None,
                                      "people": ["윤지호", "오유진"]}, view)  # fmt: skip
    assert (assign.task, assign.target, assign.targets) == ("T06", "HDS-006", ["HDS-008"])
    away = hm.to_action(d, reply | {"kind": "talk", "person": None, "people": ["오유진"]},
                        view.model_copy(update={"present": {}}))  # fmt: skip
    assert (away.kind, away.target) == ("message", "HDS-008")  # nobody here: one writes instead
    prepare = hm.to_action(d, reply | {"kind": "prepare", "task": "API 계약", "person": None}, view)
    assert (prepare.kind, prepare.task) == ("rest", None) and "API 계약 준비" in prepare.reflection
    loose = hm.to_action(d, reply | {"kind": "work", "task": None, "person": None}, view)
    assert (loose.kind, loose.task) == ("rest", None)  # r10_midweek v3 day 2, see to_plan
    engine = {"kind": "rest", "expression": "neutral", "reflection": "-", "importance": 1,
              "valence": 0, "arousal": 0}  # fmt: skip
    assert hm.to_action(d, engine, view).kind == "rest"  # the demo's engine-shaped reply
    block = {
        "kind": "work",
        "task": "고객 리서치 - 고객 인터뷰 계획 수립",
        "person": None,
        "people": [],
        "about": None,
        "place": None,
        "until": "10:30",
        "text": "인터뷰 계획부터.",
    }
    plan = hm.to_plan(d, {"plan": [block]}, view, 2)
    assert (plan[0].task, plan[0].until) == ("P12-plan", 6)
    ahead = hm.to_plan(d, {"plan": [block | {"kind": "prepare", "task": "API 계약"}]}, view, 2)
    assert (ahead[0].kind, ahead[0].task) == ("work", "T06")  # judged while it waits, see _stall
    for task in (None, "없는 일"):  # r10_midweek v3 day 2: a work block naming no task of mine
        loose = hm.to_plan(d, {"plan": [block | {"task": task, "text": "메일 확인."}]}, view, 2)
        assert (loose[0].kind, loose[0].task, loose[0].text) == ("rest", None, "메일 확인.")


def test_a_reply_label_is_the_utterance_id():
    thread = Thread([Utterance(id="dm:HDS-001:HDS-002:0", speaker="HDS-001", text="hi",
                               reply_to=None, timestamp=0)])  # fmt: skip
    _, loop, _ = world(ticks=1)
    d = hm.Directory(loop.cfg)
    _, labels = hm.thread_text(d, loop.agent("HDS-002"), thread, 0, "message", None, [])
    decision = hm.decision_from({"urge": 0.5, "reply_to": "#0", "reflection": "답하자.",
                                 "expression": "neutral", "importance": 3, "valence": 0,
                                 "arousal": 0}, labels)  # fmt: skip
    assert decision.reply_to == "dm:HDS-001:HDS-002:0"


def test_narrative_prompts_carry_no_engine_ids_and_no_one_elses_task_state():
    _, loop, llm = world(ticks=10)
    agent = loop.agent("HDS-006")
    view = loop._view(agent, 10, 0, "morning")
    agent._judge(None, agent._known(view), 10)  # an act call, judged now
    narrative = [c for c in llm.calls if not c["prompt"].lstrip().startswith("{")]
    # act, plan and speech so far (a decide needs a direct-message session, tested above)
    assert {c["schema"].__name__ if c["schema"] else None for c in narrative} >= {
        "HumanAction", "HumanPlan", None,
    }  # fmt: skip
    for call in narrative:
        assert not ENGINE_ID.search(call["system"]), call["system"][:200]
        # Demo-written memories and documents still say "Work on …" or "T06-1"; ids are gone.
        assert not re.search(r"HDS-\d{3}", call["prompt"]), call["prompt"][:400]
        # engine field names and state values (demo summaries say "ready for review" in English)
        assert not re.search(r"lifecycle|can_work|remaining_ticks|in_progress|\"ready\"",
                             call["prompt"])  # fmt: skip


@pytest.mark.parametrize(
    "scenario,agents", [("r10_human", 10), ("p0_human", 20), ("r10_midweek", 10)]
)
def test_the_human_scenarios_run_on_the_demo_backend(tmp_path, scenario, agents):
    summary = run_scenario(scenario, tmp_path / scenario)
    assert summary["run_status"] == "completed" and summary["agents"] == agents
    events = [json.loads(line) for line in (tmp_path / scenario / "events.jsonl").open()]
    assert sum(e["kind"] == "action" for e in events) > 200


def test_a_lunch_an_hour_off_is_moved_onto_lunch():
    plan = [
        PlanItem(kind="work", task="T01", until=12, text="a"),
        PlanItem(kind="eat", place="cafeteria", until=20, text="b"),  # 12-19, lunch is 16-19
        PlanItem(kind="work", task="T01", until=32, text="c"),
    ]
    fitted = hm.fit_lunch(plan, 0, 16)
    assert [(i.kind, i.until) for i in fitted] == [("work", 16), ("eat", 20), ("work", 32)]
    late = [PlanItem(kind="work", task="T01", until=20, text="a"),
            PlanItem(kind="eat", place="cafeteria", until=24, text="b"),  # 20-23
            PlanItem(kind="work", task="T01", until=32, text="c")]  # fmt: skip
    assert [(i.kind, i.until) for i in hm.fit_lunch(late, 0, 16)] == [
        ("work", 16), ("eat", 20), ("work", 32),
    ]  # fmt: skip


def test_what_i_asked_is_one_line_per_person_with_how_often_and_the_last_answer():
    _, loop, _ = world(ticks=1)
    agent, d = loop.agent("HDS-015"), hm.Directory(loop.cfg)
    agent._recent = []
    agent._asked = [
        {"to": "HDS-008", "about": ["T11"], "tick": 20, "said": "-", "reply": None},
        {"to": "HDS-014", "about": ["T11"], "tick": 22, "said": "-", "reply": "기다려요."},
        {"to": "HDS-008", "about": ["T10", "T11"], "tick": 23, "said": "-", "reply": None},
        {"to": "HDS-008", "about": ["T11"], "tick": 26, "said": "-", "reply": None},
    ]
    lines = [x for x in hm._what_i_did(d, agent, 30) if x.startswith("- ")]
    assert lines == [
        "- 14:30 서동현에게 '품질 검증' 관련해 물어봄 → 마지막 답: \"기다려요.\"",
        "- 14:00~15:30 오유진에게 '품질 검증', '통합 후보 빌드' 관련해 3번 물어봄 → 아직 답이 없다",
    ]
    assert d.span(20, 26, 40) == "어제 14:00~15:30"
    assert d.clock(20, 40 + 34) == "2일 전 14:00"


def test_evaluate_is_offered_only_in_an_evaluation_season():
    d = hm.Directory(build_company_config("r10_human"))
    assert "- evaluate:" not in hm.act_head(d) and "- evaluate:" in hm.act_head(d, evaluation=True)


def test_the_words_follow_the_company_language():
    assert {n for n in dir(hm.human_ko) if n.isupper()} == {
        n for n in dir(hm.human_en) if n.isupper()
    }  # the same names: either module renders every prompt
    for a, b in ((hm.human_ko.KIND, hm.human_en.KIND), (hm.human_ko.DEED, hm.human_en.DEED)):
        assert a.keys() == b.keys()
    cfg, loop, llm = world(ticks=10, scenario="p0_human")
    assert cfg.language == "English" and hm.Directory(cfg).w is hm.human_en
    d = hm.Directory(cfg)
    known = sorted([*d.name.values(), *d.title.values()], key=len, reverse=True)
    narrative = [c for c in llm.calls if not c["prompt"].lstrip().startswith("{")]
    assert narrative and all(hm.human_en.NORMS in c["system"] or hm.human_en.CANDOR in c["system"]
                             for c in narrative)  # fmt: skip
    for call in narrative:
        text = call["system"] + "\n" + call["prompt"]
        for k in known:  # the English preset keeps Korean names
            text = text.replace(k, "")
        assert not re.search("[가-힣]", text), text[:400]
        assert not re.search(r"HDS-\d{3}", call["prompt"])
    other = cfg.model_copy(update={"language": "Japanese"})
    assert "Say and write everything in Japanese." in hm.system(hm.Directory(other), "HDS-001", "-")


def test_a_lunch_eaten_early_frees_the_planned_one():
    _, loop, _ = world(ticks=1)
    agent = loop.agent("HDS-011")
    agent.plan = [PlanItem(kind="rest", until=16, text="a"),
                  PlanItem(kind="eat", place="cafeteria", until=20, text="b"),
                  PlanItem(kind="rest", until=32, text="c")]  # fmt: skip
    agent._planned_tick = 0
    view = agent._known(loop._view(agent, 17, 0, "lunch"))
    agent._ate = (0, 16)  # the planned lunch, started: it goes on
    assert agent._block(view, set(), 17).kind == "eat"
    agent._ate = (0, 12)  # hungry at noon
    assert agent._block(view, set(), 17).kind != "eat"


def test_todays_conversations_show_with_whom_and_the_last_words():
    _, loop, _ = world(ticks=1)
    agent, d = loop.agent("HDS-008"), hm.Directory(loop.cfg)
    agent.observe("I said to HDS-013: 지안님, 화면 같이 봐요.", tick=5, session_id="talk:5:HDS-008")
    agent.observe("HDS-013 said: 네, 확정된 부분부터 봐요.", tick=5, session_id="talk:5:HDS-008")
    agent.observe("I said: 좋아요, API 계약은 지호님 답 오면.", tick=5, session_id="talk:5:HDS-008")
    agent.observe("HDS-006 wrote to me: 아직이에요.", tick=6, session_id="dm:HDS-006:HDS-008:0")
    assert hm.talked(d, agent, 8) == [
        '- 10:15 문지안과 얼굴 보고: 문지안 "네, 확정된 부분부터 봐요." → '
        '나 "좋아요, API 계약은 지호님 답 오면."',
        '- 10:30 윤지호와 메신저로: 윤지호 "아직이에요."',
    ]
    agent.observe("I said to HDS-015: 은별님, 메뉴 골랐어요?", tick=7, session_id="talk:7:HDS-008")
    assert hm.talked(d, agent, 8)[-1].endswith('나 "은별님, 메뉴 골랐어요?" (답이 없었다)')
    assert len(hm.talked(d, agent, 8, ["HDS-006"])) == 1
    assert hm.talked(d, agent, 8, ["HDS-006"], skip="dm:HDS-006:HDS-008:0") == []
    assert hm.talked(d, agent, 8 + d.day_span) == []  # yesterday's are in memory, not here
    thread = Thread([Utterance(id="talk:9:HDS-013", speaker="HDS-013", text="유진님, 화면 볼까요?",
                               reply_to=None, timestamp=9)])  # fmt: skip
    text, _ = hm.thread_text(d, agent, thread, 0, "talk", "office", [])
    assert "앞서 나눈 대화" in text and "확정된 부분부터 봐요" in text and "아직이에요" not in text


def test_an_assignment_names_anyone_once_and_reviews_come_before_my_own_work():
    cfg, loop, _ = world(ticks=2)
    d, agent = hm.Directory(cfg), loop.agent("HDS-001")
    view = loop._view(agent, 2, 0, "morning").model_copy(update={"present": {"HDS-011": "neutral"}})
    schema = hm.act_schema(d, agent, view)
    reply = {"thought": "-", "kind": "assign", "task": "API 계약", "person": "송아린",
             "people": ["송아린", "문지안"], "about": None, "place": None, "say": None,
             "rating": None, "face": "neutral", "importance": 3, "valence": 0,
             "arousal": 0}  # fmt: skip
    schema.model_validate(reply)  # 문지안 is not here, and may still be named
    action = hm.to_action(d, reply, view)
    assert (action.target, action.targets) == ("HDS-011", ["HDS-013"])
    assert "두 번" in d.reason("name each person once")
    mine = next(t for t in view.tasks if t.role == "owner")
    asked = mine.model_copy(update={"id": "T04", "lifecycle": "review", "can_approve": True,
                                    "owner": "HDS-011", "role": "reviewer"})  # fmt: skip
    text = hm.situation(d, agent, view.model_copy(update={"tasks": [asked, *view.tasks]}), 2, [])
    assert text.index("네 승인을 기다리는 일") < text.index("네가 맡은 일")
    helped = asked.model_copy(update={"role": "contributor"})  # I helped, and I sign it off
    text = hm.situation(d, agent, view.model_copy(update={"tasks": [helped, *view.tasks]}), 2, [])
    assert "'UX 흐름과 디자인'을 끝내고 검토를 요청했다. (너도 함께한 일이다)" in text
    assert "'UX 흐름과 디자인' (함께 하는 일" not in text  # not also as my own work in review
    alone = asked.model_copy(update={"owner": "HDS-001", "role": "owner"})  # nobody above me
    text = hm.situation(d, agent, view.model_copy(update={"tasks": [alone, *view.tasks]}), 2, [])
    assert "- 네 'UX 흐름과 디자인': 위에 승인할 사람이 없어" in text
    agent._view = view.model_copy(update={"tasks": [asked, *view.tasks]})
    thread = Thread([Utterance(id="talk:9:HDS-011", speaker="HDS-011", text="민재님, 잠깐요.",
                               reply_to=None, timestamp=9)])  # fmt: skip
    talk, _ = hm.thread_text(d, agent, thread, 0, "talk", "office", [])
    assert talk.startswith("지금은 11:15.") and "송아린이 'UX 흐름과 디자인' 검토(승인)를" in talk


def test_a_day_under_way_tells_how_things_stood_and_what_came_in_with_no_ids():
    cfg, loop, llm = world(ticks=12, scenario="r10_midweek")
    d = hm.Directory(cfg)
    system = hm.system(d, "HDS-001", "-")
    assert (
        "오늘 아침 출근할 때까지의 사정(네가 아는 것, 그 뒤에 끝난 일은 따로 적혀 있다):\n"
        "- 에너지 인사이트 탭 출시는 이번 주 목요일" in system
    )
    extra = re.compile(
        "|".join(t.id for t in cfg.environment.org.tasks if not ENGINE_ID.fullmatch(t.id))
    )
    narrative = [c for c in llm.calls if not c["prompt"].lstrip().startswith("{")]
    assert narrative
    for call in narrative:  # a routine or arriving task's id never reaches the model either
        assert not extra.search(call["system"] + call["prompt"]), call["prompt"][:300]
    _, loop, _ = world(ticks=10, scenario="r10_midweek")  # before the demo hands it out
    agent = loop.agent("HDS-005")  # software's lead, at 11:30: the payment issue just came in
    loop.env.org.advance(10)
    view = agent._known(loop._view(agent, 10, 0, "morning"))
    text = hm.situation(d, agent, view, 10, [])
    assert "'결제 실패 문의 원인 파악'에 대해 들어온 내용: 11시 반, 고객센터 최수진 매니저" in text
    assert text.startswith("지금은 화요일 11:30.")  # the scenario's day: Tuesday of week three


def test_shared_work_that_finished_today_is_said_and_by_whom():
    # r10_midweek: the launch plan was done in the morning by 박소연 alone; 이도윤, who shares
    # it, still read "half done" in the backstory and kept asking to finish it together.
    cfg, loop, _ = world(ticks=6, scenario="r10_midweek")
    d = hm.Directory(cfg)
    agent = loop.agent("HDS-003")
    view = agent._known(loop._view(agent, 6, 0, "morning"))
    plan = next(t for t in view.tasks if t.id == "T12").model_copy(update={
        "lifecycle": "done", "status": "done", "role": "contributor",
        "record": {"done_tick": 6, "worked_by": {"HDS-002": 2}, "approved_by": "HDS-001"},
    })  # fmt: skip
    before = plan.model_copy(update={"id": "T03", "record": {"done_tick": -1, "worked_by": {}}})
    view = view.model_copy(
        update={"tasks": [plan, before, *(t for t in view.tasks if t.id != "T12")]}
    )
    text = hm.situation(d, agent, view, 8, [])
    assert (
        "오늘 끝난 네 일:\n- 10:30 '출시 계획'(함께 하는 일): 박소연이 끝냈다. 김민재가 승인했다."
        in text
    )
    assert "'요구사항 명세'(함께 하는 일)" not in text  # done before today: the backstory says so
    agent._view = view
    thread = Thread([Utterance(id="talk:8:HDS-002", speaker="HDS-002", text="도윤님, 잠깐요.",
                               reply_to=None, timestamp=8)])  # fmt: skip
    talk, _ = hm.thread_text(d, agent, thread, 0, "talk", "office", [])
    assert "'출시 계획'(함께 하는 일): 박소연이 끝냈다." in talk


@pytest.mark.parametrize("scenario", ["r10_human", "r10_enterprise_weekly", "p0_human"])
def test_every_call_opens_with_one_shared_prefix_across_agents_ticks_and_kinds(scenario):
    """OpenAI caches a byte-identical prefix of 1,024+ tokens. Tier 1 (persona anchor, norms,
    how people talk, the whole roster) opens every narrative call of every person, plan, act,
    decide and speak alike; then the kind of call; then who I am; what moves is in the user
    message. Korean (r10_*) and English (p0_human) alike."""
    cfg, _, llm = world(ticks=6, scenario=scenario)
    d = hm.Directory(cfg)
    shared = hm.shared_prefix(d)
    assert d.w.PERSONA_ANCHOR in shared and d.w.NORMS in shared
    narrative = [c for c in llm.calls if not c["prompt"].lstrip().startswith("{")]
    assert len(narrative) > len(cfg.agents)  # plans and acts of everyone, over several ticks
    assert all(c["system"].startswith(shared + "\n\n") for c in narrative)
    # The roster names everyone, the speaker included, so it is the same in every prompt.
    assert all(f"- {d.person_line(pid)}" in shared for pid in d.name)
    # Tier 3, the persona card, is last; what sits between is a head shared across people.
    heads = {}
    for call in narrative:
        pid = next(p for p in d.name if call["system"].endswith(hm.persona_card(d, p)))
        head = call["system"][len(shared) : -len(hm.persona_card(d, pid))]
        heads.setdefault(head, set()).add(pid)
    assert any(len(people) > 1 for people in heads.values())
    assert len(heads) > 1  # several kinds of call under one tier 1


def test_cross_day_recall_retains_observed_cost_and_excludes_future_and_other_people():
    _, loop, _ = world(ticks=1)
    cfg = loop.cfg.model_copy(
        update={"conversation_recall_days": 3, "conversation_recall_chars": 300}
    )
    d = hm.Directory(cfg)
    agent = loop.agent("HDS-008")
    detail = "Measured workload still displaces the committed delivery. " * 3
    agent.observe("HDS-006 said: " + detail, tick=5, session_id="talk:5:HDS-006")
    agent.observe("I said: I will check the task evidence.", tick=6, session_id="talk:5:HDS-006")
    agent.observe("HDS-006 said: Not confirmed.", tick=7, session_id="talk:5:HDS-006")
    agent.observe("HDS-013 said: unrelated", tick=8, session_id="talk:8:HDS-013")
    agent.observe("HDS-006 said: FUTURE", tick=3 * d.day_span, session_id="talk:future")
    rows = hm.talked(d, agent, 2 * d.day_span, ["HDS-006"])
    assert len(rows) == 1 and detail.strip() in rows[0]
    assert "Not confirmed" in rows[0]
    assert "unrelated" not in rows[0] and "FUTURE" not in rows[0]
    assert hm.talked(d, agent, 3 * d.day_span, ["HDS-006"], skip="talk:future") == []


def test_v10_changes_recall_without_changing_constraints_or_tasks():
    old = build_company_config("release_quality_v9_draft_en")
    new = build_company_config("release_quality_v10_recall_en")
    assert old.conversation_recall_days == 1
    assert new.conversation_recall_days == 3 and new.conversation_recall_chars == 300
    assert old.environment == new.environment
    assert old.scenario.meetings == new.scenario.meetings
    assert old.max_days == new.max_days == 3
