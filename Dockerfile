FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TRANSITFLOW_DATABASE_URL=sqlite:////var/lib/transitflow/transitflow.sqlite3
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd -r -u 10001 transitflow \
    && install -d -o transitflow -g transitflow /var/lib/transitflow

COPY backend ./backend
COPY frontend ./frontend
USER transitflow
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
