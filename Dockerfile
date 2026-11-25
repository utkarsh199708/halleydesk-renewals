# Ria Renewals demo image for Google Cloud Run (see docs/deploy-cloud-run.md).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RENEWALS_BIND_HOST=0.0.0.0 \
    RENEWALS_DB_PATH=/home/renewals/var/renewals.db

RUN useradd --create-home --uid 10001 renewals
WORKDIR /srv/renewals

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
COPY web/ web/

RUN mkdir -p /home/renewals/var && chown -R renewals:renewals /home/renewals /srv/renewals
USER renewals

# The server reads $PORT (Cloud Run sets it). 8080 is the default here.
ENV PORT=8080
EXPOSE 8080

# It refuses to start without RENEWALS_ACCESS_CODE, because it binds to 0.0.0.0.
CMD ["python", "-m", "app"]
