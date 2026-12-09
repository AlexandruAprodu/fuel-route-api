#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys


def main() -> None:
    """Run the Django management command given on the command line.

    Uses the develop settings unless DJANGO_SETTINGS_MODULE says otherwise.
    """
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.develop")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
