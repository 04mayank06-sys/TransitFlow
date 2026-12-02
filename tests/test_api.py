from datetime import date
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.db import get_db, init_db, make_engine
from backend.main import app
from backend.seed import seed_demo


@pytest.fixture(scope='module')
def client():
    engine = make_engine('sqlite://')
    init_db(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as session:
        seed_demo(session)

    def isolated_db():
        with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = isolated_db
    yield TestClient(app, base_url='http://127.0.0.1')
    app.dependency_overrides.clear()
    engine.dispose()


def test_overview_and_catchment_filters(client):
    assert client.get('/api/health').json()['status'] == 'ok'
    result = client.get('/api/dashboard/overview').json()
    assert result['source'] == 'demo'
    assert result['kpis']['passengers'] > 0
    assert result['kpis']['passengers'] == sum(row['passengers'] for row in result['hourly'] if row['passengers'] is not None)
    partial = client.get('/api/dashboard/overview', params={'period': 'am', 'route_id': 'R01'}).json()
    assert {row['hour'] for row in partial['hourly']} == {6, 7, 8, 9}
    assert 0 < partial['kpis']['passengers'] < result['kpis']['passengers']
    assert client.get('/api/operations').json()['simulation'] is True
    assert client.get('/api/geospatial/accessibility', params={'walking_m': 50}).status_code == 422
    assert client.get('/api/geospatial/accessibility', params={'walking_m': 500}).json()['features']


def test_fleet_assignment_and_route_edits(client):
    route = {'id': 'TEST-01', 'name': 'Test Route', 'round_trip_minutes': 65, 'stop_ids': ['S01', 'S02']}
    created = client.post('/api/routes', json=route)
    assert created.status_code == 201, created.text
    assert client.post('/api/routes', json=route).status_code == 409
    assert [stop['id'] for stop in created.json()['stops']] == ['S01', 'S02']
    route['stop_ids'] = ['S02', 'S03']
    assert client.put('/api/routes/TEST-01', json=route).status_code == 200
    vehicle = {'id': 'TEST-BUS', 'name': 'Test Bus', 'status': 'active', 'capacity': 50, 'route_id': 'TEST-01'}
    registered = client.post('/api/vehicles', json=vehicle)
    assert registered.status_code == 201, registered.text
    assert client.get('/api/routes/TEST-01').json()['assigned_vehicles'] == 1
    assert client.put('/api/vehicles/TEST-BUS', json={**vehicle, 'route_id': None}).json()['route_id'] is None
    assert client.put('/api/vehicles/TEST-BUS', json={**vehicle, 'route_id': 'missing'}).status_code == 404
    assert client.put('/api/vehicles/TEST-BUS', json=vehicle).json()['route_id'] == 'TEST-01'
    assert client.delete('/api/routes/TEST-01').status_code == 204
    assert client.get('/api/vehicles/TEST-BUS').json()['route_id'] is None
    assert client.delete('/api/vehicles/TEST-BUS').status_code == 204


def test_forecast_optimization_assistant_and_exports(client):
    forecast = client.get('/api/demand/forecast', params={'route_id': 'R01', 'horizon': '7d'}).json()
    assert len(forecast['forecast']) == 7
    assert forecast['metrics']['baseline']['rmse'] >= 0
    assert forecast['comparison']
    assert client.get('/api/demand/history', params={'date_from': '2026-02-01', 'date_to': '2026-01-01'}).status_code == 422
    assert client.post('/api/demand/forecast/save', params={'route_id': 'R01', 'horizon': '24h'}).status_code == 201
    assert client.post('/api/optimization/run', json={'start_hour': 12, 'end_hour': 10}).status_code == 422
    planned = client.post('/api/optimization/run', json={'start_hour': 7, 'end_hour': 10})
    assert planned.status_code == 200, planned.text
    result = planned.json()
    current, recommended = (result['summary'][key] for key in ('current', 'recommended'))
    assert recommended['vehicles'] <= current['vehicles']
    assert recommended['wait_minutes'] < current['wait_minutes']
    latest = client.get('/api/optimization/results').json()[0]
    assert latest['id'] == result['id']
    delta = client.post('/api/optimization/scenario', json={'route_id': 'R01', 'bus_delta': 2}).json()
    row = next(item for item in delta['routes'] if item['route_id'] == 'R01')
    assert row['recommended']['vehicles'] - row['current']['vehicles'] == 2
    answer = client.post('/api/assistant', json={'question': 'What happens if I add two buses to R01?'}).json()
    assert 'R01' in answer['answer'] and '7 buses' in answer['answer']
    pdf = client.get('/api/reports/export', params={'format': 'pdf'})
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')
    csv = client.get('/api/reports/export', params={'format': 'csv', 'route_id': 'R01'})
    assert 'recommended_buses' in csv.text and 'R01' in csv.text


def sample_gtfs():
    entries = {
        'agency.txt': 'agency_id,agency_name,agency_url,agency_timezone\nT,Trial Transit,https://example.com,Etc/UTC\n',
        'routes.txt': 'route_id,agency_id,route_short_name,route_long_name,route_type\nT01,T,1,Trial Line,3\n',
        'stops.txt': 'stop_id,stop_name,stop_lat,stop_lon\nA,North Terminal,46.78,-92.10\nB,South Terminal,46.77,-92.11\n',
        'trips.txt': 'route_id,service_id,trip_id\nT01,DAILY,AB\n',
        'stop_times.txt': 'trip_id,arrival_time,departure_time,stop_id,stop_sequence\nAB,25:00:00,25:00:00,A,1\nAB,25:15:00,25:15:00,B,2\n',
        'calendar_dates.txt': 'service_id,date,exception_type\nDAILY,20260105,1\n',
    }
    buffer = BytesIO()
    with ZipFile(buffer, 'w') as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_gtfs_import_is_idempotent_and_keeps_provenance(client):
    bad = client.post('/api/data/import', data={'kind': 'gtfs'}, files={'file': ('broken.zip', b'invalid')})
    assert bad.status_code == 422
    upload = {'file': ('trial.zip', sample_gtfs(), 'application/zip')}
    one = client.post('/api/data/import', data={'kind': 'gtfs'}, files=upload)
    assert one.status_code == 201, one.text
    two = client.post('/api/data/import', data={'kind': 'gtfs'}, files=upload)
    assert one.json()['id'] == two.json()['id']
    network = one.json()['agency_id']
    assert one.json()['source'] == 'upload' and network != 'DEMO'
    route = client.get('/api/routes', params={'agency_id': network}).json()[0]
    assert route['public_id'] == 'T01'
    assert route['passengers'] is None
    feed_day = date.today().isoformat()
    csv = f'route_id,timestamp,passengers\nT01,{feed_day}T08:00:00,125\n'
    ridership = client.post('/api/data/import', data={'kind': 'ridership', 'agency_id': network},
                            files={'file': ('boardings.csv', csv, 'text/csv')})
    assert ridership.status_code == 201, ridership.text
    assert client.get('/api/dashboard/overview', params={'agency_id': network}).json()['kpis']['passengers'] == 125


def test_rejects_untrusted_browser_writes(client):
    response = client.post('/api/optimization/run', json={}, headers={'Origin': 'https://untrusted.example'})
    assert response.status_code == 403
