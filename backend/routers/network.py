from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import Agency, Ridership, Route, RouteStop, Stop, StopTime, Trip, Vehicle, VehicleAssignment
from ..schemas import RouteCreate, RouteInput, RouteStatus, VehicleCreate, VehicleInput


router = APIRouter(tags=['Network and fleet'])
DB = Annotated[Session, Depends(get_db)]
Network = Annotated[str, Query(min_length=1, max_length=200)]


def save(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, 'Conflict with an existing record or linked data.') from error


def get_agency(db: Session, agency_id: str) -> Agency:
    agency = db.get(Agency, agency_id)
    if agency is None:
        raise HTTPException(404, 'Transport network was not found.')
    return agency


def get_route(db: Session, route_id: str, agency_id: str | None = None) -> Route:
    route = db.get(Route, route_id)
    if route is None or (agency_id is not None and route.agency_id != agency_id):
        raise HTTPException(404, 'Route was not found in this network.')
    return route


def get_vehicle(db: Session, vehicle_id: str) -> Vehicle:
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None:
        raise HTTPException(404, 'Vehicle was not found.')
    return vehicle


def select_routes(db: Session, agency_id: str, route_ids: list[str] | None = None) -> list[Route]:
    get_agency(db, agency_id)
    query = select(Route).where(Route.agency_id == agency_id).order_by(Route.public_id, Route.id)
    if route_ids is not None:
        query = query.where(Route.id.in_(route_ids))
    selected = list(db.scalars(query.options(
        selectinload(Route.route_stops).selectinload(RouteStop.stop),
        selectinload(Route.assignments).selectinload(VehicleAssignment.vehicle),
    )))
    if route_ids is not None and len(selected) != len(set(route_ids)):
        raise HTTPException(404, 'One or more routes were not found in this network.')
    return selected


def agency_json(agency: Agency) -> dict:
    return {key: getattr(agency, key) for key in ('id', 'name', 'source', 'timezone', 'url', 'currency')}


def stop_json(stop: Stop) -> dict:
    return {key: getattr(stop, key) for key in ('id', 'public_id', 'name', 'lat', 'lon', 'source')}


def vehicle_json(vehicle: Vehicle) -> dict:
    result = {key: getattr(vehicle, key) for key in (
        'id', 'name', 'capacity', 'status', 'agency_id', 'source', 'lat', 'lon',
        'occupancy', 'delay_minutes', 'position_at',
    )}
    result['route_id'] = vehicle.assignment.route_id if vehicle.assignment else None
    result['occupancy_pct'] = round(100 * vehicle.occupancy / vehicle.capacity, 1) if vehicle.occupancy is not None else None
    if vehicle.position_at:
        result['position_at'] = vehicle.position_at.replace(tzinfo=UTC)
    return result


def route_json(route: Route, passengers: int | None = None) -> dict:
    fields = ('id', 'public_id', 'short_name', 'name', 'start_name', 'end_name', 'distance_km',
              'round_trip_minutes', 'status', 'color', 'source', 'agency_id', 'shape', 'route_type')
    active = [item.vehicle for item in route.assignments if item.vehicle.status == 'active']
    reported = [vehicle for vehicle in active if vehicle.occupancy is not None]
    return {
        **{key: getattr(route, key) for key in fields},
        'assigned_vehicles': len(route.assignments),
        'active_vehicles': len(active),
        'passengers': passengers,
        'utilization_pct': round(100 * sum(v.occupancy for v in reported) / sum(v.capacity for v in reported), 1) if reported else None,
        'stops': [{**stop_json(item.stop), 'sequence': item.sequence} for item in sorted(route.route_stops, key=lambda item: item.sequence)],
    }


def latest_passengers(db: Session, route_ids: list[str]) -> dict[str, int]:
    if not route_ids:
        return {}
    day = func.date(Ridership.observed_at)
    latest = db.scalar(select(func.max(day)).where(Ridership.route_id.in_(route_ids)))
    if latest is None:
        return {}
    return dict(db.execute(select(Ridership.route_id, func.sum(Ridership.passengers)).where(
        Ridership.route_id.in_(route_ids), day == latest,
    ).group_by(Ridership.route_id)).all())


def network_stop_query(agency_id: str):
    ordered_stops = select(RouteStop.stop_id).join(Route).where(Route.agency_id == agency_id)
    scheduled_stops = select(StopTime.stop_id).join(Trip).join(Route).where(Route.agency_id == agency_id)
    return select(Stop).where(or_(Stop.agency_id == agency_id, Stop.id.in_(ordered_stops), Stop.id.in_(scheduled_stops)))


@router.get('/networks')
def networks(db: DB):
    agencies = db.scalars(select(Agency).order_by((Agency.id != 'DEMO'), Agency.name))
    return [agency_json(agency) for agency in agencies]


@router.get('/routes')
def list_routes(db: DB, agency_id: Network = 'DEMO', search: str = '', status: RouteStatus | None = None):
    term = search.strip().casefold()
    routes = [route for route in select_routes(db, agency_id)
              if (status is None or route.status == status)
              and (not term or term in f'{route.id} {route.public_id} {route.name} {route.start_name} {route.end_name}'.casefold())]
    counts = latest_passengers(db, [route.id for route in routes])
    return [route_json(route, counts.get(route.id)) for route in routes]


@router.get('/routes/{route_id}')
def route_detail(route_id: str, db: DB):
    return route_json(get_route(db, route_id), latest_passengers(db, [route_id]).get(route_id))


def update_route_fields(db: Session, route: Route, body: RouteInput) -> None:
    get_agency(db, body.agency_id)
    if route.agency_id is not None and route.agency_id != body.agency_id:
        raise HTTPException(422, 'Move service to another network by creating a new route.')
    for name, value in body.model_dump(exclude={'id', 'stop_ids', 'public_id'}, exclude_unset=True).items():
        setattr(route, name, value)
    route.agency_id = body.agency_id
    route.public_id = body.public_id or route.public_id or route.id
    existing_order = [item.stop_id for item in sorted(route.route_stops, key=lambda item: item.sequence)]
    if body.stop_ids is not None and body.stop_ids != existing_order:
        if len(body.stop_ids) != len(set(body.stop_ids)):
            raise HTTPException(422, 'Each stop can occur once in a manually edited route.')
        known_stops = db.scalars(network_stop_query(body.agency_id).where(Stop.id.in_(body.stop_ids)))
        if set(body.stop_ids) != {stop.id for stop in known_stops}:
            raise HTTPException(422, 'Select stops that belong to this network.')
        route.route_stops.clear()
        db.flush()
        route.route_stops = [RouteStop(stop_id=stop_id, sequence=i) for i, stop_id in enumerate(body.stop_ids, 1)]
        route.shape = None


@router.post('/routes', status_code=status.HTTP_201_CREATED)
def create_route(body: RouteCreate, db: DB):
    if db.get(Route, body.id) is not None:
        raise HTTPException(409, 'A route with this ID already exists.')
    route = Route(id=body.id, source='upload')
    update_route_fields(db, route, body)
    db.add(route)
    save(db)
    return route_json(route)


@router.put('/routes/{route_id}')
def update_route(route_id: str, body: RouteInput, db: DB):
    route = get_route(db, route_id)
    if 'agency_id' not in body.model_fields_set:
        body = body.model_copy(update={'agency_id': route.agency_id})
    update_route_fields(db, route, body)
    save(db)
    return route_json(route, latest_passengers(db, [route_id]).get(route_id))


@router.delete('/routes/{route_id}', status_code=status.HTTP_204_NO_CONTENT)
def delete_route(route_id: str, db: DB):
    db.delete(get_route(db, route_id))
    save(db)
    return Response(status_code=204)


@router.get('/stops')
def stops(db: DB, agency_id: Network = 'DEMO'):
    get_agency(db, agency_id)
    return [stop_json(stop) for stop in db.scalars(network_stop_query(agency_id).order_by(Stop.name))]


@router.get('/vehicles')
def list_vehicles(db: DB, agency_id: Network = 'DEMO'):
    get_agency(db, agency_id)
    return [vehicle_json(vehicle) for vehicle in get_vehicles(db, agency_id)]


def get_vehicles(db: Session, agency_id: str) -> list[Vehicle]:
    return list(db.scalars(select(Vehicle).where(Vehicle.agency_id == agency_id)
                           .options(selectinload(Vehicle.assignment)).order_by(Vehicle.id)))


@router.get('/vehicles/{vehicle_id}')
def vehicle_detail(vehicle_id: str, db: DB):
    return vehicle_json(get_vehicle(db, vehicle_id))


def update_vehicle_fields(db: Session, vehicle: Vehicle, body: VehicleInput) -> None:
    get_agency(db, body.agency_id)
    if vehicle.agency_id is not None and vehicle.agency_id != body.agency_id:
        raise HTTPException(422, 'A vehicle belongs to one network.')
    route = get_route(db, body.route_id, body.agency_id) if body.route_id else None
    values = body.model_dump(exclude={'id', 'route_id'}, exclude_unset=True)
    if 'position_at' in values and body.position_at and body.position_at.tzinfo:
        values['position_at'] = body.position_at.astimezone(UTC).replace(tzinfo=None)
    for key, value in values.items():
        setattr(vehicle, key, value)
    vehicle.agency_id = body.agency_id
    if 'route_id' not in body.model_fields_set:
        return
    if route is None:
        vehicle.assignment = None
    elif vehicle.assignment is None:
        vehicle.assignment = VehicleAssignment(route_id=route.id)
    elif vehicle.assignment.route_id != route.id:
        vehicle.assignment.route_id = route.id
        vehicle.assignment.assigned_at = datetime.now(UTC).replace(tzinfo=None)


@router.post('/vehicles', status_code=status.HTTP_201_CREATED)
def create_vehicle(body: VehicleCreate, db: DB):
    if db.get(Vehicle, body.id) is not None:
        raise HTTPException(409, 'A vehicle with this ID already exists.')
    vehicle = Vehicle(id=body.id, source='upload')
    update_vehicle_fields(db, vehicle, body)
    db.add(vehicle)
    save(db)
    return vehicle_json(vehicle)


@router.put('/vehicles/{vehicle_id}')
def update_vehicle(vehicle_id: str, body: VehicleInput, db: DB):
    vehicle = get_vehicle(db, vehicle_id)
    if 'agency_id' not in body.model_fields_set:
        body = body.model_copy(update={'agency_id': vehicle.agency_id})
    update_vehicle_fields(db, vehicle, body)
    save(db)
    return vehicle_json(vehicle)


@router.delete('/vehicles/{vehicle_id}', status_code=status.HTTP_204_NO_CONTENT)
def delete_vehicle(vehicle_id: str, db: DB):
    db.delete(get_vehicle(db, vehicle_id))
    save(db)
    return Response(status_code=204)


@router.get('/search')
def search(db: DB, q: Annotated[str, Query(min_length=1, max_length=80)], agency_id: Network = 'DEMO'):
    term = q.strip().casefold()
    selected = select_routes(db, agency_id)
    return {
        'routes': [route_json(route) for route in selected if term in f'{route.id} {route.public_id} {route.name}'.casefold()][:8],
        'vehicles': [vehicle_json(vehicle) for vehicle in get_vehicles(db, agency_id)
                     if term in f'{vehicle.id} {vehicle.name}'.casefold()][:8],
        'stops': [stop_json(stop) for stop in db.scalars(network_stop_query(agency_id).where(
            func.lower(Stop.name).contains(term, autoescape=True)).limit(8))],
    }
