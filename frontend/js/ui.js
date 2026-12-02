const paths = {
  overview: '<rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/>',
  operations: '<path d="M2 12h4l3-8 6 16 3-8h4"/>',
  routes: '<circle cx="6" cy="18" r="2"/><path d="M9 18h8a3 3 0 0 0 0-6H7a3 3 0 0 1 0-6h8"/><circle cx="18" cy="6" r="2"/>',
  forecast: '<path d="M3 3v18h18M7 15l5-5 4 3 5-6"/>',
  fleet: '<rect x="4" y="3" width="16" height="16" rx="3"/><path d="M4 11h16m-13 8v2m10-2v2M8 15h.01M16 15h.01"/>',
  optimization: '<path d="m13 2-9 12h7l-1 8 10-12h-7l1-8Z"/>',
  geography: '<path d="m3 7 6-3 6 3 6-3v13l-6 3-6-3-6 3V7Zm6-3v13m6-10v13"/>',
  reports: '<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z"/><path d="M13 2v7h7M8 13h8m-8 4h6"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/><circle cx="12" cy="12" r="7"/>',
  assistant: '<path d="M21 11a8 8 0 0 1-8 8H4l1.7-3.2A8 8 0 1 1 21 11Z"/><path d="M8 11h.01M12 11h.01M16 11h.01"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4 4"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0"/>',
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  chev: '<path d="m9 6 6 6-6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  up: '<path d="m7 14 5-5 5 5"/>',
  people: '<circle cx="9" cy="7" r="3"/><path d="M2 20v-2a4 4 0 0 1 4-4h6a4 4 0 0 1 4 4v2m0-16a3 3 0 0 1 0 6m6 10v-2a4 4 0 0 0-3-3.8"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>',
  alert: '<path d="M10.3 4.7a2 2 0 0 1 3.4 0l7.6 13a2 2 0 0 1-1.7 3H4.4a2 2 0 0 1-1.7-3Z"/><path d="M12 9v4m0 3h.01"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
  upload: '<path d="M12 16V4m5 5-5-5-5 5M4 16v4h16v-4"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5M6 8a7 7 0 0 1 12-2l2 6M4 12l2 6a7 7 0 0 0 12-2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  edit: '<path d="m14 6 4 4m-14 10 4-.8L20 7l-4-4L4 15 4 20Z"/>',
  delete: '<path d="M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5 9-5Zm9 9-9 5-9-5m0 4 9 5 9-5"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2"/>',
  pin: '<path d="M19 10c0 5-7 10-7 10S5 15 5 10a7 7 0 0 1 14 0Z"/><circle cx="12" cy="10" r="2.5"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/>',
  check: '<path d="m5 12 4 4 10-10"/>',
  link: '<path d="M14 3h7v7m0-7-9 9m7 0v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h7"/>',
  building: '<rect x="4" y="4" width="16" height="17" rx="2"/><path d="M8 8h2m4 0h2m-8 4h2m4 0h2m-6 9v-5h4v5"/>',
  gauge: '<path d="M3 14a9 9 0 1 1 18 0 7 7 0 0 1-2 5H5a7 7 0 0 1-2-5Zm9 0 4-4"/><circle cx="12" cy="14" r="1"/>',
};

export function icon(name) {
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.info}</svg>`;
}

export function escape(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character]);
}

export const escapeId = value => escape(encodeURIComponent(value));
export const title = value => String(value ?? '').replaceAll('_', ' ').replace(/\b\w/g, character => character.toUpperCase());
export const validColor = value => /^#[\da-f]{3}([\da-f]{3})?$/i.test(value || '') ? value : '#167d72';
export const number = (value, digits = 0) => (
  value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value))
    ? new Intl.NumberFormat('en', { maximumFractionDigits: digits }).format(value) : '—'
);
export const withUnit = (value, unit, digits = 1) => number(value, digits) === '—' ? '—' : `${number(value, digits)}${unit}`;
export const percent = value => withUnit(value, '%');
export const minutes = value => withUnit(value, ' min');

export function readableDate(value, options = { month: 'short', day: 'numeric', year: 'numeric' }) {
  if (!value) return '—';
  const date = new Date(`${String(value).slice(0, 10)}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('en', { ...options, timeZone: 'UTC' }).format(date);
}
export function hour(value) {
  const hourNumber = Number(value);
  if (!Number.isInteger(hourNumber) || hourNumber < 0 || hourNumber > 24) return '—';
  return `${String(hourNumber).padStart(2, '0')}:00`;
}
export const stamp = value => value ? `${readableDate(value, { month: 'short', day: 'numeric' })}${String(value).length >= 16 ? ` · ${String(value).slice(11, 16)}` : ''}` : '—';

export function source(value) {
  const key = String(value ?? '').toLowerCase();
  if (!key) return 'Source unavailable';
  if (/demo|simulat|synthetic/.test(key)) return 'Demo data';
  if (/gtfs|public/.test(key)) return 'GTFS schedule';
  if (/upload|import/.test(key)) return 'Imported data';
  return title(value);
}

export function pill(label, tone = '', symbol = '') {
  return `<span class="pill ${tone}">${symbol ? icon(symbol) : ''}${escape(label)}</span>`;
}
export function status(value) {
  const state = String(value || 'unknown').toLowerCase();
  const tone = /disrupt|overcrowd|error|failed/.test(state) ? 'bad'
    : /delay|maintenance|inactive|suspend|open/.test(state) ? 'warn'
      : /active|online|normal|resolved|optimal|complete/.test(state) ? 'good' : '';
  return pill(title(state), tone);
}
export const empty = message => `<div class="empty">${icon('info')}<span>${escape(message)}</span></div>`;
export const banner = (message, tone = '') => `<div class="banner ${tone}">${icon(tone ? 'alert' : 'info')}<span>${escape(message)}</span></div>`;
export const errorMarkup = error => banner(error?.message || 'An unexpected error occurred. Please try again.', 'bad');
export const button = (label, symbol, action, variant = '') => `<button type="button" class="button ${variant}" data-action="${escape(action)}">${symbol ? icon(symbol) : ''}${escape(label)}</button>`;

export function panel(heading, subheading, body, { right = '', footer = '', className = '', flush = false } = {}) {
  return `<section class="panel ${className}">
    <div class="panel-head"><div><h2>${escape(heading)}</h2>${subheading ? `<p>${escape(subheading)}</p>` : ''}</div>${right}</div>
    <div class="panel-body ${flush ? 'flush' : ''}">${body}</div>
    ${footer ? `<div class="panel-footer">${footer}</div>` : ''}
  </section>`;
}

export function head(heading, subtitle, controls = '', eyebrow = '') {
  return `<div class="page-head"><div>${eyebrow ? `<div class="eyebrow">${escape(eyebrow)}</div>` : ''}<h1>${escape(heading)}</h1>
    ${subtitle ? `<p>${escape(subtitle)}</p>` : ''}</div>${controls ? `<div class="page-controls">${controls}</div>` : ''}</div>`;
}

export function stat(label, value, symbol, meta = '', tone = '') {
  return `<div class="stat"><div class="stat-label"><span class="stat-icon ${tone}">${icon(symbol)}</span>${escape(label)}</div>
    <div class="stat-value">${escape(value)}</div>${meta ? `<div class="stat-meta">${meta}</div>` : ''}</div>`;
}

export function table(headers, rows, noData = 'No matching records.') {
  return `<div class="table-wrap"><table><thead><tr>${headers.map(label => `<th scope="col">${escape(label)}</th>`).join('')}</tr></thead>
    <tbody>${rows.length ? rows.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')
      : `<tr><td colspan="${headers.length}">${empty(noData)}</td></tr>`}</tbody></table></div>`;
}

export function options(items, selected, all = '') {
  const emptyOption = all ? `<option value="">${escape(all)}</option>` : '';
  return emptyOption + items.map(item => {
    const [value, label] = typeof item === 'string' ? [item, title(item)] : item;
    return `<option value="${escape(value)}"${String(value) === String(selected) ? ' selected' : ''}>${escape(label)}</option>`;
  }).join('');
}

export function routeOptions(routes) {
  return routes.map(route => [route.id, [route.public_id || route.id, route.name].filter(Boolean).join(' · ')]);
}

export function routeLink(route, label) {
  const id = route.route_id || route.id;
  const name = label || route.name || route.route_name || route.public_id || id;
  return id ? `<a class="table-link" href="#routes/${escapeId(id)}">${escape(name)}</a>` : '—';
}
export const token = (label, color) => `<span class="route-token" style="--route-color:${validColor(color)}">${escape(label)}</span>`;
export const detail = (label, value) => `<div class="detail-line"><span class="muted">${escape(label)}</span><strong>${escape(value)}</strong></div>`;
export const label = (text, input, className = '') => `<label class="field ${className}"><span>${escape(text)}</span>${input}</label>`;

export function safeLink(value) {
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : '';
  } catch {
    return '';
  }
}
