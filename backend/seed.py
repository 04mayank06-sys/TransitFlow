"""Small, deterministic demonstration network and passenger history."""

from datetime import datetime, time, timedelta, timezone
from math import asin, cos, radians, sin, sqrt
from random import Random

from sqlalchemy import insert

from .models import (
    Agency,
    DataImport,
    Incident,
    PopulationArea,
    Ridership,
    Route,
    RouteStop,
    ServiceCalendar,
    Stop,
    StopTime,
    Trip,
    User,
    Vehicle,
    VehicleAssignment,
    utc_now,
)

DEMO_NETWORK_ID = "DEMO"
DEMO_SOURCE = "demo"
DEMO_HISTORY_DAYS = 70

STOPS = {
    "S01": ("Majestic", 12.9765, 77.5713),
    "S02": ("Cubbon Park", 12.9776, 77.5976),
    "S03": ("Trinity Circle", 12.9730, 77.6173),
    "S04": ("Domlur Junction", 12.9614, 77.6389),
    "S05": ("Indiranagar", 12.9786, 77.6408),
    "S06": ("HAL Junction", 12.9576, 77.6657),
    "S07": ("Marathahalli", 12.9565, 77.7018),
    "S08": ("Whitefield", 12.9698, 77.7499),
    "S09": ("Shivajinagar", 12.9857, 77.6030),
    "S10": ("Frazer Town", 12.9970, 77.6137),
    "S11": ("Nagawara", 13.0404, 77.6247),
    "S12": ("Hebbal", 13.0392, 77.5893),
    "S13": ("Yelahanka", 13.1007, 77.5977),
    "S14": ("Corporation Circle", 12.9642, 77.5868),
    "S15": ("Lalbagh Gate", 12.9492, 77.5866),
    "S16": ("Jayanagar", 12.9279, 77.5845),
    "S17": ("BTM Layout", 12.9168, 77.6101),
    "S18": ("Silk Board", 12.9179, 77.6239),
    "S19": ("HSR Layout", 12.9115, 77.6384),
    "S20": ("Bellandur", 12.9291, 77.6742),
    "S21": ("Madiwala", 12.9248, 77.6178),
    "S22": ("Hosur Road", 12.8882, 77.6406),
    "S23": ("Electronic City", 12.8452, 77.6601),
    "S24": ("Rajajinagar", 12.9915, 77.5521),
    "S25": ("Yeshwanthpur", 13.0272, 77.5370),
    "S26": ("Peenya", 13.0324, 77.5226),
    "S27": ("Nagasandra", 13.0487, 77.5014),
}

# ID, name, color, cycle minutes, buses, capacity, weekday peak boardings/hour, stops.
ROUTES = (
    ("R01", "Eastern Crosstown", "#167D72", 110, 5, 52, 152, ("S01", "S02", "S03", "S04", "S06", "S07", "S08")),
    ("R02", "North Spine", "#BE8640", 105, 5, 54, 145, ("S01", "S09", "S10", "S11", "S12", "S13")),
    ("R03", "Garden District", "#497EA7", 80, 5, 50, 89, ("S01", "S14", "S15", "S16", "S17", "S18")),
    ("R04", "Outer Ring Connector", "#95734E", 110, 5, 48, 105, ("S05", "S04", "S07", "S20", "S19", "S18")),
    ("R05", "Tech Park Express", "#AF624A", 100, 4, 55, 139, ("S02", "S03", "S21", "S18", "S22", "S23")),
    ("R06", "Northwest Local", "#62779A", 95, 6, 52, 51, ("S01", "S24", "S25", "S26", "S27")),
)

AREAS = (
    ("Bengaluru Central", 12.9787, 77.5972, 14800, 2.3),
    ("Indiranagar East", 12.9801, 77.6450, 21100, 2.8),
    ("Kadubeesanahalli", 12.9447, 77.6943, 18300, 3.1),
    ("Horamavu", 13.0225, 77.6644, 28800, 4.3),
    ("Thanisandra East", 13.0621, 77.6461, 25100, 3.7),
    ("Sahakar Nagar", 13.0572, 77.5884, 19300, 3.0),
    ("Nagasandra East", 13.0492, 77.5049, 16700, 2.4),
    ("Uttarahalli", 12.9043, 77.5453, 26700, 3.9),
    ("BTM Central", 12.9161, 77.6096, 31200, 3.1),
    ("Bommanahalli West", 12.9061, 77.6159, 22600, 3.4),
    ("Whitefield Central", 12.9708, 77.7491, 32000, 4.0),
    ("Electronic City South", 12.8445, 77.6603, 22100, 4.2),
)


def _length_km(path):
    total = 0.0
    for (lat1, lon1), (lat2, lon2) in zip(path, path[1:]):
        a = sin(radians(lat2 - lat1) / 2) ** 2
        a += cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
        total += 6371.0088 * 2 * asin(sqrt(min(a, 1.0)))
    return round(total, 2)


def _hourly_ridership(latest):
    rng = Random(3259)
    hourly_profile = (0, 0, 0, 0, 0, .12, .35, .74, 1.0, .85, .56, .43, .48,
                      .49, .43, .47, .69, .90, .96, .73, .50, .31, .14, .06)
    for day_number in range(DEMO_HISTORY_DAYS):
        day = latest - timedelta(days=DEMO_HISTORY_DAYS - 1 - day_number)
        weekday = day.weekday()
        for route_id, _name, _color, _cycle, _fleet, _capacity, peak, _stops in ROUTES:
            for hour, share in enumerate(hourly_profile):
                if weekday >= 5:
                    share = (share * .64 if hour < 10 else (hourly_profile[hour - 1] + share) * .37)
                growth = .91 + day_number * .0018
                passengers = round(peak * share * growth * rng.uniform(.90, 1.10))
                if route_id == "R02" and day == latest and hour == 8:
                    passengers += 88
                yield {"route_id": route_id, "observed_at": datetime.combine(day, time(hour)),
                       "passengers": passengers, "source": DEMO_SOURCE}


def seed_demo(db):
    """Populate one explicitly simulated agency without resetting user work."""
    if db.get(Agency, DEMO_NETWORK_ID) is not None:
        return

    now = utc_now()
    latest = (datetime.now(timezone(timedelta(hours=5, minutes=30))).date() - timedelta(days=1))
    db.add(Agency(id=DEMO_NETWORK_ID, public_id=DEMO_NETWORK_ID, name="Bengaluru Demo Network",
                  timezone="Asia/Kolkata", source=DEMO_SOURCE, currency="INR"))
    db.add(User(name="Transit Analyst", email="analyst@example.test"))
    db.flush()
    db.add_all(Stop(id=stop_id, public_id=stop_id, name=name, lat=lat, lon=lon,
                     agency_id=DEMO_NETWORK_ID, source=DEMO_SOURCE)
               for stop_id, (name, lat, lon) in STOPS.items())
    db.add(ServiceCalendar(id="DEMO-ALL", public_id="DAILY", start_date=latest - timedelta(days=90),
                           end_date=latest + timedelta(days=90), weekdays=[True] * 7))
    db.flush()

    vehicle_number = 0
    for index, (route_id, name, color, cycle, fleet, capacity, _peak, stop_ids) in enumerate(ROUTES):
        path = [list(STOPS[stop_id][1:]) for stop_id in stop_ids]
        route = Route(id=route_id, agency_id=DEMO_NETWORK_ID, public_id=route_id, short_name=route_id,
                      name=name, start_name=STOPS[stop_ids[0]][0], end_name=STOPS[stop_ids[-1]][0],
                      distance_km=_length_km(path), round_trip_minutes=cycle, status="active",
                      color=color, source=DEMO_SOURCE, operating_cost_hour=610 + 36 * index, shape=path)
        route.route_stops = [RouteStop(stop_id=stop_id, sequence=sequence)
                             for sequence, stop_id in enumerate(stop_ids, start=1)]
        db.add(route)
        for offset in range(fleet):
            vehicle_number += 1
            vehicle_id = f"BUS-{vehicle_number:03}"
            point_index = min(int((offset + .35) / fleet * (len(path) - 1)), len(path) - 2)
            lat_a, lon_a = path[point_index]
            lat_b, lon_b = path[point_index + 1]
            ratio = .32 + .09 * (offset % 5)
            percent = (87, 82, 58, 72, 86, 40)[index] + ((offset * 13) % 27 - 11)
            if route_id == "R01" and offset == 3:
                percent = 108
            vehicle = Vehicle(id=vehicle_id, public_id=vehicle_id, agency_id=DEMO_NETWORK_ID,
                              name=f"CityBus {vehicle_number:02}", capacity=capacity, status="active",
                              source=DEMO_SOURCE, lat=lat_a + (lat_b - lat_a) * ratio,
                              lon=lon_a + (lon_b - lon_a) * ratio,
                              occupancy=round(capacity * percent / 100), delay_minutes=(7 if vehicle_number % 9 == 0 else vehicle_number % 4),
                              position_at=now)
            vehicle.assignment = VehicleAssignment(route=route)
            db.add(vehicle)

    for status in ("inactive", "inactive", "maintenance", "maintenance"):
        vehicle_number += 1
        vehicle_id = f"BUS-{vehicle_number:03}"
        db.add(Vehicle(id=vehicle_id, public_id=vehicle_id, agency_id=DEMO_NETWORK_ID,
                       name=f"CityBus {vehicle_number:02}", capacity=52, status=status, source=DEMO_SOURCE))
    db.flush()

    for route_id, _name, _color, cycle, _fleet, _capacity, _peak, stop_ids in ROUTES:
        for direction, pattern in enumerate((stop_ids, stop_ids[::-1])):
            trip_id = f"DEMO-{route_id}-{direction}"
            db.add(Trip(id=trip_id, public_id=trip_id, route_id=route_id, direction=direction,
                        service_id="DEMO-ALL", headsign=STOPS[pattern[-1]][0]))
            db.flush()
            for sequence, stop_id in enumerate(pattern):
                arrival = 8 * 3600 + direction * 1800 + round(cycle * 30 * sequence / (len(pattern) - 1))
                db.add(StopTime(trip_id=trip_id, sequence=sequence + 1, stop_id=stop_id,
                                arrival_seconds=arrival, departure_seconds=arrival))

    db.add_all(PopulationArea(id=f"DEMO-AREA-{index:02d}", agency_id=DEMO_NETWORK_ID, name=name,
                              lat=lat, lon=lon, population=count, area_km2=area_km2, source=DEMO_SOURCE)
               for index, (name, lat, lon, count, area_km2) in enumerate(AREAS, start=1))
    db.add_all((
        Incident(route_id="R01", title="Temporary lane closure near Marathahalli", opened_at=now - timedelta(hours=3),
                 source=DEMO_SOURCE),
        Incident(route_id="R05", title="Peak boarding congestion at Silk Board", opened_at=now - timedelta(hours=1),
                 source=DEMO_SOURCE),
        Incident(route_id="R02", title="Scheduled work near Hebbal", opened_at=now - timedelta(days=2),
                 status="resolved", source=DEMO_SOURCE),
    ))
    db.execute(insert(Ridership), list(_hourly_ridership(latest)))
    db.add(DataImport(kind="demo", filename="Built-in demonstration network", source=DEMO_SOURCE,
                      agency_id=DEMO_NETWORK_ID, summary={"routes": len(ROUTES), "stops": len(STOPS),
                                                        "vehicles": vehicle_number,
                                                        "ridership": DEMO_HISTORY_DAYS * len(ROUTES) * 24}))
    db.commit()
