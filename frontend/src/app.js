'use strict';

const state = {
  targetType: 'phone',
  tools: [],
  presets: {},
  currentJobId: null,
  currentJobPayload: null,
  pollTimer: null,
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

function escapeText(value) {
  return String(value ?? '');
}

function setNotice(message, kind = 'error') {
  const notice = $('#notice');
  notice.textContent = message;
  notice.className = `notice notice-${kind}`;
  if (!message) notice.classList.add('hidden');
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const payload = await response.json();
      detail = typeof payload.detail === 'string' ? payload.detail : JSON.stringify(payload.detail || payload);
    } catch (_) {
      // Keep the HTTP status when the response has no JSON body.
    }
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

function badgeClass(status) {
  if (status === 'completed' || status === 'done') return 'badge-success';
  if (status === 'error') return 'badge-error';
  if (status === 'running') return 'badge-warning';
  return 'badge-pending';
}

function formatDate(value) {
  if (!value) return '-';
  return new Intl.DateTimeFormat('fr-FR', { dateStyle: 'short', timeStyle: 'medium' }).format(new Date(value));
}

function detectType(value) {
  const target = value.trim();
  if (/^\+?[0-9][0-9\s().-]{7,}$/.test(target)) return 'phone';
  if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(target)) return 'email';
  if (/^(?:https?:\/\/)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:\/.*)?$/i.test(target)) return 'domain';
  return 'username';
}

function selectType(type, applyPreset = false) {
  state.targetType = type;
  $$('#target-types button').forEach((button) => button.classList.toggle('active', button.dataset.type === type));
  if (applyPreset) selectPreset();
}

function renderTools() {
  const grid = $('#tools-grid');
  grid.replaceChildren();
  state.tools.forEach((tool) => {
    const label = document.createElement('label');
    label.className = 'tool-option';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.name = 'tools';
    input.value = tool;
    const marker = document.createElement('span');
    marker.className = 'tool-marker';
    const name = document.createElement('span');
    name.textContent = tool;
    label.append(input, marker, name);
    grid.append(label);
  });
  selectPreset();
}

function selectPreset() {
  const selected = new Set(state.presets[state.targetType] || []);
  $$('input[name="tools"]').forEach((input) => { input.checked = selected.has(input.value); });
}

async function loadHealth() {
  try {
    await api('/api/health');
    $('#health-dot').classList.add('online');
    $('#health-label').textContent = 'API opérationnelle';
  } catch (error) {
    $('#health-dot').classList.remove('online');
    $('#health-label').textContent = 'API indisponible';
  }
}

async function loadCatalog() {
  const data = await api('/api/tools');
  state.tools = data.tools || [];
  state.presets = data.presets || {};
  renderTools();
}

async function loadStats() {
  const stats = await api('/api/stats');
  ['total', 'running', 'completed', 'errors'].forEach((key) => {
    $(`#stat-${key}`).textContent = stats[key] || 0;
  });
}

async function loadHistory() {
  const tbody = $('#history-body');
  try {
    const data = await api('/api/scans?page=1&per_page=20');
    tbody.replaceChildren();
    if (!data.items.length) {
      const row = tbody.insertRow();
      const cell = row.insertCell();
      cell.colSpan = 6;
      cell.className = 'muted';
      cell.textContent = 'Aucun scan enregistré.';
      return;
    }
    data.items.forEach((job) => {
      const row = tbody.insertRow();
      row.insertCell().textContent = `#${job.job_id}`;
      row.insertCell().textContent = escapeText(job.target);
      row.insertCell().textContent = escapeText(job.target_type);
      const statusCell = row.insertCell();
      const badge = document.createElement('span');
      badge.className = `badge ${badgeClass(job.status)}`;
      badge.textContent = job.status;
      statusCell.append(badge);
      row.insertCell().textContent = formatDate(job.created_at);
      const actionCell = row.insertCell();
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'text-button';
      button.textContent = 'Ouvrir';
      button.addEventListener('click', (event) => {
        event.stopPropagation();
        openJob(job.job_id, true, true);
      });
      actionCell.append(button);
      row.classList.add('history-row');
      row.tabIndex = 0;
      row.addEventListener('click', () => openJob(job.job_id, true, true));
      row.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') openJob(job.job_id, true, true);
      });
    });
  } catch (error) {
    tbody.innerHTML = '<tr><td colspan="6" class="muted">Historique indisponible.</td></tr>';
  }
}

function resultSummary(result) {
  const raw = result.raw_data && typeof result.raw_data === 'object' ? result.raw_data : {};
  const payload = raw.raw_data && typeof raw.raw_data === 'object' ? raw.raw_data : raw;
  if (result.status === 'pending') return 'En attente de lancement.';
  if (result.status === 'running') return 'Source en cours d’exécution.';
  const error = raw.error || payload.error;
  if (error) return `Échec: ${error}`;
  const found = Array.isArray(payload.found) ? payload.found : (Array.isArray(raw.found) ? raw.found : []);
  const count = payload.total_found ?? raw.total_found ?? payload.filtered_count ?? raw.filtered_count;
  if (found.length) return `${found.length} correspondance(s): ${found.slice(0, 5).join(', ')}`;
  if (Number.isFinite(count)) return `${count} correspondance(s) vérifiée(s).`;
  if (payload.country) return `Pays détecté: ${payload.country}.`;
  if (raw.found === true) return 'La source a retourné des informations exploitables.';
  return result.status === 'done' ? 'Exécution réussie, aucune observation positive structurée.' : 'Aucun résultat disponible.';
}

function renderJob(job, tools) {
  $('#empty-state').classList.add('hidden');
  $('#job-view').classList.remove('hidden');
  $('#job-id').textContent = `#${job.job_id}`;
  $('#job-target').textContent = job.target;
  $('#job-type').textContent = job.target_type;
  const status = $('#job-status');
  status.textContent = job.status;
  status.className = `badge ${badgeClass(job.status)}`;

  const completed = job.tools_done + job.tools_error;
  const total = Math.max(job.tools_total, 0);
  const percent = total ? Math.min(100, Math.round((completed / total) * 100)) : 0;
  $('#progress-label').textContent = `${completed} / ${total}`;
  $('#progress-bar').style.width = `${percent}%`;

  const message = $('#job-message');
  if (job.error_msg) {
    message.textContent = job.error_msg;
    message.classList.remove('hidden');
    message.classList.toggle('job-message-error', job.status === 'error');
  } else {
    message.textContent = '';
    message.classList.add('hidden');
    message.classList.remove('job-message-error');
  }

  const context = job.context || {};
  const hasContext = context.country || context.country_code || context.carrier || job.confidence;
  $('#context-card').classList.toggle('hidden', !hasContext);
  $('#context-country').textContent = context.country || '-';
  $('#context-country-code').textContent = context.country_code || '-';
  $('#context-carrier').textContent = context.carrier || '-';
  $('#context-confidence').textContent = `${job.confidence || 0}%`;

  const geoCard = $('#geo-card');
  if (job.fused_geo && Number.isFinite(job.fused_geo.latitude) && Number.isFinite(job.fused_geo.longitude)) {
    const geo = job.fused_geo;
    geoCard.classList.remove('hidden');
    $('#geo-lat').textContent = Number(geo.latitude).toFixed(6);
    $('#geo-lon').textContent = Number(geo.longitude).toFixed(6);
    $('#geo-precision').textContent = geo.precision_meters ? `± ${Number(geo.precision_meters).toLocaleString('fr-FR')} m` : 'Non précisée';
    $('#geo-source').textContent = geo.coordinate_source || 'OSINT';
    $('#geo-approx').textContent = geo.is_approximate ? 'Approximation' : 'Coordonnée directe';
    $('#geo-approx').className = `badge ${geo.is_approximate ? 'badge-warning' : 'badge-success'}`;
    $('#maps-link').href = `https://www.google.com/maps/search/${geo.latitude},${geo.longitude}`;
  } else {
    geoCard.classList.add('hidden');
  }

  const container = $('#tool-results');
  container.replaceChildren();
  (tools || []).forEach((result) => {
    const details = document.createElement('details');
    details.className = 'tool-result';
    details.open = result.status === 'error';
    const summary = document.createElement('summary');
    const name = document.createElement('strong');
    name.textContent = result.tool;
    const metadata = document.createElement('span');
    metadata.className = `badge ${badgeClass(result.status)}`;
    metadata.textContent = result.status;
    summary.append(name, metadata);
    const meta = document.createElement('p');
    meta.className = 'result-meta';
    const duration = result.duration_s == null ? '—' : `${Number(result.duration_s).toFixed(2)}s`;
    meta.textContent = `Confiance: ${result.confidence ?? 0}% | Durée: ${duration}`;
    const digest = document.createElement('p');
    digest.className = `result-digest ${result.status === 'error' ? 'result-digest-error' : ''}`;
    digest.textContent = resultSummary(result);
    const rawDetails = document.createElement('details');
    rawDetails.className = 'raw-result';
    const rawSummary = document.createElement('summary');
    rawSummary.textContent = 'Données techniques brutes';
    const pre = document.createElement('pre');
    pre.textContent = JSON.stringify(result.raw_data || {}, null, 2);
    rawDetails.append(rawSummary, pre);
    details.append(summary, meta, digest, rawDetails);
    container.append(details);
  });
  if (!tools || !tools.length) {
    const message = document.createElement('p');
    message.className = 'muted';
    message.textContent = 'Les résultats des outils apparaîtront ici.';
    container.append(message);
  }
}

async function fetchJob(jobId) {
  const [job, toolData] = await Promise.all([
    api(`/api/scan/${jobId}`),
    api(`/api/scan/${jobId}/tools`),
  ]);
  state.currentJobPayload = { job, tools: toolData.tools || [] };
  renderJob(job, toolData.tools);
  return job;
}

async function openJob(jobId, poll = true, focus = false) {
  state.currentJobId = jobId;
  setNotice('');
  window.history.replaceState({}, '', `?job=${jobId}`);
  try {
    const job = await fetchJob(jobId);
    if (focus) $('#job-view').scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (poll && ['pending', 'running'].includes(job.status)) startPolling(jobId);
    else stopPolling();
  } catch (error) {
    setNotice(`Impossible de charger le job: ${error.message}`);
  }
}

function stopPolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = null;
  $('#submit-button').disabled = false;
  $('#submit-button').textContent = "Lancer l'analyse";
}

function startPolling(jobId) {
  stopPolling();
  $('#submit-button').disabled = true;
  $('#submit-button').textContent = 'Analyse en cours...';
  state.pollTimer = setInterval(async () => {
    try {
      const job = await fetchJob(jobId);
      if (!['pending', 'running'].includes(job.status)) {
        stopPolling();
        await Promise.all([loadStats(), loadHistory()]);
        if (job.status === 'error') setNotice(job.error_msg || "L'analyse s'est terminée avec une erreur.");
      }
    } catch (error) {
      stopPolling();
      setNotice(`Suivi interrompu: ${error.message}`);
    }
  }, 2000);
}

function exportCurrentJob() {
  if (!state.currentJobPayload) {
    setNotice('Aucun résultat à exporter.');
    return;
  }
  const blob = new Blob([JSON.stringify(state.currentJobPayload, null, 2)], { type: 'application/json' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = `aura-loc-job-${state.currentJobPayload.job.job_id}.json`;
  link.click();
  URL.revokeObjectURL(link.href);
}

async function submitScan(event) {
  event.preventDefault();
  setNotice('');
  const target = $('#target').value.trim();
  const tools = $$('input[name="tools"]:checked').map((input) => input.value);
  if (!target || !tools.length) {
    setNotice('Renseignez une cible et sélectionnez au moins un outil.');
    return;
  }
  if (!$('#authorized').checked) {
    setNotice("Vous devez confirmer que l'analyse est autorisée.");
    return;
  }
  $('#submit-button').disabled = true;
  $('#submit-button').textContent = 'Démarrage...';
  try {
    const created = await api('/api/scan', {
      method: 'POST',
      body: JSON.stringify({ target, target_type: state.targetType, tools, enable_geolocation: true }),
    });
    setNotice(`Job #${created.job_id} démarré avec ${created.tools.length} outil(s).`, 'success');
    await Promise.all([openJob(created.job_id, true, true), loadStats(), loadHistory()]);
  } catch (error) {
    $('#submit-button').disabled = false;
    $('#submit-button').textContent = "Lancer l'analyse";
    setNotice(`Échec du lancement: ${error.message}`);
  }
}

async function initialize() {
  $('#scan-form').addEventListener('submit', submitScan);
  $('#preset-button').addEventListener('click', selectPreset);
  $('#refresh-history').addEventListener('click', loadHistory);
  $('#refresh-job').addEventListener('click', () => state.currentJobId && openJob(state.currentJobId));
  $('#export-job').addEventListener('click', exportCurrentJob);
  $$('#target-types button').forEach((button) => button.addEventListener('click', () => selectType(button.dataset.type, true)));
  $('#target').addEventListener('change', (event) => selectType(detectType(event.target.value), true));

  await loadHealth();
  try {
    await Promise.all([loadCatalog(), loadStats(), loadHistory()]);
    const requestedJob = Number(new URLSearchParams(window.location.search).get('job'));
    if (Number.isInteger(requestedJob) && requestedJob > 0) await openJob(requestedJob);
  } catch (error) {
    setNotice(`Initialisation incomplète: ${error.message}`);
  }
  setInterval(loadHealth, 30000);
  setInterval(loadStats, 15000);
}

document.addEventListener('DOMContentLoaded', initialize);
