FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 VGPP_VAR_DIR=/app/var
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# var/ holds the SQLite database and uploaded signed resolutions (Docker volume, see docker-compose.yml)
RUN useradd --system --uid 1001 vgpp && mkdir -p /app/var/db /app/var/media && chmod +x entrypoint.sh && chown -R vgpp /app
USER vgpp

EXPOSE 8000
CMD ["./entrypoint.sh"]
