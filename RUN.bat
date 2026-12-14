@echo off
setlocal

docker rm -f text-tagger text-tagger-container >nul 2>&1

docker build -t text-tagger "%~dp0."
if errorlevel 1 exit /b 1

docker run -d -p 8080:8080 -p 8081:8081 --name text-tagger --env-file "%~dp0.env" -e BACKLOG_DB=/data/backlog.sqlite3 -e AUTH_DB=/data/auth.sqlite3 -e RANKER_SERVER_URL=http://host.docker.internal:9090 -v text-tagger-data:/data text-tagger
if errorlevel 1 exit /b 1

echo Text-tagger started: http://localhost:8080
endlocal
