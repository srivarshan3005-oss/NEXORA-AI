"""Independent numerical verification: expected values are computed here with the standard library (statistics/math), never with NEXORA's own code,
on a seeded dataset with injected missing values, then compared with what the Data Intelligence API reports."""
import math, random, statistics as S
from test_app import c, A

def _q(v, p):                                   # linear interpolation between order statistics
    v = sorted(v); k = (len(v) - 1) * p; f = math.floor(k); hi = min(f + 1, len(v) - 1); return v[f] + (v[hi] - v[f]) * (k - f)
def _outliers(v): a, b = _q(v, .25), _q(v, .75); i = b - a; return sum(1 for t in v if t < a - 1.5 * i or t > b + 1.5 * i)

def test_statistics_quartiles_outliers_missing_and_correlation_match_independent_computation():
    random.seed(7); xs = [round(random.gauss(50, 12), 2) for _ in range(500)]; ys = [round(2.5 * x + random.gauss(0, 5), 2) for x in xs]; miss = {3, 50, 77, 120, 200, 300, 450}
    csv = "x,y,grp\n" + "\n".join(f"{a},{'' if i in miss else b},g{i % 3}" for i, (a, b) in enumerate(zip(xs, ys)))
    up = c.post("/api/data/upload?name=indep.csv", headers={**A, "Content-Type": "application/octet-stream"}, content=csv.encode()); assert up.status_code == 200, up.text
    st = c.get(f"/api/data/{up.json()['id']}/stats", headers=A).json(); cols = {x["name"]: x for x in st["columns"]}
    yy = [b for i, b in enumerate(ys) if i not in miss]; near = lambda a, b: abs(a - b) <= 1e-6 * max(1, abs(b))
    for name, v in (("x", xs), ("y", yy)):
        g = cols[name]; assert g["count"] == len(v) and g["missing"] == 500 - len(v)
        for key, want in (("mean", S.mean(v)), ("median", S.median(v)), ("std", S.stdev(v)), ("q1", _q(v, .25)), ("q3", _q(v, .75)), ("sum", sum(v)), ("min", min(v)), ("max", max(v))): assert near(g[key], want), (name, key, g[key], want)
        assert g["outliers"] == _outliers(v), name
    pairs = [(x, y) for i, (x, y) in enumerate(zip(xs, ys)) if i not in miss]; mx, my = S.mean(p[0] for p in pairs), S.mean(p[1] for p in pairs)
    r = sum((a - mx) * (b - my) for a, b in pairs) / math.sqrt(sum((a - mx) ** 2 for a, _ in pairs) * sum((b - my) ** 2 for _, b in pairs))
    assert near(st["correlations"]["matrix"]["x"]["y"], r) and cols["y"]["missing_pct"] == 1.4
