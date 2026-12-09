"""Settings, one module per environment, picked by DJANGO_SETTINGS_MODULE.

The three environments, in the order a change goes through them:

- ``config.settings.develop``: a developer's machine and ``docker compose``.
- ``config.settings.staging``: the image on staging, same as production.
- ``config.settings.production``: the image in production.

``config.settings.test`` is not an environment: it is what pytest runs
with, locally and in CI.

Each module imports ``base`` (what all share), or the one it mirrors, and
sets only what differs.
"""
