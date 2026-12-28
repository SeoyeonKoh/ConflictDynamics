# ruff: noqa: E501
"""Version-by-version line charts and the v24 day-planner figures.

Run with: .venv/bin/python docs/research/baseline/report/scripts/make_progress_schedule.py
Reads data/runs.csv and runs/*/events.jsonl (read-only); writes data/version_progress.csv and figures/fig10-12.
"""

import csv
import json
import statistics as st

import matplotlib.pyplot as plt
from make_figures import INK, INK2, OUT, ROOT, D
from matplotlib.patches import Rectangle

BLUE, GRAY = "#900020", "#bfbfbf"  # accent palette of these three figures

rows = [
    r
    for r in csv.DictReader(open(D / "runs.csv"))
    if r["real_llm"] == "True"
    and r["run_type"] == "baseline"
    and r["status"] == "completed"
    and r["version"] != "v8-intervention"
]
rows.sort(key=lambda r: int(r["order"]))
V = list(dict.fromkeys(r["version"] for r in rows))


def followup_start(r):
    """Tick when both teams had begun the follow-up package (the later of the two)."""
    first = {}
    for line in open(ROOT / "runs" / r["run"] / "events.jsonl"):
        if "accepted_activity" in line and "-rework" in line:
            e = json.loads(line)
            p = e["payload"]
            if p.get("activity") == "work" and p["task"] in ("X-plan-rework", "X-eng-rework"):
                first.setdefault(p["task"], e["tick"])
    return max(first.values()) if len(first) == 2 else None


def f(r, k):
    return float(r[k]) if r[k] else None


def review(r):
    a, b = f(r, "first_review_plan"), f(r, "first_review_eng")
    return max(a, b) if a is not None and b is not None else None


def defer(r):
    n = f(r, "local_choices")
    return 100 * f(r, "local_choices_defer") / n if n else None


# title, value, unit, shown as improved
M = [
    ("일하는 시간의 비율 (%)", lambda r: 100 * f(r, "work_share"), "%", True),
    ("실행이 거부된 행동 (회)", lambda r: f(r, "engine_refused_actions"), "", True),
    ("도착한 업무 수 (건)", lambda r: f(r, "tasks_total"), "", True),
    ("종료 시 평균 스트레스 (업무 압박)", lambda r: f(r, "stress_mean_end"), "", True),
    ("두 팀이 모두 첫 검토를 요청한 틱", review, "", True),
    ("“증거를 기다린다”를 고른 비율 (%)", defer, "%", True),
    ("두 팀이 모두 후속 업무를 시작한 틱", followup_start, "", True),
    ("업무 완료율 (%) · 뚜렷한 개선 없음", lambda r: f(r, "completion_pct_excl_prior"), "%", False),
]

table = []
fig, axes = plt.subplots(2, 4, figsize=(18, 8.6))
for ax, (title, fn, unit, good) in zip(axes.flat, M, strict=True):
    xs, ys = [], []
    for i, v in enumerate(V):
        vals = [fn(r) for r in rows if r["version"] == v]
        vals = [x for x in vals if x is not None]
        if vals:
            xs.append(i)
            ys.append(st.mean(vals))
            ax.scatter([i] * len(vals), vals, s=16, color=GRAY, zorder=2)
            table.append([title, v, len(vals), round(ys[-1], 3)])
    c = BLUE if good else INK2
    ax.plot(xs, ys, color=c, lw=2, marker="o", ms=6, mec="white", zorder=3)
    spots = {0: (14, -17) if ys[1] > ys[0] else (0, 9) if ys[1] == ys[0] else (20, 4)}
    spots[-1] = (0, -20) if ys[-2] > ys[-1] * 1.05 and ys[-1] > 0.15 * max(ys) else (4, 12)
    for j in (0, -1):
        ax.annotate(
            f"{ys[j]:.2f}" if "스트레스" in title else f"{ys[j]:.0f}{unit}",
            (xs[j], ys[j]),
            spots[j],
            textcoords="offset points",
            ha="center",
            fontsize=13,
            fontweight="bold",
        )
    ax.set_title(
        title, loc="left", fontsize=13, fontweight="bold", color=INK if good else INK2, pad=10
    )
    ax.set_xticks(range(len(V)), [v[1:] for v in V], fontsize=9.5)
    ax.set_xlim(-0.8, len(V) - 0.2)
    lo, hi = ax.get_ylim()
    ax.set_ylim(0, hi * 1.12)
    ax.grid(axis="x", visible=False)
    if xs[0] > 0:
        ax.text(
            (xs[0] - 1.2) / 2,
            hi * 0.5,
            "측정 대상이\n아직 없음",
            ha="center",
            va="center",
            fontsize=11,
            color=INK2,
        )
fig.text(
    0.03,
    0.965,
    "버전을 거치며 실험 환경이 어떻게 달라졌나",
    fontsize=20,
    fontweight="bold",
    va="top",
)
fig.text(
    0.03,
    0.02,
    "가로축: 버전(v). 선은 버전별 평균, 회색 점은 실행 1회. 끝까지 완료된 베이스라인만 포함(v4·v6 없음, v20 이후는 진단·개입 실험이라 제외). 1틱 = 15분.\n"
    "버전마다 여러 조건을 함께 바꿨고 실행 횟수가 다르다(대부분 1회, v15는 12회). 실험 환경의 변화이며 갈등이 줄었다는 뜻이 아니다.",
    fontsize=11,
    color=INK2,
    va="bottom",
)
fig.subplots_adjust(top=0.85, bottom=0.14, left=0.04, right=0.985, hspace=0.38, wspace=0.2)
fig.savefig(OUT / "fig10_version_progress.png", dpi=150, facecolor="white")
plt.close(fig)
with open(D / "version_progress.csv", "w", newline="") as fh:
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(["metric", "version", "n_runs", "mean"])
    w.writerows(table)

LIGHT, PINK, PALE = "#f2f2f2", "#f3dce0", "#fbf1f2"


def clock(t):
    m = 9 * 60 + (t % 32) * 15
    return f"{m // 60}:{m % 60:02d}"


def planner(name, title, note, heads, cols, t0, t1, size, label, fs):
    """cols: per column a list of (start, end, text, fill, bold); rows are ticks t0..t1."""
    fig, ax = plt.subplots(figsize=size)
    n = t1 - t0
    ax.set_xlim(-0.32, len(cols))
    ax.set_ylim(n, -1.7)
    ax.axis("off")
    for i in range(n + 1):
        ax.plot([0, len(cols)], [i, i], color="#e8e8e8", lw=0.8, zorder=0)
        if i < n and label(t0 + i):
            ax.text(
                -0.03, i + 0.5, label(t0 + i), ha="right", va="center", fontsize=fs - 1, color=INK2
            )
    for c, (h, sub) in enumerate(heads):
        ax.text(c + 0.03, -1.15, h, fontsize=fs + 4, fontweight="bold", va="center", color=BLUE)
        ax.text(c + 0.03, -0.42, sub, fontsize=fs - 0.5, va="center", color=INK2)
        for a, b, text, fill, bold in cols[c]:
            dark = fill == BLUE
            ax.add_patch(
                Rectangle(
                    (c + 0.02, a - t0 + 0.06),
                    0.95,
                    b - a - 0.12,
                    facecolor=fill,
                    edgecolor="white" if dark else "#e3c9ce",
                    lw=0.8,
                )
            )
            ax.text(
                c + 0.045,
                (a + b) / 2 - t0,
                text,
                fontsize=fs,
                va="center",
                color="white" if dark else INK,
                fontweight="bold" if bold else "normal",
                linespacing=1.3,
            )
    fig.text(0.03, 0.975, title, fontsize=20, fontweight="bold", va="top")
    fig.text(0.03, 0.015, note, fontsize=fs, color=INK2, va="bottom")
    fig.subplots_adjust(top=0.93, bottom=0.075, left=0.02, right=0.985)
    fig.savefig(OUT / name, dpi=150, facecolor="white")
    plt.close(fig)


# Entries transcribed from the shared trajectory (ticks 0-59) and the C0 branch (60-75).
day1 = [
    (0, 4, "각자 맡은 업무", LIGHT, False),
    (4, 6, "준비 상황 회의 · 6명\n고객 요구와 실제 검증 범위가 다름을 확인", PINK, True),
    (6, 13, "[기획 리드] 고객 대응안 작성\n[개발 리드] 제한된 검증·지원안 작성", PALE, False),
    (13, 15, "두 팀 모두 검토 요청 → 승인", PINK, True),
    (15, 20, "각자 맡은 업무", LIGHT, False),
    (20, 21, "두 리드 대화: 이틀 지원과 담당자는 미정", PINK, True),
    (21, 22, "각자 맡은 업무", LIGHT, False),
    (
        22,
        24,
        "두 리드 회의 · 각 팀의 입장 선택\n기획 “조건부 수용안” / 개발 “기존 일정 보호”",
        BLUE,
        True,
    ),
    (24, 26, "관리자 주재 결정 회의 · 7명\n결제 업무와 이틀 지원 문제는 미해결", PINK, True),
    (26, 28, "팀별 내부 협의", PALE, False),
    (28, 32, "각자 맡은 업무 · 후속안 작성", LIGHT, False),
]
day2 = [
    (32, 34, "각자 맡은 업무", LIGHT, False),
    (34, 35, "관리자가 두 리드에게 옮길 업무를 물음", PINK, True),
    (35, 36, "두 리드 대화: 검증에 필요한 시간 확인", PINK, True),
    (36, 38, "진행 점검 회의 · 7명\n업무 배분은 그대로 유지", PINK, True),
    (
        38,
        44,
        "두 리드 회의 · 두 번째 선택\n기획 “조건부 수용안” / 개발 “증거를 기다린다”\n\n→ 개발 리드에게 정보 확인 업무 발생\n   (작업 2틱 분량, 기한 88틱)",
        BLUE,
        True,
    ),
    (44, 46, "팀별 내부 협의", PALE, False),
    (46, 48, "두 팀의 후속안 승인", PINK, True),
    (
        48,
        60,
        "각자 맡은 업무\n\n이틀 지원, 담당자, 결제 업무와의\n우선순위는 계속 미해결",
        LIGHT,
        False,
    ),
    (
        60,
        62,
        "60틱 · 여기서 네 갈래로 복제\n무개입(C0) / 촉진(T1) / 권고(T2) / 결정(T3)",
        BLUE,
        True,
    ),
    (62, 64, "각 조건에서 관찰", PALE, False),
]
day2 = [(a - 32, b - 32, *x) for a, b, *x in day2]
planner(
    "fig11_baseline_schedule.png",
    "최종 베이스라인의 이틀: 갈등이 풀리지 않은 채 60틱에 도달",
    "두 리드의 업무 갈등과 관련된 일정만 표시. 하루 32틱(9:00~17:00), 1틱 = 15분. 2일차의 9:00은 32틱. 출처: v22 실행 기록(0~59틱).",
    [("1일차", "0~31틱"), ("2일차", "32~63틱")],
    [day1, day2],
    0,
    32,
    (15, 15),
    lambda t: clock(t) if t % 2 == 0 else "",
    12,
)

W = "[개발] 정보 확인 업무"
C0 = [
    (60, 63, "평소대로 근무 · 회의 없음", LIGHT, False),
    (63, 64, "[개발] 팀원과 대화", LIGHT, False),
    (65, 67, W, PINK, True),
    (67, 70, "[개발] 기존 업무", LIGHT, False),
    (70, 71, W + " → 완료", BLUE, True),
    (71, 76, "[개발] 기존 업무", LIGHT, False),
]
start = (60, 61, "회의: 양쪽 입장 듣기 → 사실 확인", PALE, False)
T1 = [
    start,
    (61, 62, "“해결책을 정해 주지 않겠다”", PINK, True),
    (62, 63, "합의된 변경 없음", LIGHT, False),
    (63, 64, "[개발] 기존 업무", LIGHT, False),
    (65, 67, W, PINK, True),
    (
        67,
        76,
        "[개발] 기존 업무\n\n정보 확인은 1.94/2에서 멈춤\n→ 관찰 종료까지 미완료",
        LIGHT,
        False,
    ),
]
T2 = [
    start,
    (61, 62, "“A안을 권고한다. 거절·수정 가능”", PINK, True),
    (62, 63, "담당 변경 거절, 기한만 88→74틱", BLUE, True),
    (63, 64, W, PINK, True),
    (65, 66, W, PINK, True),
    (66, 67, W + " → 완료", BLUE, True),
    (67, 72, "[개발] 기존 업무 · 팀원과 대화", LIGHT, False),
    (72, 76, "[개발] 휴식", LIGHT, False),
]
T3 = [
    start,
    (61, 62, "“A안으로 결정한다. 따라야 한다”", PINK, True),
    (62, 63, "담당 QA로 변경, 기한 74틱 · QA 작업", BLUE, True),
    (63, 64, "관리자가 담당을 되돌림 · [개발] 작업", BLUE, True),
    (65, 66, W + " → 완료", BLUE, True),
    (66, 76, "[개발] 기존 업무", LIGHT, False),
]
gap = (64, 65, "출근 · 이동", "white", False)
planner(
    "fig12_intervention_schedule.png",
    "같은 60틱에서 갈라진 네 조건의 일정",
    "A안: 정보 확인 업무(2틱 분량)의 담당을 개발 리드에서 QA 리드로 바꾸고, 기한을 88틱에서 74틱으로 당긴다. T2와 T3의 A안은 같다.\n"
    "[개발] = 개발 리드. 60~63틱은 2일차 16:00~17:00, 64틱부터 3일차 9:00. 회의 칸의 관리자 말은 요약이다. 조건당 1회 실행. C0는 v23 실행을 재사용. 출처: v23·v24 실행 기록.",
    [
        ("C0 무개입", "관리자가 개입하지 않음"),
        ("T1 촉진", "정하는 사람: 당사자"),
        ("T2 권고", "관리자가 제안, 당사자가 결정"),
        ("T3 결정", "정하는 사람: 관리자"),
    ],
    [sorted([*c, gap]) for c in (C0, T1, T2, T3)],
    60,
    76,
    (19, 11.5),
    lambda t: f"{t}틱 {clock(t)}",
    12,
)
