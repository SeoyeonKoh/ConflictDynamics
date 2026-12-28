"""구조적 개입 실험의 대응표본 순열검정 (사후 분석).

같은 회차의 세 조건은 시드가 같다. 회차를 블록으로 두고 조건 쌍의 차이에 대한 부호를
모두 뒤집어(2^10 = 1,024가지) 양측 정확 p값을 구한다. 공개된 기록만 읽으며 LLM을 호출하지 않는다.

사용: python paired_permutation.py    ->  paired_permutation.json, paired_permutation.csv
"""

import csv
import itertools
import json
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
RUNS = HERE.parents[3] / "runs/exp_auth_delegation_main_n10"
CONDITIONS = {"S": "r10_auth_single", "D": "r10_auth_scoped", "M": "r10_auth_cross"}
PAIRS = (("S", "D"), ("S", "M"), ("D", "M"))
N = 10
SIGNS = np.array(list(itertools.product((1, -1), repeat=N)))

# README의 결과표에 보고하는 지표. 7개 지표 × 3쌍 = 21개를 하나의 검정군으로 보정한다.
REPORTED = {
    "waiting_approval_ticks": "승인 대기로 인한 유휴 (틱)",
    "review_wait_mean": "업무당 검토 대기 (틱)",
    "completion_pct": "업무 완료율 (%)",
    "stress_hds001": "팀장의 업무 압박 지수",
    "reject_rate": "반려율",
    "rejections": "반려 (건)",
    "conflict_pairs": "부정적 관계 쌍",
}
# 해석에 사용하는 추가 지표. 지표별 3쌍만 보정한다.
ADDITIONAL = {
    "total_idle_ticks": "전체 유휴 (틱)",
    "no_workable_ticks": "수행 가능한 업무 없음 (틱)",
    "wait_per_submission": "제출당 검토 대기 (틱)",
    "on_time": "기한 내 완료 (개)",
    "core_done": "핵심 업무 완료 (개)",
    "project_done": "프로젝트 단계 업무 완료 (개)",
    "other_delta": "반려 규칙을 제외한 관계 변화",
}


def load() -> dict:
    """{지표: {조건: 회차 순 배열}}. 같은 회차의 세 조건이 같은 시드인지 확인한다."""
    rows: dict[tuple[str, int], dict] = {}
    with (RUNS / "metrics.csv").open() as handle:
        for row in csv.DictReader(handle):
            rows[row["cond"], int(row["run"].rsplit("-", 1)[1])] = dict(row)
    for row in json.loads((HERE / "reanalysis.json").read_text())["runs"]:
        rows[row["c"], row["n"]] |= row
    for n in range(1, N + 1):
        seeds = {
            json.loads((RUNS / name / f"replicate-{n}/resolved_config.json").read_text())[
                "random_seed"
            ]
            for name in CONDITIONS.values()
        }
        assert seeds == {1399 + n}, f"회차 {n}의 시드가 서로 다르다: {seeds}"
    return {
        key: {c: np.array([float(rows[c, n][key]) for n in range(1, N + 1)]) for c in CONDITIONS}
        for key in (REPORTED | ADDITIONAL)
    }


def sign_flip(diff: np.ndarray) -> float:
    """대응 차이의 평균에 대한 양측 정확 부호 순열검정."""
    null = np.abs(SIGNS @ diff) / N
    return float((null >= abs(diff.mean()) - 1e-12).mean())


def holm(ps: list[float]) -> list[float]:
    order, adjusted, running = np.argsort(ps, kind="stable"), [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        adjusted[i] = running
    return adjusted


def main() -> None:
    data, tests = load(), []
    for key, label in (REPORTED | ADDITIONAL).items():
        block = []
        for a, b in PAIRS:
            x, y = data[key][a], data[key][b]
            diff = y - x
            half = stats.t.ppf(0.975, N - 1) * diff.std(ddof=1) / np.sqrt(N)
            block.append(
                {
                    "metric": key,
                    "label": label,
                    "reported": key in REPORTED,
                    "pair": f"{b}-{a}",
                    "mean_a": float(x.mean()),
                    "mean_b": float(y.mean()),
                    "diff": float(diff.mean()),
                    "ci_low": float(diff.mean() - half),
                    "ci_high": float(diff.mean() + half),
                    "up": int((diff > 0).sum()),
                    "down": int((diff < 0).sum()),
                    "seed_correlation": float(np.corrcoef(x, y)[0, 1]),
                    "p_paired": sign_flip(diff),
                }
            )
        for row, p in zip(block, holm([row["p_paired"] for row in block]), strict=True):
            row["p_holm_metric"] = p
        tests += block
    reported = [row for row in tests if row["reported"]]
    for row, p in zip(reported, holm([row["p_paired"] for row in reported]), strict=True):
        row["p_holm_all21"] = p
    result = {
        "status": "사후 분석. 결과를 확인한 뒤 추가했다",
        "unit": "회차(시드 1400~1409) 10개",
        "min_p": 2 / len(SIGNS),
        "tests": tests,
    }
    (HERE / "paired_permutation.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    )
    columns = [k for k in tests[0] if k not in ("label", "reported")]
    with (HERE / "paired_permutation.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, columns, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(
            {k: f"{v:.6g}" if isinstance(v, float) else v for k, v in row.items()} for row in tests
        )
    for r in tests:
        print(
            f"{r['metric']:24}{r['pair']} {r['diff']:+9.4f} [{r['ci_low']:+.4f}, "
            f"{r['ci_high']:+.4f}] {r['up']}/{r['down']} r={r['seed_correlation']:+.2f} "
            f"p={r['p_paired']:.4f} Holm3={r['p_holm_metric']:.4f} "
            f"Holm21={r.get('p_holm_all21', float('nan')):.4f}"
        )


if __name__ == "__main__":
    main()
