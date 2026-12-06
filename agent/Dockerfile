FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRACEPILOT_DATA_DIR=/app/data \
    TRACEPILOT_RUNS_DIR=/app/runs

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY config ./config
COPY evals ./evals

RUN pip install --no-cache-dir .

RUN mkdir -p /app/data /app/runs

EXPOSE 8000

CMD ["python", "-m", "tracepilot", "serve", "--host", "0.0.0.0", "--port", "8000"]
