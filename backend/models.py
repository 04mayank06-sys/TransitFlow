"""Relational models shared by the API, importer, and analytical services."""

from datetime import date as calendar_date
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    role: Mapped[str] = mapped_column(String(40), default="analyst")


class Agency(Base):
    __tablename__ = "agencies"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    public_id: Mapped[str | None] = mapped_column(String(180))
    name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(String(80), default="UTC")
    source: Mapped[str] = mapped_column(String(24), default="upload")
    currency: Mapped[str] = mapped_column(String(3), default="USD")

    routes: Mapped[list["Route"]] = relationship(back_populates="agency")


class Route(Base):
    __tablename__ = "routes"
    __table_args__ = (
        UniqueConstraint("agency_id", "public_id"),
        CheckConstraint("distance_km IS NULL OR distance_km >= 0"),
        CheckConstraint("round_trip_minutes IS NULL OR round_trip_minutes > 0"),
        CheckConstraint("operating_cost_hour >= 0"),
    )

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    agency_id: Mapped[str] = mapped_column(ForeignKey("agencies.id"), index=True)
    public_id: Mapped[str | None] = mapped_column(String(180))
    short_name: Mapped[str | None] = mapped_column(String(160))
    name: Mapped[str] = mapped_column(String(255))
    start_name: Mapped[str | None] = mapped_column(String(255))
    end_name: Mapped[str | None] = mapped_column(String(255))
    distance_km: Mapped[float | None]
    round_trip_minutes: Mapped[float | None]
    status: Mapped[str] = mapped_column(String(24), default="active")
    color: Mapped[str] = mapped_column(String(7), default="#167D72")
    source: Mapped[str] = mapped_column(String(24), default="upload")
    route_type: Mapped[int] = mapped_column(default=3)
    operating_cost_hour: Mapped[float] = mapped_column(default=50.0)
    shape: Mapped[list | None] = mapped_column(JSON(none_as_null=True))

    agency: Mapped["Agency"] = relationship(back_populates="routes")
    route_stops: Mapped[list["RouteStop"]] = relationship(
        back_populates="route", order_by="RouteStop.sequence", cascade="all, delete-orphan"
    )
    assignments: Mapped[list["VehicleAssignment"]] = relationship(
        back_populates="route", cascade="all, delete-orphan"
    )


class Stop(Base):
    __tablename__ = "stops"
    __table_args__ = (
        CheckConstraint("lat IS NULL OR (lat >= -90 AND lat <= 90)"),
        CheckConstraint("lon IS NULL OR (lon >= -180 AND lon <= 180)"),
    )

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    public_id: Mapped[str | None] = mapped_column(String(180))
    name: Mapped[str] = mapped_column(String(255))
    lat: Mapped[float | None]
    lon: Mapped[float | None]
    agency_id: Mapped[str | None] = mapped_column(ForeignKey("agencies.id"), index=True)
    location_type: Mapped[int] = mapped_column(default=0)
    source: Mapped[str] = mapped_column(String(24), default="upload")
    parent_station_id: Mapped[str | None] = mapped_column(ForeignKey("stops.id"))


class RouteStop(Base):
    __tablename__ = "route_stops"
    __table_args__ = (CheckConstraint("sequence >= 0"),)

    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    stop_id: Mapped[str] = mapped_column(ForeignKey("stops.id"), index=True)

    route: Mapped["Route"] = relationship(back_populates="route_stops")
    stop: Mapped["Stop"] = relationship()


class ServiceCalendar(Base):
    __tablename__ = "service_calendars"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(180))
    start_date: Mapped[calendar_date | None]
    end_date: Mapped[calendar_date | None]
    weekdays: Mapped[list[bool] | None] = mapped_column(JSON(none_as_null=True))


class ServiceException(Base):
    __tablename__ = "service_exceptions"
    __table_args__ = (CheckConstraint("exception_type IN (1, 2)"),)

    service_id: Mapped[str] = mapped_column(ForeignKey("service_calendars.id", ondelete="CASCADE"), primary_key=True)
    date: Mapped[calendar_date] = mapped_column(primary_key=True)
    exception_type: Mapped[int]


class Trip(Base):
    __tablename__ = "trips"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    public_id: Mapped[str] = mapped_column(String(180))
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[str] = mapped_column(ForeignKey("service_calendars.id"), index=True)
    headsign: Mapped[str | None] = mapped_column(String(255))
    direction: Mapped[int | None]
    shape_id: Mapped[str | None] = mapped_column(String(255))


class StopTime(Base):
    __tablename__ = "stop_times"

    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    stop_id: Mapped[str] = mapped_column(ForeignKey("stops.id"), index=True)
    arrival_seconds: Mapped[int | None]
    departure_seconds: Mapped[int | None]


class TripFrequency(Base):
    __tablename__ = "trip_frequencies"

    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), primary_key=True)
    start_seconds: Mapped[int] = mapped_column(primary_key=True)
    end_seconds: Mapped[int]
    headway_seconds: Mapped[int]
    exact_times: Mapped[bool]


class ShapePoint(Base):
    __tablename__ = "shape_points"

    shape_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    lat: Mapped[float]
    lon: Mapped[float]


class Vehicle(Base):
    __tablename__ = "vehicles"
    __table_args__ = (
        UniqueConstraint("agency_id", "public_id"),
        CheckConstraint("capacity > 0"),
        CheckConstraint("occupancy IS NULL OR occupancy >= 0"),
        CheckConstraint("lat IS NULL OR (lat >= -90 AND lat <= 90)"),
        CheckConstraint("lon IS NULL OR (lon >= -180 AND lon <= 180)"),
    )

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    public_id: Mapped[str | None] = mapped_column(String(180))
    agency_id: Mapped[str | None] = mapped_column(ForeignKey("agencies.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    capacity: Mapped[int]
    status: Mapped[str] = mapped_column(String(24), default="active")
    source: Mapped[str] = mapped_column(String(24), default="upload")
    lat: Mapped[float | None]
    lon: Mapped[float | None]
    occupancy: Mapped[int | None]
    delay_minutes: Mapped[int | None]
    position_at: Mapped[datetime | None]

    assignment: Mapped["VehicleAssignment | None"] = relationship(
        "VehicleAssignment", back_populates="vehicle", cascade="all, delete-orphan", uselist=False
    )


class VehicleAssignment(Base):
    __tablename__ = "vehicle_assignments"

    vehicle_id: Mapped[str] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"), index=True)
    assigned_at: Mapped[datetime] = mapped_column(default=utc_now)

    route: Mapped["Route"] = relationship(back_populates="assignments")
    vehicle: Mapped["Vehicle"] = relationship(back_populates="assignment")


class PassengerCount(Base):
    __tablename__ = "passenger_counts"
    __table_args__ = (CheckConstraint("boardings >= 0 AND alightings >= 0"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), index=True)
    stop_id: Mapped[str] = mapped_column(ForeignKey("stops.id"))
    observed_at: Mapped[datetime]
    boardings: Mapped[int]
    alightings: Mapped[int] = mapped_column(default=0)
    source: Mapped[str] = mapped_column(String(24), default="upload")


class Ridership(Base):
    __tablename__ = "ridership_history"
    __table_args__ = (
        UniqueConstraint("route_id", "observed_at"),
        Index("ix_ridership_observed_route", "observed_at", "route_id"),
        CheckConstraint("passengers >= 0"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"))
    observed_at: Mapped[datetime]
    passengers: Mapped[int]
    source: Mapped[str] = mapped_column(String(24), default="upload")


class DemandPrediction(Base):
    __tablename__ = "demand_predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"), index=True)
    forecast_at: Mapped[datetime]
    predicted: Mapped[float]
    model: Mapped[str] = mapped_column(String(100))


class OptimizationResult(Base):
    __tablename__ = "optimization_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
    parameters: Mapped[dict] = mapped_column(JSON)
    results: Mapped[dict] = mapped_column(JSON)


class Incident(Base):
    __tablename__ = "operational_incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    route_id: Mapped[str | None] = mapped_column(ForeignKey("routes.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24), default="open")
    opened_at: Mapped[datetime] = mapped_column(default=utc_now)
    source: Mapped[str] = mapped_column(String(24), default="upload")


class DataImport(Base):
    __tablename__ = "data_imports"
    __table_args__ = (UniqueConstraint("kind", "scope", "digest", "source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))
    filename: Mapped[str] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(24))
    source_url: Mapped[str | None] = mapped_column(Text)
    agency_id: Mapped[str | None] = mapped_column(ForeignKey("agencies.id"), index=True)
    scope: Mapped[str] = mapped_column(String(255), default="")
    digest: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    summary: Mapped[dict] = mapped_column(JSON)


class PopulationArea(Base):
    __tablename__ = "population_areas"
    __table_args__ = (
        CheckConstraint("lat >= -90 AND lat <= 90"),
        CheckConstraint("lon >= -180 AND lon <= 180"),
        CheckConstraint("population >= 0"),
    )

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    agency_id: Mapped[str | None] = mapped_column(ForeignKey("agencies.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    lat: Mapped[float]
    lon: Mapped[float]
    population: Mapped[int]
    area_km2: Mapped[float | None]
    source: Mapped[str] = mapped_column(String(24), default="upload")
