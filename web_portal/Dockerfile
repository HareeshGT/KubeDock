# Build from the repository root:
#   docker build -f web_portal/Dockerfile -t kubedock-web .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/kubedock

RUN useradd --create-home --shell /usr/sbin/nologin kubedock \
    && install -d -m 0700 -o kubedock -g kubedock /home/kubedock/.ssh \
    && install -d -m 0750 -o kubedock -g kubedock /home/kubedock/.kubedock

WORKDIR /app
COPY web_portal/requirements.txt /app/web_portal/requirements.txt
RUN python -m pip install --no-cache-dir --disable-pip-version-check \
    -r /app/web_portal/requirements.txt

COPY web_portal /app/web_portal
RUN chown -R kubedock:kubedock /app

USER kubedock
EXPOSE 8765
CMD ["uvicorn", "web_portal.app:app", "--host", "0.0.0.0", "--port", "8765"]
