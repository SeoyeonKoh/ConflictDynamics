# ruff: noqa: E501
"""Draft analysis figures, every value read from data/*.csv or the v24 PRIMARY.json files (read-only).

Run with: .venv/bin/python docs/research/final_report/scripts/make_figures.py
Set FIG_PALETTE=kubig to write the team template's colors to figures/kubig/ instead.
"""

import json
import os
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from analyze import D, base, load, main, num, shares

ROOT = D.parents[3]
OUT = D.parent / "figures"
BLUE, ORANGE, AQUA, GRAY = "#257de0", "#f47230", "#00b894", "#b5b5b5"
INK, INK2, GRID = "#191919", "#666666", "#e8e8e8"
if os.environ.get("FIG_PALETTE") == "kubig":  # colors read from the team deck
    OUT = OUT / "kubig"
    OUT.mkdir(exist_ok=True)
    BLUE, ORANGE, AQUA, GRAY = "#900020", "#c98a96", "#666666", "#bfbfbf"
TH = 0.570617
plt.rcParams.update(
    {
        "font.family": ["Apple SD Gothic Neo", "DejaVu Sans"],
        "axes.unicode_minus": False,
        "font.size": 11,
        "axes.edgecolor": GRID,
        "axes.labelcolor": INK2,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "text.color": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": GRID,
        "axes.axisbelow": True,
        "legend.frameon": False,
    }
)


def save(fig, name, title, note, top=0.84):
    fig.text(0.02, 0.965, title, fontsize=14, fontweight="bold", va="top")
    fig.text(0.02, 0.02, note, fontsize=9, color=INK2, va="bottom")
    fig.subplots_adjust(top=top, bottom=0.2, left=0.09, right=0.97)
    if name.startswith("fig9"):
        fig.subplots_adjust(left=0.2, bottom=0.27)
    fig.savefig(OUT / name, dpi=160, facecolor="white")
    plt.close(fig)


def dots(ax, rows, m, color=BLUE):
    vs = list(dict.fromkeys(r["version"] for r in rows))
    for i, v in enumerate(vs):
        ys = [num(r[m]) for r in rows if r["version"] == v and num(r[m]) is not None]
        off = [0] if len(ys) == 1 else [(-0.28 + 0.56 * k / (len(ys) - 1)) for k in range(len(ys))]
        ax.scatter(
            [i + o for o in off],
            sorted(ys),
            s=52,
            color=color,
            edgecolor="white",
            linewidth=1.2,
            zorder=3,
        )
    ax.set_xticks(range(len(vs)), [f"{v}\n(n={sum(r['version'] == v for r in rows)})" for v in vs])
    ax.grid(axis="x", visible=False)


def f1():
    fig, ax = plt.subplots(figsize=(10, 5))
    dots(ax, [r for r in base if r["version"] != "v8-intervention"], "stress_mean_end")
    ax.set_ylabel("72시간 종료 시 10명 평균 스트레스 (0–1)")
    ax.set_ylim(0, 0.6)
    save(
        fig,
        "fig1_stress_by_version.png",
        "상호 검토 업무를 넣은 v11부터 종료 스트레스가 대체로 높아졌다",
        "점 1개 = 완주한 독립 baseline 1회. 버전마다 여러 설정이 함께 바뀌어 특정 요인의 효과로 해석할 수 없음.",
    )


def f2():
    fig, ax = plt.subplots(figsize=(10, 5))
    dots(ax, [r for r in base if r["version"] != "v8-intervention"], "craft_max")
    ax.axhline(TH, color=INK2, lw=1.5, ls=(0, (6, 4)), zorder=1)
    ax.text(-0.4, TH + 0.008, "CRAFT 임계값 0.571", ha="left", color=INK2, fontsize=10)
    ax.set_ylabel("실행별 최대 CRAFT 점수")
    ax.set_ylim(0.4, 0.9)
    over, n = sum(num(r["craft_max"]) > TH for r in main), len(main)
    save(
        fig,
        "fig2_craft_vs_conflict.png",
        "CRAFT는 임계값을 자주 넘었지만 개입 기준을 충족한 갈등은 0건이었다",
        f"v7–v19 완주 {n}회 중 {over}회가 임계값 초과. 의미 검토의 개입 적격 판정은 0회(v7·v8은 최종 기준의 정식 판정 기록이 없음).\n"
        "공개 생성 발언만 동일한 방법으로 재채점. CRAFT는 영어 위키 대화에서 학습한 '이후 공격' 예측 모델임.",
    )


def f3():
    fig, ax = plt.subplots(figsize=(10, 5.2))
    g = defaultdict(lambda: [0, 0, 0])
    for r in main:
        for i, k in enumerate(("appraisals_pos", "appraisals_zero", "appraisals_neg")):
            g[r["version"]][i] += int(num(r[k]) or 0)
    vs = list(g)[::-1]
    left = [0.0] * len(vs)
    for i, (lab, c) in enumerate((("긍정", BLUE), ("중립(0)", "#dcdcdc"), ("부정", ORANGE))):
        w = [100 * g[v][i] / sum(g[v]) for v in vs]
        ax.barh(vs, w, left=left, color=c, height=0.6, edgecolor="white", linewidth=2, label=lab)
        left = [a + b for a, b in zip(left, w)]
    for y, v in enumerate(vs):
        ax.text(100.8, y, f"부정 {g[v][2]}/{sum(g[v])}", va="center", fontsize=9, color=INK2)
    ax.set_xlim(0, 113)
    ax.set_xticks(range(0, 101, 25), [f"{x}%" for x in range(0, 101, 25)])
    ax.grid(axis="y", visible=False)
    ax.legend(ncol=3, loc="lower left", bbox_to_anchor=(0, 1.0))
    save(
        fig,
        "fig3_appraisal_mix.png",
        "관계 평가는 거의 중립·긍정이었고, v18은 긍정으로 쏠렸다",
        "만남 뒤 상대에 대한 비공개 평가(valence) 부호의 비율. v18·v19는 평가 지침이 달라 이전 버전과 직접 비교할 수 없음.",
        top=0.82,
    )


def f4():
    fig, axs = plt.subplots(1, 3, figsize=(11, 4.6))
    f = [r for r in base if r["version"] == "v15"]
    for ax, (m, t) in zip(
        axs,
        (
            ("document_returns", "패키지 반려 (건)"),
            ("stress_mean_end", "종료 평균 스트레스"),
            ("craft_max", "최대 CRAFT"),
        ),
    ):
        for s, mk in (("1400", "o"), ("1401", "s"), ("1402", "^")):
            ys = [
                num(next(r[m] for r in f if r["condition"] == c and r["seed"] == s)) for c in "ABCD"
            ]
            j = {"1400": -0.13, "1401": 0, "1402": 0.13}[s]
            ax.scatter(
                [i + j for i in range(4)],
                ys,
                marker=mk,
                s=60,
                color=BLUE,
                edgecolor="white",
                linewidth=1.2,
                label=f"시드 {s}",
                zorder=3,
            )
        ax.set_xticks(range(4), ["A\n기존", "B\n구조", "C\n편향", "D\n둘 다"])
        ax.set_title(t, fontsize=11, loc="left", color=INK2)
        ax.grid(axis="x", visible=False)
        ax.margins(y=0.15)
    axs[0].set_yticks([0, 1, 2])
    axs[0].legend(fontsize=9, loc="upper right")
    save(
        fig,
        "fig4_v15_factorial.png",
        "v15 2×2: D의 스트레스는 모두 높았지만 관계 갈등 기준 충족은 0/12였다",
        "조건당 3회(시드 1400–1402). 반려와 CRAFT는 조건 간에 겹침. 사후에 발견한 차이이므로 효과로 단정할 수 없음.",
        top=0.8,
    )


def f5():
    fig, ax = plt.subplots(figsize=(10, 5))
    st = load("stress_timeline.csv")
    for v, c in (("v8", GRAY), ("v15", BLUE), ("v17", ORANGE)):
        ids = {r["run"] for r in main if r["version"] == v}
        by = defaultdict(list)
        for x in st:
            if x["run"] in ids:
                by[int(x["tick"])].append(num(x["mean_stress"]))
        k = [t for t in sorted(by) if len(by[t]) == len(ids)]
        y = [sum(by[t]) / len(by[t]) for t in k]
        ax.plot(k, y, color=c, lw=2)
        ax.text(k[-1] + 1, y[-1], f"{v} (n={len(ids)})", va="center")
    for d in (32, 64):
        ax.axvline(d, color=INK2, lw=0.8)
    for x, t in ((1, "1일차"), (33, "2일차"), (65, "3일차")):
        ax.text(x, 0.575, t, color=INK2, fontsize=10)
    ax.set_xlim(0, 107)
    ax.set_ylim(0, 0.6)
    ax.set_xticks([0, 32, 64, 95])
    ax.set_xlabel("틱 (1틱 = 15분)")
    ax.set_ylabel("10명 평균 스트레스")
    save(
        fig,
        "fig5_stress_trajectory.png",
        "스트레스는 업무가 도착하는 2–3일차에 쌓인다",
        "버전별 완주 실행 평균. 모든 실행이 값을 가진 틱만 표시.",
    )


def f6():
    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    arms = ["C0 무개입", "T1 촉진", "T2 권고", "T3 결정"]
    ev = {
        0: [(70, "70 완료")],
        1: [],
        2: [(62, "62 기한 88→74\n담당 유지"), (66, "66 완료")],
        3: [(62, "62 QA 이전"), (63, "63 관리자 철회\n→ 개발 리드"), (65, "65 완료")],
    }
    for i, a in enumerate(arms):
        y = 3 - i
        end = 70 if i == 0 else 66 if i == 2 else 65 if i == 3 else 72
        ax.plot([60, end], [y, y], color=GRAY if i == 0 else BLUE, lw=5, solid_capstyle="butt")
        if i == 3:
            ax.plot([62, 63], [y, y], color=ORANGE, lw=5, solid_capstyle="butt")
        if i == 1:
            ax.text(72.15, y, "72틱까지 미완료 (1.94/2)", va="center", fontsize=10)
        for t, lab in ev[i]:
            ax.scatter(
                [t], [y], s=80, color=INK if "완료" in lab else "white", edgecolor=INK, zorder=4
            )
            dy, ha = (0.2, "center")
            if i == 3 and t == 62:
                ha = "right"
            if i == 3 and t == 63:
                dy, ha = -0.55, "center"
            ax.text(t, y + dy, lab, ha=ha, fontsize=9.5, va="bottom")
    ax.set_yticks([3, 2, 1, 0], arms)
    ax.set_ylim(-0.8, 3.8)
    ax.set_xlim(59.5, 76)
    ax.set_xticks(range(60, 77, 2))
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("틱")
    save(
        fig,
        "fig6_v24_task_timeline.png",
        "v24: 같은 정보 확인 업무(2틱 분량)의 처리 경로",
        "색이 다른 구간 = QA 담당. 조건별 1회 실행. C0는 v23에서 재사용한 과거 궤적이며 동시에 돌린 대조군이 아님.",
        top=0.88,
    )


def f7():
    p = ROOT / "runs/actionable-interventions-v24-final-20261227/branches"
    rel = [
        x
        for x in load("relation_changes.csv")
        if x["version"] == "v24"
        and x["run"].endswith(("/T1", "/T2", "/T3"))
        and 60 <= int(x["tick"]) < 72
    ]
    arms = ["C0", "T1", "T2", "T3"]
    mut = [json.loads((p / a / "PRIMARY.json").read_text())["relation_mean_change"] for a in arms]
    man = [0.0] + [
        sum(
            num(x["delta"])
            for x in rel
            if x["run"].endswith("/" + a)
            and x["target"] == "HDS-001"
            and x["source"] in ("HDS-002", "HDS-005")
        )
        / 2
        for a in arms[1:]
    ]
    fig, ax = plt.subplots(figsize=(9, 4.8))
    for off, vals, c, lab in (
        (-0.17, mut, BLUE, "기획 리드 ↔ 개발 리드"),
        (0.17, man, ORANGE, "두 리드 → 관리자"),
    ):
        xs = [i + off for i in range(4)]
        ax.bar(xs, vals, width=0.3, color=c, label=lab)
        for x, v in zip(xs, vals):
            ax.text(
                x,
                v + (0.0015 if v >= 0 else -0.0015),
                f"{v:+.4f}" if v else "0",
                ha="center",
                va="bottom" if v >= 0 else "top",
                fontsize=9,
            )
    ax.axhline(0, color=INK2, lw=1)
    ax.set_xticks(range(4), ["C0 무개입", "T1 촉진", "T2 권고", "T3 결정"])
    ax.set_ylabel("관계값 변화 (12틱, 방향별 평균)")
    ax.set_ylim(-0.062, 0.045)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="lower left")
    save(
        fig,
        "fig7_v24_relations.png",
        "v24 T3: 두 리드 사이는 좋아지고 관리자에 대한 평가는 나빠졌다",
        "조건별 1회. 변화는 모두 61틱 회의 직후 1회 평가에서 발생. C0는 회의가 없어 평가 기회 자체가 없었음.",
        top=0.88,
    )
    print("f7", mut, man)


def f8():
    ag, ids = load("agents.csv"), {r["run"] for r in main}
    names = {
        "HDS-001": "팀장",
        "HDS-002": "기획 리드",
        "HDS-003": "기획 담당",
        "HDS-005": "개발 리드",
        "HDS-006": "백엔드",
        "HDS-008": "웹",
        "HDS-011": "제품경험 리드",
        "HDS-013": "제품경험 담당",
        "HDS-014": "QA 리드",
        "HDS-015": "QA 담당",
    }
    rows = []
    for a, n in names.items():
        v = [x for x in ag if x["agent"] == a and x["run"] in ids]
        rows.append(
            (
                sum(num(x["stress_end"]) for x in v) / len(v),
                sum(num(x["public_utterances"]) for x in v) / len(v),
                n,
            )
        )
    rows.sort()
    fig, axs = plt.subplots(1, 2, figsize=(10.5, 5), sharey=True)
    for ax, i, t, c in (
        (axs[0], 0, "종료 스트레스 (평균)", ORANGE),
        (axs[1], 1, "공개 발언 수 (실행당 평균)", BLUE),
    ):
        ax.barh([r[2] for r in rows], [r[i] for r in rows], color=c, height=0.55)
        for y, r in enumerate(rows):
            ax.text(r[i], y, f" {r[i]:.2f}" if i == 0 else f" {r[i]:.1f}", va="center", fontsize=9)
        ax.set_title(t, loc="left", fontsize=11, color=INK2)
        ax.grid(axis="y", visible=False)
        ax.margins(x=0.12)
    save(
        fig,
        "fig8_agent_burden.png",
        "부담은 실무자에게 쌓이고, 발언은 리드가 주도했다",
        f"v7–v19 완주 baseline {len(main)}회 평균. 버전이 섞인 기술 통계.",
        top=0.82,
    )
    axs[0].figure.subplots_adjust(left=0.14)


def f9():
    ids = {r["run"] for r in main}
    g = defaultdict(float)
    n = defaultdict(int)
    for x in load("relation_changes.csv"):
        if x["run"] in ids and num(x["delta"]) < 0:
            g[x["cause"]] += num(x["delta"])
            n[x["cause"]] += 1
    lab = {
        "rule_no_reply": "규칙: 요청에 무응답",
        "rule_refusal_or_return": "규칙: 거절·문서 반려",
        "appraisal": "LLM: 만남 뒤 평가",
    }
    ks = sorted(g, key=lambda k: -g[k])
    fig, ax = plt.subplots(figsize=(9, 3.8))
    ax.barh(
        [lab[k] for k in ks],
        [-g[k] for k in ks],
        color=[BLUE if k == "appraisal" else ORANGE for k in ks],
        height=0.5,
    )
    for y, k in enumerate(ks):
        ax.text(-g[k], y, f"  {-g[k]:.2f} ({n[k]}건)", va="center", fontsize=10)
    ax.set_xlabel("관계값 하락분의 합 (절댓값)")
    ax.margins(x=0.18)
    ax.grid(axis="y", visible=False)
    s = 100 * sum(v for k, v in g.items() if k != "appraisal") / sum(g.values())
    save(
        fig,
        "fig9_relation_decline_source.png",
        f"관계 악화의 {s:.0f}%는 LLM의 해석이 아니라 고정된 코드 규칙이 만들었다",
        f"v7–v19 완주 {len(main)}회. 거절·반려·무응답 1건마다 −0.15(공개 상황 1.5배)가 자동 적용됨.",
    )
    print("f9", dict(g), dict(n))


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for r in main:
        r["pos_share"], r["neg_share"] = shares(r)
    for f in (f1, f2, f3, f4, f5, f6, f7, f8, f9):
        f()
