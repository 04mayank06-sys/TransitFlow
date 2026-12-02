# TransitFlow

TransitFlow is a local-first public transportation analytics and planning application. It combines published service schedules, passenger counts, fleet inventory, and population samples so a planner can see where service is strained and test a change before moving vehicles or changing headways.

## How to Run on Windows

Install 64-bit Python 3.12 if it is missing. From PowerShell in this project folder, run the following. The virtual environment is local to this folder and activation is optional. [Python for Windows](https://www.python.org/downloads/windows/)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 pu
```

Open [TransitFlow](http://127.0.0.1:8000) and use the **Bengaluru Demo Network**. Swagger is available at [API documentation](http://127.0.0.1:8000/docs). Stop the server with `Ctrl+C`. The first launch creates `data/transitflow.sqlite3` and seeds it once. Later starts preserve edits and imports.

One Uvicorn process serves the API, HTML, maps, and charts. SQLite saves to a local file. Forecasts fit on request against a bounded history using one numerical thread by default. The demo works offline with its own geometry and local Chart.js and Leaflet bundles. The OpenStreetMap basemap and the public-feed download use the internet.

If port 8000 is busy, change `--port` in the command and use the same port in the browser. To set environment variables, assign them in PowerShell before launching, for example `$env:TRANSITFLOW_SEED_DEMO = '0'`. `.env.example` documents settings. Use Uvicorn's `--env-file` only with `python-dotenv` installed.

## Demo walkthrough for the project

1. In **Overview**, filter ridership by service date, route, or time period. Compare the selected date's boardings to the prior day and view route demand, peak hours, and current fleet metrics.
2. In **Optimization**, run the morning fleet plan. Compare active vehicle allocation, estimated wait and headway, offered capacity, unmet demand, utilization, and service cost before and after. The plan is saved for reporting.
3. In the scenario calculator, select **R01 Eastern Crosstown** and add **2 buses**. A five-bus service with a 110-minute cycle has an expected wait of **11.0 minutes**. Seven buses reduce the formula-based estimate to **7.86 minutes**. The model recalculates demand load and estimated cost against the selected period.
4. In **Demand Forecasting**, choose 24 hours or 7 days. Compare the baseline and the fitted model on a historical holdout, see the selected model's forecast, or select one route to inspect its crowding risk.
5. Use **Live Operations** to inspect explicitly labeled simulated vehicle positions or uploaded vehicle observations. Use **Geographic Intelligence** to inspect GTFS patterns, stops, demand hotspots, and population catchments. Export a dated **CSV** or **PDF** from **Reports**.

Other workflows include route CRUD with ordered stops, vehicle registration and assignment, maintenance status, network search, alerts and a data-grounded local natural-language assistant. The assistant handles supported questions about demand, crowding, walking access, and route scenarios without an external model or API key.

## Import real data 

**Duluth Transit Authority** publishes a GTFS Schedule ZIP. Under **Settings**, choose **Import Duluth Transit GTFS** to download it directly from the agency. Alternatively, download the ZIP and upload it as **GTFS schedule**. The built-in import records the official feed URL. Select the resulting network to explore its published network and schedules. Ridership and operations remain empty until you provide observations for that agency. [Duluth Transit Authority Developer Resources](https://www.duluthtransit.com/home/doing-business/developer-resources/)

| Format | Contents |
| --- | --- |
| GTFS Schedule ZIP | `agency.txt`, `routes.txt`, `stops.txt`, `trips.txt`, `stop_times.txt`, and `calendar.txt` or `calendar_dates.txt`. Optional shapes and frequencies are supported. Times after 24:00 retain their service-day offsets. |
| Ridership CSV | `route_id,timestamp,passengers`. Record whole agency-local hours, including known zero-boardings hours. Use a GTFS `route_id` or an internal route ID. Explicit UTC offsets are converted to the agency timezone. |
| Vehicles JSON | An array of vehicle records with `id`, `name`, `capacity`, `status`, and optional `route_id`, coordinates, passenger `occupancy`, `position_at`, and `delay_minutes`. |
| Population CSV | `id,name,lat,lon,population,area_km2`. Represent each small geographic unit by its centroid and population. Area is optional and enables density. |
| Network JSON | A payload with `agency`, `stops`, and `routes`. Each route's `stop_ids` lists the service order. |

The synthetic files in `data/sample/` demonstrate the upload formats. Import `network.json` to create a sample network, choose it in the network selector, and use its ID for the accompanying ridership, vehicle, and population uploads. The few sample boarding records demonstrate ingestion. An evaluated forecast requires several weeks of hourly observations.

Upload validation checks file size, archive content, coordinates, identifiers, and relations before committing changes. Exact duplicate batches reuse the prior import record. Static GTFS versions have separate identities and preserve original route/stop identifiers. Provenance distinguishes the seeded demo, the agency's public schedule, and user uploads.

See the [GTFS Schedule reference](https://gtfs.org/documentation/schedule/reference/) and the [Mobility Database](https://mobilitydatabase.org/) for other networks. Map tiles are provided with [OpenStreetMap attribution and tile policy](https://operations.osmfoundation.org/policies/tiles/).

## Methodology

### Fleet allocation and service planning

For each modeled route and time window, the engine derives hourly boardings from available historical observations. If you supply a planned service date, it estimates demand from the same weekday and hours in recent earlier observations. The operating model uses cycle time, active assigned vehicles and a conservative vehicle capacity. For `n` vehicles with a cycle of `T` minutes, headway is `T/n`, expected wait is `T/(2n)`, and hourly seat supply is `60 × n × capacity/T`. Expected wait assumes evenly spaced service and uniform arrivals. Demand divided by supply represents estimated occupancy and can exceed 100%. Vehicle utilization caps served demand at available supply. Cost is calculated from vehicle-hours and the route's operating cost per vehicle-hour.

The integer solver allocates vehicles by marginal improvement in demand-weighted waiting time, unmet demand, and operating cost. It maintains the configured fleet budget, preserves at least one bus per eligible route when feasible, and reports missing or excluded inputs. Unassigned active fleet can be included through an explicit budget. A separate what-if calculation adjusts one route's fleet and identifies additional buses needed beyond the reserve. Saved plans preserve inputs and results without applying assignments automatically. Dollar or rupee cost follows the selected agency's currency and input assumptions.

Route alternatives use NetworkX shortest paths over the directed graph of representative transit stop sequences. The comparison flags distance and removed stops. It evaluates existing transit connections and uses geographic segment distance. A route planner still needs to check street geometry, maneuver restrictions, transfer quality, service equity, and travel times before implementing a change.

### Forecast and performance(Still working)

Forecasting compares an hour-of-week historical mean baseline with a small scikit-learn gradient boosting regressor on calendar and historical demand features. It uses at most 400 days of history and a chronological holdout, reports MAE, RMSE, and MAPE computed on eligible nonzero actuals, then uses the lower-RMSE model for the forward series. Unknown hours remain missing. A route's hourly forecast is compared with its modeled seats per hour to surface crowding risk. The demonstration forecast measures performance on synthetic counts.

Overview marks unusual route demand against recent observations for the same weekday and selected time period. On-time performance uses vehicles with reported delay, considering arrivals from one minute early to five minutes late on time. Boarding comparisons use the selected date. Inventory, occupancy, and delay describe the present snapshot, with no reconstructed history.

### Geographic intelligence

Leaflet draws routes, stop patterns, vehicle positions, and catchments. Where route shapes are unavailable, the map connects mapped stops. Route-level demand is shown along representative corridors as a hotspot proxy. Coverage uses haversine distance from each population centroid to the nearest served stop and a configurable distance threshold. Access results are estimates based on straight-line distance. Population density uses the uploaded area value, when present.

## Architecture and data

| Layer | Components |
| --- | --- |
| Browser | Vanilla HTML, CSS, ES modules, Chart.js, Leaflet, and local icon assets |
| HTTP | FastAPI, Pydantic validation, Swagger, same-origin API, Uvicorn |
| Persistence | SQLAlchemy, SQLite by default, PostgreSQL-compatible model types |
| Data and analytics | GTFS/CSV/JSON validation, NumPy, scikit-learn, NetworkX, ReportLab |

The database initialization in `backend/db.py` creates the schema. `backend/models.py` defines agencies, routes, stops and ordered route stops, trip calendars and exceptions, trips, stop times, shapes, frequencies, vehicle inventory and assignments, users, boarding counts, ridership history, demand predictions, optimization results, operational incidents, data imports, and population areas. Registry records, imports, and saved plans persist in the database. See `backend/routers/` for the HTTP contracts.

| API | Operations |
| --- | --- |
| `/api/networks`, `/api/dashboard/overview`, `/api/operations` | Network, executive metrics and selected operational snapshot |
| `/api/routes`, `/api/stops`, `/api/vehicles` | Search, read and maintain inventory, routes and assignments |
| `/api/demand/history`, `/api/demand/forecast`, `/api/demand/forecast/save` | Time series, evaluation, projections and optional route forecast persistence |
| `/api/optimization/run`, `/api/optimization/scenario`, `/api/optimization/results`, `/api/optimization/alternatives/{route_id}` | Allocate, simulate, retrieve and compare |
| `/api/geospatial/routes`, `/api/geospatial/hotspots`, `/api/geospatial/accessibility` | Map-ready features, demand and accessibility |
| `/api/data/import`, `/api/data/public-feed`, `/api/data/imports` | Import ZIP, CSV or JSON, fetch the official feed and view provenance |
| `/api/reports/export`, `/api/search`, `/api/assistant`, `/api/health` | Exports, search, supported analytics questions and database readiness |

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use disposable SQLite databases and local fixtures. They cover route and vehicle writes, invalid and repeated inputs, GTFS time offsets, analytics calculations, chronological forecasting, geospatial layers, intake provenance, and report exports.

## Optional deployment

Docker Compose runs the same single application server with a persistent volume. It binds the host port to localhost.

```powershell
docker compose up --build
docker compose down
```

For PostgreSQL install the `psycopg[binary]` driver and set `TRANSITFLOW_DATABASE_URL` to a `postgresql+psycopg://...` connection string. This build was verified against SQLite. The app has a local workspace profile. Before using it across a team, put authentication and role-based authorization in front of the application, set explicit allowed hosts and origins for the deployment, and establish database migrations and backups.

## Screenshots

Open these screens in the running application to reproduce the browser checks. [Overview](http://127.0.0.1:8000/#overview) shows the network and optimization summary. [Optimization](http://127.0.0.1:8000/#optimization) shows the before-and-after comparison and the scenario tool. [Geographic Intelligence](http://127.0.0.1:8000/#geography) shows route and walking-access layers. The desktop layout was checked at 1440 px and the mobile navigation at 390 px.

## Future enhancements
Add automated GTFS-Realtime ingestion, real operating cost calibration, travel-time and street-network walking models, stronger spatial demand data, and evaluation against agency-measured boarding and waiting times. Feed refreshes are manual in this build and operate on demand from the app.
