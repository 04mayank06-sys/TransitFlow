import { banner, detail, empty, escape, escapeId, head, hour, icon, label, minutes, number, options, panel, percent, pill, readableDate, routeLink, routeOptions, source, stamp, stat, status, table, title, token } from './ui.js';
import { drawChart, drawMap } from './graphics.js';

const hourField = (text, name, value) => label(text, `<input required type="number" name="${name}" min="${name === 'end_hour' ? 1 : 0}" max="${name === 'end_hour' ? 24 : 23}" step="1" value="${escape(value)}">`);
const dateField = (text, name, value) => label(text, `<input type="date" name="${name}" value="${escape(value)}">`);
const comparisons = [
  ['Active vehicles', 'vehicles', number],
  ['Estimated average wait', 'wait_minutes', minutes],
  ['Projected load', 'occupancy_pct', percent],
  ['Vehicle utilization', 'utilization_pct', percent],
  ['Unserved demand / hour', 'unserved_per_hour', value => number(value, 1)],
  ['Operating cost / hour', 'cost_per_hour', value => number(value, 2)],
  ['Operating cost in service window', 'cost_for_period', value => number(value, 2)],
];

function inlinePair(current, next, fmt = number) {
  return `<span class="cell-num">${escape(fmt(current))} → <strong>${escape(fmt(next))}</strong></span>`;
}

function resultMarkup(result, routes) {
  if (!result) return empty('Run an allocation or a scenario to compare the current service with an estimate.');
  const { summary, period } = result;
  const current = summary?.current;
  const next = summary?.recommended;
  const names = new Map(routes.map(route => [route.id, route]));
  const warnings = (result.warnings || []).map(message => banner(message, 'warn')).join('');
  const scenario = result.kind === 'scenario';
  const name = scenario ? 'Scenario comparison' : 'Allocation comparison';
  const dates = period?.date_from && period?.date_to
    ? ` · ${readableDate(period.date_from)} to ${readableDate(period.date_to)}` : '';
  const serviceDate = period?.service_date ? ` · Plan for ${readableDate(period.service_date)}` : '';
  const subheading = `${hour(period?.start_hour ?? 7)}–${hour(period?.end_hour ?? 10)}${dates}${serviceDate} · ${source(result.source)}`;
  const resultBadge = pill(title(result.status), result.status === 'optimal' || result.status === 'simulated' ? 'good' : 'warn');
  if (!current || !next) return panel(name, subheading, warnings || empty('There is insufficient data for this calculation.'), { right: resultBadge });
  const currency = result.currency || 'cost units';
  const cells = comparisons.map(([labelText, key, fmt]) => [
    escape(key.startsWith('cost_') ? `${labelText} (${currency})` : labelText), escape(fmt(current[key])), escape(fmt(next[key])),
  ]);
  const routeRows = (result.routes || []).map(row => {
    const route = names.get(row.route_id);
    const before = row.current || {};
    const after = row.recommended || {};
    return [
      `${token(route?.public_id || row.route_id, route?.color)} <span class="meta">${routeLink(row)}</span>`,
      number(row.demand_per_hour, 1),
      inlinePair(before.vehicles, after.vehicles),
      inlinePair(before.headway_minutes, after.headway_minutes, minutes),
      inlinePair(before.wait_minutes, after.wait_minutes, minutes),
      inlinePair(before.occupancy_pct, after.occupancy_pct, percent),
      inlinePair(before.peak_occupancy_pct, after.peak_occupancy_pct, percent),
      inlinePair(before.utilization_pct, after.utilization_pct, percent),
      inlinePair(before.cost_per_hour, after.cost_per_hour, value => number(value, 2)),
      `<button class="button small" type="button" data-action="route-alternative" data-id="${escape(row.route_id)}">Check path</button>`,
    ];
  });
  return `<div class="cols-2">
      ${panel(name, subheading, table(['Network metric', 'Current', scenario ? 'Scenario' : 'Recommended'], cells), { flush: true, right: resultBadge })}
      ${panel('Waiting time and projected load', 'Calculated from allocation, headway and route capacity', `
        <div class="chart-legend"><span><i style="--swatch:#526d89"></i> Current</span><span><i style="--swatch:#167d72"></i> ${scenario ? 'Scenario' : 'Recommended'}</span></div>
        <div id="optimization-wait" class="chart-wrap short" data-label="Before and after waiting time by route"></div>`,
      { footer: '<span>Waiting time shown in minutes by route.</span><span>Modeled estimates</span>' })}
    </div>
    <div class="section-gap">${panel('Route-level recommendations', 'Current → recommended service configuration', table(
      ['Route', 'Demand / h', 'Buses', 'Headway', 'Wait', 'Projected load', 'Peak load', 'Utilization', `Cost / h (${currency})`, 'Route path'],
      routeRows, 'No routes qualified for modeling.',
    ), { flush: true })}</div>
    ${warnings ? `<div class="section-gap">${warnings}</div>` : ''}
    ${result.assumptions?.length ? `<div class="section-gap">${panel('Model assumptions', result.demand_method || '', `<ul class="list">${result.assumptions.map(item => `<li class="list-row">${escape(item)}</li>`).join('')}</ul>`)}</div>` : ''}`;
}

export async function optimization(context) {
  const { api, state, enginePreview } = context;
  const [routes, history] = await Promise.all([api('/routes'), api('/optimization/results')]);
  const current = state.optimization || history[0]?.results || await enginePreview().catch(() => null);
  const fields = state.runFields || {};
  const scenario = state.scenarioFields || {};
  const selectedRoutes = routeOptions(routes);
  const runForm = `<form data-form="run" class="field-grid">
    ${label('Route scope', `<select name="route_id">${options(selectedRoutes, fields.route_id, 'All eligible routes')}</select>`, 'full')}
    ${hourField('Start hour', 'start_hour', fields.start_hour ?? 7)} ${hourField('End hour', 'end_hour', fields.end_hour ?? 10)}
    ${dateField('Demand history from', 'date_from', fields.date_from || '')} ${dateField('Demand history to', 'date_to', fields.date_to || '')}
    ${dateField('Plan for service date (optional)', 'service_date', fields.service_date || '')}
    ${label('Active fleet limit (optional)', `<input type="number" name="fleet_size" min="1" step="1" value="${escape(fields.fleet_size ?? '')}" placeholder="Keep current fleet budget">`, 'full')}
    <div class="actions"><button class="button primary" type="submit">${icon('optimization')} Run optimization</button></div>
    <div class="form-error full" data-form-error hidden></div>
  </form>`;
  const scenarioForm = `<form data-form="scenario" class="field-grid">
    ${label('Scenario route', `<select name="route_id" required>${options(selectedRoutes, scenario.route_id || routes[0]?.id, 'Pick a route')}</select>`)}
    ${label('Change in vehicle count', `<input type="number" name="bus_delta" min="-50" max="50" step="1" required value="${escape(scenario.bus_delta ?? 2)}">`)}
    ${hourField('Start hour', 'start_hour', scenario.start_hour ?? 7)} ${hourField('End hour', 'end_hour', scenario.end_hour ?? 10)}
    ${dateField('Demand history from', 'date_from', scenario.date_from || '')} ${dateField('Demand history to', 'date_to', scenario.date_to || '')}
    ${dateField('Plan for service date (optional)', 'service_date', scenario.service_date || '')}
    <div class="actions"><button class="button" type="submit">${icon('operations')} Simulate scenario</button></div>
    <div class="form-error full" data-form-error hidden></div>
  </form>`;
  const rows = history.map(run => [
    escape(stamp(run.created_at)), escape(title(run.results?.kind || 'allocation')),
    status(run.results?.status), escape(minutes(run.results?.summary?.recommended?.wait_minutes)),
    `<button class="button small" type="button" data-action="load-run" data-id="${escape(run.id)}">View run</button>`,
  ]);
  const graph = `<form class="toolbar" data-form="alternative">
    ${label('Route to evaluate', `<select name="route_id" required>${options(selectedRoutes, '', 'Pick a route')}</select>`)}
    <button class="button" style="align-self:end" type="submit">${icon('routes')} Check path</button>
  </form>`;
  return {
    html: `${head('Optimization engine', 'Test fleet, frequency, and route changes before changing service.', `<button type="button" class="button" data-action="jump-scenario">${icon('operations')} Plan a scenario</button><button type="button" class="button primary" data-action="jump-allocation">${icon('optimization')} Configure allocation</button>`, 'Service planning')}
      <div id="model-results">${resultMarkup(current, routes)}</div>
      <div class="cols-2 section-gap">
        ${panel('Vehicle allocation', 'Allocate active buses within the available fleet budget.', runForm)}
        ${panel('What-if scenario', 'Add or remove buses from one route during selected hours.', scenarioForm)}
      </div>
      <div class="cols-2 section-gap">
        ${panel('Saved optimization runs', 'Reopen a prior allocation calculation.', table(['Run time (UTC)', 'Type', 'Status', 'Estimated wait', ''], rows), { flush: true })}
        ${panel('Route path analysis', 'Compare a shorter path through the mapped stop network.', routes.length ? graph : empty('Import routes with ordered stops to evaluate alternatives.'))}
      </div>`,
    mount() {
      const resultRoutes = current?.routes || [];
      drawChart('optimization-wait', {
        labels: resultRoutes.map(route => routes.find(candidate => candidate.id === route.route_id)?.public_id || route.route_id),
        series: [
          { label: 'Current', values: resultRoutes.map(route => route.current?.wait_minutes), color: '#526d89' },
          { label: current?.kind === 'scenario' ? 'Scenario' : 'Recommended', color: '#167d72', values: resultRoutes.map(route => route.recommended?.wait_minutes) },
        ],
        type: 'bar',
        suffix: ' min',
      });
      state.runs = history;
    },
  };
}

export async function alternativeDetails(context, routeId) {
  const [detailResult, mapped] = await Promise.all([
    context.api(`/optimization/alternatives/${encodeURIComponent(routeId)}`),
    context.api('/geospatial/routes', { query: { route_id: routeId } }),
  ]);
  const coords = detailResult.alternative_coordinates || [];
  const features = mapped?.features || [];
  const notes = detailResult.warnings || [];
  const stops = detailResult.omitted_stops || [];
  const formatStop = stop => typeof stop === 'string' ? stop : stop.name || stop.id || stop.stop_id;
  const groups = {
    routes: features.filter(item => item.geometry?.type === 'LineString'),
    stops: features.filter(item => item.geometry?.type === 'Point'),
    alternatives: coords.length > 1 ? [{ type: 'Feature', geometry: { type: 'LineString', coordinates: coords },
      properties: { name: 'Modeled alternative' } }] : [],
  };
  return {
    html: `${status(detailResult.status)}
      ${detail('Current path', number(detailResult.current_distance_km, 2) + ' km')}
      ${detail('Alternative path', number(detailResult.alternative_distance_km, 2) + ' km')}
      ${detail('Modeled distance savings', number(detailResult.savings_km, 2) + ' km')}
      ${stops.length ? detail('Stops bypassed', stops.map(formatStop).join(', ')) : ''}
      ${detailResult.reason ? banner(detailResult.reason) : ''}
      ${notes.map(message => banner(message, 'warn')).join('')}
      <div id="alternative-map" class="map section-gap" aria-label="Route path comparison"></div>`,
    mount() { drawMap('alternative-map', groups); },
  };
}

export async function forecast(context) {
  const { api, filters } = context;
  const horizon = filters.horizon || '24h';
  const [routes, data] = await Promise.all([
    api('/routes'),
    api('/demand/forecast', { query: { horizon, route_id: filters.route_id } }),
  ]);
  const optionsMarkup = `<select name="route_id" aria-label="Forecast route" data-filter>${options(routeOptions(routes), filters.route_id, 'Network forecast')}</select>
    <select name="horizon" aria-label="Forecast horizon" data-filter>${options([['24h', 'Next 24 hours'], ['7d', 'Next 7 days']], horizon)}</select>`;
  const comparisons = data.comparison || [];
  const predicted = data.forecast || [];
  const metrics = data.metrics || {};
  const anomalies = data.anomalies || [];
  const crowding = data.overcrowding || [];
  const metricRows = [[data.model, metrics.model], [data.baseline, metrics.baseline]].filter(([, metric]) => metric).map(([model, metric]) => [
    `${escape(model)} ${model === data.selected_model ? pill('Selected', 'good') : ''}`,
    number(metric.mae, 2), number(metric.rmse, 2), percent(metric.mape),
  ]);
  return {
    html: `${head('Demand forecasting', 'Predict passenger boardings from local service history.', optionsMarkup, 'Service planning')}
      ${data.status === 'ready' ? `<div class="stats">
        ${stat('Forecast method', data.selected_model || '—', 'forecast')}
        ${stat('Forecast peak', number(data.peak?.passengers), 'people', escape(stamp(data.peak?.timestamp)))}
        ${stat('Historical observations', number(data.observations), 'database')}
        ${stat('Validation observations', number(data.validation_observations), 'check')}
      </div>` : banner('Import at least three days of hourly boarding observations to train a forecast.', 'warn')}
      <div class="overview-grid">
        ${panel(horizon === '7d' ? 'Seven-day forecast' : 'Twenty-four-hour forecast',
          'Starts after the latest boarding observation',
          predicted.length ? '<div id="future-demand" data-label="Predicted boardings" class="chart-wrap tall"></div>' : empty('A forecast cannot be calculated with the available history.'), {
            right: pill(source(data.source), /demo|simulat/.test(data.source || '') ? 'warn' : ''),
          })}
        ${panel('Validation accuracy', 'Measured on a chronological holdout', table(['Method', 'MAE', 'RMSE', 'MAPE'], metricRows, 'No validation metrics are available.'), {
          flush: true,
          footer: `<span>${data.validation_start ? `Holdout ${readableDate(data.validation_start)} – ${readableDate(data.validation_end)}` : 'History is required for a holdout.'}</span>`,
        })}
      </div>
      <div class="cols-2 section-gap">
        ${panel('Observed versus predicted', 'Most recent holdout observations', comparisons.length
          ? '<div class="chart-legend"><span><i style="--swatch:#167d72"></i> Actual</span><span><i style="--swatch:#d09038"></i> Predicted</span><span><i style="--swatch:#526d89"></i> Baseline</span></div><div id="demand-holdout" data-label="Actual and predicted boardings during holdout" class="chart-wrap"></div>'
          : empty('Upload boarding history to compare the forecast with observations.'))}
        ${panel('Unusual demand', 'Holdout observations flagged by the forecast', table(['Observation', 'Actual', 'Predicted'], anomalies.map(item => [
          escape(stamp(item.timestamp)), number(item.actual), number(item.predicted),
        ]), 'No flagged observations in the current validation window.'), { flush: true })}
      </div>
      ${filters.route_id && data.status === 'ready' ? `<div class="section-gap">${panel('Projected crowding', data.crowding_method || 'Forecast boardings compared with available seats.', table(
        ['Forecast hour', 'Boardings', 'Projected load', 'Unserved / h'], crowding.map(item => [
          escape(stamp(item.timestamp)), number(item.passengers, 1), percent(item.load_pct), number(item.unserved_per_hour, 1),
        ]), 'No forecast hours exceeded the crowding threshold with the available vehicle assignments.',
      ), { flush: true })}</div>` : ''}`,
    mount() {
      drawChart('future-demand', {
        labels: predicted.map(point => horizon === '7d' ? readableDate(point.timestamp, { month: 'short', day: 'numeric' }) : String(point.timestamp).slice(11, 16)),
        series: [{ label: 'Projected boardings', values: predicted.map(point => point.passengers) }],
        type: horizon === '7d' ? 'bar' : 'line',
        fill: true,
      });
      drawChart('demand-holdout', {
        labels: comparisons.map(point => stamp(point.timestamp)),
        series: [
          { label: 'Actual', values: comparisons.map(point => point.actual) },
          { label: 'Predicted', values: comparisons.map(point => point.predicted) },
          { label: 'Baseline', values: comparisons.map(point => point.baseline) },
        ],
      });
    },
  };
}
