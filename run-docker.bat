@echo off
setlocal
cd /d "%~dp0"

if not defined KUBEDOCK_GOOGLE_CLIENT_ID set /p KUBEDOCK_GOOGLE_CLIENT_ID=Google client ID: 
if not defined KUBEDOCK_ALLOWED_EMAILS set /p KUBEDOCK_ALLOWED_EMAILS=Allowed email addresses, comma separated: 

if not exist "%USERPROFILE%\.ssh\known_hosts" (
  echo known_hosts not found. Run "ssh user@server-ip" once, type yes, then run this again.
  exit /b 1
)

docker build -f web_portal/Dockerfile -t kubedock-ui web_portal || exit /b 1

if not exist "%USERPROFILE%\kubedock-certs" mkdir "%USERPROFILE%\kubedock-certs"
if not exist "%USERPROFILE%\kubedock-data" mkdir "%USERPROFILE%\kubedock-data"
if not exist "%USERPROFILE%\kubedock-certs\cert.pem" docker run --rm -v "%USERPROFILE%\kubedock-certs:/certs" kubedock-ui openssl req -x509 -newkey rsa:2048 -nodes -days 365 -keyout /certs/key.pem -out /certs/cert.pem -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" || exit /b 1

echo.
echo Open https://localhost:8765 and sign in with Google.
echo Data is saved in %USERPROFILE%\kubedock-data
echo Press Ctrl+C to stop.
echo.

docker run --rm --name kubedock-ui -p 127.0.0.1:8765:8765 -e KUBEDOCK_GOOGLE_CLIENT_ID -e KUBEDOCK_ALLOWED_EMAILS -e KUBEDOCK_WEB_ALLOW_SHELL=1 -v "%USERPROFILE%\.ssh\known_hosts:/home/kubedock/.ssh/known_hosts:ro" -v "%USERPROFILE%\kubedock-certs:/certs:ro" -v "%USERPROFILE%\kubedock-data:/home/kubedock/.kubedock" kubedock-ui uvicorn web_portal.app:app --host 0.0.0.0 --port 8765 --ssl-keyfile /certs/key.pem --ssl-certfile /certs/cert.pem
