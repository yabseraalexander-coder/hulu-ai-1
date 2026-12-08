import os, sqlite3

PATH = os.environ.get("DATABASE_PATH", "hulu.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user');
CREATE TABLE IF NOT EXISTS tools(id INTEGER PRIMARY KEY, developer_id INTEGER REFERENCES users(id), name TEXT NOT NULL,
  category TEXT NOT NULL, description TEXT NOT NULL, instructions TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  runs INTEGER NOT NULL DEFAULT 0, successes INTEGER NOT NULL DEFAULT 0, quality_total REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id), goal TEXT NOT NULL,
  language TEXT NOT NULL, status TEXT NOT NULL, result TEXT, steps TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS reviews(user_id INTEGER REFERENCES users(id), tool_id INTEGER REFERENCES tools(id),
  rating INTEGER NOT NULL, comment TEXT, PRIMARY KEY(user_id, tool_id));
"""

SEED = [
    ("Summarizer", "summarize", "Shortens long text into key points.", "Summarize the text clearly and briefly."),
    ("Translator", "translate", "Translates between English, Amharic and Afaan Oromo.", "Translate accurately. Return only the translation."),
    ("Writer", "write", "Writes adverts, emails and posts.", "Write what the user asks for in a clear, friendly style."),
    ("General Assistant", "general", "Answers questions and handles other tasks.", "Answer helpfully and say when you are unsure."),
]

def connect():
    con = sqlite3.connect(PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

def init():
    con = connect()
    with con:
        con.executescript(SCHEMA)
        con.execute("BEGIN IMMEDIATE")
        if not con.execute("SELECT 1 FROM tools").fetchone():
            con.executemany("INSERT INTO tools(name,category,description,instructions,status) VALUES(?,?,?,?,'approved')", SEED)
    con.close()
