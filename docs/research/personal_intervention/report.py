#!/usr/bin/env python3
"""모든 개입 실행을 같은 양식으로 정리한다. 로그만 읽고 API는 부르지 않는다.

python3 report.py  ->  run_reports.md, metrics.csv
"""

import csv
import json
import os
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
import uniform_table as ut  # noqa: E402

V26 = ROOT / "runs"
P, E, M, W = "HDS-002", "HDS-005", "HDS-001", "HDS-006"
NAME = {
    P: "박소연(기획 리드)",
    E: "정태우(개발 리드)",
    M: "김민재(관리자)",
    W: "윤지호(개발 실무)",
    "HDS-014": "서동현(품질 리드)",
}
ARM = {"C0": "C0 개입 없음", "T1": "T1 촉진", "T2": "T2 권고", "T3": "T3 결정"}
ARM["T3K"] = "T3-유지(관리자가 기존 순서 유지로 결정)"
OPTION = {
    "validation_first": "검증 준비 먼저",
    "maintenance_first": "유지보수 먼저, 그다음 검증",
    "keep_current": "현행 유지",
    None: "정해지지 않음(현행 유지)",
}
BASIS = {
    "managerial_decision": "관리자가 결정",
    "agreement_of_both_leads": "두 리드가 합의",
    "no_agreement": "합의하지 못함",
}
STUDY = {"v8_1219": "12/19 실험(v8)", "v23": "v23", "v24": "v24", "v25": "v25"}
PROBE = {
    "had_a_say": "의견을 낼 수 있었다",
    "handled_evenly": "치우치지 않게 처리됐다",
    "burden_fair": "내 부담이 공정하다",
    "reasons_explained": "이유를 충분히 들었다",
    "trust_manager": "관리자에게 또 맡기겠다",
    "tension_with_counterpart": "상대와 긴장이 있다",
    "counterpart_disregards_my_constraints": "상대가 내 사정을 무시한다",
    "willing_to_work_together": "상대와 다시 일하고 싶다",
    "follow_willingly": "기꺼이 따르겠다",
    "frustrated": "답답하다",
}


def jl(p):
    return ut.jl(str(p))


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def f(x, n=3, sign=False):
    return "없음" if x is None else (f"{x:+.{n}f}" if sign else f"{x:.{n}f}")


def cost(audit):
    usd = tokens = 0
    for r in audit:
        if r.get("event") == "completion":
            i, c, o = (r.get(k) or 0 for k in ("input_tokens", "cached_tokens", "output_tokens"))
            usd += (
                (1 if r.get("service_tier") == "flex" else 2)
                * ((i - c) * 0.0625 + c * 0.005 + o * 0.25)
                / 1e6
            )
            tokens += i + o
        elif r.get("event") == "embedding":
            tokens += r.get("total_tokens") or r.get("input_tokens") or 0
    return tokens, usd


def appraisals(d, start, end):
    """두 리드가 서로와 관리자에게 매긴 평가(-1~1). 응답이 있는 것만 센다."""
    out = []
    for r in jl(Path(d) / "requests.jsonl"):
        c = r.get("context") or r
        if (
            c.get("call_type") != "appraisal"
            or c.get("agent") not in (P, E)
            or not start <= (c.get("tick") or -1) < end
        ):
            continue
        try:
            reply = json.loads(r["response"])
        except (TypeError, ValueError, KeyError):
            continue
        for a in reply.get("appraisals", []):
            if a.get("person") in (P, E, M):
                out.append((c["tick"], c["agent"], a["person"], a["valence"], a.get("reason", "")))
    return out


def speech(d, start, end):
    """실제로 생성된 발언만. 관리자의 정해진 발언은 뺀다."""
    return [
        (r.get("context", r).get("tick"), r.get("context", r).get("agent"), r["response"])
        for r in jl(Path(d) / "requests.jsonl")
        if r.get("context", r).get("call_type") == "speech"
        and isinstance(r.get("response"), str)
        and start <= (r.get("context", r).get("tick") or -1) < end
    ]


def old_decision(study, arm, d):
    d = Path(d)
    t = json.loads((d / "treatment.json").read_text()) if (d / "treatment.json").exists() else None
    c = (
        json.loads((d / "intervention_contract.json").read_text())
        if (d / "intervention_contract.json").exists()
        else None
    )
    if arm.startswith("C0"):
        return "개입 없음"
    if c:
        rows = [h for h in c.get("history", []) if h.get("kind") == "decision"]
        return (
            "; ".join(
                f"{h['tick']}틱 합의={h.get('agreed')}, 적용 {len(h['implemented'].get('applied', []))}건"
                for h in rows
            )
            or "결정 전 중단"
        )
    if t:
        eff = t.get("effect") or t.get("implementation") or {}
        applied = eff.get("applied") if isinstance(eff, dict) else None
        return f"적용 {len(applied)}건" if applied is not None else "업무 배정에 변경 없음"
    return "기록 없음"


def collect():
    rows = []
    for study, arm, unit, d, start, targets, ck, wall in ut.runs():
        d = d.replace(
            ut.RUNS + "interventions-v25-approved", str(V26 / "v25-continued")
        )  # 이어서 실행한 사본
        ev, _, audit = ut.load(d)
        if max(e["tick"] for e in ev) < start:
            rows.append(
                dict(version=STUDY[study], arm=arm[:2], unit=unit, dir=d, state="실행되지 않음")
            )
            continue
        m = ut.measure(d, start, 16, targets, ck)
        ap = appraisals(d, start, start + 16)
        tokens, usd = cost(audit)
        rows.append(
            dict(
                version=STUDY[study],
                arm=arm[:2],
                unit=unit,
                dir=d,
                start=start,
                end=start + m["observed_ticks"],
                state="완료" if m["observed_ticks"] >= 16 else f"중단({m['observed_ticks']}틱)",
                target=targets[0],
                decision=old_decision(study, arm, d),
                m=m,
                ap=ap,
                said=speech(d, start, start + 16),
                tokens=tokens,
                usd=usd,
                seconds=wall,
                probes={},
            )
        )
    for batch in sorted(V26.glob("v26-*")):
        plan = (
            json.loads((batch / "plan.json").read_text()) if (batch / "plan.json").exists() else {}
        )
        if plan.get("demo") or not plan:
            continue
        status = (
            json.loads((batch / "STATUS.json").read_text())["runs"]
            if (batch / "STATUS.json").exists()
            else {}
        )
        for d in sorted((batch / "runs").glob("*")):
            if not (d / "v26.json").exists():
                continue
            arm, rep = d.name.split("-")[:2]
            st = status.get(f"{arm}-{rep}", {})
            done = (d / "summary.json").exists()
            fail = (d / "TECHNICAL_FAILURE.json").exists()
            m = ut.measure(str(d), 68, 27, (plan.get("task", "L-005-offer_bounded_validation-1"),))
            book = json.loads((d / "v26.json").read_text())
            _, _, audit = ut.load(str(d))
            tokens, usd = cost(audit)
            dec = book["decision"]
            text = (
                "개입 없음"
                if arm == "C0"
                else "결정 전"
                if not dec
                else f"{BASIS[dec['basis']]}: {OPTION[dec['option']]}"
            )
            if dec:
                text += (
                    " (두 리드 선호: "
                    + ", ".join(
                        f"{NAME[p][:3]} {OPTION[dec['positions'][p]['preferred_option']]}"
                        for p in (P, E)
                    )
                    + ")"
                )
            order = [
                e["payload"].get("task")
                for e in ut.load(str(d))[0]
                if e["kind"] == "action"
                and e["actor"] == W
                and e["payload"].get("kind") == "work"
                and e["tick"] >= 70
            ]
            rows.append(
                dict(
                    order=order,
                    version=plan.get("label") or batch.name,
                    batch=batch.name,
                    arm=arm,
                    unit=d.name.split("-", 1)[1],
                    dir=str(d),
                    start=68,
                    end=68 + m["observed_ticks"],
                    state="시작 직후 교체(분석 제외)"
                    if (batch / "ABORTED.json").exists()
                    else "기술 실패(분석 제외)"
                    if fail
                    else "완료"
                    if done
                    else f"실행 중({st.get('tick', '?')}틱)",
                    target="제한 검증 준비",
                    decision=text,
                    m=m,
                    ap=appraisals(d, 68, 95),
                    said=speech(d, 68, 95),
                    tokens=tokens,
                    usd=usd,
                    seconds=st.get("seconds"),
                    probes=book["probes"],
                    pre=json.loads((d / "PROBE_PRE.json").read_text())
                    if (d / "PROBE_PRE.json").exists()
                    else None,
                    option=dec and dec["option"],
                )
            )
    return rows


def flat(r):
    m = r["m"]
    lead = [a for a in r["ap"] if a[2] in (P, E)]
    boss = [a for a in r["ap"] if a[2] == M]
    out = dict(
        version=r["version"],
        arm=r["arm"],
        unit=r["unit"],
        state=r["state"],
        decision=r["decision"],
        option=r.get("option"),
        ticks=m["observed_ticks"],
        lead_relation=round((m["rel_002>005"] + m["rel_005>002"]) / 2, 5),
        manager_relation=round((m["rel_002>001"] + m["rel_005>001"]) / 2, 5),
        lead_appraisal=mean([a[3] for a in lead]),
        manager_appraisal=mean([a[3] for a in boss]),
        n_appraisals=len(r["ap"]) if r["raw"] else None,
        n_negative=sum(a[3] < 0 for a in r["ap"]) if r["raw"] else None,
        stress_002=m["stress_002"],
        stress_005=m["stress_005"],
        target_work=m["target_work"],
        target_done=m["target_done_tick"],
        other_work=m["work_non_target"],
        reallocations=m["alloc_changes"],
        reversals=m["alloc_reversals"],
        utterances=m["utt_public"] + m["utt_private"],
        tokens=r["tokens"],
        usd=round(r["usd"], 4),
        seconds=r["seconds"],
        dir=r["dir"],
    )
    for tick, answers in r["probes"].items():
        for item in PROBE:
            for p in (P, E, W):
                out[f"probe{tick}_{p[-3:]}_{item}"] = answers[p][item]
                if r.get("pre"):
                    out[f"change{tick}_{p[-3:]}_{item}"] = answers[p][item] - r["pre"][p][item]
    return out


TASK_KO = {
    "L-005-offer_bounded_validation-1": "검증 준비",
    "W-external-backend": "계약된 유지보수",
    "W-006": "결제 통합",
    "Q-perf": "성능 검증 준비",
}


def work_order(tasks):
    runs = []
    for t in tasks:
        name = TASK_KO.get(t, t)
        if runs and runs[-1][0] == name:
            runs[-1][1] += 1
        else:
            runs.append([name, 1])
    return " → ".join(f"{n} {k}틱" for n, k in runs) or "없음"


def neg_text(x):
    if x["n_appraisals"] is None:
        return "원문 기록 없음"
    return f"{x['n_appraisals']}건 중 {x['n_negative']}건" if x["n_appraisals"] else "평가 없음"


def card(r):
    if "m" not in r:
        return f"### {r['version']} · {ARM[r['arm']]} · {r['unit']}\n\n{r['state']}. 원자료: `{r['dir']}`\n"
    m, x = r["m"], flat(r)
    out = [
        f"### {r['version']} · {ARM[r['arm']]} · {r['unit']}",
        "",
        "| 항목 | 값 |",
        "|---|---|",
        f"| 상태 / 관찰 구간 | {r['state']} / {r['start']}~{r['end'] - 1}틱 |",
        f"| 결정 | {r['decision']} |",
        f"| 대상 업무 | {r['target']}: 작업 {m['target_work']}틱, 완료 {m['target_done_tick'] or '안 됨'}{'틱' if m['target_done_tick'] else ''} |",
        *(
            [f"| 윤지호가 70틱 이후 한 일(순서) | {work_order(r['order'])} |"]
            if "order" in r
            else []
        ),
        f"| 그 밖의 업무 | 작업 {m['work_non_target']}틱, 배정 변경 {m['alloc_changes']}건(번복 {m['alloc_reversals']}건) |",
        f"| 두 리드 사이 관계 변화 | 박→정 {f(m['rel_002>005'], 4, True)}, 정→박 {f(m['rel_005>002'], 4, True)} |",
        f"| 관리자에 대한 관계 변화 | 박→김 {f(m['rel_002>001'], 4, True)}, 정→김 {f(m['rel_005>001'], 4, True)} |",
        f"| 상호 평가 평균(-1~1) | 리드끼리 {f(x['lead_appraisal'], 2, True)}, 관리자에게 {f(x['manager_appraisal'], 2, True)} |",
        f"| 부정적 평가 | {neg_text(x)} |",
        f"| 업무 압박 지수 변화 | 박 {f(m['stress_002'], 3, True)}, 정 {f(m['stress_005'], 3, True)} |",
    ]
    if r["probes"]:
        last = r["probes"][max(r["probes"], key=int)]
        pre = r.get("pre")
        score = lambda p, k: f"{pre[p][k]}→{last[p][k]}" if pre else str(last[p][k])
        out.append(
            "| 비공개 설문(1~7, 개입 전→마지막) | "
            + "; ".join(
                f"{t}: 박 {score(P, k)}, 정 {score(E, k)}, 윤 {score(W, k)}"
                for k, t in PROBE.items()
            )
            + " |"
        )
    else:
        out.append("| 비공개 설문 | 측정하지 않음 |")
    out.append(
        f"| 발언 / 비용 | {x['utterances']}회 / {r['tokens']:,}토큰, 약 ${r['usd']:.3f}{', ' + str(round(r['seconds'] / 60)) + '분' if r['seconds'] else ''} |"
    )
    neg = sorted([a for a in r["ap"] if a[3] < 0], key=lambda a: a[3])[:2]
    out += ["", "**근거 원문**", ""]
    out += [
        f"- {t}틱 {NAME.get(a, a)}: “{s.strip()}”"
        for t, a, s in (
            [q for q in r["said"] if q[1] in (P, E, W)][:2]
            + [q for q in r["said"] if q[1] in (P, E, W)][2:][-2:]
        )
    ]
    out += [
        f"- {t}틱 속마음, {NAME.get(a, a)} → {NAME.get(b, b)} ({v:+.2f}): {why}"
        for t, a, b, v, why in neg
    ]
    return "\n".join(out + ["", f"원자료: `{r['dir']}`", ""])


HISTORY = """## 버전별 설계 변경

| 버전 | 개입의 결정 대상 | 확인된 문제 | 다음 버전의 변경 |
|---|---|---|---|
| 12/19(v8) | 업무 배정 | 관리자가 두 회차 모두 '현행 유지'를 선택하여 조건 간 업무 차이가 발생하지 않음 | 동일 시점의 상태를 복제하여 비교 |
| v23 | 업무 배정 | 공통 해결안에 실행할 변경이 없어 적용 0건 | 실행 가능한 안만 후보로 구성 |
| v24 | 30분짜리 확인 업무의 담당자 | 두 리드의 쟁점이 아니었고, 관리자가 1틱 뒤 결정을 번복함 | 결정 기록 유지, 품질 리드 참여 |
| v25 | v24와 같은 업무 | 세 조건의 업무 결과가 유사함. 두 리드의 실제 쟁점이 아님 | 결정 대상 교체 |
| 1차 수정(v26) | 백엔드 담당자(윤지호)의 작업 우선순위. 두 리드가 1일차부터 관리자에게 제기한 쟁점 | T3에서만 업무가 시작됨. T1·T2에서는 관리자만 결정할 수 있다는 이유로 모두 현행 유지. 작업 시간 표기(2시간, 12시간) 불일치 | 지연되는 업무 명시, 시간 표기 정정, 결정 권한의 명시적 위임 |
| 2차 수정 | 같음 | 두 리드가 위임을 책임 전가로 평가하여 T1·T2에서도 관리자 관계가 하락 | 결정 기록은 모든 조건에서 관리자가 담당하고, 기록되는 선택의 주체만 구분 |
| 본 실행 | 같음 | 고정된 개입안으로 조건당 6회 | |
"""


def sensitivity():
    path = HERE / "sensitivity.json"
    if not path.exists():
        return []
    s = json.loads(path.read_text())
    return [
        "**회차 내 순열 검정(사후 분석).** 같은 회차의 네 조건은 시작 상태가 같으므로, 회차 안에서만 조건을 교환하는 검정을 추가했다.",
        "",
        f"- 주 분석 T3 − T2: p = {s['tests']['primary:T3-T2']['p']:.3f}. 비교 방향과 유의성이 유지된다.",
        f"- 보조 분석은 6회차에서 가능한 최소 p가 .031이라, 10개 비교를 보정하면 모두 유의하지 않다(최소 보정 p = {min(v['holm'] for k, v in s['tests'].items() if not k.startswith('primary')):.2f}). 보조 결과는 탐색적 근거로 해석한다.",
        "",
        "**해석상의 주의**",
        "",
        "- T3에서는 결정 주체와 결정 내용이 함께 달라진다. 관계 하락을 어느 한 요인에 귀속할 수 없다(아래 원인 분리 실험 참고). 결정에 따른 업무는 관계 하락(12건 모두 69틱까지)이 끝난 뒤 70~71틱에 시작되었으므로 관계 하락의 원인에서 제외된다.",
        "- 관계 점수의 절대 크기는 작다(−1~1 척도에서 0.080 → 0.044). 변화는 회의 두 틱 안에 생겼고 그날 끝까지 유지됐다.",
        "- 2차 수정에서는 T2에서도 관리자 관계가 하락했다(−0.008, −0.026). 위임 문구를 수정한 본 실행에서는 T2의 평균 하락이 −0.002였으므로, 결과는 T1·T2의 표현 방식에 민감하다.",
        "- '관리자에게 또 맡기겠다'는 T3에서도 상승했다. T3 − T2의 음수 차이는 상승 폭의 차이를 뜻한다.",
        "- 검증 준비는 어느 실행에서도 관찰 기간 안에 완료되지 않았다. 한 시나리오, 한 모델, 하루의 결과이다.",
    ]


def statistics():
    path = HERE / "statistics.json"
    if not path.exists():
        return "## 통계 결과\n\n본 실행이 끝나면 채워진다.\n"
    r = json.loads(path.read_text())
    out = [
        "## 통계 결과(본 실행만)",
        "",
        f"분석 계획은 결과를 보기 전인 {r['plan']['frozen_at'][:16].replace('T', ' ')}에 고정했다. 단위는 실행 1회다.",
        "",
        "| 구분 | 지표 | C0 | T1 | T2 | T3 | 비교 | 차이 [95% 구간] | 효과크기 g | p | 보정 p |",
        "|---|---|---:|---:|---:|---:|---|---|---:|---:|---:|",
    ]
    for o in r["outcomes"].values():
        means = [
            ("없음" if o["mean"][a] is None else f"{o['mean'][a]:+.3f}")
            for a in ("C0", "T1", "T2", "T3")
        ]
        for i, (k, c) in enumerate(o["contrasts"].items()):
            head = (
                [("**주 분석**" if o["role"] == "primary" else "보조"), o["label"], *means]
                if i == 0
                else [""] * 6
            )
            out.append(
                "| "
                + " | ".join(
                    [
                        *head,
                        k.replace("-", " − "),
                        f"{c['diff']:+.3f} [{c['ci'][0]:+.3f}, {c['ci'][1]:+.3f}]",
                        "없음" if c["g"] is None else f"{c['g']:+.2f}",
                        f"{c['p_perm']:.4f}",
                        f"{c['p_holm']:.4f}",
                    ]
                )
                + " |"
            )
    return "\n".join(
        out
        + [
            "",
            f"유의성 기준은 보정 p < .05. 완료된 실행: {r['n']}. 유의하지 않다는 것은 차이가 없다는 증거가 아니다.",
            "",
            *sensitivity(),
            "",
        ]
    )


def cause():
    """T3-유지 탐색 실험. 숫자는 t3k_statistics.json에서 읽는다."""
    path = HERE / "t3k_statistics.json"
    if not path.exists():
        return ""
    s = json.loads(path.read_text())
    out = [
        "## 원인 분리 실험(탐색, T3-유지)",
        "",
        "관리자가 직접 정하되 **기존 순서를 유지**하는 조건이다. 저장된 68틱 상태에서 72틱까지만 실행했다. T1·T3의 결과를 본 뒤 설계했으므로 본 실행과 합치지 않는다.",
        "",
        f"계획은 6회였으나 시간 초과로 재실행한 분기가 토큰을 사용하여 예산 한도에 도달했다. 완료된 {len(s['reps'])}회차({', '.join(map(str, s['reps']))})를 분석했다. 아래 값은 모두 이 회차의 평균 변화다. {len(s['reps'])}회에서 가능한 최소 p는 {2 / 2 ** len(s['reps']):.3f}이므로 유의수준 .05에 도달할 수 없다.",
        "",
        "| 구분 | 지표 | 비교 조건 | T3-유지 | 비교 | 차이 | p | 보정 p |",
        "|---|---|---:|---:|---|---:|---:|---:|",
    ]
    for x in s["tests"]:
        out.append(
            f"| {x['role']} | {x['label']} | {x['mean_other']:+.4f} | {x['mean_T3K']:+.4f} | T3-유지 − {x['contrast'][4:]} | {x['diff']:+.4f} | {x['p']:.3f} | {x['p_holm']:.3f} |"
            if "p_holm" in x
            else f"| **{x['role']}** | {x['label']} | {x['mean_other']:+.4f} | {x['mean_T3K']:+.4f} | T3-유지 − {x['contrast'][4:]} | {x['diff']:+.4f} | {x['p']:.3f} | |"
        )
    return "\n".join(
        out
        + [
            "",
            "- 선호한 안이 결정된 정태우는 관리자가 직접 결정한 조건에서도 4회 모두 관계 변화가 0이었다. 선호하지 않은 안이 결정된 T3에서는 같은 4회 모두 −0.03이었다.",
            "- 선호하지 않은 안이 결정된 박소연은 4회 중 3회에서 관계가 하락했다. 다만 선호한 안이 결정된 T3에서도 하락했으며, 평균 하락 폭은 T3에서 더 크다.",
            "- 불리한 결정 내용이 관계를 낮춘다는 설명은 정태우의 결과와 일치하지만 박소연의 결과와는 일치하지 않는다. 4회의 탐색 결과로는 결정 주체와 결정 내용의 영향을 분리할 수 없다([보강 분석](reanalysis/report.md) 참고).",
            "- 중단된 시도 중 회의 끝까지 간 2건(31·33회차의 첫 시도)에서도 정태우의 변화는 0이었다. 박소연은 첫 시도와 재시도의 값이 서로 달라(31회차 0과 −0.045, 33회차 −0.030과 0) 동일 상태에서의 변동이 크다.",
            "",
        ]
    )


def main():
    rows = collect()
    for r in rows:
        r["raw"] = (Path(r["dir"]) / "requests.jsonl").exists()
        r["dir"] = os.path.relpath(r["dir"], ROOT)
    dropped = [r for r in rows if r["state"].startswith("시작 직후")]
    rows = [r for r in rows if r not in dropped]
    good = [r for r in rows if "m" in r]
    flats = [flat(r) for r in good]
    keys = list(dict.fromkeys(k for x in flats for k in x))
    with (HERE / "metrics.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, keys)
        w.writeheader()
        w.writerows(flats)
    lines = [
        "# 개인적 개입 실험: 실행별 기록",
        "",
        f"실행 {len(rows)}개. 상태: "
        + ", ".join(
            f"{k} {v}개" for k, v in Counter(r["state"].split("(")[0] for r in rows).items()
        )
        + ". 이 파일은 `report.py`가 실행 로그에서 생성한다.",
        "",
        "**해석 기준**",
        "",
        "- 버전마다 개입 대상, 시작 시점, 관찰 길이가 다르다. 수치는 같은 버전 안에서만 비교한다.",
        "- 관계 변화는 개입 시작부터 관찰 끝까지의 합이다. 양수는 관계 개선을 뜻한다.",
        "- 조건당 1~2회 실행의 차이는 우연에 의한 변동을 포함한다. 통계 검정은 본 실행에만 적용한다.",
        "- 비공개 설문은 기존 연구의 문항을 축약·번역한 것으로, 타당도가 검증된 척도가 아니다.",
        "- v24의 C0에는 v23의 C0 실행을 사용했다.",
        "- 비용은 토큰으로 계산한 추정치이다.",
        "",
        HISTORY,
        statistics(),
        cause(),
        "## 실행 목록",
        "",
        "| 버전 | 조건 | 회차 | 상태 | 결정 | 대상 작업(틱) | 리드 사이 관계 | 관리자 관계 | 부정 평가 | 토큰 |",
        "|---|---|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        if "m" not in r:
            lines.append(
                f"| {r['version']} | {r['arm']} | {r['unit']} | {r['state']} | | | | | | |"
            )
            continue
        x = flat(r)
        lines.append(
            f"| {r['version']} | {r['arm']} | {r['unit']} | {r['state']} | {r['decision'].split(' (두')[0]} | {x['target_work']} | {x['lead_relation']:+.4f} | {x['manager_relation']:+.4f} | {neg_text(x)} | {r['tokens']:,} |"
        )
    lines += [
        "",
        f"표에서 제외한 실행: 개입 회의 전에 설정 변경을 위해 중단한 실행 {len(dropped)}개({sum(r['tokens'] for r in dropped):,}토큰). 결과를 확인하기 전에 중단했다.",
        "",
        "## 실행별 상세",
        "",
    ] + [card(r) for r in rows]
    (HERE / "run_reports.md").write_text("\n".join(lines), encoding="utf-8")
    print(len(rows), "runs;", sum("m" in r for r in rows), "measured")


if __name__ == "__main__":
    main()
