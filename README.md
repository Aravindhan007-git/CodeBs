# CodeBs

An AI assistant that answers questions about a software repository, grounded in its actual source code.

## Current Status

CodeBs is being built incrementally as a learning and production-engineering project:

- **API service**: FastAPI app factory with `/`, `/health`, and `/docs`.
- **Repository ingestion**: `walk_repository()` filters out excluded directories, virtualenvs, sensitive files, lockfiles, minified assets, binaries, oversized files, symlinks, and `.gitignore`-matched paths, while detecting source languages.
- **CI/CD & Deployment**: GitHub Actions runs `ruff` and `pytest`, publishes a Docker image to GHCR, and triggers deployment on Render.

## Local Development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
# Install dependencies (including dev tools)
uv sync --all-groups

# Run the API server locally
uv run uvicorn codebs.api.app:create_app --factory --reload

# Lint and test
uv run ruff check .
uv run pytest -q
```

## Endpoints

- `GET /` — Status and roadmap landing page
- `GET /health` — Service health, version, and environment JSON
- `GET /docs` — Interactive OpenAPI documentation
