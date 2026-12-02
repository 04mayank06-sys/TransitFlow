import logging
from datetime import UTC, date
from pathlib import PurePath
from typing import Annotated, Literal
from urllib.error import URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from sqlalchemy import select

from ..ingestion import MAX_UPLOAD_BYTES, import_data
from ..models import DataImport
from ..reports import csv_report, pdf_report, report_data
from .insights import validate_dates
from .network import DB, Network, get_agency, save


logger = logging.getLogger(__name__)
router = APIRouter(tags=['Data and reports'])
MAX_FILE = MAX_UPLOAD_BYTES
PUBLIC_FEED_URL = 'https://duluthtransit.com/gtf/google_transit.zip'
PUBLIC_FEED_INFO = 'https://www.duluthtransit.com/home/doing-business/developer-resources/'


def import_json(record: DataImport) -> dict:
    return {**{key: getattr(record, key) for key in ('id', 'kind', 'filename', 'agency_id', 'source', 'source_url', 'summary')},
            'created_at': record.created_at.replace(tzinfo=UTC)}


@router.get('/data/imports')
def imports(db: DB, agency_id: str | None = None):
    query = select(DataImport).order_by(DataImport.id.desc()).limit(100)
    if agency_id:
        get_agency(db, agency_id)
        query = query.where(DataImport.agency_id == agency_id)
    return [import_json(record) for record in db.scalars(query)]


def ingest(db, kind, filename, content, **options):
    if len(content) > MAX_FILE:
        raise HTTPException(413, f'Maximum file size is {MAX_FILE // (1024 * 1024)} MB.')
    if not content:
        raise HTTPException(422, 'Upload a non-empty file.')
    try:
        record = import_data(db, kind, filename, content, **options)
        save(db)
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from error
    return import_json(record)


ImportKind = Literal['gtfs', 'ridership', 'vehicles', 'population', 'network']


@router.post('/data/import', status_code=201)
def upload(db: DB, kind: Annotated[ImportKind, Form()], file: Annotated[UploadFile, File()],
           agency_id: Annotated[str | None, Form(max_length=255)] = None):
    content = file.file.read(MAX_FILE + 1)
    filename = PurePath((file.filename or 'upload').replace('\\', '/')).name[:240]
    return ingest(db, kind, filename, content, agency_id=agency_id)


@router.post('/data/public-feed', status_code=201)
def public_feed(db: DB):
    query = Request(PUBLIC_FEED_URL, headers={'User-Agent': 'TransitFlow/1.0 (GTFS schedule importer)'})
    try:
        with urlopen(query, timeout=15) as response:
            content = response.read(MAX_FILE + 1)
    except (URLError, TimeoutError, OSError) as error:
        logger.warning('Duluth public GTFS download failed: %s', error)
        raise HTTPException(502, 'Could not reach the official Duluth feed. Try again or upload its GTFS ZIP from the agency site.') from error
    return ingest(db, 'gtfs', 'duluth-gtfs.zip', content, source='public_gtfs', source_url=PUBLIC_FEED_URL)


@router.get('/data/sources')
def sources():
    return {'public_gtfs': {'name': 'Duluth Transit Authority', 'url': PUBLIC_FEED_INFO, 'type': 'GTFS Schedule'},
            'gtfs_reference': 'https://gtfs.org/documentation/schedule/reference/', 'catalog': 'https://mobilitydatabase.org/'}


@router.get('/reports/export')
def export_report(db: DB, agency_id: Network = 'DEMO', date_from: date | None = None, date_to: date | None = None,
                  route_id: str | None = None, period: Literal['all', 'am', 'midday', 'pm', 'evening'] = 'all',
                  format: Literal['csv', 'pdf'] = 'csv'):
    validate_dates(date_from, date_to)
    data = report_data(db, agency_id, date_from, date_to, route_id, period)
    payload, media = (pdf_report(data), 'application/pdf') if format == 'pdf' else (csv_report(data), 'text/csv; charset=utf-8')
    filename = f"transitflow-report-{data['date_from']}-{data['date_to']}.{format}"
    return Response(payload, media_type=media, headers={'Content-Disposition': f'attachment; filename="{filename}"'})
