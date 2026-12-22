"""Importing this package registers every released formula, oldest version first."""

from app.core.engine import register
from app.modules.dossier import v1_0_0 as dossier_v1_0_0
from app.modules.server import virtualization_v1_0_0

register(virtualization_v1_0_0.FORMULA)
register(dossier_v1_0_0.FORMULA)
