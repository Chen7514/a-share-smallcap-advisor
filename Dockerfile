FROM python:3.11-slim

LABEL org.opencontainers.image.source="https://github.com/Chen7514/a-share-smallcap-advisor" \
      org.opencontainers.image.description="Zero-API-key China A-share analysis & risk-control MCP server (10 tools)" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home --uid 10001 appuser
COPY . .
RUN mkdir -p cache data exports journal config repos/a-share-skill/a-share-data/cache \
    && ([ -f journal/observation_log.json ] || printf '[]\n' > journal/observation_log.json) \
    && chown -R appuser:appuser /app

USER appuser

ENTRYPOINT ["python", "scripts/mcp_server.py"]
