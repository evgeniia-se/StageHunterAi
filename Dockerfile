FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/stagehunter
COPY pyproject.toml README.md ./
COPY app/ app/
COPY config/ config/
RUN python -m pip install --no-cache-dir . && mkdir data backups && chown 10001:10001 data backups
USER 10001:10001
ENTRYPOINT ["python", "-m", "app"]
CMD ["boards"]
