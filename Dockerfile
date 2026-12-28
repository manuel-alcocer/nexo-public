# Built for amd64 and arm64 by .github/workflows/ci.yml on every version tag.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
ENV PATH=/app/.venv/bin:$PATH
COPY . .

USER 65534:65534
EXPOSE 8080
CMD ["gunicorn", "config.wsgi"]
