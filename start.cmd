@echo off
rem AabFlow on Windows with Docker Desktop. From the project folder:
rem   .\start         build if needed, start the app and open it in the browser
rem   .\start stop    stop the app
rem   .\start logs    follow the logs (Ctrl+C to leave)
rem   .\start test    run the tests
rem Run .\start again after editing code. Without Docker, use start-windows.bat instead.
setlocal
cd /d "%~dp0"

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=up"

where docker >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Docker is not installed. Install Docker Desktop, or run start-windows.bat instead.
  exit /b 1
)

if /i "%ACTION%"=="up" goto up
if /i "%ACTION%"=="stop" goto stop
if /i "%ACTION%"=="logs" goto logs
if /i "%ACTION%"=="test" goto test
echo Usage: .\start [stop ^| logs ^| test]
exit /b 1

:up
call :ensure_docker || exit /b 1
echo Starting AabFlow. The first run downloads and builds for several minutes.
docker compose up -d --build --remove-orphans || exit /b 1
echo Waiting for the app...
for /l %%i in (1,1,60) do (
  curl.exe -fs -o nul http://127.0.0.1:8000/api/meta && goto ready
  ping -n 3 127.0.0.1 >nul
)
echo [ERROR] The app did not answer. See: .\start logs
exit /b 1

:ready
echo.
echo AabFlow is running:  http://127.0.0.1:8000
echo Stop it with:        .\start stop
start "" http://127.0.0.1:8000
exit /b 0

:stop
docker compose stop
exit /b %errorlevel%

:logs
docker compose logs -f --tail 100
exit /b %errorlevel%

:test
call :ensure_docker || exit /b 1
docker compose build || exit /b 1
docker compose run --rm --no-deps app pytest -q
exit /b %errorlevel%

:ensure_docker
docker info >nul 2>&1
if not errorlevel 1 exit /b 0
set "DOCKER_DESKTOP=%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
if not exist "%DOCKER_DESKTOP%" (
  echo [ERROR] Docker is not running. Start Docker, then run this again.
  exit /b 1
)
echo Starting Docker Desktop, please wait...
start "" "%DOCKER_DESKTOP%"
for /l %%i in (1,1,80) do (
  ping -n 4 127.0.0.1 >nul
  docker info >nul 2>&1 && exit /b 0
)
echo [ERROR] Docker did not start in time. Open Docker Desktop and run this again.
exit /b 1
