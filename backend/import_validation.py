"""Validation for public timetable files and locally supplied data."""

import csv
import hashlib
import math
import re
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def csv_rows(stream, required, label, limit):
    reader = csv.DictReader(stream, strict=True)
    try:
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields):
            raise ValueError(f"{label} has duplicate column names.")
        missing = set(required).difference(fields)
        if missing:
            raise ValueError(f"{label} is missing {', '.join(sorted(missing))}.")
        for index, row in enumerate(reader, start=1):
            if index > limit:
                raise ValueError(f"{label} exceeds the {limit:,}-row local upload limit.")
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{label} line {reader.line_num} has an unexpected number of fields.")
            yield {field: value.strip() for field, value in row.items()}, f"{label} line {reader.line_num}"
    except (csv.Error, UnicodeError) as exc:
        raise ValueError(f"{label} contains invalid UTF-8 CSV.") from exc


def string(value, field, *, required=False, limit=255):
    if value is None or value == "":
        if required:
            raise ValueError(f"{field} is required.")
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text.")
    cleaned = value.strip()
    if not cleaned:
        if required:
            raise ValueError(f"{field} is required.")
        return None
    if len(cleaned) > limit or any(ord(character) < 32 for character in cleaned):
        raise ValueError(f"{field} must contain at most {limit} characters and no control characters.")
    return cleaned


def identifier(value, field, *, required=True):
    return string(value, field, required=required, limit=180)


def integer(value, field, minimum=0, maximum=2_147_483_647, *, required=True):
    if value is None or value == "":
        if required:
            raise ValueError(f"{field} is required.")
        return None
    if isinstance(value, bool) or not re.fullmatch(r"-?[0-9]{1,12}", str(value)):
        raise ValueError(f"{field} must be an integer.")
    result = int(value)
    if not minimum <= result <= maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}.")
    return result


def number(value, field, minimum, maximum, *, required=True):
    if value is None or value == "":
        if required:
            raise ValueError(f"{field} is required.")
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be numeric.")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be numeric.") from exc
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}.")
    return result


def point(latitude, longitude, label, *, required=True):
    lat = number(latitude, f"{label} latitude", -90, 90, required=required)
    lon = number(longitude, f"{label} longitude", -180, 180, required=required)
    if (lat is None) != (lon is None):
        raise ValueError(f"{label} must provide both latitude and longitude.")
    return lat, lon


def web_url(value, field, *, required=False):
    url = string(value, field, required=required, limit=2000)
    if url:
        try:
            parsed = urlsplit(url)
            if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username:
                raise ValueError
        except ValueError as exc:
            raise ValueError(f"{field} must be an HTTP or HTTPS URL.") from exc
    return url


def zone(value, field):
    name = string(value, field, required=True, limit=80)
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"{field} must be an IANA time zone such as Asia/Kolkata.") from exc


def timestamp(value, field, *, required=False):
    value = string(value, field, required=required, limit=50)
    if value is None:
        return None
    if not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
        raise ValueError(f"{field} must be an ISO date and time.")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date and time.") from exc


def internal_id(scope, category, public_id):
    digest = hashlib.sha256(f"{scope}\0{category}\0{public_id}".encode()).hexdigest()[:24]
    return f"{category}-{digest}"


def unique_add(collection, key, value, label):
    if key in collection:
        raise ValueError(f"{label} is duplicated.")
    collection[key] = value
