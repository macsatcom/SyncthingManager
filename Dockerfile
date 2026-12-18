FROM python:3.12-slim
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
  CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"SM_PORT\",\"8400\")}/healthz',timeout=4)"
CMD ["python", "-m", "app.main"]
