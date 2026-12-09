FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production \
    PORT=8000

WORKDIR /app

# Dependencies first: this layer is rebuilt only when requirements.txt changes.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Static files are baked into the image. These values are throwaways,
# needed only to load the production settings; nothing connects to them.
RUN DJANGO_SECRET_KEY=build-only DJANGO_ALLOWED_HOSTS=build \
    DATABASE_URL=postgres://build/build REDIS_URL=redis://build \
    TRIP_CACHE_URL=redis://build \
    python manage.py collectstatic --noinput \
    && chmod +x docker/entrypoint.sh \
    && useradd --create-home app

USER app
EXPOSE ${PORT}

ENTRYPOINT ["docker/entrypoint.sh"]
# gunicorn reads PORT (binds 0.0.0.0:$PORT) and WEB_CONCURRENCY (workers)
# from the environment by itself.
CMD ["gunicorn", "config.wsgi:application", "--access-logfile", "-"]
