# Hulu AI Marketplace (first version)

Planner, selector, worker, reviewer and composer agents over a tool marketplace.

## Run on your computer
Needs Python 3.10+.

    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python app.py                      # open http://localhost:5000

## Settings (environment variables)
| Name | Purpose |
| --- | --- |
| SECRET_KEY | Long random text. Required online |
| COOKIE_SECURE | Set to 1 online (HTTPS) |
| ADMIN_EMAIL, ADMIN_PASSWORD | Creates the admin account (password 8+ characters) |
| LLM_API_KEY, LLM_MODEL | Connects a real AI model. Without a key the app runs in demo mode |
| LLM_BASE_URL | Any OpenAI-compatible API. Default https://api.openai.com/v1 |
| DAILY_TASK_LIMIT | Tasks per user per day (default 20) |
| DATABASE_PATH | SQLite file location |

Set them in the terminal or in your host's settings page. Never put keys in the code or on GitHub.

## Deploy on Render
1. Upload these files to a GitHub repository (app.py at the top level).
2. On render.com choose New > Web Service and select the repository.
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn app:app --workers 2 --threads 4 --timeout 600`
5. Add the settings above, then deploy.

Without a persistent disk, the SQLite database is erased when the service restarts, redeploys or (on the free plan) sleeps after 15 idle minutes.
The admin account and starter tools are recreated; users, tasks and published tools are lost.

## Tests
    pip install pytest
    python -m pytest

## Not built yet
React frontend, FastAPI, PostgreSQL/pgvector, Redis queue, LangGraph, meaning-based search,
wallet, content filtering, external developer APIs, and the evaluation study.

## Streamlit version
Run: `streamlit run streamlit_app.py`
Deploy: share.streamlit.io, main file `streamlit_app.py`, settings go in the app's Secrets box.
The SQLite database on Community Cloud is not permanent.
