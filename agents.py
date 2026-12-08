"""Planner -> Selector -> Worker -> Reviewer -> Composer."""
import json, os, re
from concurrent.futures import ThreadPoolExecutor
import requests

CATEGORIES = ("summarize", "translate", "write", "general")
MAX_STEPS, MAX_ATTEMPTS, PASS_SCORE = 4, 2, 3

def demo_mode():
    return not os.environ.get("LLM_API_KEY")

def llm(system, user):
    """Call any OpenAI-compatible chat completions API."""
    base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    r = requests.post(f"{base}/chat/completions", timeout=45,
                      headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"},
                      json={"model": os.environ["LLM_MODEL"],
                            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()

def parse_json(text):
    return json.loads(re.search(r"[\[{].*[\]}]", text, re.S).group(0))

def rule_plan(goal):
    g, steps = goal.lower(), []
    for category, words in (("summarize", ("summar", "shorten")), ("write", ("write", "advert", "email", "post")),
                            ("translate", ("translat", "amharic", "oromo"))):
        if any(w in g for w in words):
            steps.append({"category": category, "instruction": f"{category.title()} as the goal requires",
                          "depends_on": [len(steps) - 1] if steps else []})
    return steps or [{"category": "general", "instruction": "Complete the goal", "depends_on": []}]

def plan(goal, language):
    if demo_mode():
        return rule_plan(goal)
    prompt = (f"Split the goal into 1-{MAX_STEPS} steps. Categories: {', '.join(CATEGORIES)}. "
              "Return only a JSON list of {\"category\", \"instruction\", \"depends_on\": [earlier step indexes, from 0]}. "
              f"The final answer must be in {language}.")
    try:
        steps = []
        for i, s in enumerate(parse_json(llm(prompt, goal))[:MAX_STEPS]):
            steps.append({"category": s["category"] if s["category"] in CATEGORIES else "general",
                          "instruction": str(s["instruction"]),
                          "depends_on": [d for d in s.get("depends_on", []) if isinstance(d, int) and 0 <= d < i]})
        return steps or rule_plan(goal)
    except Exception:
        return rule_plan(goal)

def rank(tools, category):
    """Best first. Smoothed success rate and quality, so new tools still get a chance."""
    def score(t):
        success = (t["successes"] + 1) / (t["runs"] + 2)
        quality = (t["quality_total"] + 3) / (t["successes"] + 1) / 5
        return 0.5 * success + 0.5 * quality
    matches = [t for t in tools if t["category"] == category] or [t for t in tools if t["category"] == "general"]
    return sorted(matches, key=score, reverse=True)

def work(tool, step, goal, language, context):
    if demo_mode():
        return f"[DEMO - no AI connected] {tool['name']} would now: {step['instruction']}."
    return llm(f"{tool['instructions']}\nRespond in {language} unless the step says otherwise.",
               f"Overall goal: {goal}\nYour step: {step['instruction']}\nEarlier results:\n{context}")

def review(step, goal, output):
    if demo_mode():
        return 3, "Demo mode: quality not checked"
    try:
        data = parse_json(llm('Score the output from 1 to 5 for this step. Return only JSON {"score": n, "reason": "..."}.',
                              f"Goal: {goal}\nStep: {step['instruction']}\nOutput: {output}"))
        return max(1, min(5, int(data["score"]))), str(data.get("reason", ""))
    except Exception:
        return None, "Review unavailable"

def run_step(step, tools, goal, language, context):
    ranked, attempts, best = rank(tools, step["category"]), [], None
    for n in range(MAX_ATTEMPTS):
        if not ranked:
            break
        tool = ranked[n % len(ranked)]  # switch tool on retry when another exists
        try:
            output = work(tool, step, goal, language, context)
            score, reason = review(step, goal, output)
        except Exception as e:
            attempts.append({"tool_id": tool["id"], "tool": tool["name"], "ok": False, "score": None, "reason": type(e).__name__})
            continue
        attempts.append({"tool_id": tool["id"], "tool": tool["name"], "ok": True, "score": score, "reason": reason})
        if best is None or (score or 0) > best[0]:
            best = (score or 0, output)
        if score is None or score >= PASS_SCORE:
            break
    status = "failed" if best is None else ("weak" if 0 < best[0] < PASS_SCORE else "done")
    return {**step, "status": status, "output": best[1] if best else "", "attempts": attempts}

def orchestrate(goal, language, tools):
    steps = plan(goal, language)
    done = {}
    with ThreadPoolExecutor(max_workers=MAX_STEPS) as pool:
        while len(done) < len(steps):
            ready = [i for i, s in enumerate(steps) if i not in done and all(d in done for d in s["depends_on"])]
            futures = {}
            for i in ready:
                deps = steps[i]["depends_on"]
                if any(done[d]["status"] == "failed" for d in deps):
                    done[i] = {**steps[i], "status": "failed", "output": "", "attempts": []}
                    continue
                context = "\n".join(done[d]["output"] for d in deps)
                futures[i] = pool.submit(run_step, steps[i], tools, goal, language, context)
            for i, f in futures.items():
                done[i] = f.result()
    results = [done[i] for i in range(len(steps))]
    used = {d for s in steps for d in s["depends_on"]}
    final = "\n\n".join(s["output"] for i, s in enumerate(results) if i not in used and s["output"])  # composer
    status = "failed" if any(s["status"] == "failed" for s in results) else \
             ("needs_review" if any(s["status"] == "weak" for s in results) else "done")
    return status, final, results
