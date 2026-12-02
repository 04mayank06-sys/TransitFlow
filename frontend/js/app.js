import { banner, button, detail, empty, errorMarkup, escape, escapeId, head, icon, label, number, options, panel, pill, readableDate, routeLink, safeLink, source, stamp, status, table, title } from './ui.js';
import { disposeGraphics } from './graphics.js';
import { overview, reports } from './overview.js';
import { alternativeDetails, forecast, optimization } from './planning.js';
import { fleet, geography, operations, routeForm, routes, vehicleForm } from './network.js';

const workspace = document.getElementById('workspace');
const sidebar = document.getElementById('sidebar');
const topbar = document.getElementById('topbar');
const dialog = document.getElementById('dialog');
const notice = document.getElementById('notice');
const mobileScrim = document.getElementById('mobile-scrim');
const desktop = window.matchMedia('(min-width: 901px)');
const navGroups = [
  ['Operations', ['overview', 'operations', 'routes', 'fleet']],
  ['Service planning', ['optimization', 'forecast', 'geography', 'reports']],
  ['Tools', ['assistant']],
];
const names = {
  overview: 'Overview', operations: 'Live operations', routes: 'Route management',
  fleet: 'Fleet management', optimization: 'Optimization', forecast: 'Demand forecasting',
  geography: 'Geographic intelligence', reports: 'Reports', assistant: 'Analytics assistant', settings: 'Settings',
};
const pages = { overview, operations, routes, fleet, optimization, forecast, geography, reports,
  settings, assistant: assistantPage };
const state = { agencyId: localStorage.getItem('transitflow.network') || 'DEMO', networks: [], filters: {}, apiHealthy: null };
let renderVersion = 0;
let modalVersion = 0;
let noticeTimeout;
let searchTimeout;
const pendingPreviews = new Map();

function currentRoute() {
  const [name, encodedId] = location.hash.slice(1).split('/');
  if (!Object.hasOwn(pages, name)) return { page: 'overview', id: '' };
  let id = '';
  try { id = encodedId ? decodeURIComponent(encodedId) : ''; } catch { /* Treat malformed IDs as absent. */ }
  return { page: name, id };
}

function apiUrl(path, query = {}, agencyId = state.agencyId) {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries({ agency_id: agencyId, ...query })) {
    if (value !== null && value !== undefined && value !== '') params.set(name, value);
  }
  const search = params.toString();
  return `/api${path}${search ? `?${search}` : ''}`;
}

function detailError(body, response) {
  if (typeof body?.detail === 'string') return body.detail;
  if (Array.isArray(body?.detail)) {
    return body.detail.map(item => `${item.loc?.slice(1).join('.') || 'Input'} · ${item.msg}`).join(' ');
  }
  return `Request failed (HTTP ${response.status}).`;
}

async function api(path, { query, method = 'GET', body, signal } = {}, agencyId = state.agencyId) {
  const headers = { Accept: 'application/json' };
  let payload = body;
  if (body && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(apiUrl(path, query, agencyId), { method, headers, body: payload, signal });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('The TransitFlow server is unreachable. Check the connection and retry.');
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(detailError(data, response));
  if (data === null) throw new Error('The server returned an unreadable response.');
  return data;
}

async function loadNetworks() {
  state.networks = await api('/networks', {}, '');
  if (!state.networks.some(network => network.id === state.agencyId)) {
    state.agencyId = state.networks[0]?.id ?? '';
    if (state.agencyId) localStorage.setItem('transitflow.network', state.agencyId);
    else localStorage.removeItem('transitflow.network');
  }
}

function network() {
  return state.networks.find(item => item.id === state.agencyId);
}

function localToday() {
  try {
    return new Intl.DateTimeFormat('en', { timeZone: network()?.timezone || 'UTC', dateStyle: 'medium' }).format(new Date());
  } catch {
    return new Intl.DateTimeFormat('en', { dateStyle: 'medium' }).format(new Date());
  }
}

function contextFor(route = currentRoute()) {
  const agency = state.agencyId;
  const selectedNetwork = network();
  const localApi = (path, config) => api(path, config, agency);
  return {
    ...route,
    state,
    network: selectedNetwork,
    filters: state.filters[route.page] || {},
    api: localApi,
    apiUrl: (path, query) => apiUrl(path, query, agency),
    enginePreview(data) {
      const key = agency;
      if (!pendingPreviews.has(key)) {
        const result = localApi('/optimization/run', { method: 'POST', body: {
          agency_id: agency, start_hour: 7, end_hour: 10, save: false,
        } }).catch(error => {
          pendingPreviews.delete(key);
          throw error;
        });
        pendingPreviews.set(key, result);
      }
      return pendingPreviews.get(key);
    },
  };
}

function navLink(id, page) {
  return `<a class="nav-item" href="#${id}" ${id === page ? 'aria-current="page"' : ''}>${icon(id)}<span>${escape(names[id])}</span></a>`;
}

function renderShell(page) {
  const selected = network();
  document.title = `TransitFlow · ${names[page]}`;
  document.getElementById('network-card').innerHTML = `${icon('building')}<label><small>Transport network</small>
    <select id="network-picker" aria-label="Transport network"${state.networks.length ? '' : ' disabled'}>${state.networks.length
      ? options(state.networks.map(item => [item.id, item.name]), state.agencyId)
      : `<option>${state.apiHealthy === null ? 'Loading networks' : 'No networks imported'}</option>`}</select></label>${icon('down')}`;
  document.getElementById('navigation').innerHTML = navGroups.map(([group, ids]) =>
    `<section class="nav-group" aria-label="${group}"><h2>${group}</h2>${ids.map(id => navLink(id, page)).join('')}</section>`).join('');
  const health = state.apiHealthy === null ? 'Connecting to API' : state.apiHealthy ? 'API connected' : 'API unavailable';
  document.getElementById('side-footer').innerHTML = `${navLink('settings', page)}
    <div class="service-state"><span class="state-dot${state.apiHealthy === false ? ' is-error' : ''}"></span>${health}</div>`;
  topbar.innerHTML = `<div class="top-left">
    <button class="icon-button menu-toggle" type="button" data-action="menu" aria-expanded="${sidebar.classList.contains('is-open')}" aria-controls="sidebar" aria-label="Open navigation">${icon('menu')}</button>
    <div class="crumb"><span>Workspace</span>${icon('chev')}<strong>${escape(names[page])}</strong></div>
    </div>
    <div class="top-actions">
      ${selected && /demo|simulat/.test(selected.source || '') ? pill('Demo network', 'warn') : ''}
      <div class="top-date" title="Current date in the selected network’s time zone">${icon('calendar')} ${escape(localToday())}</div>
      <button class="top-search" type="button" data-action="search" aria-label="Search network">${icon('search')}<span>Search network</span><kbd>Ctrl K</kbd></button>
      <button class="icon-button" type="button" data-action="notifications" aria-label="Service notifications">${icon('bell')}${state.incidents?.length ? '<span class="indicator"></span>' : ''}</button>
      <button class="profile-button" type="button" data-action="profile" aria-label="Workspace profile and settings">TF</button>
    </div>`;
}

async function render({ scroll = false } = {}) {
  const version = ++renderVersion;
  const route = currentRoute();
  const context = contextFor(route);
  renderShell(route.page);
  disposeGraphics();
  workspace.setAttribute('aria-busy', 'true');
  workspace.innerHTML = '<div class="page-status"><span class="spinner" aria-hidden="true"></span> Loading workspace</div>';
  if (scroll) window.scrollTo(0, 0);
  if (!context.network && route.page !== 'settings') {
    workspace.innerHTML = `${head(names[route.page], 'Import a transport network to open this workspace.')}
      ${empty('This database has no transport networks.')}
      <div class="section-gap"><a class="button primary" href="#settings">${icon('upload')} Open data imports</a></div>`;
    workspace.removeAttribute('aria-busy');
    return;
  }
  try {
    const response = await pages[route.page](context);
    if (version !== renderVersion) return;
    workspace.innerHTML = response.html;
    response.mount?.();
    if (response.incidents) {
      state.incidents = response.incidents;
      renderShell(route.page);
    }
  } catch (error) {
    if (version !== renderVersion) return;
    workspace.innerHTML = `${head(names[route.page], '')}${errorMarkup(error)}${button('Retry', 'refresh', 'refresh')}`;
  } finally {
    if (version === renderVersion) workspace.removeAttribute('aria-busy');
  }
}

function switchNetwork(next) {
  if (!next || state.agencyId === next) return;
  state.agencyId = next;
  localStorage.setItem('transitflow.network', next);
  state.filters = {};
  state.optimization = null;
  state.runFields = null;
  state.scenarioFields = null;
  state.incidents = [];
  if (currentRoute().id) location.hash = '#routes';
  else render();
}

function setMobile(open) {
  sidebar.classList.toggle('is-open', open);
  sidebar.inert = !desktop.matches && !open;
  const toggle = topbar.querySelector('.menu-toggle');
  toggle?.setAttribute('aria-expanded', String(open));
  toggle?.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
  mobileScrim.hidden = !open;
  if (open) sidebar.querySelector('a')?.focus();
}

function openDialog(heading, html) {
  const version = ++modalVersion;
  dialog.innerHTML = `<div class="panel-head"><h2 id="dialog-title">${escape(heading)}</h2>
    <button class="icon-button" type="button" aria-label="Close dialog" data-action="close-dialog">${icon('close')}</button>
    </div><div class="dialog-body">${html}</div>`;
  if (!dialog.open) dialog.showModal();
  return version;
}

function replaceDialog(version, html) {
  if (!dialog.open || version !== modalVersion) return false;
  dialog.querySelector('.dialog-body').innerHTML = html;
  return true;
}

function dialogLoading(heading) {
  return openDialog(heading, '<div class="actions" aria-live="polite"><span class="spinner" aria-hidden="true"></span> Loading</div>');
}

function alertNotice(message, bad = false) {
  window.clearTimeout(noticeTimeout);
  notice.textContent = message;
  notice.classList.toggle('bad', bad);
  notice.hidden = false;
  noticeTimeout = window.setTimeout(() => { notice.hidden = true; }, bad ? 6800 : 3900);
}

function invalidateModels() {
  pendingPreviews.delete(state.agencyId);
  state.optimization = null;
}

async function editRecord(kind, id) {
  const plural = kind === 'route' ? 'routes' : 'vehicles';
  const version = dialogLoading(id ? `Edit ${kind}` : kind === 'route' ? 'Add route' : 'Register vehicle');
  const [record, references] = await Promise.all([
    id ? api(`/${plural}/${encodeURIComponent(id)}`) : null,
    api(kind === 'route' ? '/stops' : '/routes'),
  ]);
  replaceDialog(version, kind === 'route' ? routeForm(record, references) : vehicleForm(record, references));
}

function confirmDelete(kind, id) {
  openDialog(`Delete ${kind}`, `
    <p>Delete ${escape(id)} from this network? Associated assignments may be affected.</p>
    <form data-form="delete-record" data-kind="${escape(kind)}" data-id="${escape(id)}">
      <div class="form-error" data-form-error hidden></div>
      <div class="actions">${button('Cancel', '', 'close-dialog')}<button type="submit" class="button danger">${icon('delete')} Delete ${escape(kind)}</button></div>
    </form>`);
}

function searchDialog() {
  if (!state.agencyId) {
    openDialog('Search network', empty('Import a transport network before searching.'));
    return;
  }
  openDialog('Search network', `<form data-form="search" role="search">
    <input type="search" name="q" maxlength="80" placeholder="Enter a route, vehicle, or stop" aria-label="Search network records" autofocus>
    </form><div id="search-results" class="section-gap" aria-live="polite">${empty('Enter a name or identifier to search this network.')}</div>`);
  dialog.querySelector('input').focus();
}

let searchVersion = 0;
async function updateSearch(text) {
  const target = dialog.querySelector('#search-results');
  if (!target) return;
  const version = ++searchVersion;
  if (!text.trim()) {
    target.innerHTML = empty('Enter a name or identifier to search this network.');
    return;
  }
  target.textContent = 'Searching…';
  try {
    const data = await api('/search', { query: { q: text.trim() } });
    if (version !== searchVersion) return;
    const rows = Object.entries(data).filter(([, items]) => items.length).map(([kind, items]) => `
      <h3 class="search-category">${escape(kind)}</h3><ul class="list">${items.map(item => {
        const action = kind === 'routes' ? routeLink(item) : kind === 'vehicles'
          ? `<button class="button subtle small" type="button" data-action="edit-vehicle" data-id="${escape(item.id)}">${escape(item.name)}</button>`
          : `<a class="table-link" href="#geography">${escape(item.name)}</a>`;
        return `<li class="list-row">${action}<span class="meta mono-id">${escape(item.public_id || item.id)}</span></li>`;
      }).join('')}</ul>`).join('');
    target.innerHTML = rows || empty('No matching network records.');
  } catch (error) {
    if (version === searchVersion) target.innerHTML = errorMarkup(error);
  }
}

async function notificationsDialog() {
  if (!state.agencyId) {
    openDialog('Service notifications', empty('No transport network is selected.'));
    return;
  }
  const version = dialogLoading('Service notifications');
  const { incidents = [] } = await api('/operations');
  state.incidents = incidents;
  replaceDialog(version, incidents.length ? `<ul class="list">${incidents.map(item => `<li class="list-row"><span><strong>${escape(item.title)}</strong>
    <span class="meta">${routeLink(item, item.route_id)} · ${escape(stamp(item.opened_at))}</span></span>${status(item.status)}</li>`).join('')}</ul>`
    : empty('No open service incidents.'));
}

async function alternativeDialog(id) {
  const version = dialogLoading('Route path analysis');
  const result = await alternativeDetails(contextFor(), id);
  if (replaceDialog(version, result.html)) result.mount();
}

const uploadKinds = [['gtfs', 'GTFS schedule (.zip)'], ['ridership', 'Passenger counts (.csv)'],
  ['vehicles', 'Vehicle data (.json)'], ['population', 'Population areas (.csv)'], ['network', 'Routes and stops (.json)']];
const uploadHints = {
  gtfs: ['.zip,application/zip', 'Static schedule ZIP with agency, routes, stops, trips, stop times, and service calendars. The import creates or updates its own network.'],
  ridership: ['.csv,text/csv', 'CSV with route_id, observed_at, passengers, and optional stop_id. Use local network observation times.'],
  vehicles: ['.json,application/json', 'JSON vehicle records with id, capacity, status, and optional route_id, position, and passenger count.'],
  population: ['.csv,text/csv', 'CSV with id, name, lat, lon, population, and optional area_km2. Coordinates represent area centroids.'],
  network: ['.json,application/json', 'JSON with routes and stops. Include an agency object when creating a separate network.'],
};

async function settings(context) {
  const [imports, sources] = await Promise.all([context.api('/data/imports'), context.api('/data/sources')]);
  const selected = context.network || {};
  const official = safeLink(sources.public_gtfs?.url);
  const agencyUrl = safeLink(selected.url);
  const accepted = selected.id ? uploadKinds : uploadKinds.filter(([id]) => id === 'gtfs' || id === 'network');
  const upload = `<form data-form="import" class="field-grid">
    ${label('Data format', `<select name="kind" data-import-type>${options(accepted, 'gtfs')}</select>`)}
    ${label('File (up to 16 MB)', '<input type="file" name="file" accept=".zip,application/zip" required>')}
    <p id="upload-hint" class="meta full">${uploadHints.gtfs[1]}</p>
    ${selected.id ? '<div id="upload-network-scope" class="checks full" hidden><label><input type="checkbox" name="use_network"> Add routes and stops to the selected network</label></div>' : ''}
    <div class="actions"><button class="button primary" type="submit">${icon('upload')} Validate and import</button></div><div class="form-error full" data-form-error hidden></div>
    </form>`;
  const networkFacts = detail('Network', selected.name || '—') + detail('Source', source(selected.source)) + detail('Time zone', selected.timezone || '—');
  const rows = imports.map(item => [
    `<strong>${escape(item.filename)}</strong>`, escape(title(item.kind)), escape(source(item.source)), escape(stamp(item.created_at)),
    escape(Object.entries(item.summary || {}).filter(([, value]) => Number.isFinite(value)).map(([key, value]) => `${number(value)} ${key.replaceAll('_', ' ')}`).slice(0, 4).join(' · ') || 'Completed'),
  ]);
  return {
    html: `${head('Settings', 'Manage the selected network, data sources, and basemap.', '', 'Workspace')}
      <div class="overview-grid">
        ${panel('Upload network data', 'Files are validated before changes are committed.', upload)}
        ${panel('Network profile', '', networkFacts + `<div class="checks section-gap"><label><input type="checkbox" id="tiles-preference" ${localStorage.getItem('transitflow.tiles') === 'off' ? '' : 'checked'}> Load OpenStreetMap street tiles</label></div>`,
        { footer: agencyUrl ? `<a href="${escape(agencyUrl)}" target="_blank" rel="noopener">Agency website</a>` : '<span>Lab workspace</span>' })}
      </div>
      <div class="cols-2 section-gap">
        ${panel('Duluth Transit Authority GTFS', 'Import the public static schedule as a separate network.', `
          <div class="actions">${button('Import Duluth Transit GTFS', 'download', 'import-public', 'primary')}
            ${official ? `<a class="button" href="${escape(official)}" target="_blank" rel="noopener">Agency feed details</a>` : ''}
          </div>`)}
        ${panel('Data references', 'Browse feeds and documentation for additional networks.', `
          <div class="actions">
            <a class="button" href="${escape(safeLink(sources.catalog))}" target="_blank" rel="noopener">Mobility Database</a>
            <a class="button" href="${escape(safeLink(sources.gtfs_reference))}" target="_blank" rel="noopener">GTFS reference</a>
            <a class="button" href="/docs" target="_blank" rel="noopener">API documentation</a>
          </div>`)}
      </div>
      <div class="section-gap">${panel('Import history', 'Recent successful imports for this network.', table(['File', 'Format', 'Source', 'Imported', 'Records'], rows, 'No files have been imported into this network.'), { flush: true })}</div>`,
  };
}

async function assistantPage(context) {
  const [first] = await context.api('/routes');
  const suggestions = ['Which route has the highest passenger demand?', 'Which routes are overcrowded?',
    'Which areas have poor transportation accessibility?'];
  if (first) suggestions.push(`What happens if I add two buses to ${first.public_id || first.id}?`);
  return {
    html: `${head('Analytics assistant', 'Ask questions about the selected network’s records and calculated scenarios.', '', 'Analysis')}
      <div class="overview-grid">
        ${panel('Ask about the network', '', `<form data-form="assistant">
          ${label('Question', '<textarea name="question" required minlength="3" maxlength="500" placeholder="Which routes are overcrowded?"></textarea>')}
          <button class="button primary" type="submit">${icon('assistant')} Ask assistant</button>
          <div class="form-error" data-form-error hidden></div>
          </form><div id="assistant-answer" class="section-gap" aria-live="polite">${empty('Answers use the selected network data.')}</div>`)}
        ${panel('Example questions', '', `<ul class="list">${suggestions.map(text => `<li class="list-row"><button class="button subtle small prompt-button" type="button" data-action="prompt" data-text="${escape(text)}">${escape(text)}</button></li>`).join('')}</ul>`)}
      </div>`,
  };
}

async function completeImport(result) {
  invalidateModels();
  await loadNetworks();
  if (result.agency_id && result.agency_id !== state.agencyId) switchNetwork(result.agency_id);
  else await render();
  alertNotice(`Imported ${result.filename || 'network data'}.`);
}

const actions = {
  menu: () => setMobile(!sidebar.classList.contains('is-open')),
  profile: () => { location.hash = '#settings'; },
  refresh: () => state.networks.length ? render() : start(),
  search: searchDialog,
  notifications: notificationsDialog,
  'close-dialog': () => dialog.close(),
  'new-route': () => editRecord('route', ''),
  'edit-route': target => editRecord('route', target.dataset.id),
  'delete-route': target => confirmDelete('route', target.dataset.id),
  'new-vehicle': () => editRecord('vehicle', ''),
  'edit-vehicle': target => editRecord('vehicle', target.dataset.id),
  'delete-vehicle': target => confirmDelete('vehicle', target.dataset.id),
  'route-alternative': target => alternativeDialog(target.dataset.id),
  'jump-allocation': () => focusForm('run'),
  'jump-scenario': () => focusForm('scenario'),
  'load-run': target => {
    const run = state.runs?.find(item => String(item.id) === target.dataset.id);
    if (run) {
      state.optimization = run.results;
      return render({ scroll: true });
    }
  },
  'import-public': async target => {
    target.disabled = true;
    try {
      await completeImport(await api('/data/public-feed', { method: 'POST' }));
    } finally {
      target.disabled = false;
    }
  },
  prompt: target => {
    const form = workspace.querySelector('[data-form="assistant"]');
    form.elements.question.value = target.dataset.text;
    form.requestSubmit();
  },
};

function focusForm(name) {
  const form = workspace.querySelector(`[data-form="${name}"]`);
  form?.closest('.panel')?.scrollIntoView({ block: 'center' });
  form?.querySelector('input, select')?.focus({ preventScroll: true });
}

function fieldValues(form) {
  return Object.fromEntries(new FormData(form));
}

function changeFilters(values) {
  const page = currentRoute().page;
  state.filters[page] = { ...state.filters[page], ...values };
  return render();
}

const toNumber = value => value === '' || value == null ? null : Number(value);
const nullable = value => value?.trim() || null;
const serviceWindow = values => ({
  start_hour: Number(values.start_hour), end_hour: Number(values.end_hour),
  date_from: nullable(values.date_from), date_to: nullable(values.date_to),
  ...(values.service_date ? { service_date: values.service_date } : {}),
});

const formActions = {
  'route-search': (_, values) => changeFilters(values),
  'fleet-search': (_, values) => changeFilters(values),
  reports: (_, values) => changeFilters(values),
  accessibility: (_, values) => changeFilters(values),
  alternative: (_, values) => alternativeDialog(values.route_id),
  search: (_, values) => updateSearch(values.q),
  run: async (_, values) => {
    const result = await api('/optimization/run', { method: 'POST', body: {
      ...serviceWindow(values), agency_id: state.agencyId, route_ids: values.route_id ? [values.route_id] : null,
      fleet_size: toNumber(values.fleet_size),
    } });
    state.runFields = values;
    state.optimization = result;
    await render({ scroll: true });
    alertNotice('Optimization calculation complete.');
  },
  scenario: async (_, values) => {
    const result = await api('/optimization/scenario', { method: 'POST', body: {
      ...serviceWindow(values), route_id: values.route_id, bus_delta: Number(values.bus_delta),
    } });
    state.scenarioFields = values;
    state.optimization = result;
    await render({ scroll: true });
    alertNotice('Scenario calculation complete.');
  },
  'save-route': async (form, values) => {
    const id = form.dataset.id;
    const record = {
      agency_id: state.agencyId, name: values.name, public_id: nullable(values.public_id),
      start_name: values.start_name, end_name: values.end_name, status: values.status,
      color: values.color, distance_km: Number(values.distance_km), round_trip_minutes: toNumber(values.round_trip_minutes),
    };
    if (!id) record.id = values.id.trim();
    const serialized = values.stop_ids.split(/\r?\n/).map(item => item.trim()).filter(Boolean);
    if (serialized.join('\n') !== form.dataset.initialStops || !id) record.stop_ids = serialized;
    await api(id ? `/routes/${encodeURIComponent(id)}` : '/routes', { method: id ? 'PUT' : 'POST', body: record });
    dialog.close();
    invalidateModels();
    await render();
    alertNotice('Route saved.');
  },
  'save-vehicle': async (form, values) => {
    const id = form.dataset.id;
    const record = {
      agency_id: state.agencyId, name: values.name, capacity: Number(values.capacity), status: values.status,
      route_id: nullable(values.route_id), occupancy: toNumber(values.occupancy), delay_minutes: toNumber(values.delay_minutes),
      lat: toNumber(values.lat), lon: toNumber(values.lon), position_at: nullable(values.position_at),
    };
    if (!id) record.id = values.id.trim();
    await api(id ? `/vehicles/${encodeURIComponent(id)}` : '/vehicles', { method: id ? 'PUT' : 'POST', body: record });
    dialog.close();
    invalidateModels();
    await render();
    alertNotice('Vehicle saved.');
  },
  'delete-record': async form => {
    const { kind, id } = form.dataset;
    await api(`/${kind === 'route' ? 'routes' : 'vehicles'}/${encodeURIComponent(id)}`, { method: 'DELETE' });
    dialog.close();
    invalidateModels();
    if (currentRoute().id === id) location.hash = '#routes';
    else await render();
    alertNotice(`${title(kind)} deleted.`);
  },
  import: async (form, values) => {
    if (values.file.size > 16 * 1024 * 1024) throw new Error('Choose a file no larger than 16 MB.');
    const body = new FormData(form);
    const scoped = values.kind !== 'gtfs' && (values.kind !== 'network' || values.use_network === 'on');
    if (scoped && state.agencyId) body.set('agency_id', state.agencyId);
    body.delete('use_network');
    await completeImport(await api('/data/import', { method: 'POST', body }));
  },
  assistant: async (_, values) => {
    const output = document.getElementById('assistant-answer');
    output.textContent = 'Analyzing network data…';
    const response = await api('/assistant', { method: 'POST', body: { question: values.question, agency_id: state.agencyId } });
    output.innerHTML = `<p>${escape(response.answer)}</p><div class="section-gap">${pill(source(response.source))}</div>`;
  },
};

document.addEventListener('click', async event => {
  const target = event.target.closest('[data-action]');
  if (!target) {
    if (event.target.closest('a[href^="#"]') && dialog.open) dialog.close();
    return;
  }
  const action = actions[target.dataset.action];
  if (!action) return;
  try {
    await action(target);
  } catch (error) {
    if (dialog.open) replaceDialog(modalVersion, errorMarkup(error));
    else alertNotice(error.message || 'Action failed.', true);
  }
});

document.addEventListener('submit', async event => {
  const form = event.target;
  const handler = formActions[form.dataset.form];
  if (!handler) return;
  event.preventDefault();
  const values = fieldValues(form);
  const submit = event.submitter;
  const errorLabel = form.querySelector('[data-form-error]');
  if (submit) submit.disabled = true;
  if (errorLabel) errorLabel.hidden = true;
  try {
    await handler(form, values);
  } catch (error) {
    if (errorLabel) {
      errorLabel.textContent = error.message;
      errorLabel.hidden = false;
    } else alertNotice(error.message, true);
    if (form.dataset.form === 'assistant') {
      const output = document.getElementById('assistant-answer');
      if (output) output.innerHTML = empty('No answer is available for this request.');
    }
  } finally {
    if (submit) submit.disabled = false;
  }
});

document.addEventListener('change', event => {
  const input = event.target;
  if (input.id === 'network-picker') switchNetwork(input.value);
  if (input.hasAttribute('data-filter')) {
    const search = input.form?.elements.search;
    changeFilters({ ...(search ? { search: search.value } : {}), [input.name]: input.value });
  }
  if (input.hasAttribute('data-append-stop') && input.value) {
    const order = input.form.elements.stop_ids;
    order.value = [order.value.trim(), input.value].filter(Boolean).join('\n');
    input.value = '';
  }
  if (input.hasAttribute('data-import-type')) {
    const [accept, text] = uploadHints[input.value];
    input.form.elements.file.accept = accept;
    input.form.elements.file.value = '';
    document.getElementById('upload-hint').textContent = text;
    const scope = document.getElementById('upload-network-scope');
    if (scope) scope.hidden = input.value !== 'network';
  }
  if (input.id === 'tiles-preference') {
    localStorage.setItem('transitflow.tiles', input.checked ? 'on' : 'off');
    alertNotice('Basemap preference saved.');
  }
});

document.addEventListener('input', event => {
  if (event.target.form?.dataset.form !== 'search') return;
  clearTimeout(searchTimeout);
  const value = event.target.value;
  searchTimeout = setTimeout(() => updateSearch(value), 180);
});

document.addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    searchDialog();
  }
  if (event.key === 'Escape' && sidebar.classList.contains('is-open')) setMobile(false);
});
document.querySelector('.skip-link').addEventListener('click', event => {
  event.preventDefault();
  workspace.focus();
});
dialog.addEventListener('close', () => { modalVersion += 1; });
mobileScrim.addEventListener('click', () => setMobile(false));
desktop.addEventListener('change', () => setMobile(false));
window.addEventListener('hashchange', () => {
  setMobile(false);
  if (dialog.open) dialog.close();
  render({ scroll: true });
});

async function start() {
  setMobile(false);
  renderShell(currentRoute().page);
  try {
    await Promise.all([loadNetworks(), api('/health', {}, '')]);
    state.apiHealthy = true;
    await render();
  } catch (error) {
    state.apiHealthy = false;
    renderShell(currentRoute().page);
    workspace.innerHTML = `${head('TransitFlow', '')}${errorMarkup(error)}${button('Retry', 'refresh', 'refresh')}`;
  }
}

start();
