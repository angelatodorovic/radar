FROM python:3.12-slim
WORKDIR /srv
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt
COPY pipeline pipeline
COPY server server
COPY site site
ENV RADAR_DATA_DIR=/data/data RADAR_DB=/data/radar.db PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8000
WORKDIR /srv/server
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
