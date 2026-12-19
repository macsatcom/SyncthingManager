FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/macsatcom/SyncthingManager" \
      org.opencontainers.image.description="Central web UI for managing multiple Syncthing v2 instances"
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
ARG INSTALL_DEV=0
WORKDIR /src
COPY pyproject.toml requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock && \
    if [ "$INSTALL_DEV" = "1" ]; then \
      mkdir app && touch app/__init__.py && \
      pip install --no-cache-dir -c requirements.lock ".[dev]" && \
      pip uninstall -y syncthing-manager && rm -rf app build; \
    fi
COPY app /src/app
RUN useradd --uid 1000 --create-home app && mkdir -p /data && chown app:app /data
USER app
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-m", "app.healthcheck"]
CMD ["python", "-m", "app.main"]
