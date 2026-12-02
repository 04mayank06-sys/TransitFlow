from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.db import init_db, make_engine
from backend.ingestion import import_data
from backend.models import Agency, DataImport, PopulationArea, Ridership, Route, ServiceException, StopTime, Vehicle
from backend.seed import DEMO_NETWORK_ID, seed_demo


@pytest.fixture
def db():
    engine = make_engine("sqlite://")
    init_db(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def gtfs_zip(*, stop_times=None, agency_name="Example Transit"):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("feed/agency.txt", f"agency_name,agency_url,agency_timezone\n{agency_name},https://example.test,America/Chicago\n")
        archive.writestr("feed/routes.txt", "route_id,route_short_name,route_long_name,route_type\nR01,1,Example Route,3\n")
        archive.writestr("feed/stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nA,Example A,41.0,-90.0\nB,Example B,41.1,-90.1\n")
        archive.writestr("feed/trips.txt", "route_id,service_id,trip_id,direction_id,shape_id\nR01,NIGHT,T1,0,S\n")
        archive.writestr("feed/calendar_dates.txt", "service_id,date,exception_type\nNIGHT,20261201,1\n")
        archive.writestr("feed/shapes.txt", "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\nS,41,-90,1\nS,41.1,-90.1,2\n")
        archive.writestr("feed/stop_times.txt", stop_times or
                         "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nT1,24:50:00,24:50:00,A,1\nT1,25:10:00,25:10:00,B,2\n")
    return data.getvalue()


def test_gtfs_namespaces_service_day_shape_and_replay(db):
    data = gtfs_zip()
    record = import_data(db, "gtfs", "example.zip", data)
    replay = import_data(db, "gtfs", "renamed.zip", data)
    assert replay.id == record.id
    second = import_data(db, "gtfs", "other.zip", gtfs_zip(agency_name="Second Example"))
    assert second.agency_id != record.agency_id
    assert record.summary["stop_times"] == 2
    routes = db.scalars(select(Route)).all()
    assert len(routes) == 2
    assert routes[0].id != routes[1].id
    assert routes[0].public_id == routes[1].public_id == "R01"
    assert routes[0].round_trip_minutes == 40
    assert len(routes[0].shape) == 2
    assert len(routes[0].route_stops) == 2
    assert db.scalar(select(func.max(StopTime.arrival_seconds))) == 25 * 3600 + 10 * 60
    assert db.scalar(select(func.count()).select_from(ServiceException)) == 2
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Route)) == 0


def test_malformed_gtfs_leaves_no_partial_rows(db):
    data = gtfs_zip(stop_times="trip_id,arrival_time,departure_time,stop_id,stop_sequence\nT1,24:50:00,24:50:00,MISSING,1\n")
    with pytest.raises(ValueError, match="unknown trip_id or stop_id"):
        import_data(db, "gtfs", "broken.zip", data)
    assert db.scalar(select(func.count()).select_from(Agency)) == 0
    assert db.scalar(select(func.count()).select_from(DataImport)) == 0


def test_demo_is_idempotent(db):
    seed_demo(db)
    seed_demo(db)
    assert db.get(Agency, DEMO_NETWORK_ID).currency == "INR"
    assert db.scalar(select(func.count()).select_from(Ridership)) == 10_080
    assert db.scalar(select(func.count()).select_from(Vehicle)) == 34
    assert len(db.get(Route, "R01").assignments) == 5


def test_sample_network_and_uploads(db):
    samples = Path(__file__).resolve().parents[1] / "data" / "sample"
    network = import_data(db, "network", "network.json", (samples / "network.json").read_bytes())
    kwargs = {"agency_id": network.agency_id}
    for kind, filename in (("ridership", "ridership.csv"), ("vehicles", "vehicles.json"), ("population", "population.csv")):
        result = import_data(db, kind, filename, (samples / filename).read_bytes(), **kwargs)
        assert result.source == "upload"
    route = db.scalar(select(Route).where(Route.public_id == "SAMPLE-1"))
    assert len(route.assignments) == 1
    assert db.scalar(select(func.count()).select_from(PopulationArea)) == 2
    assert db.scalar(select(func.count()).select_from(Ridership)) == 6
    correction = b"route_id,timestamp,passengers\nSAMPLE-1,2026-12-01T01:30:00Z,88\n"
    result = import_data(db, "ridership", "correction.csv", correction, **kwargs)
    assert result.summary["updated"] == 1
    corrected = db.scalar(select(Ridership).where(Ridership.observed_at == datetime(2026, 12, 1, 7)))
    assert corrected.passengers == 88
    vehicle = route.assignments[0].vehicle
    import_data(db, "vehicles", "unassignment.json", b'[{"id":"SAMPLE-BUS-1","route_id":null}]', **kwargs)
    assert vehicle.assignment is None


def test_ridership_rejects_duplicate_local_hours(db):
    seed_demo(db)
    data = b"route_id,timestamp,passengers\nR01,2026-12-02T08:00:00,23\nR01,2026-12-02T02:30:00Z,25\n"
    with pytest.raises(ValueError, match="route and hour is duplicated"):
        import_data(db, "ridership", "duplicated.csv", data, agency_id=DEMO_NETWORK_ID)
    assert db.scalar(select(func.count()).select_from(Ridership)) == 10_080
