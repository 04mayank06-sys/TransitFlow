"""Discrete vehicle allocation, schedule estimates, and route path comparison."""

from dataclasses import dataclass
from heapq import heappop, heappush
from math import inf

import networkx as nx
from sqlalchemy import select

from .forecasting import as_date, period_rates, source_label
from .geospatial import distance_m, ordered_stops
from .models import Vehicle, VehicleAssignment

UNSERVED_PENALTY_MINUTES = 60
COST_WEIGHT = 0.1


@dataclass(frozen=True)
class RouteInput:
    route_id: str
    name: str
    demand: float
    observations: int
    cycle_minutes: float
    capacity: int
    current_vehicles: int
    cost_per_hour: float
    agency_id: str = ""
    hourly_demand: tuple[tuple[int, float, int], ...] = ()

    def hourly_capacity(self, vehicles):
        return 60 * self.capacity * vehicles / self.cycle_minutes

    @property
    def peak_hour(self):
        return max(self.hourly_demand, key=lambda hour: hour[1]) if self.hourly_demand else None

    @property
    def peak_demand(self):
        peak = self.peak_hour
        return peak[1] if peak else self.demand

    def unserved(self, vehicles):
        capacity = self.hourly_capacity(vehicles)
        if not self.hourly_demand:
            return max(0, self.demand - capacity)
        return sum(
            max(0, demand - capacity) * count for _, demand, count in self.hourly_demand
        ) / sum(count for _, _, count in self.hourly_demand)

    def objective(self, vehicles):
        wait_cost = self.demand * self.cycle_minutes / (2 * vehicles)
        unserved_cost = self.unserved(vehicles)
        return wait_cost + unserved_cost * UNSERVED_PENALTY_MINUTES + (
            self.cost_per_hour * vehicles * COST_WEIGHT
        )


def optimize(
    db, routes, start_hour=7, end_hour=10, date_from=None, date_to=None, fleet_size=None, service_date=None
):
    inputs, result, reserves = _inputs(db, routes, start_hour, end_hour, date_from, date_to, service_date)
    if not inputs:
        return result
    assigned = sum(item.current_vehicles for item in inputs)
    available = assigned + sum(reserves.values())
    budget = assigned if fleet_size is None else fleet_size
    result.update(fleet_budget=budget, fleet_available=available)
    if budget < len(inputs) or budget > available:
        result["status"] = "infeasible"
        result["warnings"].append(
            f"The eligible routes need at least {len(inputs)} buses. "
            f"The selected fleet can supply at most {available} active buses."
        )
        return _result_metrics(result, inputs, [item.current_vehicles for item in inputs])

    agency_caps = {}
    for item in inputs:
        agency_caps[item.agency_id] = agency_caps.get(item.agency_id, 0) + item.current_vehicles
    if fleet_size is not None:
        for agency_id, reserve in reserves.items():
            agency_caps[agency_id] = agency_caps.get(agency_id, 0) + reserve
    allocations = allocate_fleet(inputs, budget, agency_caps)
    if allocations is None:
        result["status"] = "infeasible"
        result["warnings"].append(
            "Each agency needs enough active vehicles to keep one bus on every modeled route."
        )
        return _result_metrics(result, inputs, [item.current_vehicles for item in inputs])
    result["status"] = "optimal"
    return _result_metrics(result, inputs, allocations)


def allocate_fleet(inputs, budget, agency_caps=None):
    """Optimize a separable convex objective over integer route allocations.

    A heap visits the highest positive marginal improvement at each available bus.
    Each route's marginal improvements decrease as it receives buses, so this is
    exact with a shared fleet budget, optional per-agency fleet limits, and
    the minimum one-bus floor.
    """
    if budget < len(inputs):
        return None
    allocations = [1] * len(inputs)
    marginals = []
    agency_totals = {}
    for item in inputs:
        agency_totals[item.agency_id] = agency_totals.get(item.agency_id, 0) + 1
    if agency_caps is None:
        agency_caps = dict.fromkeys(agency_totals, budget)
    if any(count > agency_caps.get(agency_id, 0) for agency_id, count in agency_totals.items()):
        return None

    def enqueue(index):
        item = inputs[index]
        vehicles = allocations[index]
        improvement = item.objective(vehicles) - item.objective(vehicles + 1)
        # On a tie, preserve the current assignment and break remaining ties by route order.
        distance_to_current = vehicles + 1 - item.current_vehicles
        heappush(marginals, (-improvement, distance_to_current, index))

    for index in range(len(inputs)):
        enqueue(index)
    available = budget - len(inputs)
    while available and marginals:
        improvement, _, index = heappop(marginals)
        if improvement >= -1e-9:
            break
        agency_id = inputs[index].agency_id
        if agency_totals[agency_id] == agency_caps[agency_id]:
            continue
        allocations[index] += 1
        agency_totals[agency_id] += 1
        available -= 1
        enqueue(index)
    return allocations


def scenario(
    db, routes, route_id, bus_delta, start_hour=7, end_hour=10, date_from=None, date_to=None, service_date=None
):
    if not any(route.id == route_id for route in routes):
        raise ValueError("The requested route is outside the selected network.")
    inputs, result, reserves = _inputs(db, routes, start_hour, end_hour, date_from, date_to, service_date)
    result.update(kind="scenario", route_id=route_id, bus_delta=bus_delta)
    if not inputs:
        return result
    if not any(item.route_id == route_id for item in inputs):
        result["warnings"].append("The selected route has no usable demand or cycle-time evidence.")
        return result
    allocations = [
        item.current_vehicles + (bus_delta if item.route_id == route_id else 0)
        for item in inputs
    ]
    if any(vehicles < 0 for vehicles in allocations):
        raise ValueError("The scenario cannot remove more buses than the route currently has.")
    if not all(allocations):
        result["warnings"].append("A route with zero buses has no modeled service in this period.")
    agency_id = next(item.agency_id for item in inputs if item.route_id == route_id)
    reserve = reserves.get(agency_id, 0)
    if bus_delta > reserve:
        result["warnings"].append(
            f"This scenario needs {bus_delta - reserve} additional buses beyond the "
            "active unassigned fleet."
        )
    result["status"] = "simulated"
    result["fleet_available"] = sum(item.current_vehicles for item in inputs) + sum(reserves.values())
    return _result_metrics(result, inputs, allocations)


def _inputs(db, routes, start_hour, end_hour, date_from, date_to, service_date):
    if not 0 <= start_hour < end_hour <= 24:
        raise ValueError("The service period needs an end hour later than its start hour.")
    route_ids = [route.id for route in routes]
    service_date = as_date(service_date)
    rates, sources, first_date, last_date = period_rates(
        db, routes, start_hour, end_hour, date_from, date_to, service_date
    )
    result = {
        "status": "insufficient_data",
        "kind": "allocation",
        "estimated": True,
        "source": source_label(sources),
        "period": {
            "start_hour": start_hour,
            "end_hour": end_hour,
            "date_from": first_date.isoformat() if first_date else None,
            "date_to": last_date.isoformat() if last_date else None,
            "service_date": service_date.isoformat() if service_date else None,
        },
        "method": "Convex integer allocation of active buses",
        "demand_method": (
            "Projected service-date boardings from the recent seasonal hourly baseline"
            if service_date else "Hourly boarding averages from the selected observation window"
        ),
        "summary": {},
        "routes": [],
        "warnings": [],
        "currency": None,
        "assumptions": [
            "Regular dispatch and random arrivals imply an expected wait of half the headway.",
            "Average wait covers routes with regular service. The unserved measure captures excess demand.",
            "Route boardings approximate demand at one representative loading point. "
            "Occupancy estimates reflect this proxy.",
            "Capacity shortfalls are calculated hour by hour before averaging across the service period.",
            "Capacity uses the smallest participating active bus to allow fleet interchange.",
            "An unserved boarding adds 60 passenger-minutes to the solver objective. "
            f"A unit of operating cost adds {COST_WEIGHT:g} passenger-minutes.",
            "Cost is an hourly operating estimate in the configured network's cost units.",
        ],
    }
    if not route_ids or not rates:
        result["warnings"].append("Import hourly passenger counts to estimate fleet allocation.")
        return [], result, {}
    eligible = [
        route
        for route in routes
        if route.status == "active" and (route.round_trip_minutes or 0) > 0 and route.id in rates
    ]
    eligible_ids = {route.id for route in eligible}
    result["omitted_routes"] = [route.id for route in routes if route.id not in eligible_ids]
    if result["omitted_routes"]:
        result["warnings"].append(
            "Only active routes with both a cycle time and matching hourly boardings were modeled. "
            "Vehicles assigned to other routes stay on those routes."
        )
    if service_date and any(len(rates[route.id]["hourly_demand"]) < end_hour - start_hour for route in eligible):
        result["warnings"].append("Some routes have no comparable seasonal observations for every requested hour.")
    if not eligible:
        return [], result, {}

    agency_ids = {route.agency_id for route in eligible}
    currencies = {route.agency.currency for route in eligible}
    if len(currencies) > 1:
        result["status"] = "infeasible"
        result["warnings"].append("Select routes using a common currency to compare operating costs.")
        return [], result, {}
    result["currency"] = next(iter(currencies))
    assignments = db.execute(
        select(VehicleAssignment.route_id, Vehicle.capacity)
        .join(Vehicle, Vehicle.id == VehicleAssignment.vehicle_id)
        .where(VehicleAssignment.route_id.in_(eligible_ids), Vehicle.status == "active", Vehicle.capacity > 0)
    )
    assigned = {}
    for route_id, capacity in assignments:
        assigned.setdefault(route_id, []).append(capacity)
    spare_capacities = {}
    for agency_id, capacity in db.execute(
        select(Vehicle.agency_id, Vehicle.capacity)
        .outerjoin(VehicleAssignment, VehicleAssignment.vehicle_id == Vehicle.id)
        .where(
            Vehicle.agency_id.in_(agency_ids),
            Vehicle.status == "active",
            Vehicle.capacity > 0,
            VehicleAssignment.vehicle_id.is_(None),
        )
    ):
        spare_capacities.setdefault(agency_id, []).append(capacity)
    fleet_capacities = {agency_id: values.copy() for agency_id, values in spare_capacities.items()}
    for route in eligible:
        fleet_capacities.setdefault(route.agency_id, []).extend(assigned.get(route.id, []))

    agencies_without_capacity = {
        agency_id for agency_id, capacities in fleet_capacities.items() if not capacities
    }
    if agencies_without_capacity:
        result["warnings"].append(
            "Routes in agencies without active buses with known capacities were omitted."
        )
        result["omitted_routes"].extend(
            route.id for route in eligible if route.agency_id in agencies_without_capacity
        )
    inputs = [
        RouteInput(
            route.id,
            route.name,
            rates[route.id]["demand"],
            rates[route.id]["observations"],
            float(route.round_trip_minutes),
            min(fleet_capacities[route.agency_id]),
            len(assigned.get(route.id, [])),
            float(route.operating_cost_hour),
            route.agency_id,
            rates[route.id]["hourly_demand"],
        )
        for route in sorted(eligible, key=lambda item: item.id)
        if route.agency_id not in agencies_without_capacity
    ]
    return inputs, result, {agency_id: len(values) for agency_id, values in spare_capacities.items()}


def route_metrics(item, vehicles):
    if vehicles < 0:
        raise ValueError("Vehicle count must be nonnegative.")
    capacity = item.hourly_capacity(vehicles)
    headway = item.cycle_minutes / vehicles if vehicles else None
    unserved = item.unserved(vehicles)
    served = max(0, item.demand - unserved)
    return {
        "vehicles": vehicles,
        "headway_minutes": round(headway, 2) if headway is not None else None,
        "wait_minutes": round(headway / 2, 2) if headway is not None else None,
        "occupancy_pct": round(100 * item.demand / capacity, 2) if capacity else None,
        "peak_occupancy_pct": round(100 * item.peak_demand / capacity, 2) if capacity else None,
        "utilization_pct": round(100 * served / capacity, 2) if capacity else None,
        "cost_per_hour": round(vehicles * item.cost_per_hour, 2),
        "served_per_hour": round(served, 2),
        "unserved_per_hour": round(unserved, 2),
        "seat_supply_per_hour": round(capacity, 2),
        "overcrowded": item.peak_demand > capacity,
        "underutilized": bool(capacity and item.demand / capacity < 0.4),
    }


def _result_metrics(result, inputs, allocations):
    result["routes"] = [
        {
            "route_id": item.route_id,
            "route_name": item.name,
            "demand_per_hour": round(item.demand, 2),
            "peak_demand_per_hour": round(item.peak_demand, 2),
            "peak_hour": item.peak_hour[0] if item.peak_hour else None,
            "observations": item.observations,
            "capacity": item.capacity,
            "cycle_minutes": item.cycle_minutes,
            "current": route_metrics(item, item.current_vehicles),
            "recommended": route_metrics(item, allocation),
        }
        for item, allocation in zip(inputs, allocations, strict=True)
    ]
    current = _summary(inputs, [item.current_vehicles for item in inputs])
    recommended = _summary(inputs, allocations)
    span = result["period"]["end_hour"] - result["period"]["start_hour"]
    for values in (current, recommended):
        values["cost_for_period"] = round(values["cost_per_hour"] * span, 2)
    result["summary"] = {"current": current, "recommended": recommended}
    result["crowding_risk_routes"] = [
        row["route_id"] for row in result["routes"] if row["current"]["overcrowded"]
    ]
    result["underutilized_routes"] = [
        row["route_id"] for row in result["routes"] if row["current"]["underutilized"]
    ]
    return result


def _summary(inputs, allocations):
    total_demand = sum(item.demand for item in inputs)
    service_demand = sum(item.demand for item, count in zip(inputs, allocations, strict=True) if count)
    supply = sum(item.hourly_capacity(count) for item, count in zip(inputs, allocations, strict=True))
    unserved = sum(
        item.unserved(count)
        for item, count in zip(inputs, allocations, strict=True)
    )
    served = max(0, total_demand - unserved)
    weighted_wait = sum(
        item.demand * item.cycle_minutes / (2 * count)
        for item, count in zip(inputs, allocations, strict=True)
        if count
    )
    return {
        "vehicles": sum(allocations),
        "wait_minutes": round(weighted_wait / service_demand, 2) if service_demand else None,
        "demand_per_hour": round(total_demand, 2),
        "occupancy_pct": round(100 * total_demand / supply, 2) if supply else None,
        "utilization_pct": round(100 * served / supply, 2) if supply else None,
        "cost_per_hour": round(sum(
            item.cost_per_hour * count for item, count in zip(inputs, allocations, strict=True)
        ), 2),
        "served_per_hour": round(served, 2),
        "unserved_per_hour": round(unserved, 2),
        "seat_supply_per_hour": round(supply, 2),
        "overcrowded_routes": sum(
            item.peak_demand > item.hourly_capacity(count)
            for item, count in zip(inputs, allocations, strict=True)
        ),
    }


def path_alternatives(db, routes, route_id):
    route = next((item for item in routes if item.id == route_id), None)
    if route is None:
        raise ValueError("The requested route is outside the selected network.")
    original = ordered_stops(route)
    result = {
        "route_id": route_id,
        "status": "insufficient_data",
        "current_stops": [_stop_summary(stop) for stop in original],
        "current_coordinates": [[stop.lon, stop.lat] for stop in original],
        "current_distance_km": None,
        "alternative_distance_km": None,
        "savings_km": None,
        "alternative_stops": [],
        "alternative_coordinates": [],
        "omitted_stops": [],
        "estimated": True,
        "method": "Shortest path over consecutive stops in existing route patterns",
        "warnings": [],
        "reason": "At least two mapped stops are needed to evaluate a route path.",
    }
    if len(original) < 2:
        return result
    graph = nx.DiGraph()
    stops = {}
    for network_route in routes:
        if network_route.id != route_id and network_route.status != "active":
            continue
        ordered = ordered_stops(network_route)
        for stop in ordered:
            stops[stop.id] = stop
            graph.add_node(stop.id)
        for first, second in zip(ordered, ordered[1:]):
            distance = distance_m(first.lat, first.lon, second.lat, second.lon) / 1000
            if distance < graph.get_edge_data(first.id, second.id, {}).get("distance", inf):
                graph.add_edge(first.id, second.id, distance=distance)

    original_ids = [stop.id for stop in original]
    length = nx.path_weight(graph, original_ids, weight="distance")
    result["current_distance_km"] = round(length, 3)
    result["status"] = "no_shorter_path"
    result["reason"] = "No shorter path was found through the existing route patterns."
    # Routes beginning and ending at the same stop are loops. A zero-length graph
    # path would remove all of their service.
    if original_ids[0] == original_ids[-1]:
        result["status"] = "loop"
        result["reason"] = "This route is a loop. Its service cannot be evaluated as a terminal shortcut."
        return result

    shortest = nx.shortest_path(graph, original_ids[0], original_ids[-1], weight="distance")
    shortest_length = nx.path_weight(graph, shortest, weight="distance")
    if length - shortest_length < 0.005:
        return result
    included = set(shortest)
    result.update(
        status="shorter_path_found",
        alternative_distance_km=round(shortest_length, 3),
        savings_km=round(length - shortest_length, 3),
        alternative_stops=[_stop_summary(stops[stop_id]) for stop_id in shortest],
        alternative_coordinates=[[stops[stop_id].lon, stops[stop_id].lat] for stop_id in shortest],
        omitted_stops=[_stop_summary(stop) for stop in original if stop.id not in included],
        reason=None,
        warnings=[
            "Distances use straight segments between stops. Review road suitability and service at bypassed stops."
        ],
    )
    return result


def _stop_summary(stop):
    return {"stop_id": stop.id, "name": stop.name, "lat": stop.lat, "lon": stop.lon}
