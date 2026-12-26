const $ = (id) => document.getElementById(id);
let STATUSES = [];
let lastScore = null;

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Request failed");
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function loadProfile() {
  const { profile, statuses } = await api("/api/profile");
  STATUSES = statuses;
  $("profile-line").textContent =
    `${profile.name} · ${profile.title} · ${profile.years_experience} yrs · ${profile.location} · notice: ${profile.notice_period}`;
}

async function loadPlan() {
  const { actions } = await api("/api/plan");
  $("plan").innerHTML = actions.length
    ? actions.map((a) => `<li><strong>${esc(a.action)}</strong><br><span class="muted">${esc(a.why)}</span></li>`).join("")
    : "<li>Nothing urgent. Find one new strong-match role and draft it.</li>";
}

async function loadTracker() {
  const { applications } = await api("/api/applications");
  $("tracker").innerHTML = applications.map((a) => `
    <div class="app-row">
      <div><strong>${esc(a.company)}</strong><div class="notes">${esc(a.notes || "")}</div></div>
      <div>${esc(a.role)}<div class="notes">
        ${a.event_date ? "Date: " + esc(a.event_date) : ""}
        ${a.deadline ? " · Deadline: " + esc(a.deadline) : ""}
        ${a.score != null ? " · Match: " + esc(a.score) + "/100" : ""}
      </div></div>
      <select data-id="${a.id}">
        ${STATUSES.map((s) => `<option ${s === a.status ? "selected" : ""}>${esc(s)}</option>`).join("")}
      </select>
    </div>`).join("");
  document.querySelectorAll("#tracker select").forEach((sel) => {
    sel.addEventListener("change", async () => {
      await api(`/api/applications/${sel.dataset.id}/status`, {
        method: "POST", body: JSON.stringify({ status: sel.value }),
      });
      loadPlan();
    });
  });
}

let foundJobs = [];
let resumeAttachment = null;
let previewItemId = null;

$("email-template").value = `Dear Hiring Team,

I am writing to apply for the {role} position at {company}. I am a {title} based in {location} with {years} years of commercial experience. {skills_sentence}

Relevant highlights:
{highlights}

Portfolio: {portfolio}
GitHub: {github}

Notice period: {notice_period}.
{salary_line}
I would welcome the opportunity to discuss how my experience fits your team. My CV is attached for your review.

Best regards,
{name}
{title} | {location}
{email}

[Draft only - review, attach your CV, and send it yourself.]`;

$("resume-file").addEventListener("change", () => {
  const file = $("resume-file").files[0];
  if (!file) { resumeAttachment = null; return; }
  const reader = new FileReader();
  reader.onload = async () => {
    const b64 = String(reader.result).split(",")[1];
    resumeAttachment = { name: file.name, content_base64: b64 };
    $("resume-status").textContent = "Reading resume…";
    try {
      const result = await api("/api/resume-extract", {
        method: "POST",
        body: JSON.stringify({ name: file.name, content_base64: b64 }),
      });
      $("resume-text").value = result.text;
      const d = result.detected;
      $("resume-status").textContent =
        `Resume loaded: ${d.name}, ${d.title}, ${d.years_experience} yrs · skills detected: ${d.skills.join(", ")}. ` +
        "This same file will be attached to approved emails.";
    } catch (err) {
      $("resume-status").textContent = err.message +
        " The file is still attached to emails; paste its text above for matching.";
    }
  };
  reader.readAsDataURL(file);
});

function matchPayload() {
  return {
    resume_text: $("resume-text").value,
    template: $("email-template").value,
    expected_salary: salaryText(),
  };
}

$("find-btn").addEventListener("click", async () => {
  const btn = $("find-btn");
  btn.disabled = true; btn.textContent = "Searching live boards…";
  $("find-status").textContent = "";
  try {
    const result = await api("/api/find-jobs", {
      method: "POST",
      body: JSON.stringify({
        force_refresh: $("force-refresh").checked,
        min_score: Number($("min-score").value),
        eligible_only: $("eligible-only").checked,
        scope: $("scope").value,
        ...matchPayload(),
      }),
    });
    foundJobs = result.jobs;
    $("portal-links").innerHTML = (result.portal_links || []).length
      ? `<p class="notes"><strong>Portals without a public API</strong> (LinkedIn, Facebook,
         Bdjobs…): open the ready-made search, then paste any JD into the analyzer below.<br>` +
        result.portal_links.map((l) =>
          `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.name)}</a>`).join(" · ") +
        "</p>"
      : "";
    $("find-status").textContent =
      `Scanned ${result.total_scanned} live listings · ${result.relevant} relevant to this resume (${result.profession || "your field"}) · ` +
      (result.from_cache ? "from cache (refreshes every 6 hours)" : "fresh from the job boards") +
      ` · tools: ${result.tools_used.join(" → ")}` +
      (result.errors && result.errors.length ? ` · unavailable: ${result.errors.join("; ")}` : "");
    $("job-results").innerHTML = foundJobs.length ? foundJobs.map((j, i) => `
      <div class="app-row">
        <div><strong>${esc(j.title)}</strong>
          <div class="notes">${esc(j.company)} · via ${esc(j.source)}${j.region ? " · " + esc(j.region) : ""}${j.posted ? " · " + esc(j.posted) : ""}</div>
          <div class="notes">${esc(j.location_note)}${j.location ? " (" + esc(j.location) + ")" : ""}</div>
          <div class="notes">Matched: ${esc(j.matched.join(", ") || "—")}${j.gaps.length ? " · Gaps: " + esc(j.gaps.join(", ")) : ""}</div>
          <div class="notes">${(j.breakdown || []).map((b) =>
            `${esc(b.label)} ${b.score}/${b.max}`).join(" · ")}</div>
          <details><summary>Email draft for this job</summary>
            <p class="notes"><strong>${esc(j.draft_subject)}</strong></p>
            <textarea rows="10" readonly>${esc(j.draft_body)}</textarea>
          </details>
          <label>Recipient email (company HR)
            <input data-recipient="${i}" placeholder="hr@company.com"></label>
        </div>
        <div><span class="chip ${j.score >= 55 ? "ok" : ""}">${j.score}% · ${esc(j.verdict)}</span>
          <div class="notes"><a href="${esc(j.url)}" target="_blank" rel="noopener">View on ${esc(j.source)}</a></div>
        </div>
        <div>
          <button data-analyze="${i}">Analyze &amp; draft</button>
          <button data-preview="${i}" class="primary" style="margin-top:8px">Preview &amp; approve email</button>
        </div>
      </div>`).join("")
      : "<p>No roles passed your filters right now. Lower the minimum match or try again later.</p>";
    document.querySelectorAll("[data-analyze]").forEach((b) => {
      b.addEventListener("click", () => {
        const job = foundJobs[Number(b.dataset.analyze)];
        $("company").value = job.company;
        $("role").value = job.title;
        $("jd").value = job.description;
        document.getElementById("analyzer").scrollIntoView({ behavior: "smooth" });
        $("analyze-btn").click();
      });
    });
    document.querySelectorAll("[data-preview]").forEach((b) => {
      b.addEventListener("click", async () => {
        const i = Number(b.dataset.preview);
        const job = foundJobs[i];
        const recipient = document.querySelector(`[data-recipient="${i}"]`).value;
        try {
          const { item } = await api("/api/outbox", {
            method: "POST",
            body: JSON.stringify({
              company: job.company, role: job.title, job_url: job.url,
              score: job.score, recipient_email: recipient,
              subject: job.draft_subject, body: job.draft_body,
              attachment: resumeAttachment,
            }),
          });
          showPreview(item);
          loadOutbox();
          document.getElementById("outbox-card").scrollIntoView({ behavior: "smooth" });
        } catch (err) { alert(err.message); }
      });
    });
  } catch (err) {
    $("find-status").textContent = err.message;
  } finally {
    btn.disabled = false; btn.textContent = "Find jobs for me";
  }
});

$("sample-btn").addEventListener("click", () => {
  $("company").value = "Example Tech Ltd";
  $("role").value = "Laravel Developer";
  $("jd").value =
`We are hiring a Laravel Developer with 3+ years of experience in PHP and Laravel.
You will build REST APIs, ERP and POS modules, and integrate payment gateways
(bKash, Stripe) with MySQL. Experience with Git, JavaScript, and unit tests is
expected. Docker experience is a plus.`;
});

$("analyze-btn").addEventListener("click", async () => {
  const btn = $("analyze-btn");
  btn.disabled = true; btn.textContent = "Agent working…";
  try {
    const { analysis, draft, tools_used } = await api("/api/analyze", {
      method: "POST",
      body: JSON.stringify({
        company: $("company").value, role: $("role").value,
        jd: $("jd").value, ...matchPayload(),
      }),
    });
    lastScore = analysis.score;
    $("analysis").hidden = false;
    $("score-num").textContent = analysis.score;
    $("score-bar").style.width = analysis.score + "%";
    $("verdict").textContent = analysis.verdict;
    $("recommendation").textContent = analysis.recommendation;
    const e = analysis.experience;
    $("exp-line").textContent =
      `Experience: JD asks ${e.required_years ?? "—"} yrs · you have ${e.your_years} yrs · ${e.fit}`;
    $("matched").innerHTML = analysis.matched.length
      ? analysis.matched.map((m) => `<li><strong>${esc(m.skill)}</strong> — ${esc(m.evidence)}</li>`).join("")
      : "<li>No known skills detected in this JD.</li>";
    $("gaps").innerHTML = analysis.gaps.length
      ? analysis.gaps.map((g) => `<span class="chip">${esc(g.skill)}</span>`).join("")
      : '<span class="chip ok">No gaps detected</span>';
    $("red-flags").innerHTML = analysis.red_flags.map((f) => `<p>⚠ ${esc(f)}</p>`).join("");
    $("draft-subject").textContent = "Subject: " + draft.subject;
    $("draft").value = draft.body;
    $("tools-line").textContent = "Tools used: " + tools_used.join(" → ");
  } catch (err) {
    alert(err.message);
  } finally {
    btn.disabled = false; btn.textContent = "Run agent: analyze + draft";
  }
});

$("copy-btn").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("draft").value);
  $("copy-btn").textContent = "Copied ✓";
  setTimeout(() => ($("copy-btn").textContent = "Copy draft"), 1500);
});

$("save-btn").addEventListener("click", async () => {
  await api("/api/applications", {
    method: "POST",
    body: JSON.stringify({
      company: $("company").value || "Unknown company",
      role: $("role").value || "Unknown role",
      status: "Draft - unsent", score: lastScore,
    }),
  });
  await Promise.all([loadTracker(), loadPlan()]);
  $("save-btn").textContent = "Saved to tracker ✓";
  setTimeout(() => ($("save-btn").textContent = "Save to tracker as draft"), 1500);
});

$("enhance-btn").addEventListener("click", async () => {
  const btn = $("enhance-btn");
  btn.disabled = true; btn.textContent = "Asking Gemini…";
  try {
    const { draft } = await api("/api/enhance", {
      method: "POST",
      body: JSON.stringify({ draft: $("draft").value, jd: $("jd").value }),
    });
    $("draft").value = draft;
  } catch (err) {
    alert(err.message);
  } finally {
    btn.disabled = false; btn.textContent = "Enhance with Gemini (optional)";
  }
});

async function sendChat() {
  const input = $("chat-input");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  const log = $("chat-log");
  log.insertAdjacentHTML("beforeend", `<div class="msg user">${esc(message)}</div>`);
  try {
    const { reply, tools_used } = await api("/api/chat", {
      method: "POST", body: JSON.stringify({ message }),
    });
    log.insertAdjacentHTML("beforeend",
      `<div class="msg agent">${esc(reply)}<span class="tools">Tools: ${esc((tools_used || []).join(" → "))}</span></div>`);
  } catch (err) {
    log.insertAdjacentHTML("beforeend", `<div class="msg agent">${esc(err.message)}</div>`);
  }
  log.scrollTop = log.scrollHeight;
}
$("chat-send").addEventListener("click", sendChat);
$("chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter") sendChat(); });
$("refresh-plan").addEventListener("click", loadPlan);

Promise.all([loadProfile(), loadPlan(), loadTracker()]);


function showPreview(item) {
  previewItemId = item.id;
  $("preview").hidden = false;
  $("pv-to").textContent = item.recipient_email || "(enter recipient email)";
  $("pv-subject").textContent = item.subject;
  $("pv-attachment").textContent = item.attachment_name || "No resume attached";
  $("pv-job").textContent = `${item.role} at ${item.company} · match ${item.score}% · ${item.job_url}`;
  $("pv-body").value = item.body;
  $("pv-result").textContent = item.smtp_configured === false
    ? "Note: SMTP is not configured yet (.env), so sending will wait until you add it. Scheduling still works."
    : "";
}

async function loadOutbox() {
  const { items, smtp_configured } = await api("/api/outbox");
  $("outbox-status").textContent = items.length
    ? `${items.length} draft(s) in outbox · SMTP ${smtp_configured ? "configured" : "not configured yet (see .env.example)"}`
    : "No drafts yet. Find jobs, then Preview & approve email on a match.";
  $("outbox").innerHTML = items.map((it) => `
    <div class="app-row">
      <div><strong>${esc(it.role)}</strong> at ${esc(it.company)}
        <div class="notes">To: ${esc(it.recipient_email || "—")} · match ${esc(it.score)}%
        ${it.attachment_name ? " · 📎 " + esc(it.attachment_name) : ""}
        ${it.scheduled_at ? " · scheduled " + esc(it.scheduled_at) : ""}
        ${it.error ? " · ⚠ " + esc(it.error) : ""}</div></div>
      <div><span class="chip ${it.status === "sent" ? "ok" : ""}">${esc(it.status)}</span></div>
      <button data-outbox-preview="${it.id}">Preview</button>
    </div>`).join("");
  document.querySelectorAll("[data-outbox-preview]").forEach((b) => {
    b.addEventListener("click", () => {
      const item = items.find((x) => x.id === Number(b.dataset.outboxPreview));
      showPreview({ ...item, smtp_configured });
    });
  });
}

async function approve(action) {
  if (!previewItemId) return;
  const payload = { action, recipient_email: $("pv-to").textContent };
  if (action === "schedule") payload.scheduled_at = $("pv-when").value;
  try {
    const { item } = await api(`/api/outbox/${previewItemId}/approve`, {
      method: "POST", body: JSON.stringify(payload),
    });
    $("pv-result").textContent =
      item.status === "sent" ? `Sent to ${item.recipient_email} with resume attached.`
      : item.status === "scheduled" ? `Approved and scheduled for ${item.scheduled_at}. The agent will send it then.`
      : `Approved, but sending failed: ${item.error}`;
    loadOutbox();
  } catch (err) { $("pv-result").textContent = err.message; }
}
$("pv-send").addEventListener("click", () => approve("send_now"));
$("pv-schedule").addEventListener("click", () => approve("schedule"));
$("pv-close").addEventListener("click", () => { $("preview").hidden = true; });
loadOutbox();

let convertedSalary = "";
function salaryText() { return convertedSalary; }
async function updateSalaryPreview() {
  const amount = Number($("salary-amount").value || 0);
  const from = $("salary-from").value, to = $("salary-to").value;
  if (!amount) { convertedSalary = ""; $("salary-preview").textContent = ""; return; }
  try {
    const r = await api("/api/convert-salary", {method: "POST",
      body: JSON.stringify({amount, from_currency: from, to_currency: to})});
    const fmt = (n) => n.toLocaleString(undefined, {maximumFractionDigits: 0});
    convertedSalary = `${fmt(r.converted)} ${to}/month`;
    $("salary-preview").textContent = from === to
      ? `Salary line in drafts: ${convertedSalary}`
      : `${fmt(amount)} ${from}/month = ${convertedSalary} (${r.source}). ` +
        `Drafts will use the converted amount.`;
  } catch (e) { $("salary-preview").textContent = e.message; }
}
["salary-amount","salary-from","salary-to"].forEach(id =>
  $(id).addEventListener("change", updateSalaryPreview));
updateSalaryPreview();
