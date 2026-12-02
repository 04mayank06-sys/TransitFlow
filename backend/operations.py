from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from statistics import mean, pstdev

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Incident, Ridership
from .routers.network import agency_json, get_agency, get_vehicles, select_routes, vehicle_json


PERIODS = {'all': (0, 24), 'am': (6, 10), 'midday': (10, 16), 'pm': (16, 20), 'evening': (20, 24)}


def incident_records(db: Session, route_ids: list[str]) -> list[dict]:
    query = select(Incident).where(Incident.route_id.in_(route_ids)).order_by(Incident.opened_at.desc())
    return [{**{key: getattr(incident, key) for key in ('id', 'route_id', 'title', 'status')},
             'opened_at': incident.opened_at.replace(tzinfo=UTC)}
            for incident in db.scalars(query)]


def current_operations(db: Session, agency_id: str) -> dict:
    agency = get_agency(db, agency_id)
    routes = select_routes(db, agency_id)
    route_index = {route.id: route for route in routes}
    incidents = [item for item in incident_records(db, list(route_index)) if item['status'] != 'resolved']
    now = datetime.now(UTC)
    records = []
    for index, vehicle in enumerate(get_vehicles(db, agency_id)):
        record = vehicle_json(vehicle)
        route = route_index.get(record['route_id'])
        record['route_name'] = route.name if route else None
        record['route_status'] = route.status if route else None
        record['eta_minutes'] = None
        if vehicle.source == 'demo' and route and route.round_trip_minutes and vehicle.status == 'active':
            points = (route.shape or [[item.stop.lat, item.stop.lon] for item in route.route_stops])
            if len(points) >= 2:
                interval = max(1, route.round_trip_minutes / (2 * (len(points) - 1)))
                progress = (now.timestamp() / 60 + (index * 0.37 * interval)) % (2 * (len(points) - 1) * interval)
                outbound = progress / interval
                position = min(outbound, 2 * (len(points) - 1) - outbound)
                start = min(int(position), len(points) - 2)
                fraction = position - start
                record['lat'], record['lon'] = [round(a + fraction * (b - a), 6) for a, b in zip(points[start], points[start + 1])]
                record['position_at'] = now
                record['eta_minutes'] = round(max(1, interval - progress % interval) + max(0, vehicle.delay_minutes or 0))
        records.append(record)
    active = [v for v in records if v['status'] == 'active']
    return {
        'source': agency.source, 'simulation': agency.source == 'demo' and any(v['source'] == 'demo' for v in records),
        'as_of': now, 'vehicles': records, 'incidents': incidents,
        'summary': {'active': len(active), 'delayed': sum(v['delay_minutes'] is not None and v['delay_minutes'] > 5 for v in active),
                    'overcrowded': sum(v['occupancy_pct'] is not None and v['occupancy_pct'] >= 90 for v in active),
                    'disrupted': len({route.id for route in routes if route.status == 'disrupted'} | {i['route_id'] for i in incidents})},
    }


def occupancy(vehicles: list[dict]) -> float | None:
    reported = [v for v in vehicles if v['occupancy'] is not None]
    return round(100 * sum(v['occupancy'] for v in reported) / sum(v['capacity'] for v in reported), 1) if reported else None


def overview(db: Session, agency_id: str, route_id: str | None, chosen_date: date | None, period: str) -> dict:
    agency = get_agency(db, agency_id)
    routes = select_routes(db, agency_id, [route_id] if route_id else None)
    ids = [route.id for route in routes]
    lower_hour, upper_hour = PERIODS[period]
    latest_timestamp = db.scalar(select(func.max(Ridership.observed_at)).where(Ridership.route_id.in_(ids)))
    latest = latest_timestamp.date() if latest_timestamp else None
    day = chosen_date or latest or date.today()
    history = db.execute(select(Ridership.route_id, Ridership.observed_at, Ridership.passengers, Ridership.source).where(
        Ridership.route_id.in_(ids), Ridership.observed_at >= datetime.combine(day, time.min) - timedelta(days=27),
        Ridership.observed_at < datetime.combine(day, time.min) + timedelta(days=1),
    ))
    daily, hourly, by_route = Counter(), Counter(), Counter()
    reference_counts = defaultdict(Counter)
    seen_dates, sources, present_routes = set(), set(), set()
    for ridership_route, observed_at, passengers, source in history:
        if not lower_hour <= observed_at.hour < upper_hour:
            continue
        observed_day = observed_at.date()
        seen_dates.add(observed_day)
        daily[observed_day] += passengers
        if observed_day == day:
            hourly[observed_at.hour] += passengers
            by_route[ridership_route] += passengers
            present_routes.add(ridership_route)
            sources.add(source)
        elif observed_day.weekday() == day.weekday():
            reference_counts[ridership_route][observed_day] += passengers

    current_fleet = [vehicle_json(v) for v in get_vehicles(db, agency_id) if not route_id or (v.assignment and v.assignment.route_id == route_id)]
    active = [v for v in current_fleet if v['status'] == 'active']
    active_by_route = defaultdict(list)
    for item in active:
        if item['route_id']:
            active_by_route[item['route_id']].append(item)
    wait_numerator = wait_passengers = 0
    breakdown = []
    for route in routes:
        vehicles = active_by_route[route.id]
        passengers = by_route[route.id]
        if vehicles and route.round_trip_minutes and passengers:
            wait_numerator += passengers * route.round_trip_minutes / (2 * len(vehicles))
            wait_passengers += passengers
        breakdown.append({'route_id': route.id, 'route_name': route.name, 'public_id': route.public_id,
                          'passengers': passengers if route.id in present_routes else None, 'vehicles': len(vehicles),
                          'occupancy_pct': occupancy(vehicles), 'status': route.status, 'color': route.color})
    delays = [v['delay_minutes'] for v in active if v['delay_minutes'] is not None]
    incidents = [item for item in incident_records(db, ids) if item['status'] != 'resolved']
    current = {'active_vehicles': len(active), 'total_routes': len(routes),
               'passengers': daily[day] if day in seen_dates else None,
               'avg_wait_minutes': round(wait_numerator / wait_passengers, 1) if wait_passengers else None,
               'occupancy_pct': occupancy(active), 'on_time_pct': round(100 * sum(-1 <= delay <= 5 for delay in delays) / len(delays), 1) if delays else None,
               'utilization_pct': round(100 * sum(bool(v['route_id']) for v in active) / len(current_fleet), 1) if current_fleet else None,
               'disruptions': len({r.id for r in routes if r.status == 'disrupted'} | {i['route_id'] for i in incidents})}
    previous = dict.fromkeys(current)
    yesterday = day - timedelta(days=1)
    previous['passengers'] = daily[yesterday] if yesterday in seen_dates else None
    anomalies = []
    for route in routes:
        readings = list(reference_counts[route.id].values())
        if len(readings) < 3 or route.id not in present_routes:
            continue
        expected = mean(readings)
        observed = by_route[route.id]
        if abs(observed - expected) > max(20, 2.5 * pstdev(readings), expected * 0.2):
            anomalies.append({'route_id': route.id, 'route_name': route.name, 'passengers': observed,
                              'expected_passengers': round(expected), 'direction': 'high' if observed > expected else 'low'})
    return {'date': day, 'latest_date': latest, 'previous_date': yesterday, 'network': agency_json(agency),
            'source': next(iter(sources)) if len(sources) == 1 else ('mixed' if sources else agency.source),
            'as_of': datetime.now(UTC), 'period': period, 'kpis': current, 'previous_kpis': previous,
            'hourly': [{'hour': hour, 'passengers': hourly[hour] if hour in hourly else None} for hour in range(lower_hour, upper_hour)],
            'by_route': sorted(breakdown, key=lambda row: -(row['passengers'] or 0)),
            'daily': [{'date': day - timedelta(days=offset), 'passengers': daily.get(day - timedelta(days=offset))} for offset in range(6, -1, -1)],
            'peaks': [{'hour': hour, 'passengers': passengers} for hour, passengers in hourly.most_common(3)],
            'incidents': incidents, 'anomalies': anomalies,
            'data_coverage': {'vehicles_with_delay': len(delays), 'historical_snapshot': False,
                              'wait_is_estimated': True, 'wait_passengers_in_model': wait_passengers}}
