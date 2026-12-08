import os, sys, tempfile
os.environ.update(DATABASE_PATH=os.path.join(tempfile.mkdtemp(), "t.db"), ADMIN_EMAIL="admin@example.com",
                  ADMIN_PASSWORD="adminpass123", DAILY_TASK_LIMIT="3")
os.environ.pop("LLM_API_KEY", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agents
from app import app

def client(email, role="user"):
    c = app.test_client()
    assert c.post("/api/register", json={"name": "A", "email": email, "password": "password123", "role": role}).status_code == 200
    return c

def test_task_runs_steps_in_order():
    r = client("u@x.com").post("/api/tasks", json={"goal": "Summarize and translate to Amharic", "language": "Amharic"}).get_json()
    assert [s["category"] for s in r["steps"]] == ["summarize", "translate"] and r["status"] == "done"

def test_tool_needs_admin_approval():
    dev = client("d@x.com", "developer")
    tool = {"name": "Poet", "category": "write", "description": "Poems", "instructions": "Write poems"}
    assert dev.post("/api/tools", json=tool).status_code == 200
    assert "Poet" not in [t["name"] for t in dev.get("/api/tools").get_json()]
    assert dev.get("/api/admin/pending").status_code == 403
    admin = app.test_client()
    admin.post("/api/login", json={"email": "admin@example.com", "password": "adminpass123"})
    tool_id = admin.get("/api/admin/pending").get_json()[0]["id"]
    admin.post(f"/api/admin/tools/{tool_id}", json={"approve": True})
    assert "Poet" in [t["name"] for t in dev.get("/api/tools").get_json()]

def test_limits_and_auth():
    assert app.test_client().post("/api/tasks", json={}).status_code == 401
    assert app.test_client().post("/api/login", data="a=1").status_code == 415
    c = client("l@x.com")
    codes = [c.post("/api/tasks", json={"goal": "hi", "language": "English"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]

def test_reviewer_switches_tool_on_weak_output(monkeypatch):
    tools = [{"id": i, "name": f"T{i}", "category": "write", "instructions": "", "runs": 0, "successes": 0, "quality_total": 0} for i in (1, 2)]
    scores = iter([(1, "weak"), (5, "good")])
    monkeypatch.setattr(agents, "work", lambda tool, *a: tool["name"])
    monkeypatch.setattr(agents, "review", lambda *a: next(scores))
    r = agents.run_step({"category": "write", "instruction": "x", "depends_on": []}, tools, "g", "English", "")
    assert r["output"] == "T2" and r["status"] == "done" and len(r["attempts"]) == 2
