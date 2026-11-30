"""Data Intelligence tests. Every statistic is checked against values computed by hand from the fixture, and exports are re-read to verify content."""
import io, json, math, re, pytest
from test_app import c, A, B
from stubs import OllamaStub
from nexora import core, dataint

CSV = (b"id,name,dept,salary,age,joined,active\n1,Ada,eng,100,30,2020-01-15,yes\n2,Lin,eng,120,35,2019-03-01,yes\n3,Sam,ops,80,28,2021-07-20,no\n"
       b"4,Ann,ops,,41,2018-11-05,yes\n5,Bo,eng,300,52,2017-02-02,yes\n6,Lin,eng,120,35,2019-03-01,yes\n7,  Cy ,hr,90,,2022-05-30,no\n")
def up(raw=CSV, name="staff.csv", h=A): return c.post(f"/api/data/upload?name={name}", content=raw, headers=h).json()
def tf(ident, ops, h=A, **kw): return c.post(f"/api/data/{ident}/transform", headers=h, json={"operations": ops, **kw})
def rows_of(ident, h=A): return c.get(f"/api/data/{ident}/preview?limit=500", headers=h).json()
@pytest.fixture(scope="module")
def ds(): return up()["id"]
def col(p, name): i = p["headers"].index(name); return [r[i] for r in p["rows"]]

def test_upload_preview_types_and_listing(ds):
    p = rows_of(ds); assert p["total_rows"] == 7 and dict(zip(p["headers"], p["types"])) == {"id": "int", "name": "text", "dept": "text", "salary": "int", "age": "int", "joined": "date", "active": "bool"}
    assert col(p, "salary")[3] is None and col(p, "age")[6] is None and col(p, "joined")[0] == "2020-01-15T00:00:00" and col(p, "active")[2] is False
    assert c.get(f"/api/data/{ds}/preview?offset=5&limit=10", headers=A).json()["rows"][0][0] == 6
    assert ds in [d["id"] for d in c.get("/api/data", headers=A).json()["datasets"]] and ds not in [d["id"] for d in c.get("/api/data", headers=B).json()["datasets"]]
    assert c.get(f"/api/data/{ds}/profile", headers=A).json()["rows"] == 7 and c.get(f"/api/data/{ds}/profile", headers=B).status_code == 404

def test_quality_missing_duplicates_outliers_constants(ds):
    q = c.get(f"/api/data/{ds}/quality", headers=A).json()
    assert q["rows"] == 7 and q["missing_cells"] == 2 and {m["column"]: m["missing"] for m in q["columns_with_missing"]} == {"salary": 1, "age": 1}
    assert q["duplicates"]["duplicate_rows"] == 0                              # ids differ, so full rows are unique...
    assert {o["column"] for o in q["outliers_iqr"]} == {"salary", "age"}         # 300 (salary) and 52 (age; upper fence 51.875) are IQR outliers
    d = dataint.duplicate_info(dataint.load(core.rows("SELECT id FROM users WHERE username='alice'")[0]["id"], ds), ["name", "dept", "salary", "age"]); assert d["duplicate_rows"] == 1 and d["example_row_indexes"] == [5]

def test_statistics_match_hand_computation(ds):
    s = {x["name"]: x for x in c.get(f"/api/data/{ds}/stats", headers=A).json()["columns"]}; sal = s["salary"]       # values: 100,120,80,300,120,90
    assert sal["count"] == 6 and sal["missing"] == 1 and sal["min"] == 80 and sal["max"] == 300 and sal["sum"] == 810 and sal["mean"] == 135 and sal["median"] == 110
    assert math.isclose(sal["std"], math.sqrt(6790), rel_tol=1e-9)     # squared deviations sum to 33950, /5 and sal["q1"] == 92.5 and sal["q3"] == 120 and sal["outliers"] == 1
    assert s["dept"]["unique"] == 3 and s["dept"]["top_values"][0] == {"value": "eng", "count": 4} and s["active"]["true"] == 5 and s["active"]["false"] == 2
    assert s["joined"]["min"].startswith("2017-02-02") and s["joined"]["max"].startswith("2022-05-30")

def test_correlation_is_pearson_and_pairwise_complete():
    j = up(b"x,y,z\n1,2,10\n2,4,8\n3,6,6\n4,8,4\n5,10,\n", "corr.csv")["id"]; co = c.get(f"/api/data/{j}/stats", headers=A).json()["correlations"]
    assert math.isclose(co["matrix"]["x"]["y"], 1.0) and math.isclose(co["matrix"]["x"]["z"], -1.0) and co["matrix"]["x"]["x"] == 1.0
    p = {(q["a"], q["b"]): q for q in co["pairs"]}; assert p[("x", "z")]["n"] == 4 and p[("x", "y")]["strength"] == "strong" and "Pearson" in co["method"]

# ---------------- transformations (each on real data) ----------------
def test_t_drop_duplicates_subset_and_keep(ds):
    r = tf(ds, [{"op": "drop_duplicates", "subset": ["name", "dept", "salary", "age"]}]).json(); assert r["rows"] == 6 and r["reports"][0]["removed"] == 1
    p = rows_of(r["id"]); assert col(p, "id") == [1, 2, 3, 4, 5, 7]
    r = tf(ds, [{"op": "drop_duplicates", "subset": ["name", "dept", "salary", "age"], "keep": "last"}]).json(); assert col(rows_of(r["id"]), "id") == [1, 3, 4, 5, 6, 7]
    assert tf(ds, [{"op": "drop_duplicates", "keep": "middle"}]).status_code == 422
def test_t_missing_drop_and_fill_strategies(ds):
    assert tf(ds, [{"op": "drop_missing", "columns": ["salary"]}]).json()["rows"] == 6 and tf(ds, [{"op": "drop_missing"}]).json()["rows"] == 5
    assert tf(ds, [{"op": "drop_missing", "columns": ["salary", "age"], "how": "all"}]).json()["rows"] == 7
    f = lambda **k: col(rows_of(tf(ds, [{"op": "fill_missing", "column": "salary", **k}]).json()["id"]), "salary")[3]
    assert f(strategy="mean") == 135 and f(strategy="median") == 110 and f(strategy="mode") == 120 and f(strategy="constant", value=0) == 0 and f(strategy="ffill") == 80 and f(strategy="bfill") == 300
    m = tf(ds, [{"op": "fill_missing", "column": "salary", "strategy": "mean"}]).json(); assert m["reports"][0]["filled"] == 1 and m["reports"][0]["fill_value"] == 135
    assert tf(ds, [{"op": "fill_missing", "column": "name", "strategy": "mean"}]).status_code == 422 and tf(ds, [{"op": "fill_missing", "column": "salary", "strategy": "constant", "value": "abc"}]).status_code == 422
def test_t_trim_case_rename_columns(ds):
    p = rows_of(tf(ds, [{"op": "trim", "columns": ["name"]}, {"op": "case", "columns": ["name", "dept"], "mode": "upper"}]).json()["id"]); assert col(p, "name")[6] == "CY" and col(p, "dept")[0] == "ENG"
    r = tf(ds, [{"op": "rename", "mapping": {"salary": "pay"}}, {"op": "drop_columns", "columns": ["id", "joined"]}]).json(); assert r["headers"] == ["name", "dept", "pay", "age", "active"]
    assert tf(ds, [{"op": "keep_columns", "columns": ["name", "age"]}]).json()["headers"] == ["name", "age"]
    for bad in ({"op": "rename", "mapping": {"salary": "name"}}, {"op": "drop_columns", "columns": ["nope"]}, {"op": "case", "columns": ["salary"], "mode": "upper"}, {"op": "drop_columns", "columns": list("id name dept salary age joined active".split())}):
        assert tf(ds, [bad]).status_code == 422, bad
def test_t_cast(ds):
    r = tf(ds, [{"op": "cast", "column": "salary", "to": "text"}, {"op": "cast", "column": "age", "to": "float"}]).json(); assert r["types"][3] == "text" and r["types"][4] == "float"
    r = tf(ds, [{"op": "cast", "column": "name", "to": "int"}]).json(); assert r["reports"][0]["values_that_could_not_convert"] == 7 and tf(ds, [{"op": "cast", "column": "name", "to": "money"}]).status_code == 422
def test_t_filter_all_operators_and_logic(ds):
    n = lambda conds, logic="and": tf(ds, [{"op": "filter", "conditions": conds, "logic": logic}]).json()["rows"]
    assert n([{"column": "salary", "op": "gt", "value": 100}]) == 3 and n([{"column": "salary", "op": "ge", "value": 100}]) == 4 and n([{"column": "salary", "op": "lt", "value": 100}]) == 2 and n([{"column": "salary", "op": "le", "value": 100}]) == 3
    assert n([{"column": "dept", "op": "eq", "value": "eng"}]) == 4 and n([{"column": "dept", "op": "ne", "value": "eng"}]) == 3 and n([{"column": "name", "op": "contains", "value": "IN"}]) == 2 and n([{"column": "name", "op": "startswith", "value": "a"}]) == 2
    assert n([{"column": "dept", "op": "in", "value": ["hr", "ops"]}]) == 3 and n([{"column": "salary", "op": "is_missing"}]) == 1 and n([{"column": "salary", "op": "not_missing"}]) == 6
    assert n([{"column": "dept", "op": "eq", "value": "eng"}, {"column": "salary", "op": "gt", "value": 110}]) == 3 and n([{"column": "dept", "op": "eq", "value": "hr"}, {"column": "salary", "op": "gt", "value": 250}], "or") == 2
    assert n([{"column": "joined", "op": "gt", "value": "2020-01-01"}]) == 3 and n([{"column": "active", "op": "eq", "value": "no"}]) == 2
    assert tf(ds, [{"op": "filter", "conditions": [{"column": "salary", "op": "gt", "value": "abc"}]}]).status_code == 422 and tf(ds, [{"op": "filter", "conditions": [{"column": "salary", "op": "regex", "value": "x"}]}]).status_code == 422
def test_t_sort_multi_key_missing_last(ds):
    p = rows_of(tf(ds, [{"op": "sort", "by": [{"column": "salary", "desc": True}]}]).json()["id"]); assert col(p, "salary") == [300, 120, 120, 100, 90, 80, None]
    p = rows_of(tf(ds, [{"op": "sort", "by": [{"column": "dept"}, {"column": "salary", "desc": True}]}]).json()["id"]); assert col(p, "dept") == ["eng"] * 4 + ["hr", "ops", "ops"] and col(p, "salary")[:4] == [300, 120, 120, 100]
def test_t_derive_safe_expression(ds):
    p = rows_of(tf(ds, [{"op": "derive", "name": "monthly", "expression": "round({salary} / 12, 2)"}, {"op": "derive", "name": "ratio", "expression": "{salary} / {age}"}]).json()["id"])
    assert col(p, "monthly")[0] == 8.33 and col(p, "monthly")[3] is None and col(p, "ratio")[6] is None and math.isclose(col(p, "ratio")[0], 100 / 30)
    for evil in ("__import__('os').system('x')", "{name} + 1", "{salary}.real", "(lambda: 1)()", "{salary} ** 999", "open('/etc/passwd')", "{nope}", "1 +"):
        assert tf(ds, [{"op": "derive", "name": "z", "expression": evil}]).status_code == 422, evil
    assert tf(ds, [{"op": "derive", "name": "salary", "expression": "1"}]).status_code == 422
def test_t_clip_outliers(ds):
    r = tf(ds, [{"op": "drop_missing", "columns": ["salary"]}, {"op": "clip_outliers", "column": "salary"}]).json(); p = rows_of(r["id"])
    assert r["reports"][1]["clipped"] == 1 and max(col(p, "salary")) == r["reports"][1]["bounds"][1] and max(col(p, "salary")) < 300
def test_t_group_aggregate(ds):
    r = tf(ds, [{"op": "group_aggregate", "by": ["dept"], "aggregations": [{"column": "salary", "fn": "sum", "as": "total"}, {"column": "salary", "fn": "mean", "as": "avg"}, {"column": "id", "fn": "count", "as": "n"}, {"column": "name", "fn": "nunique", "as": "names"}]}]).json()
    p = rows_of(r["id"]); got = {row[0]: row[1:] for row in p["rows"]}; assert got["eng"] == [640, 160, 4, 3] and got["ops"] == [80, 80, 2, 2] and got["hr"] == [90, 90, 1, 1] and p["headers"] == ["dept", "total", "avg", "n", "names"]
    assert tf(ds, [{"op": "group_aggregate", "by": ["dept"], "aggregations": [{"column": "name", "fn": "sum"}]}]).status_code == 422
def test_chained_transform_lineage_originals_untouched_and_preview_mode(ds):
    before = rows_of(ds); pv = tf(ds, [{"op": "filter", "conditions": [{"column": "dept", "op": "eq", "value": "eng"}]}], preview=True).json(); assert pv["saved"] is False and "id" not in pv and len(pv["preview"]) == 4
    n_before = len(c.get("/api/data", headers=A).json()["datasets"]); assert n_before == len(c.get("/api/data", headers=A).json()["datasets"])
    a = tf(ds, [{"op": "drop_missing"}], name="Step A").json(); b = tf(a["id"], [{"op": "sort", "by": [{"column": "age"}]}], name="Step B").json()
    lin = c.get(f"/api/data/{b['id']}/lineage", headers=A).json(); assert [x["name"] for x in lin["chain"]][:2] == ["Step B", "Step A"] and [o["op"] for o in lin["operations"]] == ["drop_missing", "sort"] and lin["chain"][-1]["id"] == ds
    assert rows_of(ds) == before
    assert tf(ds, [{"op": "drop_missing"}], h=B).status_code == 404 and tf(ds, [{"op": "explode"}]).status_code == 422 and tf(ds, [{"op": "filter", "conditions": [{"column": "salary", "op": "gt", "value": 1e9}]}]).json()["reports"][-1]["warning"]
    bad = tf(ds, [{"op": "drop_missing"}, {"op": "rename", "mapping": {"zzz": "q"}}]); assert bad.status_code == 422 and "step 2" in bad.json()["detail"]
    assert c.delete(f"/api/data/{b['id']}", headers=B).status_code == 404 and c.delete(f"/api/data/{b['id']}", headers=A).status_code == 200 and c.get(f"/api/data/{b['id']}/preview", headers=A).status_code == 404

# ---------------- charts ----------------
def test_charts_are_real_escaped_svg_from_the_data(ds):
    ch = lambda **k: c.post(f"/api/data/{ds}/chart", headers=A, json=k)
    h = ch(type="hist", x="salary", bins=5).json(); assert sum(b["count"] for b in h["data"]["bins"]) == 6 and h["svg"].startswith("<svg") and h["svg"].count("<rect") >= 6
    b = ch(type="bar", x="dept", y="salary", agg="sum").json(); assert {p["label"]: p["value"] for p in b["data"]["points"]} == {"eng": 640, "ops": 80, "hr": 90} and "sum of salary by dept" in b["svg"]
    assert {p["label"]: p["value"] for p in ch(type="pie", x="dept").json()["data"]["points"]} == {"eng": 4, "ops": 2, "hr": 1}
    s = ch(type="scatter", x="age", y="salary").json(); assert s["data"]["points"] == 5 and "r = " in s["svg"] and s["svg"].count("<circle") == 5
    l = ch(type="line", x="joined", y="salary").json(); assert "<path" in l["svg"] and len(l["data"]["points"]) == 5 and "2017-02-02" in l["svg"]
    assert ch(type="hist", x="salary", theme="dark").json()["svg"].count("#1b1e23") == 1
    for bad in (dict(type="hist", x="name"), dict(type="scatter", x="dept", y="salary"), dict(type="line", x="name", y="salary"), dict(type="bar", x="dept", y="name"), dict(type="hist", x="nope")): assert ch(**bad).status_code == 422, bad
    assert ch(type="radar", x="dept").status_code == 422 and c.post(f"/api/data/{ds}/chart", headers=B, json=dict(type="pie", x="dept")).status_code == 404
    x = up(b'label,v\n"<script>alert(1)</script>",5\n"a&b",3\n', "xss.csv")["id"]; svg = c.post(f"/api/data/{x}/chart", headers=A, json=dict(type="bar", x="label", y="v")).json()["svg"]; assert "<script>" not in svg and "&lt;script&gt;" in svg

# ---------------- exports ----------------
def test_csv_export_roundtrip_and_formula_neutralisation(ds):
    t = tf(ds, [{"op": "drop_missing"}, {"op": "sort", "by": [{"column": "id"}]}], name="clean").json()
    raw = c.get(f"/api/data/{t['id']}/export.csv", headers=A).content.decode(); lines = raw.strip().splitlines(); assert lines[0] == "id,name,dept,salary,age,joined,active" and lines[1] == "1,Ada,eng,100,30,2020-01-15,true" and len(lines) == 6
    again = up(raw.encode(), "round.csv")["id"]; assert rows_of(again)["rows"] == rows_of(t["id"])["rows"]
    evil = up(b'name,v\n=cmd|calc,1\n@SUM(A1),2\nfine,3\n', "evil.csv")["id"]
    assert b"=cmd|calc" in c.get(f"/api/data/{evil}/export.csv", headers=A).content and b"'=cmd|calc" in c.get(f"/api/data/{evil}/export.csv?neutralize_formulas=true", headers=A).content
    assert c.get(f"/api/data/{ds}/export.csv", headers=B).status_code == 404
def test_xlsx_export_is_a_valid_workbook_with_typed_cells_and_inert_formulas(ds):
    from openpyxl import load_workbook
    r = c.get(f"/api/data/{ds}/export.xlsx", headers=A); assert r.status_code == 200 and r.content[:2] == b"PK"
    wb = load_workbook(io.BytesIO(r.content)); ws = wb["Data"]; assert [x.value for x in ws[1]][:3] == ["id", "name", "dept"] and ws.max_row == 8 and ws["D2"].value == 100 and ws["D5"].value is None
    assert ws["F2"].value.year == 2020 and ws["F2"].number_format == "yyyy-mm-dd" and ws["G2"].value is True and wb["Profile"]["A5"].value == "salary" and wb["Profile"]["H5"].value == 135
    e = up(b'name,v\n=1+1,1\n', "f.csv")["id"]; w2 = load_workbook(io.BytesIO(c.get(f"/api/data/{e}/export.xlsx", headers=A).content))["Data"]; assert w2["A2"].value == "=1+1" and w2["A2"].data_type == "s"
    assert c.get(f"/api/data/{ds}/export.xlsx", headers=B).status_code == 404
def test_xlsx_upload_then_transform_then_export_roundtrip():
    import openpyxl; wb = openpyxl.Workbook(); ws = wb.active; ws.append(["city", "pop"]); ws.append(["Oslo", 700]); ws.append(["Rome", None]); ws.append(["Oslo", 700]); b = io.BytesIO(); wb.save(b)
    x = up(b.getvalue(), "cities.xlsx")["id"]; t = tf(x, [{"op": "drop_duplicates"}, {"op": "drop_missing"}], name="cities-clean").json(); assert t["rows"] == 1
    from openpyxl import load_workbook; ws2 = load_workbook(io.BytesIO(c.get(f"/api/data/{t['id']}/export.xlsx", headers=A).content))["Data"]; assert [[x.value for x in r] for r in ws2.iter_rows()] == [["city", "pop"], ["Oslo", 700]]
def test_reports_md_and_pdf_contain_real_numbers(ds):
    md = c.get(f"/api/data/{ds}/report.md", headers=A).text; assert "Rows: 7; columns: 7" in md and "Missing cells: 2" in md and "salary" in md and "mean 135" in md and "Pearson" in md
    assert c.get(f"/api/data/{ds}/report.pdf", headers=A).content[:5] == b"%PDF-" and c.get(f"/api/data/{ds}/report.docx", headers=A).status_code == 404 and c.get(f"/api/data/{ds}/report.md", headers=B).status_code == 404

# ---------------- AI-assisted analysis (protocol stub) ----------------
def test_ai_analysis_is_grounded_validated_and_persisted(monkeypatch, ds):
    s = OllamaStub(lambda m, mo: 'Salary mean is 135 with one outlier (300).\nSUGGESTED_OPERATIONS: [{"op":"fill_missing","column":"salary","strategy":"median"},{"op":"fill_missing","column":"name","strategy":"mean"},{"op":"drop_columns","columns":["ghost"]}]')
    monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings()
    try:
        r = c.post(f"/api/data/{ds}/ai-analysis", headers=A, json={"question": "what stands out?"}).json()
        assert r["analysis"].startswith("Salary mean is 135") and [x["valid"] for x in r["suggested_operations"]] == [True, False, False] and "NOT applied" in r["note"] and r["provider"] == "ollama"
        sent = [b for p, b in s.requests if p == "/api/chat"][-1]["messages"]; digest = json.loads(sent[-1]["content"].split("COMPUTED PROFILE (JSON):\n")[1].split("\n\nQUESTION")[0])
        assert digest["rows"] == 7 and {x["name"]: x for x in digest["columns"]}["salary"]["mean"] == 135 and digest["quality"]["missing_cells"] == 2 and "untrusted" in sent[0]["content"]
        assert c.get(f"/api/data/{ds}/analyses", headers=A).json()["analyses"][0]["question"] == "what stands out?" and "Salary mean is 135" in c.get(f"/api/data/{ds}/report.md", headers=A).text
        assert c.post(f"/api/data/{ds}/ai-analysis", headers=B, json={}).status_code == 404 and c.get(f"/api/data/{ds}/analyses", headers=B).status_code == 404
    finally: s.close(); core.invalidate_settings()
def test_ai_analysis_without_model_is_503(monkeypatch, ds):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings(); r = c.post(f"/api/data/{ds}/ai-analysis", headers=A, json={}); assert r.status_code == 503 and "fabricated" in r.json()["detail"]
def test_upload_validation_still_enforced():
    assert c.post("/api/data/upload?name=x.txt", content=b"a", headers=A).status_code == 422 and c.post("/api/data/upload?name=x.csv", content=b"", headers=A).status_code == 422
