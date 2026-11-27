"""viva-impulse composites. Importing fires the @composite_generator decorators so the
demo generators register in process-bigraph's generator registry (dashboard Composites tab)."""
from . import demos  # noqa: F401 — side-effect: register generators

from .demos import bouncing_ball, thermostat, harvested_logistic

__all__ = ["bouncing_ball", "thermostat", "harvested_logistic"]
