FROM python:3.13-slim
WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 TIKTOKEN_CACHE_DIR=/app/tokenizer-cache
RUN pip install --no-cache-dir uv==0.11.29
COPY backend/pyproject.toml backend/uv.lock backend/README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/src ./src
COPY backend/alembic.ini ./
RUN uv sync --frozen --no-dev
# Cache public vocabulary at build time; runtime chunking does not need network access.
RUN uv run --no-sync python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "hometech.main:app", "--host", "0.0.0.0", "--port", "8000"]
