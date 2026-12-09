"""Settings for development: a developer's machine and ``docker compose``.

Runs without any configuration: the secret has an insecure default, never
used outside this environment, and DEBUG is on unless DJANGO_DEBUG=False.
"""

from config.settings.base import *  # noqa: F403
from config.settings.base import env

SECRET_KEY = env("DJANGO_SECRET_KEY", default="develop-only-insecure-key")
DEBUG = env.bool("DJANGO_DEBUG", default=True)
