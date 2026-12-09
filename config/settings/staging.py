"""Settings for staging: the last stop before production.

Staging runs the same image with the same settings as production, so what
passes here passes there. It differs only in the values it reads from its
environment: its own secret, hosts, database and cache.
"""

from config.settings.production import *  # noqa: F403
