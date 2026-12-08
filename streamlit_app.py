"""Streamlit interface for Hulu AI. Reuses agents.py and db.py."""
import json, os, sqlite3
import streamlit as st
from werkzeug.security import generate_password_hash, check_password_hash

try:  # copy Streamlit secrets into environment variables
    for key, value in st.secrets.items():
        if isinstance(value, (str, int)):
            os.environ[key] = str(value)
except FileNotFoundError:  # no secrets file: demo mode
    pass

import agents, db

LANGUAGES = ("English", "Amharic", "Afaan Oromo")
DAILY_LIMIT = int(os.environ.get("DAILY_TASK_LIMIT", "20"))

def query(sql, args=()):
    con = db.connect()
    try:
        with con:
            return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()

def setup():
    db.init()
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    if email and len(password) >= 8 and not query("SELECT 1 FROM users WHERE email=?", (email,)):
        query("INSERT OR IGNORE INTO users(name,email,password_hash,role) VALUES('Admin',?,?,'admin')",
              (email, generate_password_hash(password)))

def account_page():
    login, register = st.tabs(["Log in", "Register"])
    with login, st.form("login"):
        email = st.text_input("Email").strip().lower()
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Log in"):
            rows = query("SELECT * FROM users WHERE email=?", (email,))
            if rows and check_password_hash(rows[0]["password_hash"], password):
                st.session_state.uid = rows[0]["id"]
                st.rerun()
            st.error("Wrong email or password")
    with register, st.form("register"):
        name = st.text_input("Name").strip()
        new_email = st.text_input("Your email").strip().lower()
        new_password = st.text_input("New password (8+ characters)", type="password")
        role = st.selectbox("I am a", ["user", "developer"])
        if st.form_submit_button("Register"):
            if not name or "@" not in new_email or len(new_password) < 8:
                st.error("Enter a name, a valid email and a password of 8+ characters")
                return
            try:
                query("INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,?)",
                      (name, new_email, generate_password_hash(new_password), role))
            except sqlite3.IntegrityError:
                st.error("Email already registered")
                return
            st.session_state.uid = query("SELECT id FROM users WHERE email=?", (new_email,))[0]["id"]
            st.rerun()

def reserve_task(user_id, goal, language):
    con = db.connect()
    try:
        with con:  # lock so parallel requests cannot pass the limit
            con.execute("BEGIN IMMEDIATE")
            used = con.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND date(created_at)=date('now')",
                               (user_id,)).fetchone()[0]
            if used >= DAILY_LIMIT:
                return None
            return con.execute("INSERT INTO tasks(user_id,goal,language,status) VALUES(?,?,?,'running')",
                               (user_id, goal, language)).lastrowid
    finally:
        con.close()

def agents_page(user):
    with st.form("task"):
        goal = st.text_area("Your goal", placeholder="Summarize this text and translate it to Amharic: ...", max_chars=5000)
        language = st.selectbox("Answer language", LANGUAGES)
        submitted = st.form_submit_button("Run agents")
    if not submitted:
        return
    if not goal.strip():
        st.error("Enter a goal")
        return
    task_id = reserve_task(user["id"], goal.strip(), language)
    if task_id is None:
        st.error("Daily task limit reached")
        return
    with st.spinner("Agents are working..."):
        status, result, steps = agents.orchestrate(goal.strip(), language,
                                                   query("SELECT * FROM tools WHERE status='approved'"))
    if not agents.demo_mode():  # demo runs must not affect tool ranking
        for a in (a for s in steps for a in s["attempts"]):
            scored = a["ok"] and a["score"] is not None
            if scored or not a["ok"]:
                query("UPDATE tools SET runs=runs+1, successes=successes+?, quality_total=quality_total+? WHERE id=?",
                      (int(scored), a["score"] if scored else 0, a["tool_id"]))
    query("UPDATE tasks SET status=?,result=?,steps=? WHERE id=?", (status, result, json.dumps(steps), task_id))
    st.subheader("Agent steps")
    for number, step in enumerate(steps, 1):
        with st.expander(f"{number}. {step['category']}: {step['status']}", expanded=True):
            st.text(step["instruction"])
            for a in step["attempts"]:
                st.text(f"{a['tool']}: {'score ' + str(a['score']) if a['ok'] else 'error'} ({a['reason']})")
    st.subheader(f"Result: {status}")
    st.text(result or "No result.")

def marketplace_page(user):
    q = f"%{st.text_input('Search tools')}%"
    tools = query("""SELECT t.id,t.name,t.category,t.description,t.runs,ROUND(AVG(r.rating),1) AS rating
                     FROM tools t LEFT JOIN reviews r ON r.tool_id=t.id
                     WHERE t.status='approved' AND (t.name LIKE ? OR t.description LIKE ? OR t.category LIKE ?)
                     GROUP BY t.id ORDER BY t.id""", (q, q, q))
    for t in tools:
        with st.container(border=True):
            st.text(f"{t['name']}\n{t['description']}")
            st.caption(f"{t['category']} · rating {t['rating'] or 'none'} · {t['runs']} runs")
            rating = st.selectbox("Your rating", [None, 1, 2, 3, 4, 5], key=f"rate{t['id']}")
            if st.button("Save rating", key=f"save{t['id']}") and rating:
                query("INSERT OR REPLACE INTO reviews VALUES(?,?,?,'')", (user["id"], t["id"], rating))
                st.rerun()

def publish_page(user):
    with st.form("tool", clear_on_submit=True):
        name = st.text_input("Tool name", max_chars=80).strip()
        category = st.selectbox("Category", agents.CATEGORIES)
        description = st.text_input("What does it do?", max_chars=300).strip()
        instructions = st.text_area("Instructions for the AI", max_chars=2000).strip()
        if st.form_submit_button("Submit for approval"):
            if name and description and instructions:
                query("INSERT INTO tools(developer_id,name,category,description,instructions) VALUES(?,?,?,?,?)",
                      (user["id"], name, category, description, instructions))
                st.success("Submitted. An admin must approve it.")
            else:
                st.error("Fill in every field")

def admin_page(user):
    waiting = query("SELECT * FROM tools WHERE status='pending'")
    if not waiting:
        st.info("Nothing waiting.")
    for t in waiting:
        with st.container(border=True):
            st.text(f"{t['name']} ({t['category']})\n{t['description']}\n\n{t['instructions']}")
            for label, status in (("Approve", "approved"), ("Reject", "rejected")):
                if st.button(label, key=f"{status}{t['id']}"):
                    query("UPDATE tools SET status=? WHERE id=?", (status, t["id"]))
                    st.rerun()

def main():
    st.set_page_config(page_title="Hulu AI Marketplace")
    setup()
    st.title("Hulu AI Marketplace")
    if agents.demo_mode():
        st.warning("Demo mode: no AI model is connected, so results are placeholders.")
    rows = query("SELECT id,name,role FROM users WHERE id=?", (st.session_state.get("uid"),))
    if not rows:
        account_page()
        return
    user = rows[0]
    st.sidebar.text(f"{user['name']} ({user['role']})")
    if st.sidebar.button("Log out"):
        st.session_state.clear()
        st.rerun()
    pages = {"Agents": agents_page, "Marketplace": marketplace_page}
    if user["role"] in ("developer", "admin"):
        pages["Publish a tool"] = publish_page
    if user["role"] == "admin":
        pages["Approvals"] = admin_page
    pages[st.sidebar.radio("Menu", list(pages))](user)

main()
