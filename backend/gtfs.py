"""Parse and store bounded GTFS Schedule snapshots without extracting archives."""

from collections import Counter, defaultdict
from datetime import datetime
from io import BytesIO, TextIOWrapper
from math import asin, cos, radians, sin, sqrt
from statistics import median
from zipfile import BadZipFile, ZipFile

from sqlalchemy import insert

from .import_validation import (
    csv_rows,
    identifier,
    integer,
    internal_id,
    point,
    string,
    unique_add,
    web_url,
    zone,
)
from .models import Agency, Route, RouteStop, ServiceCalendar, ServiceException, ShapePoint, Stop, StopTime, Trip, TripFrequency

MAX_GTFS_EXPANDED_BYTES = 48 * 1024 * 1024
FILES = {
    "agency.txt", "routes.txt", "stops.txt", "trips.txt", "stop_times.txt",
    "calendar.txt", "calendar_dates.txt", "shapes.txt", "frequencies.txt",
}
REQUIRED_FILES = {"agency.txt", "routes.txt", "stops.txt", "trips.txt", "stop_times.txt"}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _archives(archive):
    if len(archive.infolist()) > 128:
        raise ValueError("The GTFS ZIP contains more than 128 entries.")
    if sum(entry.file_size for entry in archive.infolist()) > MAX_GTFS_EXPANDED_BYTES:
        raise ValueError("The expanded GTFS ZIP exceeds the 48 MB local processing limit.")
    members = {}
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        leaf = entry.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if leaf not in FILES:
            continue
        if entry.flag_bits & 1:
            raise ValueError("Encrypted GTFS ZIP entries cannot be imported.")
        unique_add(members, leaf, entry, leaf)
    if missing := REQUIRED_FILES.difference(members):
        raise ValueError(f"The GTFS ZIP is missing {', '.join(sorted(missing))}.")
    if "calendar.txt" not in members and "calendar_dates.txt" not in members:
        raise ValueError("The GTFS ZIP requires calendar.txt, calendar_dates.txt, or both.")
    return members


def _gtfs_time(value, field):
    if not value:
        return None
    pieces = value.split(":")
    if len(pieces) != 3:
        raise ValueError(f"{field} must use HH:MM:SS.")
    hours = integer(pieces[0], field, maximum=99)
    minutes = integer(pieces[1], field, maximum=59)
    seconds = integer(pieces[2], field, maximum=59)
    return (hours * 60 + minutes) * 60 + seconds


def _gtfs_date(value, field):
    try:
        if len(value) != 8 or not value.isascii() or not value.isdecimal():
            raise ValueError
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError as exc:
        raise ValueError(f"{field} must be a calendar date in YYYYMMDD form.") from exc


def _agencies(rows, key, source):
    agencies = {}
    for row, label in rows("agency.txt", {"agency_name", "agency_url", "agency_timezone"}, 128):
        public_id = identifier(row.get("agency_id"), f"{label} agency_id", required=False) or "agency"
        agency = Agency(id=key("agency", public_id), public_id=public_id,
                        name=string(row["agency_name"], f"{label} agency_name", required=True),
                        url=web_url(row["agency_url"], f"{label} agency_url", required=True),
                        timezone=zone(row["agency_timezone"], f"{label} agency_timezone").key, source=source)
        unique_add(agencies, public_id, agency, f"{label} agency_id {public_id!r}")
    if not agencies:
        raise ValueError("agency.txt must contain at least one agency.")
    return agencies


def _routes(rows, key, source, agencies):
    routes = {}
    only_agency = next(iter(agencies)) if len(agencies) == 1 else None
    for row, label in rows("routes.txt", {"route_id", "route_type"}, 5000):
        public_id = identifier(row["route_id"], f"{label} route_id")
        agency_id = row.get("agency_id") or only_agency
        if agency_id not in agencies:
            raise ValueError(f"{label} references an unknown agency_id.")
        short_name = string(row.get("route_short_name"), f"{label} route_short_name", limit=160)
        long_name = string(row.get("route_long_name"), f"{label} route_long_name")
        if short_name is None and long_name is None:
            raise ValueError(f"{label} requires route_short_name or route_long_name.")
        color = row.get("route_color") or "167D72"
        if len(color) != 6 or any(char not in "0123456789abcdefABCDEF" for char in color):
            raise ValueError(f"{label} route_color must contain six hexadecimal digits.")
        route = Route(id=key("route", public_id), public_id=public_id, short_name=short_name,
                      agency_id=agencies[agency_id].id, name=long_name or short_name,
                      color=f"#{color.upper()}", source=source,
                      route_type=integer(row["route_type"], f"{label} route_type", maximum=9999))
        unique_add(routes, public_id, route, f"{label} route_id {public_id!r}")
    return routes


def _stops(rows, key, source, agencies):
    stops = {}
    parents = {}
    agency_id = next(iter(agencies.values())).id if len(agencies) == 1 else None
    for row, label in rows("stops.txt", {"stop_id"}, 30_000):
        public_id = identifier(row["stop_id"], f"{label} stop_id")
        kind = integer(row.get("location_type") or "0", f"{label} location_type", maximum=4)
        named_location = kind in (0, 1, 2)
        name = string(row.get("stop_name"), f"{label} stop_name", required=named_location) or public_id
        lat, lon = point(row.get("stop_lat"), row.get("stop_lon"), label, required=named_location)
        stop = Stop(id=key("stop", public_id), public_id=public_id, name=name, lat=lat, lon=lon,
                    agency_id=agency_id, source=source, location_type=kind)
        unique_add(stops, public_id, stop, f"{label} stop_id {public_id!r}")
        if parent := row.get("parent_station"):
            parents[public_id] = parent
    for public_id, parent in parents.items():
        if parent == public_id or parent not in stops:
            raise ValueError(f"Stop {public_id!r} references an invalid parent_station.")
    return stops, parents


def _service(rows, key):
    calendars = {}
    for row, label in rows("calendar.txt", {"service_id", "start_date", "end_date", *WEEKDAYS}, 5000):
        public_id = identifier(row["service_id"], f"{label} service_id")
        start_date = _gtfs_date(row["start_date"], f"{label} start_date")
        end_date = _gtfs_date(row["end_date"], f"{label} end_date")
        if end_date < start_date:
            raise ValueError(f"{label} ends before it starts.")
        calendar = ServiceCalendar(id=key("service", public_id), public_id=public_id,
                                   start_date=start_date, end_date=end_date,
                                   weekdays=[bool(integer(row[day], f"{label} {day}", maximum=1)) for day in WEEKDAYS])
        unique_add(calendars, public_id, calendar, f"{label} service_id {public_id!r}")

    exceptions = {}
    for row, label in rows("calendar_dates.txt", {"service_id", "date", "exception_type"}, 40_000):
        public_id = identifier(row["service_id"], f"{label} service_id")
        day = _gtfs_date(row["date"], f"{label} date")
        change = integer(row["exception_type"], f"{label} exception_type", minimum=1, maximum=2)
        if public_id not in calendars:
            calendars[public_id] = ServiceCalendar(id=key("service", public_id), public_id=public_id)
        unique_add(exceptions, (public_id, day), {"service_id": calendars[public_id].id, "date": day,
                                                  "exception_type": change}, f"{label} service and date")
    return calendars, exceptions


def _shapes(rows):
    shapes = defaultdict(dict)
    fields = {"shape_id", "shape_pt_sequence", "shape_pt_lat", "shape_pt_lon"}
    for row, label in rows("shapes.txt", fields, 200_000):
        shape_id = identifier(row["shape_id"], f"{label} shape_id")
        sequence = integer(row["shape_pt_sequence"], f"{label} shape_pt_sequence")
        coordinates = point(row["shape_pt_lat"], row["shape_pt_lon"], label)
        unique_add(shapes[shape_id], sequence, coordinates, f"{label} shape and sequence")
    return shapes


def _trips(rows, key, routes, calendars, shapes):
    trips = {}
    trip_shapes = {}
    for row, label in rows("trips.txt", {"route_id", "service_id", "trip_id"}, 50_000):
        public_id = identifier(row["trip_id"], f"{label} trip_id")
        if row["route_id"] not in routes or row["service_id"] not in calendars:
            raise ValueError(f"{label} references an unknown route_id or service_id.")
        shape_id = row.get("shape_id") or None
        if shape_id and shape_id not in shapes:
            raise ValueError(f"{label} references an unknown shape_id.")
        trip = Trip(id=key("trip", public_id), public_id=public_id, route_id=routes[row["route_id"]].id,
                    service_id=calendars[row["service_id"]].id,
                    direction=integer(row.get("direction_id"), f"{label} direction_id", maximum=1, required=False),
                    headsign=string(row.get("trip_headsign"), f"{label} trip_headsign"),
                    shape_id=key("shape", shape_id) if shape_id else None)
        unique_add(trips, public_id, trip, f"{label} trip_id {public_id!r}")
        trip_shapes[public_id] = shape_id
    return trips, trip_shapes


def _stop_times(rows, trips, stops):
    times = defaultdict(dict)
    fields = {"trip_id", "stop_sequence"}
    for row, label in rows("stop_times.txt", fields, 480_000):
        trip_id = row["trip_id"]
        stop_id = row.get("stop_id")
        if not stop_id and (row.get("location_id") or row.get("location_group_id")):
            raise ValueError("This importer supports scheduled fixed-stop service. Flexible location rows require GTFS Flex handling.")
        if trip_id not in trips or stop_id not in stops:
            raise ValueError(f"{label} references an unknown trip_id or stop_id.")
        sequence = integer(row["stop_sequence"], f"{label} stop_sequence")
        arrival = _gtfs_time(row.get("arrival_time"), f"{label} arrival_time")
        departure = _gtfs_time(row.get("departure_time"), f"{label} departure_time")
        if arrival is not None and departure is not None and departure < arrival:
            raise ValueError(f"{label} departs before its arrival time.")
        unique_add(times[trip_id], sequence, (stop_id, arrival, departure), f"{label} trip and sequence")
    for trip_id in trips:
        if len(times.get(trip_id, ())) < 2:
            raise ValueError(f"Trip {trip_id!r} must have at least two stop times.")
    return times


def _frequencies(rows, trips):
    frequencies = {}
    fields = {"trip_id", "start_time", "end_time", "headway_secs"}
    for row, label in rows("frequencies.txt", fields, 50_000):
        if (trip_id := row["trip_id"]) not in trips:
            raise ValueError(f"{label} references an unknown trip_id.")
        start = _gtfs_time(row["start_time"], f"{label} start_time")
        end = _gtfs_time(row["end_time"], f"{label} end_time")
        if start is None or end is None or end <= start:
            raise ValueError(f"{label} requires an end_time later than start_time.")
        headway = integer(row["headway_secs"], f"{label} headway_secs", minimum=1)
        exact = bool(integer(row.get("exact_times") or "0", f"{label} exact_times", maximum=1))
        unique_add(frequencies, (trip_id, start), {"trip_id": trips[trip_id].id, "start_seconds": start,
                                                   "end_seconds": end, "headway_seconds": headway,
                                                   "exact_times": exact}, f"{label} trip and start time")
    return frequencies


def path_length_km(path):
    total = 0.0
    for (lat1, lon1), (lat2, lon2) in zip(path, path[1:]):
        a = sin(radians(lat2 - lat1) / 2) ** 2
        a += cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
        total += 6371.0088 * 2 * asin(sqrt(min(a, 1.0)))
    return round(total, 2)


def _summarize_routes(routes, stops, trips, trip_shapes, shapes, times):
    patterns = defaultdict(Counter)
    preferred_shapes = defaultdict(Counter)
    durations = defaultdict(lambda: defaultdict(list))
    for public_id, trip in trips.items():
        ordered = [times[public_id][index] for index in sorted(times[public_id])]
        pattern = tuple(item[0] for item in ordered)
        patterns[trip.route_id][pattern] += 1
        if shape_id := trip_shapes[public_id]:
            preferred_shapes[(trip.route_id, pattern)][shape_id] += 1
        start = ordered[0][2] if ordered[0][2] is not None else ordered[0][1]
        end = ordered[-1][1] if ordered[-1][1] is not None else ordered[-1][2]
        if start is not None and end is not None and end > start:
            durations[trip.route_id][trip.direction].append((end - start) / 60)

    for route in routes.values():
        if not patterns[route.id]:
            continue
        pattern = max(patterns[route.id], key=lambda item: (patterns[route.id][item], len(item), item))
        route.start_name = stops[pattern[0]].name
        route.end_name = stops[pattern[-1]].name
        route.route_stops = [RouteStop(sequence=sequence, stop_id=stops[public_id].id)
                             for sequence, public_id in enumerate(pattern, start=1)]
        route_shapes = preferred_shapes[(route.id, pattern)]
        if route_shapes:
            points = shapes[route_shapes.most_common(1)[0][0]]
            route.shape = [list(points[sequence]) for sequence in sorted(points)]
        else:
            route.shape = [[stops[stop_id].lat, stops[stop_id].lon] for stop_id in pattern if stops[stop_id].lat is not None]
        if len(route.shape) >= 2:
            route.distance_km = path_length_km(route.shape)
        if durations[route.id]:
            one_way = durations[route.id]
            if 0 in one_way and 1 in one_way:
                route.round_trip_minutes = round(median(one_way[0]) + median(one_way[1]), 2)
            else:
                route.round_trip_minutes = round(2 * median([minutes for samples in one_way.values() for minutes in samples]), 2)


def _batch_execute(db, model, items):
    batch = []
    for item in items:
        batch.append(item)
        if len(batch) == 2500:
            db.execute(insert(model), batch)
            batch = []
    if batch:
        db.execute(insert(model), batch)


def import_gtfs(db, content, scope, source):
    """Build one versioned namespace per distinct archive, then persist its schedule."""
    def key(category, public_id):
        return internal_id(scope, category, public_id)

    try:
        with ZipFile(BytesIO(content)) as archive:
            members = _archives(archive)

            def rows(name, fields, limit):
                if name not in members:
                    return
                with archive.open(members[name]) as raw, TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
                    yield from csv_rows(stream, fields, name, limit)

            agencies = _agencies(rows, key, source)
            routes = _routes(rows, key, source, agencies)
            stops, parents = _stops(rows, key, source, agencies)
            calendars, exceptions = _service(rows, key)
            shapes = _shapes(rows)
            trips, trip_shapes = _trips(rows, key, routes, calendars, shapes)
            times = _stop_times(rows, trips, stops)
            frequencies = _frequencies(rows, trips)
    except (BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError) as exc:
        raise ValueError("The GTFS ZIP is damaged or uses an unsupported compression format.") from exc

    if not routes or not stops or not trips:
        raise ValueError("The GTFS ZIP must contain routes, stops, and trips.")
    _summarize_routes(routes, stops, trips, trip_shapes, shapes, times)
    db.add_all(agencies.values())
    db.flush()
    db.add_all([*stops.values(), *calendars.values()])
    db.flush()
    for public_id, parent in parents.items():
        stops[public_id].parent_station_id = stops[parent].id
    db.add_all(routes.values())
    db.flush()
    db.add_all(trips.values())
    db.flush()
    _batch_execute(db, StopTime,
                   ({"trip_id": trips[trip_id].id, "sequence": sequence, "stop_id": stops[stop_id].id,
                     "arrival_seconds": arrival, "departure_seconds": departure}
                    for trip_id, ordered in times.items() for sequence, (stop_id, arrival, departure) in ordered.items()))
    _batch_execute(db, ServiceException, exceptions.values())
    _batch_execute(db, TripFrequency, frequencies.values())
    for shape_id, coords in shapes.items():
        shape_key = key("shape", shape_id)
        _batch_execute(db, ShapePoint, ({"shape_id": shape_key, "sequence": sequence, "lat": lat, "lon": lon}
                                        for sequence, (lat, lon) in coords.items()))
    agency_ids = [agency.id for agency in agencies.values()]
    return (agency_ids[0], {"agency_ids": agency_ids, "agencies": len(agencies), "routes": len(routes),
                            "stops": len(stops), "trips": len(trips), "stop_times": sum(map(len, times.values())),
                            "calendars": len(calendars), "calendar_exceptions": len(exceptions),
                            "shapes": len(shapes), "frequencies": len(frequencies)})
