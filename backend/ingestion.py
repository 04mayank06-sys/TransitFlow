"""Atomic file imports that retain provenance and isolate GTFS snapshots."""

import hashlib
import json
from datetime import timezone
from io import StringIO
from pathlib import PurePosixPath

from sqlalchemy import select

from .gtfs import import_gtfs, path_length_km
from .import_validation import (
    csv_rows,
    identifier,
    integer,
    internal_id,
    number,
    point,
    string,
    timestamp,
    unique_add,
    web_url,
    zone,
)
from .models import Agency, DataImport, PopulationArea, Ridership, Route, RouteStop, Stop, Vehicle, VehicleAssignment, utc_now

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ROUTE_STATUSES = {"active", "paused", "disrupted"}
VEHICLE_STATUSES = {"active", "inactive", "maintenance"}


def _csv(content, fields, label, limit):
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} must use UTF-8.") from exc
    yield from csv_rows(StringIO(decoded, newline=""), fields, label, limit)


def _json(content):
    try:
        return json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("The upload must be valid UTF-8 JSON.") from exc


def _items(content, field, limit, *, required=True):
    if isinstance(content, dict):
        content = content.get(field)
    if content is None and not required:
        return []
    if not isinstance(content, list) or not all(isinstance(item, dict) for item in content):
        raise ValueError(f"{field} must be an array of objects.")
    if len(content) > limit or (required and not content):
        raise ValueError(f"{field} must contain {'one to' if required else 'at most'} {limit:,} records.")
    return content


def _status(value, choices, label, default):
    if value is None or value == "":
        return default
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{label} must be one of {', '.join(sorted(choices))}.")
    return value


def _routes_lookup(db, agency_id):
    routes_query = select(Route)
    if agency_id is not None:
        routes_query = routes_query.where(Route.agency_id == agency_id)
    by_id = {}
    by_code = {}
    for route in db.scalars(routes_query):
        by_id[route.id] = route
        for code in {route.public_id, route.short_name} - {None}:
            by_code.setdefault(code, []).append(route)
    return by_id, by_code


def _route(lookup, value, label):
    if route := lookup[0].get(value):
        return route
    matches = lookup[1].get(value, ())
    if len(matches) > 1:
        raise ValueError(f"{label} route_id {value!r} is ambiguous. Select its agency or use the internal ID.")
    if not matches:
        raise ValueError(f"{label} references unknown route_id {value!r}.")
    return matches[0]


def _ingest_ridership(db, content, agency_id, source):
    lookup = _routes_lookup(db, agency_id)
    prepared = {}
    route_dates = {}
    agency_ids = set()
    time_zones = {}
    for row, label in _csv(content, {"route_id", "passengers"}, "ridership CSV", 50_000):
        route = _route(lookup, identifier(row["route_id"], f"{label} route_id"), label)
        when = timestamp(row.get("timestamp") or row.get("observed_at"), f"{label} timestamp", required=True)
        if route.agency_id not in time_zones:
            time_zones[route.agency_id] = zone(route.agency.timezone, f"{label} agency timezone")
        if when.tzinfo is not None:
            try:
                when = when.astimezone(time_zones[route.agency_id]).replace(tzinfo=None)
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"{label} timestamp falls outside the agency's representable dates.") from exc
        if any((when.minute, when.second, when.microsecond)):
            raise ValueError(f"{label} timestamp must start a whole hour in the agency's time zone.")
        count = integer(row["passengers"], f"{label} passengers", maximum=1_000_000)
        unique_add(prepared, (route.id, when), count, f"{label} route and hour")
        route_dates.setdefault(route.id, []).append(when)
        agency_ids.add(route.agency_id)
    if not prepared:
        raise ValueError("Ridership CSV must contain at least one passenger count.")

    changed = 0
    for route_id, hours in route_dates.items():
        query = select(Ridership).where(Ridership.route_id == route_id,
                                        Ridership.observed_at.between(min(hours), max(hours)))
        existing = {record.observed_at: record for record in db.scalars(query)}
        for when in hours:
            count = prepared[(route_id, when)]
            if when in existing:
                existing[when].passengers = count
                existing[when].source = source
                changed += 1
            else:
                db.add(Ridership(route_id=route_id, observed_at=when, passengers=count, source=source))
    return (next(iter(agency_ids)) if len(agency_ids) == 1 else agency_id,
            {"ridership": len(prepared), "inserted": len(prepared) - changed, "updated": changed,
             "agency_ids": sorted(agency_ids)})


def _ingest_vehicles(db, content, agency_id, source):
    items = _items(_json(content), "vehicles", 10_000)
    routes = _routes_lookup(db, agency_id)
    prepared = {}
    agency_ids = set()
    vehicles = {}
    query = select(Vehicle).where(Vehicle.agency_id == agency_id) if agency_id else select(Vehicle)
    for vehicle in db.scalars(query):
        for code in {vehicle.id, vehicle.public_id} - {None}:
            vehicles[(vehicle.agency_id, code)] = vehicle

    for index, row in enumerate(items, start=1):
        label = f"Vehicle {index}"
        public_id = identifier(row.get("id") or row.get("vehicle_id"), f"{label} id")
        route_id = identifier(row.get("route_id"), f"{label} route_id", required=False)
        route = _route(routes, route_id, label) if route_id else None
        selected = route.agency_id if route else agency_id
        if selected is None:
            raise ValueError(f"{label} needs an agency selection or route assignment.")
        existing = vehicles.get((selected, public_id))
        vehicle_id = existing.id if existing else internal_id(selected, "vehicle", public_id)
        name = string(row.get("name"), f"{label} name", limit=160)
        capacity = integer(row.get("capacity"), f"{label} capacity", 1, 2000, required=existing is None)
        status = _status(row.get("status"), VEHICLE_STATUSES, f"{label} status", existing.status if existing else "inactive")
        values = {"agency_id": selected, "name": name or (existing.name if existing else public_id),
                  "capacity": capacity or existing.capacity, "status": status, "source": source}
        if "lat" in row or "lon" in row:
            values["lat"], values["lon"] = point(row.get("lat"), row.get("lon"), label, required=False)
        if "occupancy" in row:
            values["occupancy"] = integer(row.get("occupancy"), f"{label} occupancy", maximum=5000, required=False)
        if "delay_minutes" in row:
            values["delay_minutes"] = integer(row.get("delay_minutes"), f"{label} delay_minutes", -120, 1440, required=False)
        if "position_at" in row:
            recorded = timestamp(row["position_at"], f"{label} position_at")
            if recorded is not None and recorded.tzinfo is None:
                raise ValueError(f"{label} position_at requires a UTC offset, such as Z.")
            try:
                values["position_at"] = recorded.astimezone(timezone.utc).replace(tzinfo=None) if recorded else None
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"{label} position_at falls outside representable dates.") from exc
        elif "lat" in values:
            values["position_at"] = None
        if existing is None or existing.public_id is None:
            values["public_id"] = public_id
        unique_add(prepared, vehicle_id, (existing, values, "route_id" in row, route), f"{label} id {public_id!r}")
        agency_ids.add(selected)

    for vehicle_id, (vehicle, values, change_assignment, route) in prepared.items():
        if vehicle is None:
            vehicle = Vehicle(id=vehicle_id, **values)
            db.add(vehicle)
        else:
            for name, value in values.items():
                setattr(vehicle, name, value)
        if change_assignment:
            if route is None:
                vehicle.assignment = None
            elif vehicle.assignment is None:
                vehicle.assignment = VehicleAssignment(route_id=route.id)
            elif vehicle.assignment.route_id != route.id:
                vehicle.assignment.route_id = route.id
                vehicle.assignment.assigned_at = utc_now()
    return (next(iter(agency_ids)) if len(agency_ids) == 1 else agency_id,
            {"vehicles": len(prepared), "agency_ids": sorted(agency_ids)})


def _ingest_population(db, content, agency_id, source):
    if agency_id is None:
        raise ValueError("Select an agency to import population areas.")
    prepared = {}
    fields = {"name", "lat", "lon", "population"}
    for row, label in _csv(content, fields, "population CSV", 25_000):
        name = string(row["name"], f"{label} name", required=True)
        public_id = identifier(row.get("id"), f"{label} id", required=False) or name
        area_id = internal_id(agency_id, "area", public_id)
        lat, lon = point(row["lat"], row["lon"], label)
        values = {"id": area_id, "agency_id": agency_id, "name": name, "lat": lat, "lon": lon,
                  "population": integer(row["population"], f"{label} population"),
                  "area_km2": number(row.get("area_km2"), f"{label} area_km2", .0001, 1e6, required=False),
                  "source": source}
        unique_add(prepared, area_id, values, f"{label} area id {public_id!r}")
    if not prepared:
        raise ValueError("Population CSV must contain at least one area.")
    for values in prepared.values():
        db.merge(PopulationArea(**values))
    return agency_id, {"population": len(prepared), "agency_ids": [agency_id]}


def _new_agency(content, db, source):
    agency = content.get("agency")
    if not isinstance(agency, dict):
        raise ValueError("The network JSON needs an agency object when no agency is selected.")
    public_id = identifier(agency.get("id"), "Agency id")
    agency_id = internal_id("manual", "agency", public_id)
    if existing := db.get(Agency, agency_id):
        return existing
    currency = string(agency.get("currency"), "Agency currency", limit=3) or "USD"
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        raise ValueError("Agency currency must be a three-letter currency code.")
    return Agency(id=agency_id, public_id=public_id,
                  name=string(agency.get("name"), "Agency name", required=True),
                  timezone=zone(agency.get("timezone") or "UTC", "Agency timezone").key,
                  url=web_url(agency.get("url"), "Agency URL"), currency=currency.upper(), source=source)


def _ingest_network(db, content, agency_id, source):
    data = _json(content)
    if not isinstance(data, dict):
        raise ValueError("Network JSON must be an object containing routes and stops arrays.")
    agency = db.get(Agency, agency_id) if agency_id else _new_agency(data, db, source)
    agency_id = agency.id
    lookup = _routes_lookup(db, agency_id)
    stop_items = _items(data, "stops", 15_000, required=False)
    route_items = _items(data, "routes", 5000, required=False)
    if not stop_items and not route_items:
        raise ValueError("Network JSON must include at least one route or stop.")

    known_stops = {}
    for stop in db.scalars(select(Stop).where(Stop.agency_id == agency_id)):
        known_stops[stop.id] = stop
        if stop.public_id:
            known_stops[stop.public_id] = stop
    for route in lookup[0].values():
        for membership in route.route_stops:
            known_stops[membership.stop.id] = membership.stop
            if membership.stop.public_id:
                known_stops[membership.stop.public_id] = membership.stop
    stops = {}
    for index, row in enumerate(stop_items, start=1):
        label = f"Stop {index}"
        public_id = identifier(row.get("id") or row.get("stop_id"), f"{label} id")
        stop_id = internal_id(agency_id, "stop", public_id)
        if public_id in known_stops and known_stops[public_id].id != stop_id:
            raise ValueError(f"{label} id {public_id!r} already refers to a stop in the selected network.")
        lat, lon = point(row.get("lat"), row.get("lon"), label)
        stop = Stop(id=stop_id, public_id=public_id, name=string(row.get("name"), f"{label} name", required=True),
                    lat=lat, lon=lon, agency_id=agency_id, source=source, location_type=0)
        unique_add(stops, public_id, stop, f"{label} id {public_id!r}")
    known_stops.update(stops)

    routes = {}
    for index, row in enumerate(route_items, start=1):
        label = f"Route {index}"
        public_id = identifier(row.get("id") or row.get("route_id"), f"{label} id")
        route_id = internal_id(agency_id, "route", public_id)
        existing = lookup[0].get(route_id)
        match = lookup[1].get(public_id, ())
        if match and existing is None:
            raise ValueError(f"{label} id {public_id!r} refers to an existing route. Edit it in Route Management.")
        ids = row.get("stop_ids")
        if not isinstance(ids, list) or not 2 <= len(ids) <= 300 or not all(isinstance(item, str) for item in ids):
            raise ValueError(f"{label} stop_ids must contain 2–300 ordered stop IDs.")
        pattern = []
        for stop_code in ids:
            stop_code = identifier(stop_code, f"{label} stop id")
            if stop_code not in known_stops:
                existing_stop = db.get(Stop, internal_id(agency_id, "stop", stop_code))
                if existing_stop is None:
                    raise ValueError(f"{label} references unknown stop_id {stop_code!r}.")
                known_stops[stop_code] = existing_stop
            pattern.append(known_stops[stop_code])

        shape = [[stop.lat, stop.lon] for stop in pattern if stop.lat is not None]
        values = {"agency_id": agency_id, "public_id": public_id,
                  "name": string(row.get("name"), f"{label} name", required=True),
                  "short_name": string(row.get("short_name"), f"{label} short_name", limit=160),
                  "route_type": integer(row.get("route_type", 3), f"{label} route type", maximum=9999),
                  "start_name": pattern[0].name, "end_name": pattern[-1].name, "shape": shape,
                  "distance_km": path_length_km(shape) if len(shape) >= 2 else None,
                  "round_trip_minutes": number(row.get("round_trip_minutes"), f"{label} cycle minutes", 1, 1440, required=False),
                  "operating_cost_hour": number(row.get("operating_cost_hour", 50), f"{label} operating cost", 0, 1e6),
                  "status": _status(row.get("status"), ROUTE_STATUSES, f"{label} status", "active"), "source": source}
        unique_add(routes, route_id, (existing, values, pattern), f"{label} id {public_id!r}")

    db.add(agency)
    db.flush()
    for stop in stops.values():
        db.merge(stop)
    db.flush()
    for route_id, (route, values, pattern) in routes.items():
        if route is None:
            route = Route(id=route_id, **values)
            db.add(route)
        else:
            for name, value in values.items():
                setattr(route, name, value)
        by_sequence = {membership.sequence: membership for membership in route.route_stops}
        for sequence, stop in enumerate(pattern, start=1):
            if sequence in by_sequence:
                by_sequence[sequence].stop_id = stop.id
            else:
                route.route_stops.append(RouteStop(sequence=sequence, stop_id=stop.id))
        for sequence in by_sequence.keys() - set(range(1, len(pattern) + 1)):
            route.route_stops.remove(by_sequence[sequence])
    return agency_id, {"routes": len(routes), "stops": len(stops), "agency_ids": [agency_id]}


IMPORTERS = {"ridership": _ingest_ridership, "vehicles": _ingest_vehicles, "population": _ingest_population,
             "network": _ingest_network}
IMPORT_ALIASES = {"gtfs_static": "gtfs", "csv": "ridership", "vehicle": "vehicles", "routes": "network"}


def import_data(db, kind, filename, content, *, agency_id=None, source="upload", source_url=None):
    """Validate and stage an uploaded file. The caller commits or rolls back its session."""
    kind = IMPORT_ALIASES.get(kind, kind)
    if kind not in {"gtfs", *IMPORTERS}:
        raise ValueError("Choose GTFS, ridership, vehicles, population, or network.")
    if source not in {"upload", "public_gtfs"} or (source == "public_gtfs" and kind != "gtfs"):
        raise ValueError("The data source is invalid for this import.")
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Upload a file between 1 byte and 20 MB.")
    filename = PurePosixPath((filename or "upload").replace("\\", "/")).name[:255]
    source_url = web_url(source_url, "Source URL")
    if kind == "gtfs":
        agency_id = None
    if agency_id is not None and db.get(Agency, agency_id) is None:
        raise ValueError("The selected agency no longer exists.")

    scope = agency_id or ""
    digest = hashlib.sha256(content).hexdigest()
    previous = db.scalar(select(DataImport).where(DataImport.kind == kind, DataImport.scope == scope,
                                                  DataImport.digest == digest, DataImport.source == source))
    if previous:
        return previous
    if kind == "gtfs":
        selected, summary = import_gtfs(db, content, f"{source}:{digest}", source)
    else:
        selected, summary = IMPORTERS[kind](db, content, agency_id, source)
    record = DataImport(kind=kind, filename=filename, source=source, source_url=source_url,
                        agency_id=selected, scope=scope, digest=digest, summary=summary)
    db.add(record)
    db.flush()
    return record
