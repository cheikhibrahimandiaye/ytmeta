const $ = (id) => document.getElementById(id);
let jobId = null;
let timer = null;

/**
 * Une ligne = un lien, avec un nombre de vidéos optionnel à la fin.
 * "https://youtube.com/@chaine 30" -> {url, limit: 30}
 * "https://youtube.com/@chaine"    -> {url, limit: valeur par défaut}
 */
function parseLines(text, fallback) {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const m = line.match(/^(.*?)[\s,;]+(\d+)$/);
      if (m) return { url: m[1].trim(), limit: parseInt(m[2], 10) };
      return { url: line, limit: fallback };
    });
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function renderPreview(rows) {
  const body = $("preview").querySelector("tbody");
  body.innerHTML = rows
    .map((r) => {
      const tags = (r.tags || []).slice(0, 4).join(", ");
      const chars = r.transcript_chars || 0;
      let transcript;
      if (chars) {
        transcript = `${escapeHtml(r.transcript_preview)}… <em>(${chars} car., ${escapeHtml(r.transcript_lang)}, ${escapeHtml(r.transcript_source)})</em>`;
      } else if (r.transcript_source === "failed") {
        // Des sous-titres existent mais YouTube a bloqué le téléchargement.
        transcript = "<em class='warn'>échec — réessaie avec moins de simultanés</em>";
      } else {
        transcript = "<em>pas de sous-titres</em>";
      }
      return `<tr>
        <td>${escapeHtml(r.channel_name)}</td>
        <td>${escapeHtml(r.title)}</td>
        <td>${escapeHtml(r.upload_date)}</td>
        <td>${escapeHtml(r.duration_hms)}</td>
        <td>${r.view_count == null ? "" : r.view_count.toLocaleString("fr-FR")}</td>
        <td>${escapeHtml(tags)}</td>
        <td>${transcript}</td>
      </tr>`;
    })
    .join("");
}

function showErrors(errors) {
  const box = $("errbox");
  const list = errors || [];
  if (!list.length) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  $("errcount").textContent = list.length;
  $("errors").innerHTML = list.map((e) => `<li>${escapeHtml(e)}</li>`).join("");
}

function finish(job) {
  clearInterval(timer);
  $("progress").classList.add("hidden");
  $("result").classList.remove("hidden");
  $("start").disabled = false;

  const ok = (job.preview || []).length;
  $("summary").textContent =
    `${job.total} vidéo(s) extraite(s), regroupées dans un seul fichier JSON.` +
    (ok ? ` Aperçu des ${ok} premières ci-dessous.` : "");
  showErrors(job.errors);
  renderPreview(job.preview || []);
}

async function poll() {
  const res = await fetch(`/api/jobs/${jobId}`);
  if (!res.ok) return;
  const job = await res.json();

  const pct = job.total ? Math.round((job.done / job.total) * 100) : 0;
  $("fill").style.width = `${pct}%`;

  if (job.status === "listing") {
    $("status").textContent = `Lecture des chaînes… ${job.done}/${job.total}`;
  } else if (job.status === "running") {
    $("status").textContent = `Extraction ${job.done}/${job.total} (${pct} %)`;
  }
  $("current").textContent = job.current || "";

  if (job.status === "done") finish(job);
  if (job.status === "error") {
    clearInterval(timer);
    $("start").disabled = false;
    $("status").textContent = "Échec de l'extraction.";
    $("result").classList.remove("hidden");
    showErrors(job.errors);
  }
}

$("start").addEventListener("click", async () => {
  const entries = parseLines($("links").value, parseInt($("limit").value, 10) || 10);
  if (!entries.length) {
    alert("Ajoute au moins un lien de chaîne.");
    return;
  }

  $("start").disabled = true;
  $("result").classList.add("hidden");
  $("progress").classList.remove("hidden");
  $("fill").style.width = "0%";
  $("status").textContent = "Préparation…";
  $("current").textContent = "";

  const res = await fetch("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ entries, workers: parseInt($("workers").value, 10) || 4 }),
  });

  if (!res.ok) {
    $("start").disabled = false;
    $("status").textContent = "Erreur : " + (await res.text());
    return;
  }

  jobId = (await res.json()).job_id;
  timer = setInterval(poll, 1500);
  poll();
});

$("download").addEventListener("click", () => {
  if (jobId) window.location.href = `/api/jobs/${jobId}/download`;
});
