FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p cache data exports journal config \
    && ([ -f journal/observation_log.json ] || printf '[]' > journal/observation_log.json)

ENTRYPOINT ["python", "scripts/mcp_server.py"]
