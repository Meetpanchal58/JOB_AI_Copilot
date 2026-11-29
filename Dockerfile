FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    JOBS_FILE=/feed/jobs.json \
    PRIVATE_DIR=/tmp/private \
    DATABASE_URL=sqlite:////tmp/private/dashboard.db \
    CHECKPOINT_DB=/tmp/private/checkpoints/graph.db \
    BROWSER_PROFILE_DIR=/tmp/private/browser_profile

WORKDIR /app
COPY requirements-dashboard.txt ./
RUN python -m pip install --no-cache-dir -r requirements-dashboard.txt

COPY LICENSE ./
COPY backend/__init__.py backend/config.py backend/dashboard.py backend/hosted_tailoring.py backend/
# Code for optional resume tailoring (HOSTED_TAILORING=true). Auto Apply's browser code is not included.
COPY backend/agents/__init__.py backend/agents/job_analyzer.py backend/agents/prompts.py backend/agents/resume_tailor.py backend/agents/
COPY backend/database backend/database
COPY backend/llm backend/llm
COPY backend/schemas backend/schemas
COPY backend/security/__init__.py backend/security/secrets.py backend/security/url_policy.py backend/security/
COPY backend/services/__init__.py backend/services/applicant_profile.py backend/services/jobs.py backend/services/resume_generator.py backend/services/resume_service.py backend/services/skills_lexicon.py backend/services/resume_match.py backend/services/personalized_match.py backend/services/
COPY collector/locations.py collector/
COPY web/index.html web/hosted.html web/
COPY web/fonts web/fonts
RUN chmod -R a+rX backend collector web && chmod a+r LICENSE

USER 10001:10001
CMD ["sh", "-c", "exec python -m uvicorn backend.dashboard:app --host 0.0.0.0 --port \"${PORT:-8080}\""]
