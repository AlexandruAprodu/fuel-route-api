from django.apps import AppConfig


class PlannerAppConfig(AppConfig):
    # Named PlannerAppConfig (not PlannerConfig) to avoid a clash with
    # planner.config.PlannerConfig, the domain settings object.
    default_auto_field = "django.db.models.BigAutoField"
    name = "planner"
