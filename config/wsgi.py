"""WSGI entry point, served by gunicorn (``config.wsgi:application``).

Uses the production settings unless DJANGO_SETTINGS_MODULE says otherwise.
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

application = get_wsgi_application()
