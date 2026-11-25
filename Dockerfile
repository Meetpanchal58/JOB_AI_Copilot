FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    JOBS_FILE=/feed/jobs.json

WORKDIR /app
COPY requirements-dashboard.txt ./
RUN python -m pip install --no-cache-dir -r requirements-dashboard.txt

COPY --chmod=0644 LICENSE ./
COPY --chmod=0644 backend/__init__.py backend/config.py backend/dashboard.py backend/
COPY --chmod=0644 backend/security/__init__.py backend/security/url_policy.py backend/security/
COPY --chmod=0644 backend/services/__init__.py backend/services/jobs.py backend/services/
COPY --chmod=0644 web/index.html web/index.html
RUN chmod 0755 backend backend/security backend/services web

USER 10001:10001
CMD ["sh", "-c", "exec python -m uvicorn backend.dashboard:app --host 0.0.0.0 --port \"${PORT:-8080}\""]
