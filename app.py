import json, os, secrets, sqlite3
from functools import wraps
from flask import Flask, jsonify, request, session, send_from_directory, g
from werkzeug.security import generate_password_hash, check_password_hash
import agents, db

LANGUAGES = ("English", "Amharic", "Afaan Oromo")
DAILY_LIMIT = int(os.environ.get("DAILY_TASK_LIMIT", "20"))

app = Flask(__name__, static_folder="static")
app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1", MAX_CONTENT_LENGTH=100_000)

def setup():
    db.init()
    email, password = os.environ.get("ADMIN_EMAIL", "").strip().lower(), os.environ.get("ADMIN_PASSWORD", "")
    if email and len(password) >= 8:
        con = db.connect()
        with con:
            con.execute("INSERT OR IGNORE INTO users(name,email,password_hash,role) VALUES('Admin',?,?,'admin')",
                        (email, generate_password_hash(password)))
        con.close()

def con():
    if "db" not in g:
        g.db = db.connect()
    return g.db

@app.teardown_appcontext
def close(_):
    if "db" in g:
        g.db.close()

def fail(message, code=400):
    return jsonify(error=message), code

def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}

def text(data, key, limit):
    return str(data.get(key) or "").strip()[:limit]

@app.before_request
def json_only():  # blocks cross-site form posts
    if request.method == "POST" and not request.is_json:
        return fail("JSON required", 415)

def current_user():
    return con().execute("SELECT id,name,email,role FROM users WHERE id=?", (session.get("uid"),)).fetchone()

def login_required(*roles):
    def wrap(view):
        @wraps(view)
        def inner(*args, **kwargs):
            g.user = current_user()
            if not g.user:
                return fail("Please log in", 401)
            if roles and g.user["role"] not in roles:
                return fail("Not allowed", 403)
            return view(*args, **kwargs)
        return inner
    return wrap

@app.get("/")
def home():
    return send_from_directory("static", "index.html")

@app.get("/api/me")
def me():
    user = current_user()
    return jsonify(user=dict(user) if user else None, demo=agents.demo_mode())

@app.post("/api/register")
def register():
    d = body()
    name, email, password = text(d, "name", 80), text(d, "email", 120).lower(), str(d.get("password") or "")
    if not name or "@" not in email or len(password) < 8:
        return fail("Enter a name, a valid email and a password of 8+ characters")
    role = "developer" if d.get("role") == "developer" else "user"
    try:
        with con() as c:
            uid = c.execute("INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,?)",
                            (name, email, generate_password_hash(password), role)).lastrowid
    except sqlite3.IntegrityError:
        return fail("Email already registered")
    session.clear(); session["uid"] = uid
    return jsonify(ok=True)

@app.post("/api/login")
def login():
    d = body()
    row = con().execute("SELECT * FROM users WHERE email=?", (text(d, "email", 120).lower(),)).fetchone()
    if not row or not check_password_hash(row["password_hash"], str(d.get("password") or "")):
        return fail("Wrong email or password", 401)
    session.clear(); session["uid"] = row["id"]
    return jsonify(ok=True)

@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)

@app.get("/api/tools")
def tools():
    q = f"%{request.args.get('q', '')[:50]}%"
    rows = con().execute(
        """SELECT t.id,t.name,t.category,t.description,t.runs,ROUND(AVG(r.rating),1) AS rating
           FROM tools t LEFT JOIN reviews r ON r.tool_id=t.id
           WHERE t.status='approved' AND (t.name LIKE ? OR t.description LIKE ? OR t.category LIKE ?)
           GROUP BY t.id ORDER BY t.id""", (q, q, q)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.post("/api/tools")
@login_required("developer", "admin")
def add_tool():
    d = body()
    name, desc, instructions = text(d, "name", 80), text(d, "description", 300), text(d, "instructions", 2000)
    if not (name and desc and instructions) or d.get("category") not in agents.CATEGORIES:
        return fail("Fill in every field")
    with con() as c:
        c.execute("INSERT INTO tools(developer_id,name,category,description,instructions) VALUES(?,?,?,?,?)",
                  (g.user["id"], name, d["category"], desc, instructions))
    return jsonify(ok=True)

@app.get("/api/admin/pending")
@login_required("admin")
def pending():
    rows = con().execute("SELECT id,name,category,description,instructions FROM tools WHERE status='pending'").fetchall()
    return jsonify([dict(r) for r in rows])

@app.post("/api/admin/tools/<int:tool_id>")
@login_required("admin")
def decide(tool_id):
    status = "approved" if body().get("approve") is True else "rejected"
    with con() as c:
        c.execute("UPDATE tools SET status=? WHERE id=?", (status, tool_id))
    return jsonify(ok=True)

@app.post("/api/tools/<int:tool_id>/review")
@login_required()
def add_review(tool_id):
    d = body()
    rating = d.get("rating")
    if rating not in (1, 2, 3, 4, 5) or not con().execute("SELECT 1 FROM tools WHERE id=? AND status='approved'", (tool_id,)).fetchone():
        return fail("Choose a rating from 1 to 5")
    with con() as c:
        c.execute("INSERT OR REPLACE INTO reviews VALUES(?,?,?,?)", (g.user["id"], tool_id, rating, text(d, "comment", 300)))
    return jsonify(ok=True)

@app.post("/api/tasks")
@login_required()
def create_task():
    d = body()
    goal, language = text(d, "goal", 5000), d.get("language")
    if not goal or language not in LANGUAGES:
        return fail("Enter a goal and choose a language")
    c = con()
    with c:  # reserve the slot first so parallel requests cannot pass the limit
        c.execute("BEGIN IMMEDIATE")
        used = c.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND date(created_at)=date('now')", (g.user["id"],)).fetchone()[0]
        if used >= DAILY_LIMIT:
            return fail("Daily task limit reached", 429)
        task_id = c.execute("INSERT INTO tasks(user_id,goal,language,status) VALUES(?,?,?,'running')",
                            (g.user["id"], goal, language)).lastrowid
    available = [dict(r) for r in c.execute("SELECT * FROM tools WHERE status='approved'")]
    status, result, steps = agents.orchestrate(goal, language, available)
    with c:
        if not agents.demo_mode():  # demo runs must not affect tool ranking
            for a in (a for s in steps for a in s["attempts"]):
                scored = a["ok"] and a["score"] is not None
                failed = not a["ok"]
                if scored or failed:
                    c.execute("UPDATE tools SET runs=runs+1, successes=successes+?, quality_total=quality_total+? WHERE id=?",
                              (int(scored), a["score"] if scored else 0, a["tool_id"]))
        c.execute("UPDATE tasks SET status=?,result=?,steps=? WHERE id=?", (status, result, json.dumps(steps), task_id))
    return jsonify(status=status, result=result, steps=steps)

setup()

if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", "5000")))
