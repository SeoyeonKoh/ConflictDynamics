"""조건당 필요한 실행 수. 실제 분석과 같은 순열검정으로 모의실험한다(주 가설 1개, 양측 .05)."""

from itertools import combinations
from math import comb

import numpy as np

rng = np.random.default_rng(7)


def power(d, n, alpha, sims=600):
    x = rng.normal(size=(sims, n))
    y = rng.normal(d, 1, size=(sims, n))
    z = np.concatenate([x, y], 1)
    obs = abs(y.mean(1) - x.mean(1))
    if comb(2 * n, n) <= 13000:
        idx = np.array(list(combinations(range(2 * n), n)))
    else:
        idx = np.array([rng.permutation(2 * n)[:n] for _ in range(4000)])
    tot = z.sum(1)
    hit = np.zeros(sims)
    for part in np.array_split(idx, max(1, len(idx) // 500)):
        a = z[:, part].sum(2)
        hit += (abs((2 * a - tot[:, None]) / n) >= obs[:, None] - 1e-12).sum(1)
    return (hit / len(idx) <= alpha).mean()


print("효과크기 d | 80% 검정력에 필요한 조건당 실행 수 (alpha .05 / Holm 3개 중 첫 관문 .0167)")
for d in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0):
    row = []
    for alpha in (0.05, 0.05 / 3):
        row.append(next((n for n in range(4, 27) if power(d, n, alpha) >= 0.8), ">26"))
    print(d, row)
