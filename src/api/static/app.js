let selectedJobId = null;
let currentSnapshot = null;

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 4200);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

async function loadHeaderAndManifests() {
  const [health, manifests, presets] = await Promise.all([
    api("/api/health"),
    api("/api/manifests"),
    api("/api/demo/presets"),
  ]);
  document.getElementById("meta-models").textContent =
    `${health.llm_provider}: ${health.strong_model} / ${health.cheap_model}`;
  document.getElementById("meta-specialists").textContent =
    `${manifests.length} MCP Specialists (${health.mcp_transport})`;

  const mList = document.getElementById("manifests-list");
  mList.innerHTML = manifests
    .map(
      (m) => `
      <div class="manifest-card">
        <strong>${esc(m.specialist_id)}</strong>
        <p>${esc(m.description)}</p>
        <div style="margin-top:5px;">
          ${m.mcp_tools.map((t) => `<span class="citation-pill">${esc(t.name)}</span>`).join("")}
        </div>
      </div>`
    )
    .join("");

  const pWrap = document.getElementById("preset-buttons");
  pWrap.innerHTML = presets
    .map(
      (p, i) =>
        `<button class="preset-btn" data-idx="${i}">${esc(p.label)}</button>`
    )
    .join("");
  pWrap.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("objective-input").value = presets[Number(btn.dataset.idx)].objective;
    });
  });
}

async function loadJobs() {
  const jobs = await api("/api/jobs");
  const list = document.getElementById("jobs-list");
  if (!jobs.length) {
    list.innerHTML = `<p class="muted">No jobs yet. Launch a scenario above.</p>`;
    return;
  }
  list.innerHTML = jobs
    .map(
      (j) => `
      <div class="job-item ${j.job_id === selectedJobId ? "active" : ""}" data-job="${esc(j.job_id)}">
        <div class="job-item-top">
          <span class="mono-tag">${esc(j.job_id)}</span>
          <span class="status-badge st-${esc(j.status)}">${esc(j.status)}</span>
        </div>
        <div class="job-item-obj">${esc(j.objective)}</div>
        <div class="muted" style="margin-top:4px;">Day ${j.current_sim_day} (${esc(j.as_of_date)}) · Plan v${j.plan_version}</div>
      </div>`
    )
    .join("");
  list.querySelectorAll(".job-item").forEach((el) => {
    el.addEventListener("click", () => selectJob(el.dataset.job));
  });
}

async function selectJob(jobId) {
  selectedJobId = jobId;
  const snap = await api(`/api/jobs/${jobId}`);
  renderSnapshot(snap);
  await loadJobs();
}

function renderSnapshot(snap) {
  currentSnapshot = snap;
  document.getElementById("empty-state").classList.add("hidden");
  document.getElementById("job-view").classList.remove("hidden");

  const job = snap.job;
  document.getElementById("job-id-badge").textContent = job.job_id;
  const stEl = document.getElementById("job-status-badge");
  stEl.textContent = job.status;
  stEl.className = `status-badge st-${job.status}`;
  document.getElementById("job-day-badge").textContent = `Sim Day ${job.current_sim_day} (${job.as_of_date})`;
  document.getElementById("job-plan-badge").textContent = `Plan v${job.plan_version}`;
  document.getElementById("job-objective-text").textContent = job.objective;

  const tel = snap.telemetry || {};
  document.getElementById("kpi-models").textContent = (tel.models_used || []).join(", ") || "—";
  document.getElementById("kpi-calls").textContent = tel.total_llm_calls ?? 0;
  document.getElementById("kpi-cost").textContent = `$${Number(tel.total_cost_usd || 0).toFixed(4)}`;
  document.getElementById("kpi-latency").textContent = `${tel.total_latency_ms || 0} ms`;
  document.getElementById("kpi-cits").textContent = (snap.citations || []).length;
  document.getElementById("kpi-conflicts").textContent = (snap.disagreements || []).length;

  renderApprovals(snap.pending_approvals || [], job.job_id);
  renderDisagreements(snap.disagreements || []);
  renderSteps(snap.latest_steps || [], snap.plan_versions || []);
  renderTabs(snap);
}

function renderApprovals(pending, jobId) {
  const sec = document.getElementById("approvals-section");
  const list = document.getElementById("approvals-list");
  if (!pending.length) {
    sec.classList.add("hidden");
    return;
  }
  sec.classList.remove("hidden");
  document.getElementById("pending-count-badge").textContent = `${pending.length} Pending`;
  list.innerHTML = pending
    .map(
      (ap) => `
      <div class="approval-card" data-apr="${esc(ap.approval_id)}">
        <div class="section-head">
          <div>
            <span class="mono-tag">${esc(ap.approval_id)}</span>
            <span class="pill pill-danger">${esc(ap.reason)}</span>
            <span class="pill pill-muted">Step ${esc(ap.step_id)}</span>
            <span class="pill pill-info">Confidence ${(ap.confidence * 100).toFixed(0)}%</span>
          </div>
          ${ap.idempotency_key ? `<span class="mono-tag">idem: ${esc(ap.idempotency_key)}</span>` : ""}
        </div>
        <p style="margin:6px 0;"><strong>${esc(ap.summary)}</strong></p>
        <pre>${esc(JSON.stringify(ap.proposed_action, null, 2))}</pre>
        <div style="margin-top:6px;">
          ${(ap.citations || [])
            .map((c) => `<span class="citation-pill">${esc(c.document)} @ ${esc(c.locator)}</span>`)
            .join("")}
        </div>
        <div class="approval-actions">
          <input type="text" class="apr-note" placeholder="Optional PM decision note / guidance..." />
          <button class="btn btn-ok btn-decide" data-decision="approve">Approve</button>
          <button class="btn btn-amber btn-decide" data-decision="override">Approve w/ Override</button>
          <button class="btn btn-danger btn-decide" data-decision="reject">Reject</button>
        </div>
      </div>`
    )
    .join("");

  list.querySelectorAll(".btn-decide").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".approval-card");
      const aprId = card.dataset.apr;
      const note = card.querySelector(".apr-note").value;
      const decision = btn.dataset.decision;
      btn.disabled = true;
      try {
        showToast(`Resuming LangGraph after ${decision} on ${aprId}...`);
        const snap = await api(`/api/jobs/${jobId}/approvals/${aprId}`, {
          method: "POST",
          body: JSON.stringify({ decision, note }),
        });
        renderSnapshot(snap);
        await loadJobs();
        showToast(`Decision '${decision}' applied cleanly.`);
      } catch (err) {
        showToast(`Error: ${err.message}`);
        btn.disabled = false;
      }
    });
  });
}

function renderDisagreements(conflicts) {
  const sec = document.getElementById("disagreements-section");
  const list = document.getElementById("disagreements-list");
  if (!conflicts.length) {
    sec.classList.add("hidden");
    return;
  }
  sec.classList.remove("hidden");
  list.innerHTML = conflicts
    .map(
      (c) => `
      <div class="conflict-card">
        <div class="section-head">
          <div>
            <span class="mono-tag">${esc(c.conflict_id)}</span>
            <strong>Entity: ${esc(c.entity_id)}</strong>
          </div>
          <span class="status-badge st-${esc(c.status)}">${esc(c.status)}</span>
        </div>
        <div class="conflict-grid">
          <div class="conflict-side">
            <strong>${esc(c.specialist_a)}</strong>
            <p>${esc(c.claim_a)}</p>
            <div>${(c.sources_a || []).map((s) => `<span class="citation-pill">${esc(s.document)} @ ${esc(s.locator)}</span>`).join("")}</div>
          </div>
          <div class="conflict-side">
            <strong>${esc(c.specialist_b)}</strong>
            <p>${esc(c.claim_b)}</p>
            <div>${(c.sources_b || []).map((s) => `<span class="citation-pill">${esc(s.document)} @ ${esc(s.locator)}</span>`).join("")}</div>
          </div>
        </div>
        <p class="muted" style="margin:8px 0 0;"><strong>Resolution:</strong> ${esc(c.resolution_rationale || "Pending human escalation")}</p>
      </div>`
    )
    .join("");
}

function renderSteps(steps, planVersions) {
  const latestPlan = planVersions[planVersions.length - 1];
  document.getElementById("plan-version-note").textContent = latestPlan
    ? `${planVersions.length} plan version(s) · ${latestPlan.replan_reason || latestPlan.goal_summary}`
    : "";

  const wrap = document.getElementById("steps-table-wrap");
  if (!steps.length) {
    wrap.innerHTML = `<p class="muted">No steps planned yet.</p>`;
    return;
  }
  wrap.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Step</th>
          <th>Kind / Actor</th>
          <th>Status</th>
          <th>Conf</th>
          <th>Summary &amp; Idempotency</th>
        </tr>
      </thead>
      <tbody>
        ${steps
          .map(
            (s) => `
          <tr>
            <td><strong>${esc(s.step_id)}</strong><br/><span class="muted">${esc(s.title)}</span></td>
            <td>
              <span class="pill pill-muted">${esc(s.step_kind)}</span><br/>
              <span class="mono-tag">${esc(s.target_name)}${s.tool_name ? "." + esc(s.tool_name) : ""}</span>
            </td>
            <td><span class="status-badge st-${esc(s.status)}">${esc(s.status)}</span></td>
            <td>${s.confidence != null ? `${(s.confidence * 100).toFixed(0)}%` : "—"}</td>
            <td>
              ${esc(s.output_summary || s.description)}
              ${s.idempotency_key ? `<br/><span class="citation-pill">idem: ${esc(s.idempotency_key)}</span>` : ""}
            </td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;
}

function renderTabs(snap) {
  const report = snap.report;
  const rEl = document.getElementById("tab-report");
  if (report) {
    rEl.innerHTML = `
      <p><strong>Executive Next-Day Brief (Confidence: ${(report.overall_confidence.score * 100).toFixed(0)}%):</strong></p>
      <p style="background:#f8fafc;padding:12px;border-radius:8px;border-left:4px solid #d97706;">${esc(report.executive_summary)}</p>
      <h3>Recommended Next-Day Actions</h3>
      <ul>${(report.recommended_next_day_actions || []).map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
      ${
        (report.missing_data_flags || []).length
          ? `<h3>Missing Data Flags (Never Fabricated)</h3><ul>${report.missing_data_flags.map((m) => `<li style="color:#b45309;">${esc(m)}</li>`).join("")}</ul>`
          : ""
      }
      <h3>Executed Side Effects (${(report.executed_actions || []).length}) · Skipped Duplicates (${(report.skipped_duplicate_actions || []).length})</h3>
      <pre>${esc(JSON.stringify({ executed: report.executed_actions, skipped_duplicates: report.skipped_duplicate_actions }, null, 2))}</pre>
    `;
  } else {
    rEl.innerHTML = `<p class="muted">Final report will be compiled once pending steps / human approvals complete.</p>`;
  }

  document.getElementById("tab-logs").innerHTML = `
    <table>
      <thead><tr><th>#</th><th>Day</th><th>Actor</th><th>Action</th><th>Status</th><th>Latency</th><th>Details</th></tr></thead>
      <tbody>
        ${(snap.action_logs || [])
          .map(
            (l) => `
          <tr>
            <td>${l.log_id}</td>
            <td>D${l.simulated_day}</td>
            <td><span class="mono-tag">${esc(l.actor)}</span></td>
            <td>${esc(l.action_type)}</td>
            <td><span class="status-badge st-${esc(l.status)}">${esc(l.status)}</span></td>
            <td>${l.latency_ms || 0} ms</td>
            <td><span class="muted">${esc(JSON.stringify(l.response || l.request).slice(0, 180))}</span></td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;

  document.getElementById("tab-citations").innerHTML = `
    <table>
      <thead><tr><th>Verified</th><th>Type</th><th>Document</th><th>Locator</th><th>Excerpt</th></tr></thead>
      <tbody>
        ${(snap.citations || [])
          .map(
            (c) => `
          <tr>
            <td>${c.verified ? "✅" : "❌"}</td>
            <td>${esc(c.source_type)}</td>
            <td><span class="mono-tag">${esc(c.document)}</span></td>
            <td><span class="citation-pill">${esc(c.locator)}</span></td>
            <td>${esc(c.excerpt)}</td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;

  document.getElementById("tab-events").innerHTML = (snap.events || []).length
    ? `<table>
        <thead><tr><th>Day</th><th>Event ID</th><th>Type</th><th>Status</th><th>Description</th></tr></thead>
        <tbody>${snap.events
          .map(
            (e) => `<tr><td>D${e.simulated_day}</td><td class="mono-tag">${esc(e.event_id)}</td><td>${esc(e.event_type)}</td><td><span class="status-badge st-VERIFIED">${esc(e.status)}</span></td><td>${esc(e.description)}</td></tr>`
          )
          .join("")}</tbody></table>`
    : `<p class="muted">No simulated-day events yet. Click "Advance Sim Day (+1)" to inject Day 2..4 replies, slips, tool outages, and forced restarts.</p>`;

  document.getElementById("tab-json").innerHTML = `
    <pre>${esc(JSON.stringify(snap.report || snap, null, 2))}</pre>`;
}

// Event Listeners
document.getElementById("btn-start-job").addEventListener("click", async () => {
  const objective = document.getElementById("objective-input").value.trim();
  const threshold = parseFloat(document.getElementById("threshold-input").value || "0.75");
  if (!objective) {
    showToast("Enter a plain-English procurement job first.");
    return;
  }
  const btn = document.getElementById("btn-start-job");
  btn.disabled = true;
  btn.textContent = "Planning & Executing...";
  try {
    const snap = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify({ objective, confidence_threshold: threshold }),
    });
    selectedJobId = snap.job.job_id;
    renderSnapshot(snap);
    await loadJobs();
    showToast(`Job ${snap.job.job_id} status: ${snap.job.status}`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Launch Amber Computer";
  }
});

document.getElementById("btn-advance-day").addEventListener("click", async () => {
  if (!selectedJobId) return;
  const btn = document.getElementById("btn-advance-day");
  btn.disabled = true;
  try {
    showToast("Advancing simulated day & injecting multi-day events...");
    const data = await api(`/api/jobs/${selectedJobId}/advance-day`, {
      method: "POST",
      body: JSON.stringify({ auto_resume: true }),
    });
    renderSnapshot(data.snapshot);
    await loadJobs();
    showToast(data.advance_result.summary);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("btn-simulate-restart").addEventListener("click", async () => {
  if (!selectedJobId) return;
  try {
    showToast("Destroying orchestrator & cold-restarting from SQLite...");
    const snap = await api(`/api/jobs/${selectedJobId}/simulate-restart`, { method: "POST" });
    renderSnapshot(snap);
    await loadJobs();
    showToast("Cold restart succeeded with zero duplicate actions.");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
});

document.getElementById("btn-resume-job").addEventListener("click", async () => {
  if (!selectedJobId) return;
  try {
    const snap = await api(`/api/jobs/${selectedJobId}/resume`, { method: "POST" });
    renderSnapshot(snap);
    await loadJobs();
    showToast("Job resumed.");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
});

document.getElementById("btn-reset-workspace").addEventListener("click", async () => {
  try {
    const res = await api("/api/workspace/reset", { method: "POST" });
    showToast(`Dataset reset: ${res.dataset.submittals} submittals, ${res.dataset.emails} emails.`);
  } catch (err) {
    showToast(`Reset error: ${err.message}`);
  }
});

document.getElementById("btn-refresh-jobs").addEventListener("click", loadJobs);

document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    tab.classList.add("active");
    document.getElementById(`tab-${tab.dataset.tab}`).classList.add("active");
  });
});

(async function init() {
  await loadHeaderAndManifests();
  await loadJobs();
})();
