"""Django app registration for the planner."""

from django.apps import AppConfig


class PlannerAppConfig(AppConfig):
    """Registers the planner app with Django.

    Named PlannerAppConfig, not PlannerConfig, so it does not clash with
    ``planner.config.PlannerConfig``, the domain settings object.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "planner"
