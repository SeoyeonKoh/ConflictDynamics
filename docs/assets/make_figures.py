"""README의 그림 네 개를 저장소의 설정과 공개된 실행별 지표에서 만든다.

사용: uv run --extra analysis python docs/assets/make_figures.py
입력: conf/personas/korean_enterprise_10_ko.yaml, 두 실험의 metrics.csv. LLM을 호출하지 않는다.
글꼴은 Pretendard를 우선 사용한다. 한글 글꼴이 없으면 글자가 표시되지 않는다.
"""

import csv
from pathlib import Path
from statistics import fmean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import yaml
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BLUE, TINT, INK, INK2, GRID, DOT = "#257de0", "#e9f2fd", "#191919", "#666666", "#e6e6e6", "#b5b5b5"
INSTALLED = {f.name for f in font_manager.fontManager.ttflist}
KOREAN = ("Pretendard", "Apple SD Gothic Neo", "Noto Sans CJK KR", "NanumGothic")
plt.rcParams.update(
    {
        "font.family": [f for f in KOREAN if f in INSTALLED] + ["DejaVu Sans"],
        "axes.unicode_minus": False,
        "text.color": INK,
        "axes.edgecolor": GRID,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.axisbelow": True,
    }
)


def canvas(width: float, height: float):
    fig, ax = plt.subplots(figsize=(width, height))
    ax.set(xlim=(0, width), ylim=(0, height))
    ax.axis("off")
    fig.subplots_adjust(0, 0, 1, 1)
    return fig, ax


def box(ax, x, y, w, h, title, lines=(), fill="white", edge="#c9c9c9"):
    ax.add_patch(
        FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0,rounding_size=0.1", fc=fill, ec=edge, lw=1.2
        )
    )
    step = 0.25
    top = y + h / 2 + step * len(lines) / 2
    ax.text(x + w / 2, top, title, ha="center", va="center", fontsize=13, fontweight="bold")
    for i, line in enumerate(lines, 1):
        ax.text(
            x + w / 2, top - step * i, line, ha="center", va="center", fontsize=10.5, color=INK2
        )


def arrow(ax, start, end, label="", at=None, ha="center", rad=0.0):
    ax.add_patch(
        FancyArrowPatch(
            start,
            end,
            arrowstyle="-|>",
            mutation_scale=14,
            lw=1.5,
            color=INK2,
            shrinkA=2,
            shrinkB=2,
            connectionstyle=f"arc3,rad={rad}",
        )
    )
    if label:
        ax.text(*at, label, fontsize=10.5, color=INK2, ha=ha, va="center")


def save(fig, name):
    fig.savefig(OUT / name, dpi=180, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def agent_loop():
    fig, ax = canvas(10, 4.7)
    ax.add_patch(
        FancyBboxPatch(
            (0.3, 1.75), 9.4, 2.7, boxstyle="round,pad=0,rounding_size=0.15", fc=TINT, ec="none"
        )
    )
    ax.text(0.5, 4.2, "에이전트", fontsize=11, color=INK2, va="center")
    y, h, w = 2.55, 1.15, 1.95
    xs = [0.55, 2.9, 5.25, 7.5]
    box(ax, xs[0], y, w, h, "기억", ["관찰, 대화, 행동 저장", "관련 기록 10개 검색"])
    box(ax, xs[1], y, w, h, "성찰", ["누적된 기억을", "상위 해석으로 요약"])
    box(ax, xs[2], y, w, h, "계획", ["하루 일정 수립", "변화가 있으면 조정"])
    box(ax, xs[3], y, w, h, "행동", ["업무, 대화, 결재", "18종 중 선택"])
    for a, b in zip(xs, xs[1:], strict=False):
        arrow(ax, (a + w, y + h / 2), (b, y + h / 2))
    arrow(ax, (xs[1] + 0.35, y), (xs[0] + w - 0.35, y), rad=-0.35)
    ax.text(2.7, 2.03, "해석도 기억에 저장", fontsize=10.5, color=INK2, ha="center", va="center")
    ax.text(
        5.0,
        4.08,
        "관계값과 업무 압박 지수는 판단의 입력이 되고, 대화와 업무의 결과로 갱신된다",
        fontsize=10.5,
        color=INK2,
        ha="center",
        va="center",
    )
    box(
        ax,
        2.9,
        0.25,
        4.3,
        0.95,
        "회사 환경",
        ["권한, 장소, 선행 조건을 판정하고 업무 상태를 변경"],
        edge=INK2,
    )
    ax.plot([8.47, 8.47], [y, 0.72], color=INK2, lw=1.5)
    arrow(ax, (8.47, 0.72), (7.2, 0.72), "행동 요청", (8.6, 1.35), "left")
    ax.plot([2.9, 1.52], [0.72, 0.72], color=INK2, lw=1.5)
    arrow(ax, (1.52, 0.72), (1.52, y), "관찰, 거부 이유", (1.4, 1.35), "right")
    save(fig, "agent_loop.png")


def org_chart():
    data = yaml.safe_load((ROOT / "conf/personas/korean_enterprise_10_ko.yaml").read_text())
    agents = {a["id"]: a for a in data["agents"]}
    teams = {
        "Product Strategy": "제품전략팀",
        "Software Engineering": "소프트웨어개발팀",
        "Product Experience": "제품경험팀",
        "Quality Engineering": "품질보증팀",
    }
    head = next(a for a in agents.values() if a["reports_to"] is None)
    leads = [a for a in agents.values() if a["reports_to"] == head["id"]]
    fig, ax = canvas(10, 5.3)
    w, h = 2.2, 0.72

    def person(x, y, agent, rank, fill="white"):
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0,rounding_size=0.08",
                fc=fill,
                ec="#c9c9c9",
                lw=1.1,
                zorder=2,
            )
        )
        ax.scatter([x + 0.31], [y + h / 2], s=430, color=BLUE, zorder=3)
        ax.text(
            x + 0.31,
            y + h / 2,
            agent["disc"],
            color="white",
            fontsize=13,
            fontweight="bold",
            ha="center",
            va="center_baseline",
            zorder=4,
        )
        ax.text(x + 0.62, y + 0.47, agent["name"], fontsize=11.5, fontweight="bold", va="center")
        ax.text(x + 1.24, y + 0.47, rank, fontsize=9.5, color=INK2, va="center")
        ax.text(x + 0.62, y + 0.22, agent["role"], fontsize=9.5, color=INK2, va="center")

    top_x, bus = 5 - w / 2, 3.62
    ax.plot([5, 5], [4.35, bus], color="#a8a8a8", lw=1.3, zorder=1)
    person(top_x, 4.35, head, "팀장", TINT)
    ax.text(top_x + w + 0.15, 4.71, teams[head["department"]], fontsize=10, color=INK2, va="center")
    xs = [0.3 + i * 2.4 for i in range(len(leads))]
    ax.plot([xs[0] + w / 2, xs[-1] + w / 2], [bus, bus], color="#a8a8a8", lw=1.3, zorder=1)
    for x, lead in zip(xs, leads, strict=True):
        members = [a for a in agents.values() if a["reports_to"] == lead["id"]]
        cx = x + w / 2
        low = 2.52 - 0.95 * len(members)
        ax.plot([cx, cx], [bus, low + h], color="#a8a8a8", lw=1.3, zorder=1)
        ax.text(
            cx,
            3.42,
            teams[lead["department"]],
            fontsize=10,
            color=INK2,
            ha="center",
            va="center",
            bbox=dict(fc="white", ec="none", pad=2),
        )
        person(x, 2.52, lead, "리드", TINT)
        for i, member in enumerate(members, 1):
            person(x, 2.52 - 0.95 * i, member, "실무자")
    ax.text(
        5,
        0.27,
        "원 안의 글자는 DISC 의사소통 유형: D 주도형, i 사교형, S 안정형, C 신중형",
        fontsize=10.5,
        color=INK2,
        ha="center",
        va="center",
    )
    save(fig, "org_chart.png")


def panel(ax, groups, title, unit, fmt, linked):
    """실행 1회를 점으로, 조건 평균을 가로선과 숫자로 표시한다."""
    names = list(groups)
    if linked:
        for values in zip(*groups.values(), strict=True):
            ax.plot(range(len(names)), values, color="#e0e0e0", lw=1, zorder=1)
    for i, name in enumerate(names):
        values, mean = groups[name], fmean(groups[name])
        n = len(values)
        spread = [0] * n if linked else [-0.16 + 0.32 * k / (n - 1) for k in range(n)]
        ax.scatter(
            [i + s for s in spread], values, s=34, color=DOT, edgecolor="white", lw=0.8, zorder=2
        )
        ax.plot([i - 0.24, i + 0.24], [mean, mean], color=BLUE, lw=3, zorder=3)
        ax.annotate(
            fmt(mean),
            (i + 0.27, mean),
            fontsize=11,
            fontweight="bold",
            va="center",
            zorder=4,
            bbox=dict(fc="white", ec="none", pad=0.6, alpha=0.85),
        )
    ax.set_xlim(-0.5, len(names) - 0.2)
    ax.set_xticks(range(len(names)), names, fontsize=10.5)
    ax.tick_params(length=0)
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_title(title, loc="left", fontsize=12, fontweight="bold", pad=24)
    ax.text(0, 1.03, unit, transform=ax.transAxes, fontsize=10, color=INK2)


def signed(fmt, value):
    return "0" if value == 0 else fmt.format(value).replace("-", "−")


def structural():
    rows = list(csv.DictReader((ROOT / "runs/exp_auth_delegation_main_n10/metrics.csv").open()))
    for r in rows:
        returned, approved = float(r["rejections"]), float(r["approvals_excl_T14_T15"])
        r["reject_rate"] = returned / (returned + approved)
    fig, axes = plt.subplots(1, 4, figsize=(13, 3.9))
    for ax, (key, title, unit, fmt, scale) in zip(
        axes,
        (
            ("waiting_approval_ticks", "승인 대기 유휴", "틱, 10명 합계", "{:.1f}", 1),
            ("completion_pct", "업무 완료율", "%", "{:.1f}", 1),
            ("reject_rate", "반려율", "%, 처리된 검토 기준", "{:.1f}", 100),
            ("stress_hds001", "팀장의 업무 압박 지수", "0~1", "{:.2f}", 1),
        ),
        strict=True,
    ):
        groups = {
            name: [scale * float(r[key]) for r in rows if r["cond"] == cond]
            for cond, name in (("S", "S 단일"), ("D", "D 범위별"), ("M", "M 교차"))
        }
        panel(ax, groups, title, unit, fmt.format, linked=False)
        ax.set_ylim(bottom=0)
    fig.subplots_adjust(left=0.035, right=0.995, top=0.81, bottom=0.17, wspace=0.2)
    fig.text(
        0.035,
        0.03,
        "회색 점: 실행 1회(조건당 10회). 파란 선과 숫자: 조건 평균.",
        fontsize=10,
        color=INK2,
    )
    save(fig, "structural_results.png")


def personal():
    path = ROOT / "docs/research/personal_intervention/metrics.csv"
    rows = [r for r in csv.DictReader(path.open(encoding="utf-8-sig")) if r["version"] == "본 실행"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.9))
    names = {"C0": "C0 무개입", "T1": "T1 촉진", "T2": "T2 권고", "T3": "T3 결정"}
    for ax, (key, title, unit, fmt) in zip(
        axes,
        (
            (
                "manager_relation",
                "관리자에 대한 관계값의 변화",
                "두 리드 평균, 회의 전 → 3일 차 종료",
                "{:+.3f}",
            ),
            ("target_work", "검증 준비에 투입된 시간", "틱", "{:.1f}"),
        ),
        strict=True,
    ):
        groups = {
            name: [float(r[key]) for r in sorted(rows, key=lambda r: r["unit"]) if r["arm"] == arm]
            for arm, name in names.items()
        }
        panel(ax, groups, title, unit, lambda v, f=fmt: signed(f, v), linked=True)
    axes[0].axhline(0, color=INK2, lw=0.8, zorder=1)
    fig.subplots_adjust(left=0.055, right=0.985, top=0.81, bottom=0.17, wspace=0.16)
    fig.text(
        0.055,
        0.03,
        "회색 점: 실행 1회(조건당 6회). 회색 선: 같은 상태에서 분기한 회차. "
        "파란 선과 숫자: 조건 평균.",
        fontsize=10,
        color=INK2,
    )
    save(fig, "personal_results.png")


if __name__ == "__main__":
    agent_loop()
    org_chart()
    structural()
    personal()
