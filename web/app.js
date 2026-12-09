const el = (id) => document.getElementById(id);

function clearNode(n) {
  while (n.firstChild) n.removeChild(n.firstChild);
}

function renderRun(run) {
  el("latest-summary").textContent =
    `${run.run_id} | ${run.service} (${run.severity}) | Status: ${run.status} | Confidence: ${(run.confidence * 100).toFixed(0)}% | Root Cause: ${run.root_cause}`;
  const list = el("trace-list");
  clearNode(list);
  for (const step of run.trace) {
    const li = document.createElement("li");
    li.className = "trace-step";
    li.textContent = `[${step.agent}] ${step.action} — ${step.detail}`;
    list.appendChild(li);
  }
}

async function refreshRuns() {
  const res = await fetch("/api/runs");
  const data = await res.json();
  const tbody = el("runs-tbody");
  clearNode(tbody);
  for (const r of data.runs) {
    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => renderRun(r));
    for (const v of [r.run_id, r.service, r.status, `${(r.confidence * 100).toFixed(0)}%`]) {
      const td = document.createElement("td");
      td.textContent = String(v);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
}

for (const btn of document.querySelectorAll("[data-preset]")) {
  btn.addEventListener("click", async () => {
    const res = await fetch("/api/incident", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset: btn.getAttribute("data-preset"),
        simulate_transient_flake: el("flake-toggle").checked,
      }),
    });
    const run = await res.json();
    renderRun(run);
    await refreshRuns();
  });
}

el("inc-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const res = await fetch("/api/incident", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      service: el("svc").value,
      severity: el("sev").value,
      proposed_override_action: el("override-act").value,
      log_text: el("log-text").value,
      simulate_transient_flake: el("flake-toggle").checked,
    }),
  });
  const run = await res.json();
  renderRun(run);
  await refreshRuns();
});

refreshRuns();
