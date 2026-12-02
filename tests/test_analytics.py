from datetime import datetime, timedelta
from itertools import product
import unittest

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend import forecasting, geospatial, optimization
from backend.db import init_db, make_engine
from backend.models import Route
from backend.seed import seed_demo


def sample_route(route_id, demand, cycle, cost, agency_id):
    return optimization.RouteInput(route_id, route_id, demand, 24, cycle, 52, 2, cost, agency_id)


class FleetSolverTests(unittest.TestCase):
    def test_solver_matches_exhaustive_integer_minimum(self):
        routes = [
            sample_route("a", 170, 110, 600, "first"),
            sample_route("b", 40, 75, 700, "first"),
            sample_route("c", 87, 90, 450, "second"),
        ]
        caps = {"first": 5, "second": 4}
        for budget in range(3, 10):
            with self.subTest(budget=budget):
                result = optimization.allocate_fleet(routes, budget, caps)
                feasible = (
                    choices
                    for choices in product(range(1, budget + 1), repeat=len(routes))
                    if sum(choices) <= budget and sum(choices[:2]) <= 5 and choices[2] <= 4
                )

                def objective(choices):
                    return sum(
                        route.objective(count)
                        for route, count in zip(routes, choices, strict=True)
                    )

                self.assertAlmostEqual(objective(result), min(map(objective, feasible)))

    def test_measures_distinguish_capacity_pressure_and_utilization(self):
        route = sample_route("a", 180, 120, 500, "first")
        metrics = optimization.route_metrics(route, 3)
        self.assertEqual(metrics["headway_minutes"], 40)
        self.assertEqual(metrics["wait_minutes"], 20)
        self.assertGreater(metrics["occupancy_pct"], 100)
        self.assertEqual(metrics["utilization_pct"], 100)
        self.assertEqual(metrics["unserved_per_hour"], 102)
        self.assertEqual(metrics["cost_per_hour"], 1_500)
        self.assertIsNone(optimization.route_metrics(route, 0)["wait_minutes"])

    def test_peak_crowding_survives_a_lower_period_mean(self):
        route = optimization.RouteInput(
            "a", "a", 90, 2, 120, 50, 4, 10,
            hourly_demand=((7, 40, 1), (8, 140, 1)),
        )
        metrics = optimization.route_metrics(route, 4)
        self.assertEqual(metrics["occupancy_pct"], 90)
        self.assertEqual(metrics["peak_occupancy_pct"], 140)
        self.assertEqual(metrics["unserved_per_hour"], 20)
        self.assertTrue(metrics["overcrowded"])


class SeedAnalyticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = make_engine("sqlite:///:memory:")
        init_db(cls.engine)
        with Session(cls.engine) as session:
            seed_demo(session)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        self.session = Session(self.engine)
        self.routes = list(self.session.scalars(
            select(Route).options(selectinload(Route.route_stops)).order_by(Route.id)
        ))

    def tearDown(self):
        self.session.close()

    def test_peak_allocation_and_route_scenario(self):
        plan = optimization.optimize(self.session, self.routes)
        self.assertEqual(plan["status"], "optimal")
        self.assertEqual(plan["currency"], "INR")
        self.assertEqual(plan["source"], "demo")
        current, proposed = (plan["summary"][key] for key in ("current", "recommended"))
        self.assertLessEqual(proposed["vehicles"], current["vehicles"])
        self.assertLess(proposed["wait_minutes"], current["wait_minutes"])
        self.assertTrue(plan["underutilized_routes"])

        simulated = optimization.scenario(self.session, self.routes, "R01", 2)
        route = next(item for item in simulated["routes"] if item["route_id"] == "R01")
        self.assertEqual(route["recommended"]["vehicles"], route["current"]["vehicles"] + 2)
        self.assertLess(route["recommended"]["wait_minutes"], route["current"]["wait_minutes"])
        self.assertTrue(simulated["warnings"])
        with self.assertRaises(ValueError):
            optimization.scenario(self.session, self.routes, "R01", -100)

    def test_chronological_forecast_and_actual_evaluation(self):
        result = forecasting.forecast(self.session, [self.routes[0]])
        self.assertEqual(result["source"], "demo")
        self.assertEqual(result["status"], "ready")
        self.assertIsNotNone(result["metrics"]["model"])
        self.assertIsNotNone(result["metrics"]["baseline"])
        self.assertEqual(len(result["forecast"]), 24)
        self.assertLess(result["training_end"], result["validation_start"])
        self.assertLess(result["validation_end"], result["forecast"][0]["timestamp"])
        self.assertIsNotNone(result["seat_supply_per_hour"])
        self.assertTrue(all(row["actual"] >= 0 for row in result["comparison"]))
        self.assertGreater(datetime.fromisoformat(result["peak"]["timestamp"]), datetime.fromisoformat(
            result["validation_end"]
        ))
        week = forecasting.forecast(self.session, [self.routes[0]], horizon="7d")
        self.assertEqual(len(week["forecast"]), 7)
        self.assertEqual(week["granularity"], "daily")

    def test_allocation_can_project_service_date_without_future_observations(self):
        observed = optimization.optimize(self.session, self.routes)
        date_to = datetime.fromisoformat(observed["period"]["date_to"]).date()
        service_date = date_to - timedelta(days=1)
        forecast_plan = optimization.optimize(self.session, self.routes, service_date=service_date)
        self.assertEqual(forecast_plan["status"], "optimal")
        self.assertEqual(forecast_plan["period"]["service_date"], service_date.isoformat())
        self.assertLess(forecast_plan["period"]["date_to"], service_date.isoformat())
        self.assertIn("Projected", forecast_plan["demand_method"])
        self.assertNotEqual(observed["routes"][0]["demand_per_hour"], forecast_plan["routes"][0]["demand_per_hour"])
        with self.assertRaisesRegex(ValueError, "before the projected service date"):
            optimization.optimize(self.session, self.routes, date_to=service_date, service_date=service_date)

    def test_geography_and_shorter_network_path(self):
        geometry = geospatial.routes(self.session, self.routes)
        self.assertEqual(sum(
            item["geometry"]["type"] == "LineString" for item in geometry["features"]
        ), len(self.routes))
        self.assertTrue(geospatial.hotspots(self.session, self.routes)["features"])
        access = geospatial.accessibility(self.session, self.routes, walking_m=700)
        self.assertEqual(access["status"], "ready")
        self.assertGreater(access["summary"]["underserved_population"], 0)
        self.assertEqual(access["summary"]["population"], (
            access["summary"]["accessible_population"] + access["summary"]["underserved_population"]
        ))
        alternatives = optimization.path_alternatives(self.session, self.routes, "R01")
        self.assertEqual(alternatives["status"], "shorter_path_found")
        self.assertGreater(alternatives["savings_km"], 0)
        self.assertTrue(alternatives["omitted_stops"])
