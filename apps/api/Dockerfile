# Stage 1: Build environment
FROM python:3.12-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt constraints.txt ./
# With dependencies: installing bare wheel files would drop the extras
# (pydantic[email], uvicorn[standard], ...) and fetch the rest unpinned.
RUN pip wheel --no-cache-dir --wheel-dir /app/wheels -r requirements.txt -c constraints.txt


# Stage 2: Runtime environment
FROM python:3.12-slim AS runtime

# Create a non-root user
RUN groupadd -g 1001 aksara && \
    useradd -u 1001 -g aksara -s /bin/sh -m aksara

WORKDIR /app

# Runtime libraries: libpq (psycopg2), libmagic (python-magic, upload type check)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libmagic1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy wheels from builder and install
COPY --from=builder /app/wheels /wheels
COPY --from=builder /app/requirements.txt .
RUN pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt

# Copy application code
COPY --chown=aksara:aksara . .

# Set environment variables
ENV PYTHONPATH=/app
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
# Proxies (Traefik) whose X-Forwarded-For uvicorn trusts. Without this every
# request appears to come from the proxy and all clients share one rate-limit
# bucket. Docker networks use private ranges and Traefik's IP is not fixed;
# override with the proxy's subnet where it is known.
ENV FORWARDED_ALLOW_IPS="10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

# Switch to non-root user
USER 1001

# Expose API port
EXPOSE 8000

# Healthcheck for API. Not /docs: it is disabled unless DEBUG=true.
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Default command (can be overridden by docker-compose for celery workers)
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\""]
