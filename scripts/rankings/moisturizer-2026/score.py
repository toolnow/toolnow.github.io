"""소비자원 시험표로 점수를 다시 계산한다. python3 score.py"""
# 이름: 보습력 별, 수분 증발 감소 별, 단위 값(원), 사용 만족도, 향료 점수(없음 1, 모름 .5, 있음 0)
P = {
    "세타필": (2, 3, 66, 4.0, 1),
    "일리윤": (2, 3, 67, 3.7, 1),
    "피지오겔": (2, 3, 153, 3.8, 1),
    "에스트라": (3, 3, 351, 3.5, 1),
    "이니스프리": (3, 3, 405, 3.6, 1),
    "바이오더마": (2, 1, 112, 3.8, 1),
    "라로슈포제": (3, 2, 456, 3.4, 1),
    "네이처리퍼블릭": (2, 1, 155, 3.5, 0),
}


def rank(w, price=None, skip=()):
    unit = {n: (price or {}).get(n, p[2]) for n, p in P.items()}
    lo, hi = min(unit.values()), max(unit.values())
    out = {}
    for n, (m, t, _, s, f) in P.items():
        parts = [w[0] * m / 3, w[1] * t / 3, w[2] * (hi - unit[n]) / (hi - lo), w[3] * s / 5, w[4] * f]
        out[n] = [round(x, 1) for x in parts] + [round(sum(parts), 1)]
    return sorted(out.items(), key=lambda kv: -kv[1][-1])


if __name__ == "__main__":
    for n, r in rank((25, 25, 25, 15, 10)):
        print(n, r)
    tests = {
        "값 15, 성능 60": (30, 30, 15, 15, 10),
        "값 0": (35, 35, 0, 20, 10),
        "값 40": (20, 20, 40, 10, 10),
        "만족도 30": (20, 20, 20, 30, 10),
        "향료 0": (28, 28, 28, 16, 0),
    }
    for k, w in tests.items():
        print(k, [(n, r[-1]) for n, r in rank(w)])
    # 2026-12-25 기준으로 확인된 공식몰 등 판매가가 있는 것만 바꿔 본 값
    now = {"피지오겔": 146, "에스트라": 351, "이니스프리": 332.5}
    print("지금 값", [(n, r[-1]) for n, r in rank((25, 25, 25, 15, 10), now)])
