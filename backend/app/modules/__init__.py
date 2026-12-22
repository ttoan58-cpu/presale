"""Importing this package registers every released formula, oldest version first."""

from app.core.engine import register
from app.modules.server import virtualization_v1_0_0

register(virtualization_v1_0_0.FORMULA)
