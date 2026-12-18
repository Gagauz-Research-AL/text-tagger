@echo off
setlocal EnableExtensions DisableDelayedExpansion

cd /d "%~dp0"

if not exist "release.pre_run.bat" (
  echo Missing release.pre_run.bat
  exit /b 1
)
call "release.pre_run.bat"
if errorlevel 1 exit /b 1

for %%V in (DOCKERHUB_IMAGE GCP_PROJECT GAR_REGION GAR_REPOSITORY IMAGE_NAME VERSION) do (
  if not defined %%V (
    echo Missing required variable: %%V
    exit /b 1
  )
)

docker build -t text-tagger:latest .
if errorlevel 1 exit /b 1

docker image tag text-tagger:latest "%DOCKERHUB_IMAGE%:%VERSION%"
if errorlevel 1 exit /b 1

REM docker push "%DOCKERHUB_IMAGE%:%VERSION%"

docker tag text-tagger:latest "%GAR_REGION%-docker.pkg.dev/%GCP_PROJECT%/%GAR_REPOSITORY%/%IMAGE_NAME%:%VERSION%"
if errorlevel 1 exit /b 1

gcloud auth configure-docker "%GAR_REGION%-docker.pkg.dev"
if errorlevel 1 exit /b 1

docker push "%GAR_REGION%-docker.pkg.dev/%GCP_PROJECT%/%GAR_REPOSITORY%/%IMAGE_NAME%:%VERSION%"
if errorlevel 1 exit /b 1

endlocal
