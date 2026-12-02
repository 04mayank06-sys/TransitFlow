import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from .. import forecasting, geospatial, optimization
from ..models import DemandPrediction, OptimizationResult
from ..operations import current_operations, overview
from ..schemas import AssistantQuestion, OptimizationInput, ScenarioInput
from .network import DB, Network, get_agency, get_route, save, select_routes


router = APIRouter(tags=['Analytics and operations'])


def validate_dates(date_from: date | None, date_to: date | None) -> None:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, 'Start date must be on or before end date.')


def result_json(run: OptimizationResult) -> dict:
    return {'id': run.id, 'created_at': run.created_at.replace(tzinfo=UTC), 'parameters': run.parameters, 'results': run.results}


def latest_runs(db: DB, agency_id: str, limit: int = 30) -> list[OptimizationResult]:
    filters = OptimizationResult.parameters['agency_id'].as_string() == agency_id
    return list(db.scalars(select(OptimizationResult).where(filters)
                           .order_by(OptimizationResult.id.desc()).limit(limit)))


@router.get('/dashboard/overview')
def dashboard(db: DB, agency_id: Network = 'DEMO', date: date | None = None, route_id: str | None = None,
              period: Literal['all', 'am', 'midday', 'pm', 'evening'] = 'all'):
    return overview(db, agency_id, route_id, date, period)


@router.get('/operations')
def operations(db: DB, agency_id: Network = 'DEMO'):
    return current_operations(db, agency_id)


@router.get('/demand/history')
def demand_history(db: DB, agency_id: Network = 'DEMO', route_id: str | None = None,
                   date_from: date | None = None, date_to: date | None = None):
    validate_dates(date_from, date_to)
    selected = select_routes(db, agency_id, [route_id] if route_id else None)
    return forecasting.history(db, selected, date_from, date_to)


@router.get('/demand/forecast')
def demand_forecast(db: DB, agency_id: Network = 'DEMO', route_id: str | None = None,
                    horizon: Literal['24h', '7d'] = '24h'):
    selected = select_routes(db, agency_id, [route_id] if route_id else None)
    return forecasting.forecast(db, selected, horizon)


@router.post('/demand/forecast/save', status_code=201)
def save_demand_forecast(db: DB, route_id: str, horizon: Literal['24h', '7d'] = '24h'):
    route = get_route(db, route_id)
    result = forecasting.forecast(db, [route], horizon)
    rows = [DemandPrediction(route_id=route.id, forecast_at=datetime.fromisoformat(point['timestamp']),
                             predicted=point['passengers'], model=result['selected_model'])
            for point in result['forecast'] if point['passengers'] is not None]
    if not rows:
        raise HTTPException(422, 'There are no forecast points to save.')
    db.add_all(rows)
    save(db)
    return {**result, 'saved_points': len(rows)}


@router.post('/optimization/run')
def run_optimization(body: OptimizationInput, db: DB):
    selected = select_routes(db, body.agency_id, body.route_ids)
    try:
        result = optimization.optimize(db, selected, body.start_hour, body.end_hour, body.date_from, body.date_to,
                                       fleet_size=body.fleet_size, service_date=body.service_date)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if body.save and result.get('routes'):
        run = OptimizationResult(parameters=body.model_dump(mode='json', exclude={'save'}), results=jsonable_encoder(result))
        db.add(run)
        save(db)
        result = {**result, 'id': run.id, 'created_at': run.created_at.replace(tzinfo=UTC)}
    return result


@router.post('/optimization/scenario')
def run_scenario(body: ScenarioInput, db: DB):
    route = get_route(db, body.route_id)
    try:
        return optimization.scenario(db, select_routes(db, route.agency_id), route.id, body.bus_delta, body.start_hour,
                                     body.end_hour, body.date_from, body.date_to, service_date=body.service_date)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/optimization/results')
def optimization_results(db: DB, agency_id: Network = 'DEMO'):
    get_agency(db, agency_id)
    return [result_json(run) for run in latest_runs(db, agency_id)]


@router.get('/optimization/alternatives/{route_id}')
def route_alternatives(route_id: str, db: DB):
    route = get_route(db, route_id)
    return optimization.path_alternatives(db, select_routes(db, route.agency_id), route.id)


@router.get('/geospatial/routes')
def map_routes(db: DB, agency_id: Network = 'DEMO', route_id: str | None = None):
    return geospatial.routes(db, select_routes(db, agency_id, [route_id] if route_id else None))


@router.get('/geospatial/hotspots')
def map_hotspots(db: DB, agency_id: Network = 'DEMO', date_from: date | None = None, date_to: date | None = None):
    validate_dates(date_from, date_to)
    return geospatial.hotspots(db, select_routes(db, agency_id), date_from, date_to)


@router.get('/geospatial/accessibility')
def map_accessibility(db: DB, agency_id: Network = 'DEMO', walking_m: Annotated[int, Query(ge=100, le=5000)] = 500):
    return geospatial.accessibility(db, select_routes(db, agency_id), walking_m)


NUMBERS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}


@router.post('/assistant')
def ask_assistant(body: AssistantQuestion, db: DB):
    agency = get_agency(db, body.agency_id)
    selected = select_routes(db, agency.id)
    question = body.question.casefold()
    source = agency.source
    data: dict | list = {}
    change = re.search(r'\b(add|assign|increase|remove|reduce)\s+(\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\b', question)
    if change:
        matches = [route for route in selected if any(
            code and re.search(rf'(?<!\w){re.escape(code.casefold())}(?!\w)', question)
            for code in (route.short_name, route.public_id, route.id, route.name))]
        amount = NUMBERS.get(change[2], 0) if not change[2].isdigit() else int(change[2])
        if len(matches) != 1 or not 0 <= amount <= 100:
            answer = 'Specify one route code and a change of up to 100 buses, for example “Add two buses to R01.”'
        else:
            route = matches[0]
            if change[1] in {'remove', 'reduce'}:
                amount = -amount
            try:
                data = optimization.scenario(db, selected, route.id, amount)
            except ValueError as error:
                return {'answer': str(error), 'source': source, 'data': {}}
            plan = next((row for row in data.get('routes', []) if row['route_id'] == route.id), None)
            if plan and plan['recommended']['wait_minutes'] is not None:
                after = plan['recommended']
                current_wait = plan['current']['wait_minutes']
                old = f'{current_wait:.1f} min' if current_wait is not None else 'no assigned service'
                answer = (f"For {route.short_name or route.public_id or route.id}, the 07:00–10:00 estimate changes from {old} "
                          f"to {after['wait_minutes']:.1f} min with {after['vehicles']} buses. "
                          f"Estimated passenger load is {after['occupancy_pct']:.0f}% of offered seats.")
            else:
                answer = 'This scenario could not produce a wait estimate. Verify the route’s service, fleet, and peak ridership.'
    elif any(word in question for word in ('access', 'underserv', 'walking', 'coverage')):
        data = geospatial.accessibility(db, selected)
        areas = [feature['properties'] for feature in data.get('features', [])]
        gaps = [area for area in areas if area.get('accessible') is False]
        answer = ('Areas outside the selected walking radius include ' + ', '.join(str(area['name']) for area in gaps[:4]) + '.'
                  if gaps else 'The current files show no identified gaps. Coverage results require population areas and mapped stops.')
    elif any(word in question for word in ('overcrowd', 'occupan', 'underutil')):
        data = [row for row in overview(db, agency.id, None, None, 'all')['by_route'] if row['occupancy_pct'] is not None]
        low = 'underutil' in question
        matches = [row for row in data if (row['occupancy_pct'] < 45 if low else row['occupancy_pct'] >= 90)]
        label = 'below 45% occupancy' if low else 'at or above 90% occupancy'
        answer = (', '.join(f"{row['public_id']} ({row['occupancy_pct']:.0f}%)" for row in matches) + f' are {label} in the fleet snapshot.'
                  if matches else (f'No reported route occupancy is {label}.' if data else 'This network has no reported vehicle occupancy.'))
    elif any(word in question for word in ('demand', 'ridership', 'passengers', 'popular', 'busiest')):
        metrics = overview(db, agency.id, None, None, 'all')
        data = [row for row in metrics['by_route'] if row['passengers'] is not None][:5]
        source = metrics['source']
        answer = (f"{data[0]['public_id']} {data[0]['route_name']} recorded the highest passenger demand on {metrics['date']}, "
                  f"with {data[0]['passengers']:,} boardings in the available data.") if data else 'This network has no imported ridership. Upload a route-level passenger CSV to compare demand.'
    else:
        answer = 'Ask about the busiest route, overcrowding, underserved areas, or a named route’s fleet scenario.'
    return {'answer': answer, 'source': source, 'data': data}
