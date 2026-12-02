import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

for variable in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ.setdefault(variable, os.getenv('TRANSITFLOW_COMPUTE_THREADS', '1'))

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .db import SessionLocal, init_db
from .routers import data, insights, network
from .seed import seed_demo


logger = logging.getLogger(__name__)
FRONTEND = Path(__file__).resolve().parent.parent / 'frontend'


@asynccontextmanager
async def lifespan(application: FastAPI):
    init_db()
    if os.getenv('TRANSITFLOW_SEED_DEMO', '1').lower() in {'1', 'true', 'yes'}:
        with SessionLocal() as db:
            seed_demo(db)
    yield


app = FastAPI(title='TransitFlow API', version='1.0.0', lifespan=lifespan,
              description='GTFS schedule ingestion, operations analytics, demand forecasting, and fleet allocation.')

origins = [origin.strip() for origin in os.getenv('TRANSITFLOW_CORS_ORIGINS', '').split(',') if origin.strip()]
hosts = [host.strip() for host in os.getenv('TRANSITFLOW_HOSTS', '127.0.0.1,localhost').split(',') if host.strip()]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=['GET', 'POST', 'PUT', 'DELETE'],
                       allow_headers=['Content-Type', 'Authorization'])


@app.middleware('http')
async def response_controls(request: Request, call_next):
    origin = request.headers.get('origin')
    if origin and request.method in {'POST', 'PUT', 'DELETE'}:
        local_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if origin != local_origin and origin not in origins:
            return JSONResponse({'detail': 'This origin is not authorized to write TransitFlow data.'}, status_code=403)
    size = request.headers.get('content-length', '')
    if request.url.path == '/api/data/import' and size.isdecimal() and int(size) > data.MAX_FILE + 65536:
        return JSONResponse({'detail': f'Maximum file size is {data.MAX_FILE // (1024 * 1024)} MB.'}, status_code=413)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    if request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    return response


@app.exception_handler(OperationalError)
async def database_error(request: Request, error: OperationalError):
    logger.error('Database operation failed on %s', request.url.path, exc_info=error)
    return JSONResponse({'detail': 'The database is temporarily unavailable. Retry the request.'}, status_code=503)


@app.get('/api/health', tags=['System'])
def health(db: network.DB):
    db.execute(text('SELECT 1'))
    return {'status': 'ok', 'application': 'TransitFlow', 'version': app.version}


for router in (network.router, insights.router, data.router):
    app.include_router(router, prefix='/api')

app.mount('/static', StaticFiles(directory=FRONTEND), name='static')


@app.get('/', include_in_schema=False)
def home():
    return FileResponse(FRONTEND / 'index.html', headers={'Cache-Control': 'no-cache'})
