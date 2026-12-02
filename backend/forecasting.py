"""Forecast and summarize observed, agency-local hourly passenger boardings."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from math import cos, pi, sin, sqrt
from statistics import fmean, median

from sqlalchemy import extract, func, select

from .models import Ridership, Vehicle, VehicleAssignment


def source_label(sources):
    kinds = sorted({source for source in sources if source})
    if len(kinds) == 1:
        return kinds[0]
    return "mixed" if kinds else "unavailable"


def aggregate_observations(db, routes, date_from=None, date_to=None, recent_only=False):
    """Return complete hourly totals for the routes with readings in the interval."""
    route_ids = [route.id for route in routes]
    if not route_ids:
        return [], [], 0
    date_from = as_date(date_from)
    date_to = as_date(date_to)
    where = [Ridership.route_id.in_(route_ids)]
    if date_to:
        where.append(Ridership.observed_at < datetime.combine(date_to + timedelta(days=1), time()))
    if recent_only and date_from is None:
        last = db.scalar(select(func.max(Ridership.observed_at)).where(*where))
        if last is not None:
            date_from = last.date() - timedelta(days=399)
    if date_from:
        where.append(Ridership.observed_at >= datetime.combine(date_from, time()))

    active_ids = set(db.scalars(select(Ridership.route_id).where(*where).distinct()))
    if not active_ids:
        return [], [], len(route_ids)
    timestamp_totals = db.execute(
        select(Ridership.observed_at, func.sum(Ridership.passengers))
        .where(*where)
        .group_by(Ridership.observed_at)
        .having(func.count(func.distinct(Ridership.route_id)) == len(active_ids))
        .order_by(Ridership.observed_at)
    )
    sources = list(db.scalars(select(Ridership.source).where(*where).distinct()))
    return (
        [(timestamp, int(total)) for timestamp, total in timestamp_totals],
        sources,
        len(route_ids) - len(active_ids),
    )


def history(db, routes, date_from=None, date_to=None):
    rows, sources, missing = aggregate_observations(db, routes, date_from, date_to)
    return {
        "route_id": routes[0].id if len(routes) == 1 else None,
        "source": source_label(sources),
        "excluded_routes": missing,
        "points": [
            {"timestamp": stamp.isoformat(), "passengers": count} for stamp, count in rows
        ],
    }


def period_rates(db, routes, start_hour, end_hour, date_from=None, date_to=None, service_date=None):
    """Estimate hourly demand from matching observed hours within a bounded window."""
    route_ids = [route.id for route in routes]
    if not route_ids:
        return {}, [], None, None
    date_from = as_date(date_from)
    date_to = as_date(date_to)
    service_date = as_date(service_date)
    scope = [Ridership.route_id.in_(route_ids)]
    if service_date:
        if date_to and date_to >= service_date:
            raise ValueError("The demand history must end before the projected service date.")
        scope.append(Ridership.observed_at < datetime.combine(service_date, time()))
    if date_to is None:
        latest = db.scalar(select(func.max(Ridership.observed_at)).where(*scope))
        if latest is None:
            return {}, [], date_from, None
        date_to = latest.date()
    date_from = date_from or (date_to - timedelta(days=27))
    if service_date:
        date_from = max(date_from, date_to - timedelta(days=55))

    observed_hour = extract("hour", Ridership.observed_at)
    scope.extend([
        Ridership.observed_at >= datetime.combine(date_from, time()),
        Ridership.observed_at < datetime.combine(date_to + timedelta(days=1), time()),
        observed_hour >= start_hour,
        observed_hour < end_hour,
    ])
    if service_date:
        rates, sources = _project_period(db, scope, service_date, range(start_hour, end_hour))
        return rates, sources, date_from, date_to

    observations = db.execute(
        select(
            Ridership.route_id, Ridership.source, observed_hour,
            func.sum(Ridership.passengers), func.count(Ridership.id),
        )
        .where(*scope)
        .group_by(Ridership.route_id, Ridership.source, observed_hour)
    )
    totals = defaultdict(lambda: defaultdict(int))
    counts = defaultdict(lambda: defaultdict(int))
    sources = set()
    for route_id, source, hour, total, count in observations:
        totals[route_id][hour] += total
        counts[route_id][hour] += count
        if source:
            sources.add(source)

    rates = {}
    for route_id, by_hour in totals.items():
        sample_size = sum(counts[route_id].values())
        rates[route_id] = {
            "demand": sum(by_hour.values()) / sample_size,
            "observations": sample_size,
            "hourly_demand": tuple(
                (hour, total / counts[route_id][hour], counts[route_id][hour])
                for hour, total in sorted(by_hour.items())
            ),
        }
    return rates, sorted(sources), date_from, date_to


def _project_period(db, scope, service_date, hours):
    rows = db.execute(
        select(Ridership.route_id, Ridership.observed_at, Ridership.passengers, Ridership.source)
        .where(*scope)
        .order_by(Ridership.observed_at)
    )
    histories = defaultdict(list)
    provenance = defaultdict(set)
    for route_id, stamp, count, source in rows:
        histories[route_id].append((stamp, count))
        if source:
            provenance[route_id].add(source)
    stamps = [datetime.combine(service_date, time(hour)) for hour in hours]
    rates = {}
    selected_sources = set()
    for route_id, history_rows in histories.items():
        baseline = SeasonalMean(history_rows)
        profile = tuple(
            (stamp.hour, baseline.predict(stamp), 1)
            for stamp in stamps
            if baseline.has_service_observations(stamp)
        )
        if not profile:
            continue
        rates[route_id] = {
            "demand": fmean(count for _, count, _ in profile),
            "observations": len(history_rows),
            "hourly_demand": profile,
        }
        selected_sources.update(provenance[route_id])
    return rates, sorted(selected_sources)


def forecast(db, routes, horizon="24h"):
    if horizon not in {"24h", "7d"}:
        raise ValueError("Use the 24h or 7d forecast horizon.")
    rows, sources, missing = aggregate_observations(db, routes, recent_only=True)
    service_days = sorted({stamp.date() for stamp, _ in rows})
    result = {
        "route_id": routes[0].id if len(routes) == 1 else None,
        "source": source_label(sources),
        "status": "insufficient_data",
        "model": None,
        "baseline": "Seasonal hourly mean",
        "metrics": {"model": None, "baseline": None},
        "comparison": [],
        "forecast": [],
        "peak": None,
        "anomalies": [],
        "observations": len(rows),
        "excluded_routes": missing,
        "granularity": "hourly" if horizon == "24h" else "daily",
        "seat_supply_per_hour": None,
        "overcrowding": [],
    }
    if len(service_days) < 3 or len(rows) < 12:
        return result

    # Reserve whole trailing days. Neither fitting pass uses the held-out target values
    # before metrics are computed.
    holdout_days = max(1, min(28, len(service_days) // 5))
    holdout_start = service_days[-holdout_days]
    train = [(stamp, count) for stamp, count in rows if stamp.date() < holdout_start]
    test = [(stamp, count) for stamp, count in rows if stamp.date() >= holdout_start]
    baseline = SeasonalMean(train)
    baseline_test = [baseline.predict(stamp) for stamp, _ in test]
    actual = [count for _, count in test]
    result["metrics"]["baseline"] = accuracy(actual, baseline_test)

    model = None
    model_test = None
    if len(train) >= 80 and len(service_days) >= 14:
        model = fit_model(train)
        model_test = _predictions(model, [stamp for stamp, _ in test])
        result["metrics"]["model"] = accuracy(actual, model_test)
        result["model"] = "Gradient-boosted trees"
    use_model = (
        model_test is not None
        and result["metrics"]["model"]["rmse"] < result["metrics"]["baseline"]["rmse"]
    )
    chosen_test = model_test if use_model else baseline_test
    result.update(
        status="ready",
        selected_model=result["model"] if use_model else result["baseline"],
        training_end=train[-1][0].isoformat(),
        validation_start=test[0][0].isoformat(),
        validation_end=test[-1][0].isoformat(),
        validation_observations=len(test),
        comparison=[
            {
                "timestamp": stamp.isoformat(),
                "actual": count,
                "predicted": round(predicted, 1),
                "baseline": round(seasonal, 1),
                "model": round(model_test[index], 1) if model_test is not None else None,
            }
            for index, ((stamp, count), predicted, seasonal) in enumerate(
                zip(test, chosen_test, baseline_test, strict=True)
            )
        ][-168:],
        anomalies=_demand_anomalies(test, chosen_test),
    )

    all_baseline = SeasonalMean(rows)
    last = rows[-1][0]
    hours = 24 if horizon == "24h" else 7 * 24
    first = last.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    if horizon == "7d":
        first = datetime.combine(last.date() + timedelta(days=1), time())
    stamps = [first + timedelta(hours=offset) for offset in range(hours)]
    known_stamps = [stamp for stamp in stamps if all_baseline.has_service_observations(stamp)]
    values = (
        _predictions(fit_model(rows), known_stamps)
        if use_model and known_stamps
        else [all_baseline.predict(stamp) for stamp in known_stamps]
    )
    by_hour = dict(zip(known_stamps, values, strict=True))
    result["forecast"] = (
        [
            {"timestamp": stamp.isoformat(), "passengers": _round_passengers(by_hour.get(stamp))}
            for stamp in stamps
        ]
        if horizon == "24h"
        else _daily_forecast(stamps, by_hour)
    )
    if by_hour:
        peak_stamp, peak = max(by_hour.items(), key=lambda item: item[1])
        result["peak"] = {"timestamp": peak_stamp.isoformat(), "passengers": round(peak)}
    if len(routes) == 1:
        result.update(_forecast_crowding(db, routes[0], by_hour))
    return result


class SeasonalMean:
    """An hourly same-weekday mean with a recent day-type fallback."""

    def __init__(self, rows):
        self.by_weekday = defaultdict(list)
        self.by_day_type = defaultdict(list)
        self.by_hour = defaultdict(list)
        for stamp, count in rows:
            self.by_weekday[stamp.weekday(), stamp.hour].append(count)
            self.by_day_type[stamp.weekday() >= 5, stamp.hour].append(count)
            self.by_hour[stamp.hour].append(count)
        self.global_mean = fmean(count for _, count in rows)

    def has_service_observations(self, stamp):
        return (stamp.weekday() >= 5, stamp.hour) in self.by_day_type

    def predict(self, stamp):
        weekday = stamp.weekday()
        hour = stamp.hour
        if readings := self.by_weekday.get((weekday, hour)):
            return fmean(readings[-4:])
        if readings := self.by_day_type.get((weekday >= 5, hour)):
            return fmean(readings[-12:])
        if readings := self.by_hour.get(hour):
            return fmean(readings[-28:])
        return self.global_mean


def accuracy(actual, predicted):
    errors = [abs(a - p) for a, p in zip(actual, predicted, strict=True)]
    percentage_errors = [e / a for a, e in zip(actual, errors, strict=True) if a > 0]
    return {
        "mae": round(fmean(errors), 2),
        "rmse": round(sqrt(fmean(error**2 for error in errors)), 2),
        "mape": round(fmean(percentage_errors) * 100, 2) if percentage_errors else None,
        "mape_observations": len(percentage_errors),
    }


def fit_model(rows):
    from sklearn.ensemble import GradientBoostingRegressor

    origin = rows[0][0].date()
    yearly = (rows[-1][0].date() - origin).days >= 365
    design = [_features(stamp, origin, yearly) for stamp, _ in rows]
    model = GradientBoostingRegressor(
        n_estimators=45,
        max_depth=3,
        min_samples_leaf=4,
        loss="huber",
        random_state=7,
    )
    model.fit(design, [count for _, count in rows])
    return model, origin, yearly


def _features(stamp, origin, yearly):
    def cycle(value, period):
        phase = 2 * pi * value / period
        return sin(phase), cos(phase)

    features = [
        stamp.hour,
        stamp.weekday(),
        stamp.weekday() >= 5,
        *cycle(stamp.hour, 24),
        *cycle(stamp.weekday(), 7),
        (stamp.date() - origin).days,
    ]
    if yearly:
        features.extend(cycle(stamp.timetuple().tm_yday, 365.25))
    return features


def _predictions(fitted, stamps):
    model, origin, yearly = fitted
    values = model.predict([_features(stamp, origin, yearly) for stamp in stamps])
    return [max(0.0, float(value)) for value in values]


def _demand_anomalies(test, predictions):
    residuals = [count - prediction for (_, count), prediction in zip(test, predictions, strict=True)]
    center = median(residuals)
    mad = median(abs(error - center) for error in residuals)
    threshold = max(10, 3.5 * 1.4826 * mad)
    candidates = [
        {
            "timestamp": stamp.isoformat(),
            "actual": count,
            "predicted": round(predicted, 1),
            "difference": round(error, 1),
        }
        for (stamp, count), predicted, error in zip(test, predictions, residuals, strict=True)
        if abs(error - center) > threshold
    ]
    return sorted(candidates, key=lambda row: abs(row["difference"]), reverse=True)[:10]


def _forecast_crowding(db, route, by_hour):
    if route.status != "active" or not route.round_trip_minutes:
        return {}
    assigned_capacity = db.scalar(
        select(func.sum(Vehicle.capacity))
        .join(VehicleAssignment, Vehicle.id == VehicleAssignment.vehicle_id)
        .where(VehicleAssignment.route_id == route.id, Vehicle.status == "active")
    )
    if not assigned_capacity:
        return {}
    supply = 60 * assigned_capacity / route.round_trip_minutes
    return {
        "seat_supply_per_hour": round(supply, 2),
        "overcrowding": [
            {
                "timestamp": stamp.isoformat(),
                "passengers": round(count),
                "load_pct": round(100 * count / supply, 1),
                "unserved_per_hour": round(count - supply, 1),
            }
            for stamp, count in by_hour.items()
            if count > supply
        ],
        "crowding_method": "Forecast boardings compared with hourly capacity at a representative loading point",
    }


def _daily_forecast(stamps, by_hour):
    totals = defaultdict(list)
    for stamp in stamps:
        totals.setdefault(stamp.date(), [])
        if stamp in by_hour:
            totals[stamp.date()].append(by_hour[stamp])
    return [
        {
            "timestamp": day.isoformat(),
            "passengers": round(sum(values)) if values else None,
            "hours_estimated": len(values),
        }
        for day, values in totals.items()
    ]


def _round_passengers(value):
    return round(value) if value is not None else None


def as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return date.fromisoformat(value)
    return value
