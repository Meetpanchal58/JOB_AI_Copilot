FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Kolkata
WORKDIR /app

COPY collector/requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY --chown=10001:10001 collector/collector.py collector/apify_workday.py collector/locations.py collector/portal_probe.py collector/portal_discovery.py collector/public_boards.py collector/ats_config.json collector/
COPY --chown=10001:10001 tools/build_feed_json.py tools/refresh_cloud_feed.py tools/

USER 10001:10001
CMD ["python", "-m", "tools.refresh_cloud_feed"]
