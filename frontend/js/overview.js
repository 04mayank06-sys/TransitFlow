import { banner, button, empty, escape, head, hour, icon, label, minutes, number, options, panel, percent, pill, readableDate, routeLink, routeOptions, source, stat, status, table, token, withUnit } from './ui.js';
import { drawChart } from './graphics.js';

export const servicePeriods = [
  ['all', 'Full service day'],
  ['am', 'Morning peak'],
  ['midday', 'Midday'],
  ['pm', 'Afternoon peak'],
  ['evening', 'Evening'],
];

export function exportHref({ apiUrl }, format, dateFrom, dateTo, routeId, period) {
  return escape(apiUrl('/reports/export', { format, date_from: dateFrom, date_to: dateTo, route_id: routeId, period }));
}

function comparison(value, previous, unit = '', digits = 1) {
  if (!Number.isFinite(value) || !Number.isFinite(previous)) return 'Previous day unavailable';
  const delta = value - previous;
  if (Math.abs(delta) < .05) return 'No change from previous day';
  return `<strong>${delta > 0 ? '+' : '−'}${number(Math.abs(delta), digits)}${unit}</strong> vs previous day`;
}

function snapshotDate(timestamp, timeZone = 'UTC') {
  if (!timestamp) return '';
  const normalized = /(?:z|[+-]\d{2}:\d{2})$/i.test(timestamp) ? timestamp : `${timestamp}Z`;
  const value = new Date(normalized);
  if (Number.isNaN(value.getTime())) return '';
  try {
    return new Intl.DateTimeFormat('en', { timeZone, month: 'short', day: 'numeric' }).format(value);
  } catch {
    return `${readableDate(timestamp, { month: 'short', day: 'numeric' })} UTC`;
  }
}

function optimizationPreview(result, data) {
  if (!result?.summary?.recommended) {
    return panel('Optimization engine', 'Fleet and frequency planning', empty(
      data.source === 'demo' ? 'Run the optimizer to calculate a before-and-after comparison.' : 'Import route demand and assign vehicles to estimate service improvements.',
    ), {
      className: 'spotlight',
      right: pill('Modeled', 'light', 'optimization'),
      footer: '<span>Network scenario</span><a class="button subtle small" href="#optimization">Open engine</a>',
    });
  }
  const { current, recommended } = result.summary;
  const changed = result.routes?.filter(item => item.current && item.recommended && item.current.vehicles !== item.recommended.vehicles) || [];
  return panel('Optimization engine', 'Network average waiting time', `
    <div class="comparison">
      <div><small>Current allocation</small><strong>${escape(minutes(current.wait_minutes))}</strong></div>
      <div><small>Recommended</small><strong>${escape(minutes(recommended.wait_minutes))}</strong></div>
    </div>
    <div class="spotlight-line"><span>Vehicles in service</span><strong>${number(current.vehicles)} → ${number(recommended.vehicles)}</strong></div>
    <div class="spotlight-line"><span>Occupancy</span><strong>${percent(current.occupancy_pct)} → ${percent(recommended.occupancy_pct)}</strong></div>
    <div class="spotlight-line"><span>Routes changing allocation</span><strong>${number(changed.length)}</strong></div>`, {
    className: 'spotlight',
    right: pill('Modeled', 'light', 'optimization'),
    footer: `<span>${hour(result.period?.start_hour ?? 7)}–${hour(result.period?.end_hour ?? 10)} service</span><a class="button subtle small" href="#optimization">Open engine</a>`,
  });
}

export async function overview(context) {
  const { api, filters, enginePreview } = context;
  const [data, routes] = await Promise.all([
    api('/dashboard/overview', { query: filters }),
    api('/routes'),
  ]);
  const result = await enginePreview(data).catch(() => null);
  const kpi = data.kpis || {};
  const prior = data.previous_kpis || {};
  const incidents = data.incidents || [];
  const anomalies = data.anomalies || [];
  const hourly = data.hourly || [];
  const daily = data.daily || [];
  const byRoute = data.by_route || [];
  const peaks = data.peaks || [];
  const chosenDate = data.date || filters.date || '';
  const heading = head('Network overview', data.network?.name || 'Network activity and performance', `
    <label class="field"><span class="sr-only">Service date</span><input aria-label="Service date" name="date" data-filter type="date" value="${escape(chosenDate)}"></label>
    <select aria-label="Filter by route" name="route_id" data-filter>${options(routeOptions(routes), filters.route_id, 'All routes')}</select>
    <select aria-label="Filter by period" name="period" data-filter>${options(servicePeriods, filters.period || 'all')}</select>
    <a class="button" href="${exportHref(context, 'csv', chosenDate, chosenDate, filters.route_id, filters.period || 'all')}">${icon('download')} Export</a>`, 'Network operations');
  const rows = byRoute.map(route => [token(route.public_id || route.route_id, route.color), routeLink(route),
    number(route.passengers), number(route.vehicles), percent(route.occupancy_pct)]);
  const demandLegend = '<div class="chart-legend"><span><i style="--swatch:#167d72"></i> Passenger boardings</span></div>';
  const observedAt = snapshotDate(data.as_of, data.network?.timezone);
  const snapshot = observedAt ? `Fleet snapshot · ${observedAt}` : 'Current fleet snapshot';
  const chartSlot = (id, labelText, available, size = '') => available
    ? `<div id="${id}" data-label="${labelText}" class="chart-wrap ${size}"></div>` : empty('No passenger counts match this selection.');
  return {
    date: data.date,
    incidents,
    html: `${heading}
    <div class="stats">
      ${stat('Active vehicles', number(kpi.active_vehicles), 'fleet', snapshot)}
      ${stat('Total routes', number(kpi.total_routes), 'routes', 'Selected network')}
      ${stat('Passenger boardings', number(kpi.passengers), 'people', comparison(kpi.passengers, prior.passengers, '', 0))}
      ${stat('Estimated wait', minutes(kpi.avg_wait_minutes), 'clock', 'From headway and allocation', 'amber')}
    </div>
    <div class="signal-strip" aria-label="Additional operational indicators">
      <div><span>Occupancy</span><strong>${percent(kpi.occupancy_pct)}</strong></div>
      <div><span>On-time arrivals</span><strong>${percent(kpi.on_time_pct)}</strong></div>
      <div><span>Fleet utilization</span><strong>${percent(kpi.utilization_pct)}</strong></div>
      <div><span>Disruptions</span><strong>${number(kpi.disruptions)}</strong></div>
    </div>
    <div class="overview-grid">
      ${panel('Passenger demand', 'Recorded boardings by service hour', demandLegend + chartSlot('overview-demand', 'Hourly boardings', hourly.some(point => point.passengers !== null)), {
        right: pill(source(data.source || data.network?.source), /demo|simulat/.test(data.source || data.network?.source || '') ? 'warn' : ''),
        footer: `<span>${escape(readableDate(chosenDate))}</span>${peaks.length ? `<span>Peak ${hour(peaks[0].hour)} · ${number(peaks[0].passengers)} boardings</span>` : ''}`,
      })}
      ${optimizationPreview(result, data)}
    </div>
    <div class="cols-2 section-gap">
      ${panel('Ridership trend', 'Daily boardings for the selected route and period', chartSlot('overview-trend', 'Daily boarding trend', daily.some(point => point.passengers !== null), 'short'))}
      ${panel('Route demand and utilization', 'Passenger volume by route', chartSlot('overview-routes', 'Boardings by route', byRoute.some(point => point.passengers !== null), 'short'))}
    </div>
    <div class="cols-2 section-gap">
      ${panel('Route performance', 'Boardings and operating snapshot', table(['Route', 'Service', 'Boardings', 'Vehicles', 'Occupancy'], rows, 'No route records match these filters.'), { flush: true })}
      ${panel('Service exceptions', 'Reported disruptions and demand anomalies', `
        ${incidents.length ? `<ul class="list">${incidents.map(item => `<li class="list-row"><span><strong>${escape(item.title)}</strong><span class="meta"> ${routeLink(item, item.route_id)}</span></span>${status(item.status)}</li>`).join('')}</ul>` : empty('No service disruptions in the current snapshot.')}
        ${anomalies.length ? `<ul class="list">${anomalies.map(item => `<li class="list-row"><span>${escape(item.title || item.message || 'Unusual boardings')} <span class="meta">${routeLink(item, item.route_id)}</span></span>${pill('Demand anomaly', 'warn')}</li>`).join('')}</ul>` : ''}`)}
    </div>
    ${!hourly.some(point => point.passengers !== null) && /gtfs|public/.test(data.network?.source || '') ? `<div class="section-gap">${banner('Static GTFS supplies scheduled service. Import local boarding counts to unlock demand analysis.')}</div>` : ''}`,
    mount() {
      drawChart('overview-demand', { labels: hourly.map(point => hour(point.hour)), series: [{ label: 'Boardings', values: hourly.map(point => point.passengers) }], fill: true });
      drawChart('overview-trend', { labels: daily.map(point => readableDate(point.date, { month: 'short', day: 'numeric' })), series: [{ label: 'Boardings', values: daily.map(point => point.passengers) }] });
      drawChart('overview-routes', { labels: byRoute.map(point => point.public_id || point.route_id), series: [{ label: 'Boardings', values: byRoute.map(point => point.passengers) }], type: 'bar' });
    },
  };
}

export async function reports(context) {
  const { filters, api } = context;
  const data = await api('/dashboard/overview');
  const dateTo = filters.date_to || data.date || '';
  const dateFrom = filters.date_from || dateTo;
  const downloads = [
    ['CSV data', 'Use fleet utilization, boarding counts, disruptions, and modeled metrics in a data workflow.', 'csv'],
    ['PDF report', 'Share operational performance and optimization recommendations as a formatted report.', 'pdf'],
  ];
  return {
    html: `${head('Reports', 'Export operational and service-planning results.', '', 'Analysis')}
      <form id="report-filters" class="toolbar" data-form="reports">
        ${label('From date', `<input type="date" name="date_from" value="${escape(dateFrom)}" max="${escape(dateTo)}" required>`)}
        ${label('Through date', `<input type="date" name="date_to" value="${escape(dateTo)}" min="${escape(dateFrom)}" required>`)}
        <button class="button" type="submit" style="align-self:end">${icon('check')} Apply dates</button>
      </form>
      <div class="cols-2">${downloads.map(([titleText, desc, format]) => panel(titleText, desc,
        `<a class="button primary" href="${exportHref(context, format, dateFrom, dateTo)}">${icon('download')} Download ${format.toUpperCase()}</a>`)).join('')}</div>`,
  };
}
