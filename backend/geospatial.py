"""Route, stop, boardings, and population-centroid GeoJSON layers."""

from collections import defaultdict
from datetime import datetime, time, timedelta
from math import asin, cos, radians, sin, sqrt

from sqlalchemy import func, select

from .forecasting import as_date, source_label
from .models import PopulationArea, Ridership, Stop, StopTime, Trip

EARTH_RADIUS_M = 6_371_008.8


def distance_m(from_lat, from_lon, to_lat, to_lon):
    origin = radians(from_lat)
    destination = radians(to_lat)
    latitude = destination - origin
    longitude = radians(to_lon - from_lon)
    haversine = sin(latitude / 2) ** 2 + cos(origin) * cos(destination) * sin(longitude / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(min(1.0, haversine)))


def ordered_stops(route):
    return [
        link.stop for link in sorted(route.route_stops, key=lambda item: item.sequence)
        if link.stop is not None and link.stop.lat is not None and link.stop.lon is not None
    ]


def routes(db, selected_routes):
    features = []
    stop_routes = defaultdict(list)
    network_stops = {}
    for route in selected_routes:
        stops = ordered_stops(route)
        has_shape = bool(route.shape and len(route.shape) >= 2)
        coordinates = (
            [[lon, lat] for lat, lon in route.shape]
            if has_shape
            else [[stop.lon, stop.lat] for stop in stops]
        )
        if len(coordinates) >= 2:
            features.append(_feature(
                "LineString", coordinates,
                {
                    "kind": "route",
                    "route_id": route.id,
                    "name": route.name,
                    "color": route.color,
                    "status": route.status,
                    "source": route.source,
                    "distance_km": route.distance_km,
                    "geometry_source": "route_shape" if has_shape else "stop_connections",
                },
            ))
        for stop in stops:
            network_stops[stop.id] = stop
            if route.id not in stop_routes[stop.id]:
                stop_routes[stop.id].append(route.id)
    for route_id, stop in _trip_stops(db, selected_routes):
        network_stops[stop.id] = stop
        if route_id not in stop_routes[stop.id]:
            stop_routes[stop.id].append(route_id)
    for stop_id, stop in network_stops.items():
        features.append(_feature(
            "Point", [stop.lon, stop.lat],
            {
                "kind": "stop",
                "stop_id": stop_id,
                "name": stop.name,
                "route_ids": stop_routes[stop_id],
                "source": stop.source,
            },
        ))
    return _collection(features)


def hotspots(db, routes, date_from=None, date_to=None):
    route_ids = [route.id for route in routes]
    date_to = as_date(date_to)
    date_from = as_date(date_from)
    if not route_ids:
        return _collection([])
    if date_to is None:
        last_observation = db.scalar(
            select(func.max(Ridership.observed_at)).where(Ridership.route_id.in_(route_ids))
        )
        if last_observation is None:
            return _collection([])
        date_to = last_observation.date()
    date_from = date_from or (date_to - timedelta(days=6))
    data = db.execute(
        select(
            Ridership.route_id, Ridership.source, func.sum(Ridership.passengers), func.count(Ridership.id)
        )
        .where(
            Ridership.route_id.in_(route_ids),
            Ridership.observed_at >= datetime.combine(date_from, time()),
            Ridership.observed_at < datetime.combine(date_to + timedelta(days=1), time()),
        )
        .group_by(Ridership.route_id, Ridership.source)
    )
    metrics = defaultdict(list)
    for route_id, source, passengers, observations in data:
        metrics[route_id].append((source, passengers, observations))
    features = []
    for route in routes:
        if route.id not in metrics:
            continue
        stops = ordered_stops(route)
        if not stops:
            continue
        representative = stops[len(stops) // 2]
        activity = metrics[route.id]
        features.append(_feature(
            "Point", [representative.lon, representative.lat],
            {
                "kind": "hotspot",
                "route_id": route.id,
                "name": route.name,
                "passengers": sum(row[1] for row in activity),
                "observations": sum(row[2] for row in activity),
                "representative_stop": representative.name,
                "estimated": True,
                "source": source_label(row[0] for row in activity),
            },
        ))
    features.sort(key=lambda item: item["properties"]["passengers"], reverse=True)
    return _collection(
        features,
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
        method="Recorded route boardings placed at a representative stop",
    )


def accessibility(db, routes, walking_m=500):
    if not 100 <= walking_m <= 5000:
        raise ValueError("Enter an access radius from 100 to 5,000 meters.")
    agencies = {route.agency_id for route in routes}
    areas = list(db.scalars(
        select(PopulationArea).where(PopulationArea.agency_id.in_(agencies)).order_by(PopulationArea.id)
    ))
    active_routes = [route for route in routes if route.status == "active"] if areas else []
    by_id = {stop.id: stop for route in active_routes for stop in ordered_stops(route)}
    by_id.update({stop.id: stop for _, stop in _trip_stops(db, active_routes)})
    nearest = _nearest_stops(areas, list(by_id.values()))
    features = []
    accessible_population = 0
    underserved_population = 0
    underserved_areas = 0

    for area, (distance, stop) in zip(areas, nearest, strict=True):
        accessible = distance <= walking_m if distance is not None else None
        if accessible is True:
            accessible_population += area.population
        if accessible is False:
            underserved_population += area.population
            underserved_areas += 1
        features.append(_feature(
            "Point", [area.lon, area.lat],
            {
                "kind": "accessibility",
                "area_id": area.id,
                "name": area.name,
                "population": area.population,
                "area_km2": area.area_km2,
                "population_density_km2": (
                    round(area.population / area.area_km2, 1) if area.area_km2 else None
                ),
                "distance_m": round(distance) if distance is not None else None,
                "accessible": accessible,
                "nearest_stop": stop.name if stop else None,
                "walking_m": walking_m,
                "source": area.source,
            },
        ))

    population = sum(area.population for area in areas)
    status = "ready" if areas and by_id else "no_active_stops" if areas else "no_population_data"
    return _collection(
        features,
        status=status,
        source=source_label(area.source for area in areas),
        walking_m=walking_m,
        method="Straight-line distance from each population centroid to the closest active stop",
        summary={
            "population": population,
            "accessible_population": accessible_population,
            "underserved_population": underserved_population,
            "unassessed_population": population - accessible_population - underserved_population,
            "areas": len(areas),
            "underserved_areas": underserved_areas,
        },
    )


def _nearest_stops(areas, stops):
    if not areas or not stops:
        return [(None, None)] * len(areas)
    # Batch search scales to city feeds while keeping the distance metric spherical.
    from numpy import radians as to_radians
    from sklearn.neighbors import BallTree

    tree = BallTree(to_radians([(stop.lat, stop.lon) for stop in stops]), metric="haversine")
    distances, indices = tree.query(to_radians([(area.lat, area.lon) for area in areas]), k=1)
    return [
        (float(distance[0]) * EARTH_RADIUS_M, stops[index[0]])
        for distance, index in zip(distances, indices, strict=True)
    ]


def _trip_stops(db, routes):
    if not routes:
        return []
    return db.execute(
        select(Trip.route_id, Stop)
        .select_from(Trip)
        .join(StopTime, StopTime.trip_id == Trip.id)
        .join(Stop, Stop.id == StopTime.stop_id)
        .where(
            Trip.route_id.in_([route.id for route in routes]),
            Stop.lat.is_not(None),
            Stop.lon.is_not(None),
        )
        .distinct()
        .order_by(Trip.route_id, Stop.id)
    )


def _feature(geometry, coordinates, properties):
    return {
        "type": "Feature",
        "geometry": {"type": geometry, "coordinates": coordinates},
        "properties": properties,
    }


def _collection(features, **metadata):
    return {"type": "FeatureCollection", "features": features, **metadata}
