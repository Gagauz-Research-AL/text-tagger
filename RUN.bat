@echo off
setlocal

docker rm -f text-tagger text-tagger-container >nul 2>&1

docker build -t text-tagger "%~dp0."
if errorlevel 1 exit /b 1

docker stop text-tagger
docker container rm text-tagger
docker run -d -p 8080:8080 --name text-tagger --env-file "%~dp0.env" -v text-tagger-data:/data text-tagger
if errorlevel 1 exit /b 1

echo Text-tagger started: http://localhost:8080
endlocal
