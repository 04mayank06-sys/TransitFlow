import { banner, button, detail, empty, escape, head, icon, label, minutes, number, options, panel, percent, pill, routeLink, routeOptions, source, stamp, stat, status, table, token, validColor, withUnit } from './ui.js';
import { drawChart, drawMap, layerColors, positionFeatures } from './graphics.js';

const byStatus = ['active', 'paused', 'disrupted'];
const vehicleStates = ['active', 'inactive', 'maintenance'];
const actionButton = (text, symbol, action, id, classes = '') => `<button type="button" class="button small ${classes}" data-action="${action}" data-id="${escape(id)}">${icon(symbol)}${escape(text)}</button>`;
const locationGroups = geo => ({
  routes: (geo.features || []).filter(item => item.geometry?.type === 'LineString'),
  stops: (geo.features || []).filter(item => item.geometry?.type === 'Point'),
});
const mapContainer = (name, id, large = true) => `<div id="${id}" class="map ${large ? 'large' : ''}" aria-label="${escape(name)}"></div>`;
const legend = items => `<div class="legend-row">${items.map(([name, color]) => `<span><i class="legend-key" style="--swatch:${color}"></i>${escape(name)}</span>`).join('')}</div>`;
const fieldText = (text, name, value = '', additional = '', className = '') => label(text, `<input name="${name}" value="${escape(value)}" ${additional}>`, className);
const updateActions = (edit, remove, id) => `<div class="actions">${actionButton('Edit', 'edit', edit, id)}${actionButton('Delete', 'delete', remove, id, 'danger')}</div>`;

export async function routes(context) {
  const { id, api, filters } = context;
  if (id) return routeDetails(api, id);
  const routes = await api('/routes', { query: { search: filters.search, status: filters.status } });
  const rows = routes.map(route => [
    token(route.public_id || route.id, route.color), routeLink(route),
    `<span>${escape(route.start_name || '—')}</span><span class="meta">${escape(route.end_name || '—')}</span>`,
    number(route.stops?.length), withUnit(route.distance_km, ' km'), minutes(route.round_trip_minutes),
    number(route.assigned_vehicles), status(route.status), updateActions('edit-route', 'delete-route', route.id),
  ]);
  return {
    html: `${head('Route management', 'Review service structure, stop order, and operating status.', button('Add route', 'plus', 'new-route', 'primary'), 'Network operations')}
      <form class="toolbar" data-form="route-search">
        <input class="wide" type="search" aria-label="Search routes" name="search" value="${escape(filters.search || '')}" placeholder="Find a route">
        <select name="status" aria-label="Filter route status" data-filter>${options(byStatus, filters.status, 'All statuses')}</select>
        <button type="submit" class="button">${icon('search')} Search</button>
      </form>
      ${panel('Service routes', `${routes.length} records`, table(['Code', 'Route', 'Terminals', 'Stops', 'Distance', 'Cycle time', 'Fleet', 'Status', 'Actions'], rows, 'No routes match your filters.'), { flush: true })}`,
  };
}

async function routeDetails(api, id) {
  const [route, geo] = await Promise.all([api(`/routes/${encodeURIComponent(id)}`), api('/geospatial/routes', { query: { route_id: id } })]);
  const stops = route.stops || [];
  const facts = [
    ['Start terminal', route.start_name || '—'], ['End terminal', route.end_name || '—'],
    ['Route distance', withUnit(route.distance_km, ' km', 2)], ['Cycle time', minutes(route.round_trip_minutes)],
    ['Assigned vehicles', number(route.assigned_vehicles)], ['Latest daily boardings', number(route.passengers)],
    ['Reported vehicle load', percent(route.utilization_pct)], ['Record source', source(route.source)],
  ].map(([key, value]) => detail(key, value)).join('');
  return {
    html: `${head(route.name, `${route.public_id || route.id} · ${route.start_name || 'Service route'}${route.end_name ? ` to ${route.end_name}` : ''}`, `
      <a class="button" href="#routes">${icon('routes')} All routes</a>
      ${actionButton('Edit route', 'edit', 'edit-route', route.id, 'primary')}`, 'Route detail')}
      <div class="overview-grid">
        ${panel('Route map', 'Select a stop or line to inspect the service.', mapContainer('Route and stops', 'route-map'))}
        ${panel('Service profile', 'Route configuration and latest fleet snapshot', facts, { right: status(route.status) })}
      </div>
      <div class="section-gap">${panel('Ordered stops', 'Stop sequence for the primary route pattern', table(['Sequence', 'Stop', 'Code', 'Latitude', 'Longitude'], stops.map(stop => [
        number(stop.sequence), escape(stop.name), token(stop.public_id || stop.id), number(stop.lat, 5), number(stop.lon, 5),
      ]), 'This route has no mapped stops.'), { flush: true })}</div>`,
    mount() { drawMap('route-map', locationGroups(geo)); },
  };
}

export function routeForm(route, stops) {
  const ordered = (route?.stops || []).map(stop => stop.id).join('\n');
  const availableStops = stops.map(stop => [stop.id, `${stop.name} · ${stop.public_id || stop.id}`]);
  return `<form data-form="save-route" data-id="${escape(route?.id || '')}" data-initial-stops="${escape(ordered)}" class="field-grid">
    ${route ? '' : fieldText('Route ID', 'id', '', 'required maxlength="64" pattern="[A-Za-z0-9_.\\-]+" placeholder="R08"')}
    ${fieldText('Public route code', 'public_id', route?.public_id || '', 'maxlength="200" placeholder="R08"')}
    ${fieldText('Route name', 'name', route?.name || '', 'required maxlength="200"', 'full')}
    ${fieldText('Start terminal', 'start_name', route?.start_name || '', 'maxlength="200"')}
    ${fieldText('End terminal', 'end_name', route?.end_name || '', 'maxlength="200"')}
    ${fieldText('Route distance (km)', 'distance_km', route?.distance_km ?? 0, 'type="number" min="0" max="1000" step="0.01" required')}
    ${fieldText('Cycle time (min)', 'round_trip_minutes', route?.round_trip_minutes ?? '', 'type="number" min="0.01" max="2880" step="0.01"')}
    ${label('Status', `<select name="status">${options(byStatus, route?.status || 'active')}</select>`)}
    ${label('Route color', `<input name="color" type="color" value="${validColor(route?.color)}">`)}
    ${label('Stop sequence (one stop ID per line)', `<textarea name="stop_ids" rows="4">${escape(ordered)}</textarea>`, 'full')}
    ${availableStops.length ? label('Append a network stop to the sequence', `<select data-append-stop>${options(availableStops, '', 'Choose a stop')}</select>`, 'full') : '<p class="meta full">Import mapped stops before assigning a route path.</p>'}
    <div data-form-error class="form-error full" hidden></div>
    <div class="actions full">${button('Cancel', '', 'close-dialog')}<button class="button primary" type="submit">${icon('check')} Save route</button></div>
  </form>`;
}

export async function operations(context) {
  const { api } = context;
  const [data, geo, routes] = await Promise.all([api('/operations'), api('/geospatial/routes'), api('/routes')]);
  const { vehicles = [], summary = {}, incidents = [] } = data;
  const routeMap = new Map(routes.map(route => [route.id, route]));
  const rows = vehicles.map(vehicle => [
    `<strong>${escape(vehicle.name || vehicle.id)}</strong><span class="meta mono-id">${escape(vehicle.id)}</span>`,
    vehicle.route_id ? routeLink(routeMap.get(vehicle.route_id) || vehicle, routeMap.get(vehicle.route_id)?.public_id || vehicle.route_id) : '—',
    status(vehicle.position_status || (vehicle.occupancy_pct >= 90 ? 'overcrowded' : vehicle.delay_minutes > 5 ? 'delayed' : vehicle.status)),
    percent(vehicle.occupancy_pct), minutes(vehicle.delay_minutes), minutes(vehicle.eta_minutes), escape(stamp(vehicle.position_at)),
  ]);
  const locationSource = data.simulation ? 'Demo simulation' : data.source ? source(data.source) : 'Reported snapshots';
  return {
    incidents,
    html: `${head('Live operations', 'Track vehicle positions, crowding, and service incidents.', button('Refresh snapshot', 'refresh', 'refresh'), 'Network operations')}
      ${data.simulation ? banner('Demonstration mode. Vehicle positions and arrival estimates are simulated.', 'warn') : banner('Positions come from reported or uploaded vehicle snapshots, with timestamps where available.')}
      <div class="stats">
        ${stat('Active vehicles', number(summary.active), 'fleet')}
        ${stat('Delayed vehicles', number(summary.delayed), 'clock', '', 'amber')}
        ${stat('Overcrowded vehicles', number(summary.overcrowded), 'people', '', 'amber')}
        ${stat('Disrupted routes', number(summary.disrupted), 'alert', '', 'amber')}
      </div>
      <div class="overview-grid">
        ${panel('Network positions', 'Select a marker for vehicle status and available arrival estimates.', mapContainer('Vehicle positions and network lines', 'operation-map'), {
          right: pill(locationSource, data.simulation ? 'warn' : ''),
          footer: legend([['Vehicle', '#128f75'], ['Delayed', '#c68028'], ['Overcrowded', '#a43b42']]),
        })}
        ${panel('Service incidents', 'Current disruption records', incidents.length ? `<ul class="list">${incidents.map(item =>
          `<li class="list-row"><span><strong>${escape(item.title)}</strong><span class="meta"> ${routeLink(item, item.route_id)}</span></span>${status(item.status)}</li>`).join('')}</ul>`
          : empty('No service incidents have been reported.'))}
      </div>
      <div class="section-gap">${panel('Vehicle snapshot', 'Occupancy, delay, and arrival times where available', table(['Vehicle', 'Route', 'Status', 'Occupancy', 'Delay', 'ETA', 'Position time (UTC)'], rows, 'No vehicle snapshots are registered.'), { flush: true })}</div>`,
    mount() { drawMap('operation-map', { ...locationGroups(geo), vehicles: positionFeatures(vehicles) }); },
  };
}

export async function fleet(context) {
  const { api, filters } = context;
  const [vehicles, routes] = await Promise.all([api('/vehicles'), api('/routes')]);
  const routeMap = new Map(routes.map(route => [route.id, route]));
  const text = String(filters.search || '').toLowerCase();
  const filtered = vehicles.filter(vehicle => (!filters.status || vehicle.status === filters.status)
    && (!text || `${vehicle.id} ${vehicle.name} ${vehicle.route_id || ''}`.toLowerCase().includes(text)));
  const rows = filtered.map(vehicle => [
    `<strong>${escape(vehicle.name)}</strong><span class="meta mono-id">${escape(vehicle.id)}</span>`,
    status(vehicle.status), number(vehicle.capacity), vehicle.route_id ? routeLink(routeMap.get(vehicle.route_id) || vehicle, routeMap.get(vehicle.route_id)?.public_id || vehicle.route_id) : 'Unassigned',
    percent(vehicle.occupancy_pct), escape(source(vehicle.source)), updateActions('edit-vehicle', 'delete-vehicle', vehicle.id),
  ]);
  const stateCounts = Object.fromEntries(vehicleStates.map(value => [value, vehicles.filter(vehicle => vehicle.status === value).length]));
  const allocation = routes.filter(route => route.assigned_vehicles > 0);
  return {
    html: `${head('Fleet management', 'Manage fleet capacity, maintenance, and route assignments.', button('Register vehicle', 'plus', 'new-vehicle', 'primary'), 'Network operations')}
      <div class="stats">
        ${stat('Registered vehicles', number(vehicles.length), 'fleet')}
        ${stat('Active', number(stateCounts.active), 'operations')}
        ${stat('Inactive', number(stateCounts.inactive), 'clock')}
        ${stat('Maintenance', number(stateCounts.maintenance), 'settings', '', 'amber')}
      </div>
      <div class="cols-2">
        ${panel('Route allocation', 'Active and assigned vehicles by route', allocation.length
          ? '<div class="chart-legend"><span><i style="--swatch:#167d72"></i> Active</span><span><i style="--swatch:#526d89"></i> Assigned</span></div><div id="fleet-allocation" class="chart-wrap short" data-label="Active and assigned vehicles by route"></div>' : empty('Assign vehicles to routes to see allocation.'))}
        ${panel('Vehicle utilization', 'Reported load for active route vehicles', allocation.length
          ? '<div id="fleet-utilization" class="chart-wrap short" data-label="Average reported occupancy by route"></div>' : empty('Route occupancy is available after a vehicle report is uploaded.'))}
      </div>
      <form class="toolbar section-gap" data-form="fleet-search">
        <input type="search" class="wide" name="search" aria-label="Find a vehicle" placeholder="Find a vehicle" value="${escape(filters.search || '')}">
        <select name="status" aria-label="Filter fleet status" data-filter>${options(vehicleStates, filters.status, 'All statuses')}</select>
        <button class="button" type="submit">${icon('search')} Search</button>
      </form>
      ${panel('Fleet registry', `${filtered.length} matching vehicles`, table(['Vehicle', 'Status', 'Capacity', 'Route assignment', 'Occupancy', 'Source', 'Actions'], rows, 'No vehicles match these filters.'), { flush: true })}`,
    mount() {
      const labels = allocation.map(route => route.public_id || route.id);
      drawChart('fleet-allocation', { labels, type: 'bar', series: [
        { label: 'Active', values: allocation.map(route => route.active_vehicles) },
        { label: 'Assigned', values: allocation.map(route => route.assigned_vehicles), color: '#526d89' },
      ] });
      drawChart('fleet-utilization', {
        labels, type: 'bar', suffix: '%', max: 100,
        series: [{ label: 'Reported occupancy', values: allocation.map(route => route.utilization_pct) }],
      });
    },
  };
}

export function vehicleForm(vehicle, routes) {
  return `<form data-form="save-vehicle" data-id="${escape(vehicle?.id || '')}" class="field-grid">
    ${vehicle ? '' : fieldText('Vehicle ID', 'id', '', 'required maxlength="64" pattern="[A-Za-z0-9_.\\-]+" placeholder="BUS-101"')}
    ${fieldText('Display name', 'name', vehicle?.name || '', 'required maxlength="200"')}
    ${fieldText('Capacity', 'capacity', vehicle?.capacity || '', 'required type="number" min="1" max="400" step="1"')}
    ${label('Status', `<select name="status">${options(vehicleStates, vehicle?.status || 'active')}</select>`)}
    ${label('Route assignment', `<select name="route_id">${options(routeOptions(routes), vehicle?.route_id, 'Unassigned')}</select>`)}
    ${fieldText('Reported passengers', 'occupancy', vehicle?.occupancy ?? '', 'type="number" min="0" max="800" step="1"')}
    ${fieldText('Reported delay (min)', 'delay_minutes', vehicle?.delay_minutes ?? '', 'type="number" min="-180" max="1440" step="1"')}
    ${fieldText('Latitude', 'lat', vehicle?.lat ?? '', 'type="number" min="-90" max="90" step="any"')}
    ${fieldText('Longitude', 'lon', vehicle?.lon ?? '', 'type="number" min="-180" max="180" step="any"')}
    ${fieldText('Position timestamp (UTC)', 'position_at', vehicle?.position_at?.slice(0, 16) || '', 'type="datetime-local"')}
    <div data-form-error class="form-error full" hidden></div>
    <div class="actions full">${button('Cancel', '', 'close-dialog')}<button class="button primary" type="submit">${icon('check')} Save vehicle</button></div>
  </form>`;
}

export async function geography(context) {
  const radius = context.filters.walking_m || 500;
  const [{ features = [] }, hotspots, access] = await Promise.all([
    context.api('/geospatial/routes'),
    context.api('/geospatial/hotspots'),
    context.api('/geospatial/accessibility', { query: { walking_m: radius } }),
  ]);
  const groups = {
    ...locationGroups({ features }),
    hotspots: hotspots.features || [],
    underserved: (access.features || []).filter(item => item.properties?.accessible === false),
    served: (access.features || []).filter(item => item.properties?.accessible === true),
    unknown: (access.features || []).filter(item => item.properties?.accessible == null),
    density: (access.features || []).filter(item => item.properties?.population_density_km2 != null).map(item => (
      { ...item, properties: { ...item.properties, color: '#66608f' } }
    )),
  };
  const coverage = access.summary || {};
  const coverageKnown = coverage.areas > 0 && access.status === 'ready';
  const records = (access.features || []).slice().sort((a, b) => (b.properties.distance_m || 0) - (a.properties.distance_m || 0));
  const rows = records.map(({ properties: item }) => [
    escape(item.name), number(item.population), number(item.population_density_km2, 1),
    withUnit(item.distance_m, ' m', 0), escape(item.nearest_stop || '—'),
    item.accessible == null ? pill('Unknown') : item.accessible ? pill('Within radius', 'good') : pill('Underserved', 'warn'),
  ]);
  const layers = [
    ['routes', 'Routes'], ['stops', 'Stops'], ['hotspots', 'Demand hotspots'],
    ['served', 'Within radius'], ['underserved', 'Underserved'], ['unknown', 'Unknown coverage'], ['density', 'Population density'],
  ];
  return {
    html: `${head('Geographic intelligence', 'Compare transit coverage with demand and population.', '', 'Service planning')}
      <div class="stats">
        ${stat('Mapped stops', number(groups.stops.length), 'pin')}
        ${stat('Population assessed', coverageKnown ? number(coverage.population) : '—', 'people', escape(source(access.source)))}
        ${stat('Underserved residents', coverageKnown ? number(coverage.underserved_population) : '—', 'alert', '', 'amber')}
        ${stat('Underserved areas', coverageKnown ? number(coverage.underserved_areas) : '—', 'geography', '', 'amber')}
      </div>
      ${panel('Transit coverage', 'Geographic scale and location supplied by the selected network.', `
        <div class="toolbar split">
          <div class="checks" role="group" aria-label="Map layers">${layers.map(([id, name]) => `<label><input type="checkbox" data-layer-toggle="${id}" ${id !== 'density' ? 'checked' : ''} ${groups[id].length ? '' : 'disabled'}>${escape(name)}</label>`).join('')}</div>
          <form class="field-row" data-form="accessibility">${label('Access radius (m)', `<input type="number" name="walking_m" min="100" max="3000" step="1" value="${escape(radius)}" style="width:84px" required>`, 'inline')}<button class="button small" type="submit">Apply</button></form>
        </div>${mapContainer('Routes, stops, demand and coverage', 'accessibility-map')}`, {
        footer: `<span>${escape(access.method || 'Coverage is measured to the nearest active stop.')}</span>${legend([['Demand', layerColors.hotspots], ['Within radius', layerColors.served], ['Underserved', layerColors.underserved]])}`,
      })}
      <div class="section-gap">${panel('Population coverage by area', 'Centroid distances are straight-line estimates.', table(['Area', 'Residents', 'Residents / km²', 'Nearest stop', 'Stop name', 'Coverage'], rows, 'Import population areas to calculate transit access.'), { flush: true })}</div>`,
    mount() {
      const map = drawMap('accessibility-map', groups);
      document.querySelectorAll('[data-layer-toggle]').forEach(input => {
        map?.toggle(input.dataset.layerToggle, input.checked);
        input.addEventListener('change', () => map?.toggle(input.dataset.layerToggle, input.checked));
      });
    },
  };
}
