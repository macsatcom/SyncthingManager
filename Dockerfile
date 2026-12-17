FROM python:3.12-slim
ARG INSTALL_DEV=1
WORKDIR /src
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && \
    if [ "$INSTALL_DEV" = "1" ]; then pip install --no-cache-dir ".[dev]"; else pip install --no-cache-dir .; fi && \
    pip uninstall -y syncthing-manager && rm -rf app build
COPY . /src
CMD ["python", "-m", "app.main"]
