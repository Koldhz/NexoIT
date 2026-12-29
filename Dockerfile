FROM caddy:2-alpine AS proxy
RUN apk upgrade --no-cache

FROM rclone/rclone:1.76.1@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134 AS rclone
FROM python:3.13-alpine3.25
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
RUN apk upgrade --no-cache \
    && apk add --no-cache ca-certificates tzdata \
    && python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check \
    && python -m pip uninstall --yes pip \
    && addgroup -g 10001 panel \
    && adduser -D -u 10001 -G panel panel
COPY . .
RUN mkdir -p /app/data /app/staticfiles && chown -R panel:panel /app
USER panel
EXPOSE 8000
CMD ["python", "scripts/start.py"]
