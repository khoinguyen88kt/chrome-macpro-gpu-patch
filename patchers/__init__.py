"""
Browser & Electron patchers package for legacy Mac GPUs (AMD FirePro D700/D500/D300 / Kepler / GCN 1.0)
"""
from .base import BaseBrowserPatcher
from .chrome import ChromePatcher
from .opera import OperaPatcher
from .brave import BravePatcher
from .helium import HeliumPatcher
from .thorium import ThoriumPatcher
from .coccoc import CocCocPatcher
from .vivaldi import VivaldiPatcher
from .edge import EdgePatcher
from .yandex import YandexPatcher
from .electron import BaseElectronPatcher, VSCodePatcher, FigmaPatcher, ELECTRON_PATCHERS

# Browsers supported in default / automatic 'all' sweep
AVAILABLE_PATCHERS = {
    "chrome": ChromePatcher,
    "opera": OperaPatcher,
    "brave": BravePatcher,
    "helium": HeliumPatcher,
    "thorium": ThoriumPatcher,
    "coccoc": CocCocPatcher,
    "vivaldi": VivaldiPatcher,
    "edge": EdgePatcher,
}

# Opt-in only applications (skipped by 'all')
OPT_IN_PATCHERS = {**ELECTRON_PATCHERS, "yandex": YandexPatcher}

# All valid targets
ALL_PATCHERS = {**AVAILABLE_PATCHERS, **OPT_IN_PATCHERS}

__all__ = [
    "BaseBrowserPatcher",
    "ChromePatcher",
    "OperaPatcher",
    "BravePatcher",
    "HeliumPatcher",
    "ThoriumPatcher",
    "CocCocPatcher",
    "VivaldiPatcher",
    "EdgePatcher",
    "YandexPatcher",
    "BaseElectronPatcher",
    "VSCodePatcher",
    "FigmaPatcher",
    "AVAILABLE_PATCHERS",
    "ELECTRON_PATCHERS",
    "OPT_IN_PATCHERS",
    "ALL_PATCHERS",
]
