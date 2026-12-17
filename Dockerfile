FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.24 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY data/competencies.json data/demo_examples.json data/grades.json data/user.json ./data/
COPY src src
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
CMD ["/app/.venv/bin/uvicorn","review_chatbot.api:app","--host","0.0.0.0","--port","8520","--no-access-log"]
