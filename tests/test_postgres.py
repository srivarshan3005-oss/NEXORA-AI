import json, os, pytest
pytestmark = pytest.mark.skipif(not os.environ.get("NEXORA_TEST_DATABASE_URL"), reason="set NEXORA_TEST_DATABASE_URL to run PostgreSQL tests")
from sqlalchemy.exc import IntegrityError
from test_app import c, A, B, newc
from nexora import core, embed, memory

def _id(h): return c.get("/api/auth/me", headers=h).json()["id"]
def test_backend_is_postgresql_with_pgvector():
    i = core.db_info(); assert i["dialect"] == "postgresql" and i["pgvector"] is True and i["revision"] == "0006"
    assert core.rows("SELECT extversion v FROM pg_extension WHERE extname='vector'")
    assert core.rows("SELECT udt_name u FROM information_schema.columns WHERE table_name='memory' AND column_name='embedding'")[0]["u"] == "vector"
def test_search_runs_in_database_and_agrees_with_python_cosine():
    me = _id(A); memory.add(me, "I enjoy hiking in the mountains"); memory.add(me, "Quarterly budget spreadsheet review")
    top = memory.recall(me, "mountain hiking trip", k=2); assert "hiking" in top[0]["body"]
    (qv,), _, _ = embed.embed(["mountain hiking trip"])
    db = core.rows("SELECT 1 - (embedding <=> CAST(? AS vector)) s, CAST(embedding AS text) e FROM memory WHERE id=?", (embed.lit(qv), top[0]["id"]))[0]
    assert abs(float(db["s"]) - embed.cos(qv, json.loads(db["e"]))) < 1e-4 and abs(top[0]["score"] - float(db["s"])) < 1e-3
def test_vector_search_is_user_scoped():
    memory.add(_id(A), "Alice only: private hiking plan"); assert memory.recall(_id(B), "hiking plan") == []
def test_migrations_idempotent_and_indexed():
    core.migrate(core.engine()); assert core.db_info()["revision"] == "0006"
    names = {r["indexname"] for r in core.rows("SELECT indexname FROM pg_indexes WHERE tablename IN ('memory','messages','conversations')")}
    assert {"ix_memory_user_id", "ix_messages_conv_id", "ix_conversations_user_id"} <= names
def test_foreign_key_enforced_and_api_delete_still_works():
    with pytest.raises(IntegrityError): core.run("INSERT INTO messages(conv_id,role,content,created) VALUES(?,?,?,?)", (999999, "user", "x", "y"))
    cid = newc(); c.post(f"/api/conversations/{cid}/messages", json={"content": "calc 1+1"}, headers=A); assert c.delete(f"/api/conversations/{cid}", headers=A).status_code == 200

def test_research_job_persistence_and_expired_lease_recovery(monkeypatch):
    """PostgreSQL-only persistence/lease integration; scheduling is intercepted to avoid live web work."""
    from nexora.research import service
    uid = _id(A)
    pid = core.run(
        "INSERT INTO research_projects(user_id,question,status,provider,plan,created,updated,lease_owner,lease_until) VALUES(?,?,?,?,?,?,?,?,?)",
        (uid, "PostgreSQL research recovery check", "running", "duckduckgo-html", '{"queries":[]}', core.now(), core.now(), "dead-worker", "2000-01-01 00:00:00"),
    )
    core.run("INSERT INTO research_events(project_id,user_id,kind,payload,created) VALUES(?,?,?,?,?)",
             (pid, uid, "diagnostic_created", "{}", core.now()))
    assert core.rows("SELECT id FROM research_projects WHERE id=? AND user_id=?", (pid, uid))
    assert core.rows("SELECT id FROM research_events WHERE project_id=? AND user_id=?", (pid, uid))
    scheduled = []
    monkeypatch.setattr(service, "_schedule", lambda *args: scheduled.append(args[0]) or True)
    assert service.recover_projects() == 1
    assert scheduled == [pid]
