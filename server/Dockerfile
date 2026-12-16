FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
 && curl -fsSL https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp \
 && chmod +x /usr/local/bin/yt-dlp \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY VERSION ./
COPY linkpod/ ./linkpod/
COPY server/ ./server/

ENV LINKPOD_HOST=0.0.0.0 \
    LINKPOD_PORT=17890 \
    LINKPOD_MAX_CONCURRENT=2 \
    LINKPOD_FILE_TTL=1800

EXPOSE 17890

CMD ["python3", "server/linkpod_server.py"]
