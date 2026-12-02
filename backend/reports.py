import csv
from datetime import date, datetime, time, timedelta
from io import BytesIO, StringIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from .models import Ridership
from .operations import PERIODS, occupancy
from .routers.insights import latest_runs
from .routers.network import get_agency, get_vehicles, select_routes, vehicle_json


def report_data(db: Session, agency_id: str, date_from: date | None, date_to: date | None,
                route_id: str | None, period: str) -> dict:
    agency = get_agency(db, agency_id)
    routes = select_routes(db, agency_id, [route_id] if route_id else None)
    route_ids = [route.id for route in routes]
    latest = db.scalar(select(func.max(Ridership.observed_at)).where(Ridership.route_id.in_(route_ids)))
    last = date_to or (latest.date() if latest else None) or date_from or date.today()
    first = date_from or last - timedelta(days=6)
    if first > last:
        last = first
    query = select(Ridership.route_id, func.sum(Ridership.passengers)).where(
        Ridership.route_id.in_(route_ids), Ridership.observed_at >= datetime.combine(first, time.min),
        Ridership.observed_at <= datetime.combine(last, time.max),
    ).group_by(Ridership.route_id)
    start_hour, end_hour = PERIODS[period]
    if period != 'all':
        query = query.where(extract('hour', Ridership.observed_at) >= start_hour,
                            extract('hour', Ridership.observed_at) < end_hour)
    ridership = dict(db.execute(query).all())
    available = [vehicle_json(v) for v in get_vehicles(db, agency_id)]
    runs = latest_runs(db, agency_id, limit=1)
    optimized = {row['route_id']: row for row in runs[0].results.get('routes', [])} if runs else {}
    rows = []
    for route in routes:
        fleet = [v for v in available if v['route_id'] == route.id]
        active = [v for v in fleet if v['status'] == 'active']
        model_row = optimized.get(route.id, {})
        rows.append({'route_id': route.public_id or route.id, 'route_name': route.name, 'status': route.status,
                     'boardings': ridership.get(route.id), 'assigned_vehicles': len(fleet), 'active_vehicles': len(active),
                     'utilization_pct': round(100 * len(active) / len(fleet), 1) if fleet else None,
                     'occupancy_pct': occupancy(active),
                     'overcrowded_vehicles': sum(v['occupancy_pct'] is not None and v['occupancy_pct'] >= 90 for v in active),
                     'recommended_buses': model_row.get('recommended', {}).get('vehicles'),
                     'estimated_wait_min': model_row.get('recommended', {}).get('wait_minutes')})
    return {'network': agency.name, 'source': agency.source, 'date_from': first, 'date_to': last,
            'period': f'{start_hour:02}:00–{end_hour:02}:00',
            'routes': rows, 'run_id': runs[0].id if runs else None}


REPORT_COLUMNS = {
    'route_id': 'Route', 'route_name': 'Route name', 'status': 'Status', 'boardings': 'Boardings',
    'assigned_vehicles': 'Assigned buses', 'active_vehicles': 'Active buses', 'utilization_pct': 'Fleet use %',
    'occupancy_pct': 'Occupancy %', 'overcrowded_vehicles': 'Full buses', 'recommended_buses': 'Proposed buses',
    'estimated_wait_min': 'Est. wait min',
}


def spreadsheet_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def csv_report(data: dict) -> bytes:
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    dimensions = ('network', 'source', 'date_from', 'date_to', 'period', 'run_id')
    writer.writerow([*dimensions, *REPORT_COLUMNS])
    for row in data['routes']:
        writer.writerow(spreadsheet_cell(value) for value in [*(data[key] for key in dimensions), *(row[key] for key in REPORT_COLUMNS)])
    return buffer.getvalue().encode('utf-8-sig')


def pdf_report(data: dict) -> bytes:
    buffer = BytesIO()
    page_options = {'pagesize': landscape(A4), 'leftMargin': 36, 'rightMargin': 36, 'topMargin': 41, 'bottomMargin': 40}
    document = SimpleDocTemplate(buffer, title='TransitFlow | Network performance report', author='TransitFlow', **page_options)
    styles = getSampleStyleSheet()
    navy, teal, muted, border = map(colors.HexColor, ('#172B3A', '#167D72', '#687782', '#E1E6E5'))
    styles['Title'].textColor = navy
    styles['Title'].alignment = 0
    styles.add(ParagraphStyle('TransitBrand', fontName='Helvetica-Bold', fontSize=10, leading=14, textColor=teal))
    styles.add(ParagraphStyle('TransitMeta', fontSize=9, leading=14, textColor=muted))
    styles.add(ParagraphStyle('TransitCell', fontSize=8, leading=10, textColor=navy, wordWrap='CJK'))
    styles.add(ParagraphStyle('TransitHeader', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=colors.white))
    source = {'demo': 'Demonstration dataset', 'public_gtfs': 'Public GTFS schedule', 'upload': 'User data'}.get(data['source'], data['source'])
    story = [Paragraph('TransitFlow', styles['TransitBrand']), Paragraph('Network performance report', styles['Title']),
             Paragraph(f"{escape(data['network'])} · {data['date_from']} to {data['date_to']} · {data['period']} · {escape(source)}", styles['TransitMeta']),
             Spacer(1, 12)]
    if data['routes']:
        rows = [[Paragraph(title, styles['TransitHeader']) for title in REPORT_COLUMNS.values()]]
        for route in data['routes']:
            rows.append([Paragraph(escape(str(route[key])) if route[key] is not None else '—', styles['TransitCell']) for key in REPORT_COLUMNS])
        table = Table(rows, colWidths=[55, 134, 60, 59, 60, 55, 55, 57, 56, 65, 65], repeatRows=1, hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), navy), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                                  ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F5F6F4')]),
                                  ('LINEBELOW', (0, 1), (-1, -1), 0.35, border),
                                  ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 8)]))
        story.append(table)
    else:
        story.append(Paragraph('There are no routes in this network.', styles['BodyText']))
    run_text = f"Saved optimization run {data['run_id']} supplies the proposed fleet and wait estimates." if data['run_id'] else 'Save a fleet optimization run to include estimates.'
    story.extend([Spacer(1, 14), Paragraph('Boardings reflect the selected date range. Fleet and occupancy reflect the current fleet snapshot. '
                                          'Full buses have reported occupancy of 90% or higher. ' + run_text, styles['TransitMeta'])])

    def footer(canvas, doc):
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(muted)
        canvas.drawString(36, 22, 'TransitFlow / Operations analytics')
        canvas.drawRightString(doc.pagesize[0] - 36, 22, f'Page {doc.page}')

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
