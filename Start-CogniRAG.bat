@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%~dp0"
set "PY=%ROOT%backend\.venv\Scripts\python.exe"
set "VITE=%ROOT%frontend\node_modules\vite\bin\vite.js"

echo ========================================
echo             CogniRAG Launcher
echo ========================================

where node.exe >nul 2>&1
if errorlevel 1 goto missing_node
where npm.cmd >nul 2>&1
if errorlevel 1 goto missing_node

if exist "%PY%" goto check_python
where py.exe >nul 2>&1
if errorlevel 1 goto use_python
py -3 -m venv "%ROOT%backend\.venv"
if errorlevel 1 goto failed
goto check_python

:use_python
where python.exe >nul 2>&1
if errorlevel 1 goto missing_python
python -m venv "%ROOT%backend\.venv"
if errorlevel 1 goto failed

:check_python
"%PY%" -c "import fastapi, pymupdf, reportlab, multipart, uvicorn, numpy, faiss" >nul 2>&1
if not errorlevel 1 goto check_frontend
echo Installing Python dependencies...
"%PY%" -m pip install -r "%ROOT%backend\requirements.txt"
if errorlevel 1 goto failed

:check_frontend
if exist "%VITE%" goto start_api
echo Installing frontend dependencies...
pushd "%ROOT%frontend"
call npm.cmd ci --no-audit --no-fund
if errorlevel 1 goto npm_failed
popd

:start_api
"%PY%" "%ROOT%backend\check_ports.py"
if errorlevel 1 goto failed
set "COGNIRAG_LAUNCH_ID=%RANDOM%-%RANDOM%-%RANDOM%"
echo Starting backend in a separate window...
start "CogniRAG API" /D "%ROOT%backend" "%PY%" -m uvicorn main:app --host 127.0.0.1 --port 8000
echo Waiting for backend...
for /L %%I in (1,1,60) do (
    "%PY%" -c "import urllib.request,json,os; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=1)); assert d.get('launch_id')==os.environ['COGNIRAG_LAUNCH_ID']" >nul 2>&1
    if not errorlevel 1 goto start_web
    timeout /t 1 /nobreak >nul
)
echo Backend did not start. Check the CogniRAG API window.
goto failed

:start_web
echo Starting frontend in a separate window...
start "CogniRAG Web" /D "%ROOT%frontend" node.exe node_modules\vite\bin\vite.js --host 127.0.0.1 --port 5173 --strictPort
echo Waiting for frontend...
for /L %%I in (1,1,60) do (
    "%PY%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5173/workspace', timeout=1).close()" >nul 2>&1
    if not errorlevel 1 goto opened
    timeout /t 1 /nobreak >nul
)
echo Frontend did not start. Check the CogniRAG Web window.
goto failed

:opened
start "" "http://127.0.0.1:5173/workspace"
echo.
echo CogniRAG is running.
echo Keep the API and Web windows open while using CogniRAG.
echo Close both service windows to stop.
pause
exit /b 0

:npm_failed
popd
goto failed

:missing_node
echo Node.js and npm are required. Install them and try again.
goto failed

:missing_python
echo Python 3.10 or later is required. Install it and try again.
goto failed

:failed
echo.
echo Startup failed. Check the messages above.
echo If service windows opened, close them before trying again.
pause
exit /b 1
