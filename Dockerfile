FROM node:20-slim AS frontend

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build


FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN mkdir -p /data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY tagger.py mock_data.py server.py backlog.py auth.py auth_cli.py tag_rules.json tag_color_config.json ./
COPY --from=frontend /app/static/ static/

ENV BACKLOG_DB=/data/backlog.sqlite3
ENV AUTH_DB=/data/auth.sqlite3
VOLUME ["/data"]

EXPOSE 8080 8081
CMD ["python3", "server.py", "--host", "0.0.0.0", "--port", "8080"]
