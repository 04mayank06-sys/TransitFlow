import { escape, icon, number, validColor } from './ui.js';

const colors = ['#167d72', '#d09038', '#526d89', '#6f6b95'];
const chartInstances = [];
const maps = [];
let nextChartId = 0;

export function disposeGraphics() {
  chartInstances.splice(0).forEach(chart => chart.destroy());
  maps.splice(0).forEach(map => map.remove());
}

const maxNumeric = values => Math.max(0, ...values.filter(value => value !== null).map(Number).filter(Number.isFinite));

export function drawChart(id, { labels, series, type = 'line', suffix = '', fill = false, max } = {}) {
  const target = document.getElementById(id);
  if (!target || !labels?.length || !series.length) return;
  const chartSeries = series.map((dataset, index) => ({
    ...dataset, color: validColor(dataset.color || colors[index % colors.length]),
  }));
  if (!window.Chart) {
    drawChartFallback(target, { labels, series: chartSeries, type, suffix, max });
    return;
  }
  const canvas = document.createElement('canvas');
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', target.dataset.label || 'Transit data chart');
  target.replaceChildren(canvas);
  const datasets = chartSeries.map(dataset => ({
    label: dataset.label,
    data: dataset.values,
    borderColor: dataset.color,
    borderWidth: type === 'line' ? 2.2 : 0,
    backgroundColor: type === 'line' ? `${dataset.color}20` : `${dataset.color}d9`,
    pointBorderColor: dataset.color,
    pointBackgroundColor: dataset.color,
    pointRadius: labels.length <= 7 ? 2 : 0,
    pointHoverRadius: 4,
    tension: .24,
    fill,
    borderRadius: 3,
    maxBarThickness: 34,
  }));
  chartInstances.push(new window.Chart(canvas, {
    type,
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { intersect: false, mode: 'index' },
      plugins: {
        legend: { display: false },
        tooltip: {
          displayColors: chartSeries.length > 1,
          callbacks: { label: item => `${item.dataset.label}: ${number(item.raw, 1)}${suffix}` },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { color: '#667982', maxTicksLimit: 8, maxRotation: 0 } },
        y: {
          beginAtZero: true,
          ...(max === undefined ? {} : { suggestedMax: max }),
          border: { display: false },
          grid: { color: '#e8edeb' },
          ticks: { color: '#667982', maxTicksLimit: 5, callback: value => `${number(value, 1)}${suffix}` },
        },
      },
    },
  }));
}

function drawChartFallback(target, { labels, series, type, suffix, max }) {
  const width = Math.max(270, target.clientWidth);
  const height = Math.max(160, target.clientHeight);
  const left = 43;
  const bottom = height - 27;
  const chartWidth = width - left - 12;
  const chartHeight = bottom - 12;
  const limit = Math.max(1, max || 0, ...series.map(dataset => maxNumeric(dataset.values)));
  const step = labels.length ? chartWidth / labels.length : chartWidth;
  const x = index => type === 'bar' || labels.length === 1 ? left + step * (index + .5) : left + chartWidth * index / (labels.length - 1);
  const y = value => bottom - Number(value) * chartHeight / limit;
  const tick = Math.max(1, Math.ceil(labels.length / (width < 420 ? 4 : 7)));
  const guides = Array.from({ length: 5 }, (_, index) => {
    const value = limit * index / 4;
    return `<path d="M${left} ${y(value)}H${width - 12}" stroke="#e8edeb"/><text x="${left - 7}" y="${y(value) + 4}" text-anchor="end">${number(value)}${suffix}</text>`;
  }).join('');
  const ticks = labels.map((item, index) => index % tick === 0
    ? `<text x="${x(index)}" y="${height - 6}" text-anchor="${index === 0 ? 'start' : 'middle'}">${escape(item)}</text>` : '').join('');
  const drawings = series.map(({ label: name, values, color }, index) => {
    const marks = values.map((value, point) => value === null || value === undefined || !Number.isFinite(Number(value)) ? '' : (
      type === 'bar'
        ? `<rect tabindex="0" x="${x(point) - step * .34 + index * step * .68 / series.length}" y="${y(value)}" width="${step * .6 / series.length}" height="${Math.max(0, bottom - y(value))}" rx="2" fill="${color}"><title>${escape(labels[point])} · ${escape(name)} ${number(value, 1)}${suffix}</title></rect>`
        : `<circle tabindex="0" cx="${x(point)}" cy="${y(value)}" r="3" fill="${color}"><title>${escape(labels[point])} · ${escape(name)} ${number(value, 1)}${suffix}</title></circle>`
    )).join('');
    const path = values.reduce((segments, value, point) => {
      if (value !== null && value !== undefined && Number.isFinite(Number(value))) {
        segments.push(`${point > 0 && values[point - 1] != null ? 'L' : 'M'}${x(point)},${y(value)}`);
      }
      return segments;
    }, []).join(' ');
    return `${type === 'bar' ? '' : `<path d="${path}" fill="none" stroke="${color}" stroke-width="2"/>`}${marks}`;
  }).join('');
  const title = `chart-title-${++nextChartId}`;
  target.innerHTML = `<svg class="chart-fallback" role="group" aria-labelledby="${title}" viewBox="0 0 ${width} ${height}"><title id="${title}">${escape(target.dataset.label || 'Transit data chart')}</title>${guides}${ticks}${drawings}</svg>`;
}

export const layerColors = { routes: '#167d72', stops: '#456071', hotspots: '#c68028', underserved: '#a43b42', served: '#539480', unknown: '#78858a', density: '#66608f', vehicles: '#128f75', alternatives: '#91734a' };

const atPoint = (name, coordinates, properties = {}) => ({
  type: 'Feature', geometry: { type: 'Point', coordinates }, properties: { name, ...properties },
});

export function positionFeatures(vehicles) {
  return (vehicles || []).filter(vehicle => vehicle.lat != null && vehicle.lon != null).map(vehicle => {
    const details = [
      vehicle.route_id ? `Route ${vehicle.route_id}` : 'Unassigned',
      vehicle.status,
      vehicle.occupancy_pct != null ? `${number(vehicle.occupancy_pct, 1)}% occupancy` : '',
      vehicle.delay_minutes != null ? `${number(vehicle.delay_minutes, 1)} min delay` : '',
      vehicle.eta_minutes != null ? `ETA ${number(vehicle.eta_minutes, 1)} min` : '',
    ].filter(Boolean);
    const color = vehicle.occupancy_pct >= 90 ? '#a43b42' : vehicle.delay_minutes > 5 ? '#c68028' : layerColors.vehicles;
    return atPoint(vehicle.name || vehicle.id, [vehicle.lon, vehicle.lat], { details, color });
  });
}

function featureDetails(feature) {
  const props = feature.properties || {};
  const details = props.details || [
    props.public_id && `Route ${props.public_id}`,
    props.status,
    props.passengers != null && `${number(props.passengers, 1)} estimated passengers`,
    props.population != null && `Population ${number(props.population)}`,
    props.population_density_km2 != null && `${number(props.population_density_km2)} residents per km²`,
    props.distance_m != null && `${number(props.distance_m)} m to ${props.nearest_stop || 'nearest stop'}`,
    props.accessible === true && 'Within walking threshold',
    props.accessible === false && 'Outside walking threshold',
  ].filter(Boolean);
  return [props.name || props.route_id || props.stop_id || props.area_id || 'Map feature', ...details];
}

function positioned(groups) {
  const features = Object.entries(groups).flatMap(([layer, candidate]) => (
    candidate?.features || candidate || []
  ).map(feature => ({ feature, layer })));
  return features.filter(({ feature }) => {
    const lines = feature.geometry?.type === 'Point' ? [feature.geometry.coordinates] : feature.geometry?.coordinates;
    return Array.isArray(lines) && lines.length > 0 && lines.every(point => (
      Array.isArray(point) && point.length >= 2 && Number.isFinite(point[0]) && Number.isFinite(point[1])
    ));
  });
}

export function drawMap(id, groups) {
  const target = document.getElementById(id);
  if (!target) return null;
  const located = positioned(groups);
  if (!located.length) {
    target.innerHTML = '<div class="map-empty">No mapped positions are available for this network.</div>';
    return null;
  }
  return window.L ? drawLeaflet(target, located) : drawMapFallback(target, located);
}

function drawLeaflet(target, located) {
  const L = window.L;
  const map = L.map(target, { scrollWheelZoom: false, minZoom: 2, maxZoom: 19, attributionControl: true });
  maps.push(map);
  map.attributionControl.setPrefix(false);
  const tilesEnabled = localStorage.getItem('transitflow.tiles') !== 'off';
  const tileLayer = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  });
  if (tilesEnabled) {
    const available = document.createElement('div');
    let shown = false;
    tileLayer.on('tileerror', () => {
      if (shown) return;
      shown = true;
      available.className = 'map-info';
      available.textContent = 'Basemap temporarily unavailable. Transit layers remain visible.';
      target.append(available);
    });
    tileLayer.on('tileload', () => available.remove());
    tileLayer.addTo(map);
  }
  const aggregate = L.featureGroup();
  const byLayer = new Map();
  for (const { feature, layer } of located) {
    const color = validColor(feature.properties?.color || layerColors[layer]);
    const item = L.geoJSON(feature, {
      style: { color, weight: layer === 'alternatives' ? 5 : 4, opacity: .86, dashArray: layer === 'alternatives' ? '7 5' : undefined },
      pointToLayer: (_, latlng) => L.circleMarker(latlng, {
        color: 'white', weight: 1.4, fillColor: color, fillOpacity: .95,
        radius: layer === 'density' ? radiusForDensity(feature) : layer === 'stops' ? 4.2 : layer === 'vehicles' ? 6.7 : 7.3,
      }),
    });
    const [name, ...details] = featureDetails(feature);
    item.bindPopup(`<strong>${escape(name)}</strong>${details.map(line => `<br>${escape(line)}`).join('')}`);
    if (!byLayer.has(layer)) byLayer.set(layer, L.layerGroup().addTo(map));
    byLayer.get(layer).addLayer(item);
    aggregate.addLayer(item);
  }
  const bounds = aggregate.getBounds();
  if (bounds.isValid()) map.fitBounds(bounds, { padding: [22, 22], maxZoom: 15 });
  return {
    toggle(layer, visible) {
      if (!byLayer.has(layer)) return;
      const items = byLayer.get(layer);
      if (visible && !map.hasLayer(items)) items.addTo(map);
      if (!visible && map.hasLayer(items)) map.removeLayer(items);
    },
  };
}

function drawMapFallback(target, located) {
  const coordinates = located.flatMap(({ feature }) => feature.geometry.type === 'Point'
    ? [feature.geometry.coordinates] : feature.geometry.coordinates);
  const lons = coordinates.map(point => point[0]);
  const lats = coordinates.map(point => point[1]);
  const west = Math.min(...lons);
  const east = Math.max(...lons);
  const north = Math.max(...lats);
  const south = Math.min(...lats);
  const width = 750;
  const height = 430;
  const latitude = (north + south) / 2;
  const lonScale = Math.max(.1, Math.cos(latitude * Math.PI / 180));
  const scale = Math.min((width - 56) / Math.max(.006, (east - west) * lonScale), (height - 64) / Math.max(.006, north - south));
  const point = ([lon, lat]) => [
    width / 2 + (lon - (east + west) / 2) * scale * lonScale,
    height / 2 + (latitude - lat) * scale,
  ].map(value => Math.round(value * 10) / 10);
  const features = located.map(({ feature, layer }, index) => {
    const props = feature.properties || {};
    const [name, ...description] = featureDetails(feature);
    const text = [name, ...description].join(' · ');
    const data = `tabindex="0" role="button" data-feature="${index}" data-layer="${layer}" aria-label="${escape(text)}"`;
    const color = validColor(props.color || layerColors[layer]);
    if (feature.geometry.type === 'Point') {
      const [cx, cy] = point(feature.geometry.coordinates);
      return `<circle ${data} cx="${cx}" cy="${cy}" r="${layer === 'density' ? radiusForDensity(feature) : layer === 'stops' ? 4.8 : 8}" fill="${color}" stroke="white" stroke-width="1.7"><title>${escape(text)}</title></circle>`;
    }
    return `<polyline ${data} points="${feature.geometry.coordinates.map(position => point(position).join(',')).join(' ')}" fill="none" stroke="${color}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><title>${escape(text)}</title></polyline>`;
  }).join('');
  target.innerHTML = `<svg class="map-alt" viewBox="0 0 ${width} ${height}" role="group" aria-label="Interactive transit coordinates">${features}</svg>
    <div class="map-controls"><button type="button" class="icon-button" data-zoom="in" aria-label="Zoom in">${icon('plus')}</button>
    <button type="button" class="icon-button" data-zoom="out" aria-label="Zoom out">${icon('minus')}</button>
    <button type="button" class="icon-button" data-zoom="reset" aria-label="Reset map view">${icon('target')}</button></div>
    <div class="map-info" aria-live="polite">Transit coordinates · Select a route or marker</div>`;
  const svg = target.querySelector('svg');
  const info = target.querySelector('.map-info');
  let view = [0, 0, width, height];
  const update = () => svg.setAttribute('viewBox', view.join(' '));
  function zoom(operation) {
    if (operation === 'reset') view = [0, 0, width, height];
    else {
      const [x, y, w, h] = view;
      const factor = operation === 'in' ? .72 : 1.38;
      if (w * factor < width * .13 || w * factor > width * 2.2) return;
      view = [x - (w * factor - w) / 2, y - (h * factor - h) / 2, w * factor, h * factor];
    }
    update();
  }
  target.querySelectorAll('[data-zoom]').forEach(button => button.addEventListener('click', () => zoom(button.dataset.zoom)));
  function select(event) {
    const index = event.target.closest('[data-feature]')?.dataset.feature;
    if (index != null) info.textContent = featureDetails(located[index].feature).join(' · ');
  }
  svg.addEventListener('click', select);
  svg.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      select(event);
    }
  });
  let drag;
  svg.addEventListener('pointerdown', event => {
    if (!event.target.closest('[data-feature]')) {
      drag = { x: event.clientX, y: event.clientY };
      svg.setPointerCapture(event.pointerId);
    }
  });
  svg.addEventListener('pointermove', event => {
    if (!drag) return;
    const box = svg.getBoundingClientRect();
    view[0] -= (event.clientX - drag.x) * view[2] / box.width;
    view[1] -= (event.clientY - drag.y) * view[3] / box.height;
    drag = { x: event.clientX, y: event.clientY };
    update();
  });
  svg.addEventListener('pointerup', () => { drag = null; });
  svg.addEventListener('pointercancel', () => { drag = null; });
  return {
    toggle(layer, visible) {
      svg.querySelectorAll('[data-layer]').forEach(feature => {
        if (feature.dataset.layer === layer) feature.style.display = visible ? '' : 'none';
      });
    },
  };
}

function radiusForDensity(feature) {
  return Math.min(25, Math.max(5, Math.sqrt(feature.properties.population_density_km2) / 5));
}
