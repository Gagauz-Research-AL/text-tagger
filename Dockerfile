FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN mkdir -p /data
COPY tagger.py mock_data.py server.py backlog.py tag_rules.json tag_color_config.json ./
COPY static/ static/

ENV BACKLOG_DB=/data/backlog.sqlite3
VOLUME ["/data"]

EXPOSE 8080
CMD ["python3", "server.py", "--host", "0.0.0.0", "--port", "8080"]
