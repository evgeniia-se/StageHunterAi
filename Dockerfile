FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/stagehunter
RUN apt-get update && apt-get install -y --no-install-recommends python3-cairo poppler-utils fonts-dejavu-core antiword util-linux && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md ./
COPY app/ app/
COPY config/ config/
RUN python -m pip install --no-cache-dir . && mkdir data backups cv && chown 10001:10001 data backups cv
USER 10001:10001
ENTRYPOINT ["python", "-m", "app"]
CMD ["boards"]
