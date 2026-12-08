const $ = id => document.getElementById(id);
let user = null;

function el(tag, text, cls) {           // textContent only, so user input is never run as HTML
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
async function api(path, data) {
  const res = await fetch(path, data ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)} : {});
  const json = await res.json().catch(() => ({error: "Server error"}));
  if (!res.ok) throw new Error(json.error || "Request failed");
  return json;
}
const say = m => $("msg").textContent = m;
const guard = fn => async (...a) => { say(""); try { await fn(...a); } catch (e) { say(e.message); } };

async function loadTools() {
  const list = await api("/api/tools?q=" + encodeURIComponent($("search").value));
  $("tools").replaceChildren(...list.map(t => {
    const card = el("div", undefined, "card");
    card.append(el("h3", t.name), el("p", t.description), el("small", `${t.category} · rating ${t.rating ?? "none"} · ${t.runs} runs`));
    if (user) {
      const s = el("select");
      s.append(new Option("Rate", ""), ...[1, 2, 3, 4, 5].map(n => new Option(n, n)));
      s.onchange = guard(async () => { if (s.value) { await api(`/api/tools/${t.id}/review`, {rating: +s.value}); await loadTools(); } });
      card.append(s);
    }
    return card;
  }));
}
async function loadPending() {
  const list = await api("/api/admin/pending");
  $("pending").replaceChildren(...(list.length ? list.map(t => {
    const card = el("div", undefined, "card");
    card.append(el("h3", t.name), el("p", t.description), el("small", t.instructions));
    for (const [label, approve] of [["Approve", true], ["Reject", false]]) {
      const b = el("button", label);
      b.onclick = guard(async () => { await api(`/api/admin/tools/${t.id}`, {approve}); await loadPending(); await loadTools(); });
      card.append(b);
    }
    return card;
  }) : [el("p", "Nothing waiting.")]));
}
async function refresh() {
  const me = await api("/api/me");
  user = me.user;
  $("demo").hidden = !me.demo;
  $("auth").hidden = !!user;
  $("run").hidden = !user;
  $("dev").hidden = !user || user.role === "user";
  $("admin").hidden = user?.role !== "admin";
  $("who").replaceChildren();
  if (user) {
    const out = el("button", "Log out");
    out.onclick = guard(async () => { await api("/api/logout", {}); $("output").replaceChildren(); await refresh(); });
    $("who").append(el("span", `${user.name} (${user.role}) `), out);
  }
  await loadTools();
  if (user?.role === "admin") await loadPending();
}

$("authForm").onsubmit = e => { e.preventDefault(); guard(async () => {
  await api("/api/" + e.submitter.value, Object.fromEntries(new FormData(e.target)));
  e.target.reset(); await refresh();
})(); };
$("toolForm").onsubmit = e => { e.preventDefault(); guard(async () => {
  await api("/api/tools", Object.fromEntries(new FormData(e.target)));
  e.target.reset(); say("Submitted. An admin must approve it."); if (user.role === "admin") await loadPending();
})(); };
$("taskForm").onsubmit = e => { e.preventDefault(); guard(async () => {
  const button = e.submitter, data = Object.fromEntries(new FormData(e.target));
  button.disabled = true;
  $("output").replaceChildren(el("p", "Agents are working..."));
  try {
    const r = await api("/api/tasks", data);
    $("output").replaceChildren(el("h3", "Agent steps"), ...r.steps.map((s, i) => {
      const card = el("div", undefined, "card");
      card.append(el("strong", `${i + 1}. ${s.category}: ${s.status}`), el("p", s.instruction),
        ...s.attempts.map(a => el("small", `${a.tool}: ${a.ok ? "score " + (a.score ?? "n/a") : "error"} (${a.reason}) `)));
      return card;
    }), el("h3", "Result: " + r.status), el("pre", r.result || "No result."));
    await loadTools();
  } catch (err) { $("output").replaceChildren(); throw err; }
  finally { button.disabled = false; }
})(); };
$("search").oninput = guard(loadTools);
guard(refresh)();
