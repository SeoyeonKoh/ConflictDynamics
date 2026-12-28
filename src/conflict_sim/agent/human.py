# ruff: noqa: E501  (prompt text: wide characters count double)
"""The human prompt style (`prompt_style: human`): what one person knows, told the way they would
tell it to themselves.

The engine runs on ids. This layer turns an agent's view into narrative with people's names and
task titles, lets the model choose from those names and titles, and maps the choice back to ids.
Only what the person has seen, been told or done is rendered: no one else's task state or
progress, no draft still in review. Probes against the engine's JSON prompts are in
`docs/research/literature/agent_context.md` (2026-10-08).

The words are the company's language (`language` in the scenario): human_ko.py for Korean,
human_en.py for any other, which also asks for speech in that language. This module is the logic
only; both word modules have the same names.

A demo backend cannot read narrative, so every call also sets `ENGINE_PAYLOAD` to the engine's
payload and accepts a reply in the engine's own shape (ids, ticks).
"""

import re
from typing import Literal

from pydantic import BaseModel, create_model

from ..models import LUNCH_TICKS, WORK_PLACES, Action, Config, Decision, PlanItem, Thread
from . import human_en, human_ko, workflow

_SPOKEN = {"talk", "message", "gossip", "report", "evaluate", "ask_help", "approve", "reject"}
FACES = ("neutral", "pleased", "amused", "surprised", "tired", "anxious", "annoyed", "angry")


def words(language: str):
    """The word module for a company's language."""
    return human_ko if language == "Korean" else human_en


def _action_kinds(d: "Directory") -> dict[str, str]:
    kinds = dict(d.w.KIND)
    if d.received_allocation_actions:
        kinds["assign"] = (
            "권한 범위 안에서 수신한 업무를 배정하거나 기존 담당자를 변경한다. "
            "수행한 진척은 유지되며 배정만으로 인력·동의·검증 결과가 생기지 않는다."
            if d.language == "Korean"
            else "assign or transfer received work within your actual allocation authority; "
            "preserve existing progress. Assignment does not create capacity, consent or results."
        )
        kinds["propose_allocation"] = (
            "수신한 업무와 기존 직원 한 명을 후보로 제안한다. 실제 배분이나 동의가 아니며 "
            "실행 시 현재 정보로 다시 판단한다."
            if d.language == "Korean"
            else "propose one existing staff candidate for received work; not an assignment "
            "or consent. Reconsider the proposal from current facts when executing it."
        )
    return kinds


def act_head(d: "Directory", evaluation: bool = False) -> str:
    """The act instructions; `evaluate` is a kind only in an evaluation season."""
    kinds = {k: v for k, v in _action_kinds(d).items() if evaluation or k != "evaluate"}
    return d.w.ACT_HEAD + "\n".join(f"- {k}: {v}" for k, v in kinds.items())


def plan_head(d: "Directory") -> str:
    kinds = {k: v for k, v in _action_kinds(d).items() if k not in ("evaluate", "chat")}
    return d.w.PLAN_HEAD + "\n".join(f"- {k}: {v}" for k, v in kinds.items())


def josa(word: str, pair: str) -> str:
    """word + the particle that fits its last syllable; pair like "이/가", "은/는", "을/를"."""
    with_coda, without = pair.split("/")
    last = word.rstrip("'\" )")[-1:] or "a"
    if "가" <= last <= "힣":
        coda = (ord(last) - 0xAC00) % 28 != 0
    else:
        coda = last in "013678LMNlmn"
    return word + (with_coda if coda else without)


_MARK = re.compile(r"⟨([^/⟩]+)/([^⟩]+)⟩")


def fill(template: str, **fields) -> str:
    """A word module's template filled in; a Korean particle mark such as ⟨이/가⟩ becomes the
    form that fits the word before it."""
    text = template.format(**fields)
    return _MARK.sub(lambda m: josa(m.string[: m.start()], f"{m[1]}/{m[2]}")[m.start() :], text)


_PARTICLES = {"은": "은/는", "는": "은/는", "이": "이/가", "가": "이/가", "을": "을/를", "를": "을/를",
              "과": "과/와", "와": "과/와"}  # fmt: skip


class Directory:
    """Who is who and what each task is called, from the config: the common knowledge of an
    office (names, roles, who was given which task), never anyone's progress. It carries the
    company's words (`w`)."""

    def __init__(self, config: Config):
        self.meetings = config.scenario.meetings
        self.operations = config.weekly_operations
        self.received_allocation_actions = config.received_allocation_actions
        self.recall_days = config.conversation_recall_days
        self.recall_chars = config.conversation_recall_chars
        self.language = config.language
        self.w = words(config.language)
        self.weekday = config.start_weekday
        self.spec = {a.name: a for a in config.agents}
        self.name = {a.name: a.display_name or a.name for a in config.agents}
        tasks = config.environment.org.tasks if config.environment else []
        self.owner = {t.id: t.owner for t in tasks}
        self.title = {}
        for t in tasks:
            group = t.group.split(" ", 1)[-1] if t.group else None
            self.title[t.id] = f"{group} - {t.description}" if group else t.description
        # Display labels are reversible even when two tasks share a description.
        counts = {}
        for title in self.title.values():
            counts[title] = counts.get(title, 0) + 1
        self.title = {
            tid: (f"{title} [{tid}]" if counts[title] > 1 else title)
            for tid, title in self.title.items()
        }
        self.by_name = {v: k for k, v in self.name.items()}
        self.by_title = {v: k for k, v in self.title.items()}
        # Any task id in engine text, with the particle after it (the scenario's own ids too,
        # such as a routine task's "R-report"), longest first so "P12-plan" is not "P1".
        ids = "|".join(re.escape(t) for t in sorted(self.title, key=len, reverse=True)) or "(?!)"
        self._task_id = re.compile(
            rf"(?<![A-Za-z0-9-])({ids})(?![A-Za-z0-9-])(은|는|이|가|을|를|과|와)?"
        )
        self.day_span = config.ticks_per_day + config.overtime_ticks_per_day
        self.ticks_per_day = config.ticks_per_day

    def who(self, pid: str | None) -> str:
        return self.name.get(pid or "", pid or self.w.SOMEONE)

    def task(self, tid: str | None) -> str:
        return f"'{self.title.get(tid or '', tid or '')}'"

    def place(self, place: str | None, default: str = "") -> str:
        return self.w.PLACE.get(place or "", place or default)

    def clock(self, tick: int, now: int) -> str:
        minutes = 9 * 60 + 15 * (tick % self.day_span)
        hm = f"{minutes // 60:02d}:{minutes % 60:02d}"
        days = tick // self.day_span - now // self.day_span
        if days == 0:
            return hm
        named = {-1: self.w.YESTERDAY, 1: self.w.TOMORROW}.get(days)
        later = fill(self.w.DAYS_AGO, n=-days) if days < 0 else fill(self.w.DAYS_LATER, n=days)
        return (named or later) + hm

    def span(self, first: int, last: int, now: int) -> str:
        """A time or a range of times, the day said once: "어제 14:30~16:30"."""
        if first == last:
            return self.clock(first, now)
        end = self.clock(last, now)
        if first // self.day_span == last // self.day_span:
            end = end.split(" ")[-1]
        return f"{self.clock(first, now)}~{end}"

    def tick_of(self, hm: str, now: int) -> int:
        day_offset = 0
        for prefix, offset in ((self.w.YESTERDAY, -1), (self.w.TOMORROW, 1)):
            if hm.startswith(prefix):
                day_offset = offset
                hm = hm[len(prefix) :]
                break
        h, m = (int(x) for x in hm.split(":"))
        return (now // self.day_span + day_offset) * self.day_span + ((h * 60 + m) - 9 * 60) // 15

    def person_line(self, pid: str) -> str:
        s, w = self.spec[pid], self.w
        bits = [x for x in (s.team, s.role) if x]
        bits = [" ".join(bits)] + [w.POSITION.get(s.position or "", s.position or ""),
                                   w.TENURE.get(s.tenure_band or "", s.tenure_band or "")]  # fmt: skip
        return f"{self.name[pid]} ({', '.join(b for b in bits if b)})"

    def humanize(self, text: str | None) -> str:
        """Engine-written text (memory records, refusal reasons, older speech) with names and
        titles for ids."""
        if not text:
            return text or ""
        nm, w = self.who, self.w
        text = re.sub(r"I chose to (\w+) ?", lambda m: fill(w.H_CHOSE, kind=m[1]), text)
        text = re.sub(
            r"I said to (HDS-\d{3}|the room):",
            lambda m: fill(w.H_SAID_TO, who=nm(m[1]) if m[1] != "the room" else w.THE_ROOM),
            text,
        )
        text = text.replace("I said:", w.H_SAID)
        text = re.sub(r"(HDS-\d{3}) wrote to me:", lambda m: fill(w.H_WROTE, who=nm(m[1])), text)
        text = re.sub(r"(HDS-\d{3}) told me about (HDS-\d{3}):",
                      lambda m: fill(w.H_TOLD, who=nm(m[1]), about=nm(m[2])), text)  # fmt: skip
        text = re.sub(r"(HDS-\d{3}) said:", lambda m: fill(w.H_SAYS, who=nm(m[1])), text)
        text = re.sub(
            r"(HDS-\d{3}) looks (\w+) in the (\w+)\.",
            lambda m: fill(
                w.H_LOOKS, who=nm(m[1]), place=self.place(m[3]), face=w.FACE.get(m[2], m[2])
            ),  # fmt: skip
            text,
        )
        text = re.sub(r"(HDS-\d{3}) returned ([\w-]+) after review: (.*)$",
                      lambda m: fill(w.H_RETURNED, who=nm(m[1]), task=m[2],
                                     why="" if m[3] == "-" else ": " + m[3]),
                      text, flags=re.M)  # fmt: skip
        text = re.sub(r"(HDS-\d{3}) (refused my request|contradicted me)( in front of others)?\.",
                      lambda m: fill(w.H_REFUSED if m[2].startswith("refused") else w.H_CONTRADICTED,
                                     who=nm(m[1]), front=w.H_FRONT if m[3] else ""), text)  # fmt: skip
        text = re.sub(r"My (\w+) ?([\w-]*) was refused: (.*?)\.?$",
                      lambda m: fill(w.H_MY_REFUSED, kind=m[1], task=m[2], reason=self.reason(m[3])),
                      text, flags=re.M)  # fmt: skip
        text = re.sub(r"I worked on ([\w-]+)\.", lambda m: fill(w.H_WORKED, task=m[1]), text)
        text = text.replace("Today's plan:", w.H_PLAN).replace(
            "Re-planned the rest of today", w.H_REPLANNED
        )
        text = re.sub(r"HDS-\d{3}", lambda m: nm(m.group(0)), text)

        def title(m):
            tid, particle = m.group(1), m.group(2) or ""
            if tid not in self.title:
                return m.group(0)
            label = self.task(tid)
            return josa(label, _PARTICLES[particle]) if particle in _PARTICLES else label + particle

        return self._task_id.sub(title, text)

    def reason(self, reason: str) -> str:
        """An environment refusal reason, in words."""
        w = self.w

        def tasks(ids: str) -> str:
            return ", ".join(self.task(t.strip()) for t in ids.split(","))

        def people(ids: str) -> str:
            return ", ".join(self.who(p.strip()) for p in ids.split(","))

        rules = [
            (r"(\S+) is blocked by (.+)",
             lambda m: fill(w.R_BLOCKED, task=self.task(m[1]), pre=tasks(m[2]))),
            (r"(\S+) is awaiting review", lambda m: fill(w.R_REVIEW, task=self.task(m[1]))),
            (r"(\S+) is already done", lambda m: fill(w.R_DONE, task=self.task(m[1]))),
            (r"cannot work in (\S+)", lambda m: fill(w.R_PLACE, place=self.place(m[1]))),
            (r"(.+) (is|are) not here", lambda m: fill(w.R_NOT_HERE, who=people(m[1]))),
            (r"already asked (.+?) about the blocked work at tick (\d+)(?:; wait for an answer until tick (\d+))?",
             lambda m: fill(w.R_ASKED, who=people(m[1]))
             + (fill(w.R_WAIT, clock=self.clock(int(m[3]), int(m[3]))) if m[3] else "")),
            (r"(\S+) is (HDS-\d{3})'s own work; someone else signs it off",
             lambda m: fill(w.R_OWN, task=self.task(m[1]))),
            (r"(\S+) belongs to (\S+)",
             lambda m: fill(w.R_BELONGS, task=self.task(m[1]), who=self.who(m[2]))),
            (r"(\S+) does not work on (\S+)", lambda m: fill(w.R_NOT_MINE, task=self.task(m[2]))),
            (r"nothing to (\w+) on (\S+)", lambda m: fill(w.R_NOTHING, task=self.task(m[2]))),
            (r"name each person once", lambda m: w.R_ONCE),
            # A full focus room is not a reason to stop: v2 rested 9 times after one (r10_midweek).
            (r"(\S+) is full", lambda m: fill(w.R_FULL, place=self.place(m[1]))
             + (w.R_FULL_DESK if m[1] in WORK_PLACES else "")),
        ]  # fmt: skip
        for pattern, render in rules:
            if m := re.search(pattern, reason):
                return render(m)
        return self.humanize(reason)


def persona_card(d: Directory, pid: str) -> str:
    s, w = d.spec[pid], d.w
    where = " ".join(x for x in (s.team, s.role) if x)
    rank = ", ".join(
        x for x in (w.POSITION.get(s.position or ""), w.TENURE.get(s.tenure_band or "")) if x
    )
    boss = fill(w.P_BOSS, boss=d.who(s.reports_to)) if s.reports_to else w.P_TOP
    lines = [fill(w.P_ME, name=d.who(pid), where=where)
             + (fill(w.P_RANK, rank=rank) if rank else ".") + boss]  # fmt: skip
    style = " ".join(x for x in (s.communication_style, w.DISC.get(s.disc or "", "")) if x)
    if style:
        lines.append(fill(w.P_STYLE, x=style))
    if s.pressure_response:
        lines.append(fill(w.P_PRESSURE, x=s.pressure_response))
    if s.conflict_style:
        lines.append(fill(w.P_CONFLICT, x=s.conflict_style))
    if s.work_priority or s.project_goal:
        lines.append(
            fill(w.P_PRIORITY, priority=s.work_priority or "-", goal=s.project_goal or "-")
        )
    if s.relationship_notes:
        lines.append(fill(w.P_RELATIONS, x=d.humanize(s.relationship_notes)))
    if s.hobbies:
        lines.append(fill(w.P_HOBBIES, x=", ".join(s.hobbies)))
    if len(lines) == 1:  # a preset without the company fields
        lines.append(s.persona)
    if s.backstory:  # a project already under way: how things stood when today began
        lines.append(w.P_BACKSTORY + "\n".join(f"- {d.humanize(x)}" for x in s.backstory))
    return "\n".join(lines)


def _speech(d: Directory) -> str:
    """How people talk; in a language with no word module of its own, the language is named."""
    if d.language in ("Korean", "English"):
        return d.w.SPEECH
    return d.w.SPEECH + f"\n- Say and write everything in {d.language}."


def roster(d: Directory) -> str:
    """Everyone at the company, me included: one list, byte for byte the same in every
    person's prompt, so it belongs to the prefix all of them share."""
    return d.w.STAFF + "\n".join(f"- {d.person_line(p)}" for p in d.name)


def shared_prefix(d: Directory) -> str:
    """Tier 1, the same bytes for every person and every kind of call (plan, act, decide,
    speak), so OpenAI's prompt cache (a byte-identical prefix of 1,024+ tokens) serves all of
    them: how to play a person, the office norms, how people talk, and who is who."""
    norms = d.w.NORMS + ("\n\n" + d.operations.norms if d.operations else "")
    return "\n\n".join([d.w.PERSONA_ANCHOR, norms, _speech(d), roster(d)])


def system(d: Directory, pid: str, head: str) -> str:
    """Tier 1 (shared by all), tier 2 (this kind of call's head, the same for everyone), tier 3
    (who I am). Anything that changes tick to tick stays in the user message."""
    return "\n\n".join([shared_prefix(d), head, persona_card(d, pid)])


def task_receipts(d: Directory, agent) -> list[str]:
    role = (
        ["Role and action ledger: " + d.humanize(str(workflow.role_context(agent)))]
        if agent.config.person_attribution_context or agent.config.operational_decision_context
        else []
    )
    if not agent.config.task_receipts_enabled or not agent._task_receipts:
        bias = workflow.bias_context(agent)
        return role + (["Your conditional interpretation tendencies: " + str(bias)] if bias else [])
    rows = (
        workflow.evidence(agent)
        if agent.config.task_cost_evidence_enabled
        else sorted(agent._task_receipts.values(), key=lambda r: r["tick"])[-10:]
    )
    out = role + [
        "Latest workflow notifications you actually received (supersede older recollections; "
        "available document does not mean operational agreement):"
    ]
    if agent.config.experience_protocol:
        out.append(
            "Your team evaluation tasks: "
            + str(agent.config.organizational_kpis.get(agent.name, []))
        )
        out.extend(
            (
                "Observed cost/risk; motives remain for you to assess: "
                if agent.config.person_attribution_context
                else "Observed team cost/risk, not hostile intent: "
            )
            + str(e)
            for e in list(agent._experienced_events.values())[-8:]
        )
    if agent.config.decision_scope_grounding:
        out.append(
            "Current factual ledger. Estimated effort is not elapsed time; different task/round IDs are different scopes:"
        )
        for receipt in agent._task_receipts.values():
            if receipt.get("accepted_work_ticks") is not None and (
                receipt["task"].startswith(("L-", "X-"))
                or receipt["task"] in {"W-003", "Q-staffing"}
            ):
                out.append(
                    str(
                        {
                            k: receipt.get(k)
                            for k in (
                                "task",
                                "owner",
                                "status_as_of_tick",
                                "scope",
                                "effort_estimate_ticks",
                                "accepted_work_ticks",
                                "actual_work_by",
                                "completed",
                                "activation",
                            )
                        }
                    )
                )
        out.append(
            "Do not call a new pending clarification completed because an older round is done. "
            "An older cost-threshold event is not the latest cumulative total. "
            "Proposal adaptation and broader acceptance/training preparation are different tasks."
        )
    for row in rows:
        status = f"{d.task(row['task'])}: {row['lifecycle']}"
        if row.get("approved_by"):
            status += f"; approved by {d.who(row['approved_by'])}"
        if row.get("approval_note"):
            status += "; approval reason: " + d.humanize(row["approval_note"])
        if row.get("summary"):
            status += "; " + _clip(d.humanize(row["summary"]), 400)
        if row.get("rejections"):
            status += "; actual returns: " + d.humanize(str(row["rejections"]))
        if row.get("actual_revision_work_by") is not None:
            by = row["actual_revision_work_by"]
            team = {a.name for a in agent.config.agents if a.department == agent.spec.department}
            out.append(
                "Revision work performed by: "
                + str({d.who(k): v for k, v in by.items()})
                + f"; personally performed={by.get(agent.name, 0)} ticks; own team="
                + str(sum(v for k, v in by.items() if k in team))
                + " ticks. The reviewer requested correction; the reviewer did not necessarily perform it."
            )
        if row.get("activation"):
            out.append(
                "Incremental queue created by an actual local choice: "
                + d.humanize(str(row["activation"]))
            )
        if "actual_work_ticks" in row:
            status += (
                f"; actual work={row['actual_work_ticks']} ticks; "
                f"of which actual revision={row['actual_revision_work_ticks']} ticks "
                "(15 minutes each). This is real time already spent, separate from staffing changes."
            )
        out.append(status)
    if bias := workflow.bias_context(agent):
        out.append(
            "Your conditional interpretation tendencies (not evidence about others): " + str(bias)
        )
    return out


def _feelings(d: Directory, agent, others) -> list[str]:
    w, out = d.w, []
    for pid, row in agent._relations(others).items():
        bits = []
        if (r := row.get("relation")) is not None:
            bits.append(w.F_LIKE if r >= 0.3 else w.F_OK if r > 0
                        else w.F_UNEASY if r <= -0.3 else w.F_HURT)  # fmt: skip
        bits += [fill(w.F_GRIEVANCE, x=d.humanize(g)) for g in row.get("grievances", [])]
        if row.get("summary"):
            bits.append(d.humanize(row["summary"]))
        out.append(f"- {d.who(pid)}: " + "; ".join(bits))
    return out


def _strain(d: Directory, agent) -> list[str]:
    if agent.state.stress >= 0.7:
        return [d.w.S_VERY_TIRED]
    if agent.state.stress >= 0.4:
        return [d.w.S_TIRED]
    return []


def situation(d: Directory, agent, view, tick: int, memories: list[str]) -> str:
    """The view as this person knows it, in their own terms."""
    w, L = d.w, []
    L.append(fill(w.S_NOW, day=w.DAYS[(view.day + d.weekday) % 5], clock=view.clock or d.clock(tick, tick),
                  place=d.place(view.place)))  # fmt: skip
    if d.operations:
        slots = view.resources.get("weekly_break_slots", d.operations.max_breakers)
        L.append(f"동시에 쉴 수 있는 남은 인원: {slots}명. 준비·이동·회의는 휴식이 아니다.")
        for b in [*d.operations.blocks, *d.meetings]:
            if b.day == view.day and agent.name in b.participants:
                start = b.day * d.day_span + b.tick
                end = start + b.duration_ticks
                if end > tick:
                    label = getattr(b, "text", None) or b.agenda
                    L.append(f"오늘 예약 {d.span(start, end, tick)}: {label}")
    if view.present:
        L.append(w.S_AROUND + ", ".join(
            d.who(p) + ("" if f == "neutral" else f"({w.FACE.get(f, f)})")
            for p, f in view.present.items()))  # fmt: skip
    else:
        L.append(w.S_ALONE)
    L += task_receipts(d, agent)
    L += _strain(d, agent)
    if agent.state.mood <= -0.3:
        L.append(w.S_MOOD)
    if reflections := agent.memory.reflections(1):
        L.append(fill(w.S_THOUGHT, x=d.humanize(reflections[-1])))
    L += _to_assign(d, view)
    # Before my own work: the decisions others wait on (r10_human-v3: two reviews listed after a
    # long own-work section waited from 13:15 to the end of the day; probed 0 approvals in 5).
    L += _waiting_on_me(d, view, agent.name)
    L += _my_work(d, agent, view, tick)
    L += _finished_today(d, agent, view, tick)
    if view.help_wanted:
        L.append(w.S_HELP + ", ".join(
            fill(w.S_HELP_ITEM, who=d.who(h.owner), task=d.task(h.task)) for h in view.help_wanted))  # fmt: skip
    L += _what_i_did(d, agent, tick)
    if talks := talked(d, agent, tick):
        L.append(w.S_TALKED)
        L += talks
    L += [fill(w.S_UNANSWERED, who=d.who(u.to), since=d.clock(u.since_tick, tick))
          for u in view.unanswered]  # fmt: skip
    if view.rejected:
        L.append(fill(w.S_REJECTED, reason=d.reason(view.rejected.reason)))
    plan = [i for i in agent.plan if i.until > tick]
    if plan:
        L.append(w.S_PLAN)
        L += [fill(w.S_PLAN_ITEM, until=d.clock(i.until, tick), text=d.humanize(i.text))
              for i in plan]  # fmt: skip
    if memories:
        L.append(w.S_MEMORIES)
        L += [f"- {d.humanize(m)}" for m in memories]
    if feel := _feelings(d, agent, [*view.present, *(m.sender for m in view.inbox)]):
        L.append(w.S_FEELINGS)
        L += feel
    if view.inbox:
        L.append(w.S_INBOX)
        for m in view.inbox:
            if m.provenance == "hearsay" and m.subject:
                L.append(fill(w.S_HEARSAY, who=d.who(m.sender), about=d.who(m.subject),
                              text=d.humanize(m.text)))  # fmt: skip
            else:
                L.append(f'- {d.clock(m.tick, tick)} {d.who(m.sender)}: "{d.humanize(m.text)}"')
    return "\n".join(L)


def _left(d: Directory, ticks: int) -> str:
    """Work still to do, in hours and minutes."""
    left = ticks * 15
    return fill(d.w.LEFT_H, h=left // 60, m=left % 60) if left >= 60 else fill(d.w.LEFT_M, m=left)


def _my_work(d: Directory, agent, view, tick: int) -> list[str]:
    me, w = agent.name, d.w
    notes = {n["task"]: n for n in agent._task_notes(agent._known(view))}
    mine = [
        t
        for t in view.tasks
        if t.role in ("owner", "contributor", "helper") and t.lifecycle != "done"
        and not (t.lifecycle == "review" and t.can_approve)  # in the reviews waiting for me
    ]  # fmt: skip
    if not mine:
        return ["\n" + w.W_NONE]
    out = [w.W_HEAD]
    for t in mine:
        role = w.W_ROLE.get(t.role, w.W_ROLE["helper"])
        late = w.W_LATE if t.due < tick else ""
        line = fill(w.W_LINE, task=d.task(t.id), role=role, due=d.clock(t.due, tick), late=late)
        if t.lifecycle == "review":
            out.append(line + w.W_IN_REVIEW)
            continue
        line += ": " + _left(d, t.remaining_ticks)
        if t.rejections:
            last = t.rejections[-1]
            why = last.get("note") or last.get("text") or ""
            line += w.W_RETURNED + (": " + d.humanize(why) if why else "")
        note = notes.get(t.id)
        if note and note.get("can_work") == "no":
            lifecycle = {x.id: x.lifecycle for x in view.tasks}
            for wait in note.get("waits_on", []):
                pid = (
                    wait.get("owner")
                    if wait.get("owner") not in (None, "nobody")
                    else d.owner.get(wait["task"])
                )
                task = d.task(wait["task"])
                if pid == me and lifecycle.get(wait["task"]) == "review":  # mine, awaiting sign-off
                    line += fill(w.W_MY_REVIEW, task=task)
                    continue
                if pid == me:
                    line += fill(w.W_MINE_FIRST, task=task)
                    continue
                how = w.W_HOW.get(note.get("how"), "")
                how = fill(how, clock=d.clock(note.get("noted_tick", tick), tick)) if how else ""
                whose = (
                    fill(w.W_WHOSE, who=d.who(pid), task=task)
                    if pid
                    else fill(w.W_UNOWNED, task=task)
                )
                line += fill(w.W_WAITS, how=how, whose=whose)
        elif t.depends_on:
            line += w.W_PREREQ_DONE
        if t.materials:
            line += fill(w.W_MATERIALS, x=_indent(d.humanize(t.materials), 6))
        for inp in t.inputs:  # what reached me: only finished work
            if inp.get("lifecycle") == "done" and (inp.get("document") or inp.get("summary")):
                got = d.humanize(inp.get("document") or inp.get("summary")).replace(
                    "\n", "\n      "
                )
                line += fill(w.W_INPUT, task=d.task(inp["id"]), x=got)
        if t.deliverable:
            line += fill(w.W_DELIVERABLE, x=_indent(d.humanize(t.deliverable), 6))
        out.append(line)
    return out


def _finished_today(d: Directory, agent, view, tick: int) -> list[str]:
    """My work that finished today, and who did and signed it. A finished task drops out of "your
    work", and the backstory still said it was half done (r10_midweek: two pairs kept agreeing
    to finish shared work that was done hours before)."""
    w, me = d.w, agent.name
    today = tick // d.day_span
    out = []
    for t in view.tasks:
        r = t.record or {}
        done = r.get("done_tick")
        if t.role not in w.W_ROLE or done is None or done < 0 or done // d.day_span != today:
            continue
        workers = sorted(r.get("worked_by") or {}, key=lambda p: -r["worked_by"][p]) or [t.owner]
        by = w.F_ME if me in workers else fill(w.F_WHO, x=w.F_AND.join(d.who(p) for p in workers))
        line = fill(
            w.F_LINE, clock=d.clock(done, tick), task=d.task(t.id), role=w.W_ROLE[t.role], by=by
        )
        if ok := r.get("approved_by"):
            line = fill(
                w.F_LINE_OK, line=line, ok=w.F_ME if ok == me else fill(w.F_WHO, x=d.who(ok))
            )
        out.append(line + ".")
    return [w.F_HEAD, *out] if out else []


def _waiting_on_me(d: Directory, view, me: str) -> list[str]:
    w, out = d.w, []
    reviews = [t for t in view.tasks if t.lifecycle == "review" and t.can_approve]
    if reviews:
        out.append(w.A_HEAD)
    for t in reviews:
        if t.owner == me:  # nobody beside or above signs it: I close it myself
            line = fill(w.A_SELF, task=d.task(t.id))
        else:
            line = fill(w.A_LINE, who=d.who(t.owner), task=d.task(t.id))
            if t.role in ("contributor", "helper"):  # I helped, and I sign it off
                line += w.A_SHARED
        if t.summary:
            line += fill(w.A_SUMMARY, x=d.humanize(t.summary))
        if t.document:
            line += w.A_DOC + d.humanize(t.document).replace("\n", "\n    ")
        if t.criteria:
            line += fill(w.A_CRITERIA, x=_indent(d.humanize(t.criteria), 6))
        for inp in t.inputs:
            if inp.get("document"):
                got = d.humanize(inp["document"]).replace("\n", "\n      ")
                line += fill(w.A_INPUT, task=d.task(inp["id"]), x=got)
        if t.rejections:
            line += fill(w.A_RETURNED, n=len(t.rejections))
            if not t.can_reject:
                line += w.A_NO_MORE
        out.append(line)
    return out


def _to_assign(d: Directory, view) -> list[str]:
    """Work nobody owns yet that I may hand out. A meeting's "I'll take it" is not an owner: until
    it is assigned, nobody can start it (r10_human 2026-10-08: the kickoff agreed every task, the
    manager took it as settled, assigned none, and the release path stopped)."""
    assignable = [t for t in view.tasks if t.role == "assigner"]
    if not assignable and not view.allocation_options and not view.proposable_tasks:
        return []
    out = (
        [d.w.G_HEAD + ", ".join(d.task(t.id) for t in assignable), d.w.G_RULE] if assignable else []
    )
    if view.allocation_options:
        out.append(
            "Known work within your allocation authority, from received records only. "
            "You may explicitly assign a named task to existing staff, retain the current "
            "queue, or ask for missing information. An assign action really transfers "
            "responsibility; speech, a proposal or document approval alone does not. "
            "These records may be stale; the environment checks the actual action. "
            "Reallocation does not create capacity, prove performance or imply consent."
        )
        out.extend(
            f"- {d.task(o.task)}: observed owner {d.who(o.observed_owner)}, "
            f"{o.observed_lifecycle} as of tick {o.as_of_tick}; "
            f"candidate {d.who(o.proposed_owner) if o.proposed_owner else 'not proposed'}; "
            f"source {o.proposal_id or 'received task record'}."
            for o in view.allocation_options
        )
    out += [fill(d.w.G_ABOUT, task=d.task(t.id), x=_indent(d.humanize(t.materials), 6))
            for t in assignable if t.materials]  # fmt: skip
    if view.proposable_tasks:
        out.append(
            "You may use propose_allocation with a received task and an existing staff "
            "candidate. This submits a recorded candidate to the allocation authority; "
            "it does not assign anyone, free time, or imply their agreement. Name the "
            "specific work and practical displacement in say; thought stays private. Retain or ask for "
            "information if appropriate. Proposal-eligible tasks: "
            + ", ".join(d.task(t) for t in view.proposable_tasks)
        )
    if view.last_meeting:
        out.append(d.w.G_MEETING + "\n".join(f"      {d.humanize(x)}" for x in view.last_meeting))
    return out


def _indent(text: str, spaces: int) -> str:
    """A text's later lines indented under the bullet it starts on."""
    return text.replace("\n", "\n" + " " * spaces)


def _what_i_did(d: Directory, agent, tick: int) -> list[str]:
    w, out = d.w, []
    if agent._recent:
        out.append(w.D_HEAD)
        for r in agent._recent[-5:]:
            span = r["tick"].split("-")
            when = d.clock(int(span[0]), tick) + (
                f"~{d.clock(int(span[1]), tick)}" if len(span) > 1 else ""
            )
            obj = r.get("task") or r.get("target") or r.get("place") or ""
            obj = d.title.get(obj) or d.name.get(obj) or d.place(obj)
            line = f"- {when} {w.DONE.get(r['kind'], r['kind'])} {obj}".rstrip()
            if r.get("refused"):
                line += fill(w.D_REFUSED, x=d.reason(r["refused"]))
            out.append(line)
    if agent._asked:  # the gist, as one remembers it: whom, how often, about what, any answer
        out.append(w.Q_HEAD)
        people: dict[str, list[dict]] = {}
        for a in agent._asked:
            people.setdefault(a["to"], []).append(a)
        for to, asks in sorted(people.items(), key=lambda kv: kv[1][-1]["tick"]):
            about = list(dict.fromkeys(x for a in asks for x in a["about"]))
            reply = next((a["reply"] for a in reversed(asks) if a.get("reply")), None)
            out.append(fill(
                w.Q_LINE,
                when=d.span(asks[0]["tick"], asks[-1]["tick"], tick),
                who=d.who(to),
                topics=", ".join(d.task(x) for x in about),
                times=fill(w.Q_TIMES, n=len(asks)) if len(asks) > 1 else "",
                answer=fill(w.Q_LAST, x=d.humanize(reply)) if reply else w.Q_NONE,
            ))  # fmt: skip
    return out


_SAID = re.compile(r"(?s)(?:I said(?: to (\S+))?|(\S+) said|(\S+) wrote to me): (.*)")


def talked(d: Directory, agent, tick: int, people=(), skip: str | None = None,
           most: int = 4) -> list[str]:  # fmt: skip
    """Recent personally observed conversations (one day by default): with whom, and the last words said — what
    was settled is in them. Without this the same plan was agreed again and again (r10_human-v2:
    two colleagues agreed six times to go over the screens together). With `people`, only the
    conversations with any of them; `skip` is the one going on now."""
    me, day, w = agent.name, tick // d.day_span, d.w
    sessions: dict[str, list[tuple[int, str, str | None, str]]] = {}
    for r in agent.memory.records:
        within_window = day - d.recall_days < r.created_tick // d.day_span <= day
        if not r.session_id or r.session_id == skip or not within_window or r.created_tick > tick:
            continue
        if m := _SAID.fullmatch(r.description):
            to, said_by, wrote, text = m.groups()
            sessions.setdefault(r.session_id, []).append(
                (r.created_tick, said_by or wrote or me, to, text)
            )
    out = []
    for sid, lines in sorted(sessions.items(), key=lambda kv: kv[1][-1][0]):
        others = list(dict.fromkeys(x for _, s, to, _ in lines for x in (s, to) if x and x != me))
        if not others or (people and not set(others) & set(people)):
            continue
        recalled = lines[-2:] if d.recall_days == 1 else lines[:1] + lines[max(1, len(lines) - 2) :]
        said = " → ".join(f'{w.ME if s == me else d.who(s)} "{_clip(d.humanize(t), d.recall_chars)}"'
                          for _, s, _, t in recalled)  # fmt: skip
        if all(s == me for _, s, _, _ in lines):
            # Nobody answered: not an open thread to pursue (r10_human-v5: a lunch-menu question
            # left unanswered was raised again at 15:15 and 16:30, and re-planned as a first task).
            said += w.T_NO_ANSWER
        out.append(fill(w.T_LINE, when=d.span(lines[0][0], lines[-1][0], tick),
                        who=", ".join(d.who(o) for o in others),
                        how=w.HOW.get(sid.split(":")[0], ""), words=said))  # fmt: skip
    return out[-most:]


def _clip(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


# --- act ---


def _choosable(d: Directory, view) -> list[str]:
    """Task titles one can act on: open tasks, minus one's own finished work awaiting sign-off."""
    titles = [d.title[t.id] for t in view.tasks if t.id in d.title and t.lifecycle != "done"
              and not (t.lifecycle == "review" and not t.can_approve)]  # fmt: skip
    return list(
        dict.fromkeys(
            titles
            + [d.title.get(h.task, h.task) for h in view.help_wanted]
            + [d.title[o.task] for o in view.allocation_options if o.task in d.title]
            + [d.title[t] for t in view.proposable_tasks if t in d.title]
        )
    )


def _enum(values, none: str):
    values = tuple(dict.fromkeys(values))
    return Literal[values] if values else Literal[none]


def act_schema(d: Directory, agent, view, evaluation: bool = False) -> type[BaseModel]:
    """Names and titles to choose from: open tasks only, and everyone but me. `people` is not
    narrowed to who is here: an assignment's team rarely is (r10_human-v3: the manager, alone with
    the owner, could only name the owner again, and eleven assignments were refused); a talk to
    someone absent becomes a message (`to_action`)."""
    titles = _choosable(d, view)
    people = [
        n
        for pid, n in d.name.items()
        if pid != agent.name or agent.config.received_allocation_actions
    ]
    kinds = [k for k in _action_kinds(d) if evaluation or k != "evaluate"]
    places = [d.place(p) for p in view.places]
    T, P, W = (_enum(x, d.w.NONE) for x in (titles, people, places))
    return create_model(
        "HumanAction",
        thought=(str, ...),
        kind=(Literal[tuple(kinds)], ...),
        task=(T | None, ...),
        person=(P | None, ...),
        people=(list[P], ...),
        about=(P | None, ...),
        place=(W | None, ...),
        say=(str | None, ...),
        rating=(float | None, ...),
        face=(Literal[FACES], ...),
        importance=(int, ...),
        valence=(float, ...),
        arousal=(float, ...),
    )


def to_action(d: Directory, reply: dict, view) -> Action:
    """The model's choice in names and titles, as an engine Action. A reply already in the
    engine's shape (the demo backend) passes through."""
    if "thought" not in reply:
        return Action.model_validate(reply)
    place_of = {d.place(p): p for p in view.places}
    kind = reply["kind"]
    if kind == "prepare":  # looking ahead at a waiting task: no progress, so a rest to the engine
        title = reply.get("task") or d.w.WAITING_TASK
        thought = (reply.get("thought") or "").strip()
        reply = reply | {"kind": "rest", "task": None,
                         "thought": fill(d.w.PREPARE, task=title, text=thought).strip()}  # fmt: skip
        if d.operations:
            reply["thought"] = "[preparation] " + reply["thought"]
        kind = "rest"
    elif kind == "work" and not d.by_title.get(reply.get("task") or ""):
        reply, kind = reply | {"kind": "rest", "task": None}, "rest"  # see to_plan
    target = d.by_name.get(reply.get("person") or "")
    targets = [d.by_name[n] for n in reply.get("people") or [] if n in d.by_name]
    if kind == "talk" and not targets and target:
        targets = [target]
    if kind == "talk" and targets:
        here = [t for t in targets if t in view.present]
        if here:
            targets = here
        else:  # nobody named is here: one writes to them instead
            kind, target, targets = "message", targets[0], []
    if kind == "propose_allocation":
        target, targets = _allocation_candidate(d, reply), []
    elif kind == "assign":
        target, targets = _team(target, targets)
    say = (reply.get("say") or "").strip() or None
    data = {
        "kind": kind,
        "task": d.by_title.get(reply.get("task") or ""),
        "target": target,
        "targets": targets,
        "place": place_of.get(reply.get("place") or ""),
        "subject": d.by_name.get(reply.get("about") or ""),
        "text": say if kind in _SPOKEN or kind == "propose_allocation" else None,
        "rating": min(max(float(reply["rating"]), 0.0), 1.0)
        if reply.get("rating") is not None
        else None,
        "expression": reply.get("face") or "neutral",
        "reflection": (reply.get("thought") or "").strip() or "-",
        "importance": float(min(max(int(reply.get("importance") or 3), 1), 10)),
        "valence": float(min(max(float(reply.get("valence") or 0), -1), 1)),
        "arousal": float(min(max(float(reply.get("arousal") or 0), 0), 1)),
    }
    if kind in ("approve", "reject") and not data["text"]:
        data["text"] = data["reflection"]
    if kind == "eat" and not data["place"]:
        data["place"] = next((p for p in view.places if p == "cafeteria"), None)
    return Action.model_validate(data)


def _allocation_candidate(d: Directory, reply: dict) -> str:
    # Plans and actions expose the same two fields. Do not guess among multiple candidates.
    named = ([reply["person"]] if reply.get("person") else []) + (reply.get("people") or [])
    if any(name not in d.by_name for name in named):
        raise ValueError("Allocation candidate must be a known person")
    candidates = list(dict.fromkeys(d.by_name[name] for name in named))
    if len(candidates) != 1:
        raise ValueError("An allocation proposal needs exactly one candidate")
    return candidates[0]


def _team(owner: str | None, people: list[str]) -> tuple[str | None, list[str]]:
    """An assignment's owner and team, each person once: an owner named again among the team is
    a slip of the form, not a second person."""
    if owner is None and people:
        owner, people = people[0], people[1:]
    return owner, [p for p in dict.fromkeys(people) if p != owner]


def remembered(d: Directory, action: Action) -> str:
    """What I did, as I would remember it: the deed in words, then my thought."""
    w = d.w
    who = d.who(action.target) if action.target else ", ".join(d.who(t) for t in action.targets)
    if action.kind == "talk":
        who = who or w.AROUND
    deed = w.DEED.get(action.kind)
    deed = action.kind if deed is None else fill(
        deed, task=d.task(action.task) if action.task else w.A_TASK, who=who,
        place=d.place(action.place, w.ELSEWHERE), about=d.who(action.subject))  # fmt: skip
    if action.text and action.kind in _SPOKEN:
        deed += f': "{action.text}"'
    return f"{deed}. {action.reflection}"


# --- plan ---


def plan_schema(d: Directory, agent, view, marks: list[str]) -> type[BaseModel]:
    titles = _choosable(d, view)
    people = [
        n
        for pid, n in d.name.items()
        if pid != agent.name or agent.config.received_allocation_actions
    ]
    kinds = [k for k in _action_kinds(d) if k not in ("evaluate", "chat")]
    if agent.config.trial_safe_plans and agent.spec.reports_to is None:
        kinds = [k for k in kinds if k != "report"]
    places = [d.place(p) for p in view.places]
    T, P, W = (_enum(x, d.w.NONE) for x in (titles, people, places))
    block = create_model(
        "HumanBlock",
        kind=(Literal[tuple(kinds)], ...),
        task=(T | None, ...),
        person=(P | None, ...),
        people=(list[P], ...),
        about=(P | None, ...),
        place=(W | None, ...),
        until=(Literal[tuple(marks)], ...),
        text=(str, ...),
    )
    return create_model("HumanPlan", plan=(list[block], ...))


def to_plan(d: Directory, reply: dict, view, tick: int) -> list[PlanItem]:
    items = []
    place_of = {d.place(p): p for p in view.places}
    for b in reply["plan"]:
        if isinstance(b.get("until"), int):  # the engine's shape (the demo backend)
            items.append(PlanItem.model_validate(b))
            continue
        kind = b["kind"]
        if kind == "prepare" and d.by_title.get(b.get("task") or ""):
            # A work block on the waiting task: while it waits the engine judges the block, so
            # my other open work comes first (r10_human-v2: a kept prepare-rest idled four ticks
            # beside an unfinished task), and once it is free the block works it.
            text = fill(d.w.PREPARE, task=b["task"], text=b.get("text") or "").strip()
            b, kind = b | {"kind": "work", "text": text}, "work"
        elif kind == "prepare":  # see to_action
            text = fill(d.w.PREPARE, task=b.get("task") or d.w.WAITING_TASK,
                        text=b.get("text") or "").strip()  # fmt: skip
            b, kind = b | {"kind": "rest", "task": None, "text": text}, "rest"
        elif kind == "work" and not d.by_title.get(b.get("task") or ""):
            # Work on nothing of mine (checking mail, tidying up) is time of my own, not a reply
            # to re-ask: r10_midweek v3 paused on day 2 when the retry repeated such a block.
            b, kind = b | {"kind": "rest", "task": None}, "rest"
        target = d.by_name.get(b.get("person") or "")
        targets = [d.by_name[n] for n in b.get("people") or [] if n in d.by_name]
        if kind == "propose_allocation":
            target, targets = _allocation_candidate(d, b), []
        elif kind == "assign":
            target, targets = _team(target, targets)
        place = place_of.get(b.get("place") or "")
        if kind == "eat" and not place:
            place = next((p for p in view.places if p == "cafeteria"), None)
        data = {"kind": kind, "task": d.by_title.get(b.get("task") or ""), "target": target,
                "targets": targets, "place": place, "subject": d.by_name.get(b.get("about") or ""),
                "until": d.tick_of(b["until"], tick), "text": b.get("text") or "-"}  # fmt: skip
        items.append(PlanItem.model_validate(data))
    return items


# --- conversation ---


def my_work_brief(d: Directory, agent, view) -> str | None:
    """One line on what I am busy with, as I know it, for a conversation."""
    if view is None:
        return None
    w = d.w
    notes = {n["task"]: n for n in agent._task_notes(agent._known(view))}
    rows = []
    for t in view.tasks:
        if t.role not in ("owner", "contributor", "helper") or t.lifecycle == "done":
            continue
        row = d.task(t.id)
        if t.lifecycle == "review":
            row += w.B_SIGN if t.can_approve else w.B_REVIEW
        elif (n := notes.get(t.id)) and n.get("can_work") == "no":
            row += fill(
                w.B_WAITING, tasks=", ".join(d.task(x["task"]) for x in n.get("waits_on", []))
            )
        else:
            row += f" ({_left(d, t.remaining_ticks)})"
        rows.append(row)
    return w.B_HEAD + ", ".join(rows) if rows else w.W_NONE


def thread_text(d: Directory, agent, thread: Thread, seen: int, kind: str, place: str | None,
                memories: list[str], target: str | None = None) -> tuple[str, dict[str, str]]:  # fmt: skip
    """A conversation as lines "#n name: words", with labels for the reply choice; returns the
    text and label → utterance id."""
    me, w = agent.name, d.w
    people = sorted({u.speaker for u in thread.utterances} - {me})
    others = ", ".join(d.who(p) for p in people) or w.COLLEAGUE
    at = thread.utterances[-1].timestamp if thread.utterances else 0
    L = [fill(w.C_NOW, clock=d.clock(at, at)) + " " + fill(
        w.SETTING.get(kind, w.SETTING["talk"]), others=others,
        place=w.PLACE.get(place or "", w.OFFICE))]  # fmt: skip
    if brief := my_work_brief(d, agent, agent._view):
        L.append(brief)
    if agent._view is not None:  # what of mine is done, and what these people wait on me for
        L += _finished_today(d, agent, agent._view, at)
        L += [fill(w.C_REVIEW, who=d.who(t.owner), task=d.task(t.id)) for t in agent._view.tasks
              if t.lifecycle == "review" and t.can_approve and t.owner in people]  # fmt: skip
    L += task_receipts(d, agent)
    L += _strain(d, agent)
    if feel := _feelings(d, agent, people):
        L.append(w.C_FEELINGS + "\n".join(feel))
    if reflections := agent.memory.reflections(1):
        L.append(fill(w.S_THOUGHT, x=d.humanize(reflections[-1])))
    if memories:
        L.append(w.C_MEMORIES + "\n".join(f"- {d.humanize(m)}" for m in memories[:6]))
    if people:  # the root utterance's id is the session's
        if earlier := talked(d, agent, at, people, thread.utterances[0].id, 3):
            L.append(w.C_EARLIER + "\n".join(earlier))
    start = min(max(0, len(thread.utterances) - agent.config.context_size), seen)
    labels: dict[str, str] = {}
    L.append(w.C_TALK)
    for i, u in enumerate(thread.utterances[start:], start=start):
        label = f"#{i}"
        labels[label] = u.id
        who = w.ME if u.speaker == me else d.who(u.speaker)
        # A manager's precommitted statement was said aloud in the meeting: it is that person's
        # speech to everyone present (v23-v25 showed it as an administrative agenda line).
        if agent.config.source_grounding and u.source_kind not in (
            "generated_speech",
            "intervention_statement",
        ):
            who = "Administrative agenda (context, not a person's spoken conduct)"
        new = w.C_NEW if i >= seen and u.speaker != me else ""
        L.append(f"{label} {who}: {d.humanize(u.text)}{new}")
    if target is not None:
        tu = thread.get(target)
        if tu is not None:
            L.append(fill(w.C_REPLY_TO, who=d.who(tu.speaker), text=d.humanize(tu.text)))
    return "\n".join(L), labels


def decision_from(reply: dict, labels: dict[str, str]) -> Decision:
    """The decide reply with its "#n" label as the utterance id (an id passes through)."""
    reply = dict(reply)
    ref = reply.get("reply_to")
    if ref is not None:
        reply["reply_to"] = labels.get(ref, labels.get(f"#{ref}".replace("##", "#"), ref))
    return Decision.model_validate(reply)


def conversation_system(d: Directory, pid: str, head: str) -> str:
    """A conversation's system prompt, layered like `system`, with candor after the head."""
    return "\n\n".join([shared_prefix(d), head, "- " + d.w.CANDOR, persona_card(d, pid)])


def clean_speech(text: str, my_name: str) -> str:
    """One line of speech: no speaker label or quotes around it."""
    text = text.strip()
    labels = "|".join(re.escape(x) for x in (human_ko.ME, human_en.ME, my_name))
    text = re.sub(rf"^({labels})\s*[:：]\s*", "", text)
    if len(text) > 1 and text[0] in "\"'“" and text[-1] in "\"'”":
        text = text[1:-1].strip()
    return text


def replan_reason(d: Directory, reason: str) -> str:
    """The engine's re-plan reason ("T05 newly mine; T07 can be worked on now"), in words."""
    parts = []
    for part in reason.split("; "):
        if part == "the afternoon starts":
            parts.append(d.w.AFTERNOON)
            continue
        for suffix, why in d.w.REPLAN_WHY.items():
            if part.endswith(suffix):
                ids = [x.strip() for x in part[: -len(suffix)].split(",")]
                parts.append(", ".join(d.task(i) for i in ids) + f": {why}")
                break
        else:
            parts.append(d.humanize(part))
    return "; ".join(parts)


def lunch_error(d: Directory, start: int, until: int, lunch: int, tick: int) -> str:
    """Why a plan's eat block was refused, in clock times."""
    return fill(d.w.LUNCH_ERROR, start=d.clock(start, tick), until=d.clock(until, tick),
                lunch=d.clock(lunch, tick), end=d.clock(lunch + LUNCH_TICKS, tick))  # fmt: skip


def fit_lunch(plan: list[PlanItem], start: int, lunch: int,
              wait: str = human_en.WAIT_LUNCH) -> list[PlanItem]:  # fmt: skip
    """The plan's eat block moved onto lunch: lunch is cut out of whatever block covered it, and
    the time the eat block left goes to the block after. Real replies put lunch an hour early or
    late, and asking again did not fix it (2026-10-08 preflight). `wait` is the text of a wait
    for lunch when nothing comes before it."""
    end = lunch + LUNCH_TICKS
    eat = next((item for item in plan if item.kind == "eat"), None)
    if eat is None or start >= end:
        return plan
    noon = max(lunch, start)
    out: list[PlanItem] = []
    begin = start
    for item in plan:
        until, begin_was = item.until, begin
        begin = until
        if item is eat:
            continue
        if until <= noon or begin_was >= end:  # clear of lunch
            out.append(item)
        else:  # covers part of lunch: keep what lies before and after it
            if begin_was < noon:
                out.append(item.model_copy(update={"until": noon}))
            if until > end:
                out.append(item.model_copy(update={"until": until}))
    out.append(eat.model_copy(update={"until": end}))
    out.sort(key=lambda item: (item.until, item.kind != "eat"))
    at = next(n for n, item in enumerate(out) if item.kind == "eat" and item.until == end)
    if at == 0 and start < noon:  # nothing planned before lunch: wait for it
        out.insert(0, PlanItem(kind="rest", until=noon, text=wait))
    elif at > 0 and out[at - 1].until < noon:  # the block before runs on to lunch
        out[at - 1] = out[at - 1].model_copy(update={"until": noon})
    fitted: list[PlanItem] = []
    for item in out:  # a block starts where the one before ends; empty ones go
        if fitted and item.until <= fitted[-1].until:
            continue
        if fitted and fitted[-1].kind == "eat" and fitted[-1].until == end and item.until < end:
            continue
        fitted.append(item)
    return fitted
