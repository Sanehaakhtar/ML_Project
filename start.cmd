@echo off
rem FairFlow on Windows. From the project folder:
rem   .\start            start the app and open it in the browser
rem   .\start restart    restart after editing code (file changes are not picked up by Docker on Windows)
rem   .\start stop       stop the app
rem   .\start logs       follow the API and web logs (Ctrl+C to leave)
rem   .\start test       run the web and Python tests
rem Add --no-browser to start or restart without opening a browser tab.
setlocal
cd /d "%~dp0"

set "ACTION=%~1"
set "BROWSER=1"
if /i "%~1"=="--no-browser" set "ACTION="
if /i "%~1"=="--no-browser" set "BROWSER="
if /i "%~2"=="--no-browser" set "BROWSER="
if "%ACTION%"=="" set "ACTION=up"

where docker >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Docker is not installed. Install Docker Desktop, then run this again.
  exit /b 1
)

if /i "%ACTION%"=="up" goto up
if /i "%ACTION%"=="restart" goto restart
if /i "%ACTION%"=="stop" goto stop
if /i "%ACTION%"=="logs" goto logs
if /i "%ACTION%"=="test" goto test
echo Usage: .\start [restart ^| stop ^| logs ^| test] [--no-browser]
exit /b 1

:up
call :ensure_docker || exit /b 1
echo Starting FairFlow. The first run builds the images and can take several minutes.
docker compose up -d api web || exit /b 1
goto ready

:restart
call :ensure_docker || exit /b 1
docker compose up -d api web || exit /b 1
docker compose restart api web || exit /b 1
goto ready

:ready
call :wait_for http://127.0.0.1:8000/api/v2/health API || exit /b 1
call :wait_for http://127.0.0.1:5173/ Web || exit /b 1
call :check_data
echo.
echo FairFlow is running:  http://127.0.0.1:5173
echo API health:           http://127.0.0.1:8000/api/v2/health
echo Stop it with:         .\start stop
if defined BROWSER start "" http://127.0.0.1:5173
exit /b 0

:stop
docker compose stop
exit /b %errorlevel%

:logs
call :ensure_docker || exit /b 1
docker compose logs -f --tail 100 api web
exit /b %errorlevel%

:test
call :ensure_docker || exit /b 1
set "FAILED="
echo === Web tests ===
docker compose run --rm --no-deps web npm run test
if errorlevel 1 set "FAILED=1"
echo === Python tests ===
docker compose run --rm --no-deps api pytest -q --ignore=tests/scientific
if errorlevel 1 set "FAILED=1"
if defined FAILED exit /b 1
exit /b 0

rem ---------------------------------------------------------------- helpers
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

:wait_for
echo Waiting for %2...
for /l %%i in (1,1,90) do (
  curl.exe -fs -o nul %1 && exit /b 0
  ping -n 3 127.0.0.1 >nul
)
echo [ERROR] %2 did not answer at %1. See: .\start logs
exit /b 1

:check_data
rem Candidate libraries and crop simulations are not in git; without them solving fails.
docker compose exec -T api python scripts/check_data.py
if errorlevel 1 exit /b 0
if exist "data\demo\session.json" exit /b 0
echo Preparing the demo results. This happens once and takes a few minutes...
docker compose exec -T api python scripts/seed_demo_session.py
if errorlevel 1 echo [WARNING] The demo could not be prepared. The app still works without it.
exit /b 0
