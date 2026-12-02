from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
NewIdentifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64,
                                                   pattern=r"^[A-Za-z0-9_.-]+$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
RouteStatus = Literal['active', 'paused', 'disrupted']
VehicleStatus = Literal['active', 'inactive', 'maintenance']


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)


class RouteInput(Input):
    name: Name
    agency_id: Identifier = 'DEMO'
    start_name: Text = ''
    end_name: Text = ''
    public_id: Identifier | None = None
    distance_km: float = Field(default=0, ge=0, le=1000)
    round_trip_minutes: float | None = Field(default=None, gt=0, le=2880)
    status: RouteStatus = 'active'
    color: Color = '#167D72'
    stop_ids: list[Identifier] | None = Field(default=None, max_length=500)


class RouteCreate(RouteInput):
    id: NewIdentifier


class VehicleInput(Input):
    name: Name
    capacity: int = Field(gt=0, le=400)
    status: VehicleStatus = 'active'
    agency_id: Identifier = 'DEMO'
    route_id: Identifier | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    occupancy: int | None = Field(default=None, ge=0, le=800)
    delay_minutes: int | None = Field(default=None, ge=-180, le=1440)
    position_at: datetime | None = None

    @model_validator(mode='after')
    def require_coordinate_pair(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError('Provide both latitude and longitude.')
        return self


class VehicleCreate(VehicleInput):
    id: NewIdentifier


class ServiceWindow(Input):
    start_hour: int = Field(default=7, ge=0, le=23)
    end_hour: int = Field(default=10, ge=1, le=24)
    date_from: date | None = None
    date_to: date | None = None
    service_date: date | None = None

    @model_validator(mode='after')
    def validate_range(self):
        if self.end_hour <= self.start_hour:
            raise ValueError('End hour must be after start hour.')
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError('Start date must be on or before end date.')
        return self


class OptimizationInput(ServiceWindow):
    agency_id: Identifier = 'DEMO'
    route_ids: list[Identifier] | None = Field(default=None, min_length=1, max_length=150)
    fleet_size: int | None = Field(default=None, ge=0, le=500)
    save: bool = True


class ScenarioInput(ServiceWindow):
    route_id: Identifier
    bus_delta: int = Field(ge=-100, le=100)


class AssistantQuestion(Input):
    question: Annotated[str, StringConstraints(min_length=3, max_length=500)]
    agency_id: Identifier = 'DEMO'
