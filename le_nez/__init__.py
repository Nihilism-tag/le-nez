"""Public interface shared by the command line and agent workflows."""

import os
from decimal import localcontext
from pathlib import Path

from jsonschema import Draft202012Validator

from .common import DATA, load, normalize
from .cost import cost
from .lab import scale
from .research import intel, substitutes
from .safety import screen
from .supply import suppliers

TOOLS = {t["name"]: t for t in load(DATA / "tools.json")}


class Lab:
    def __init__(self, home=None):
        self.home = Path(home or os.getenv("LE_NEZ_HOME") or Path.home() / ".le-nez")
        self.handlers = {
            "search_perfume_intel": intel,
            "lookup_ingredient_substitutes": substitutes,
            "calculate_formula_scaling": scale,
            "check_ifra_compliance": screen,
            "search_raw_material_suppliers": suppliers,
            "generate_commercial_bom": cost,
        }

    def call(self, name, args):
        if name not in TOOLS:
            raise ValueError("unknown tool")
        with localcontext() as ctx:
            ctx.prec = 48
            args = normalize(args)
            error = next(Draft202012Validator(TOOLS[name]["parameters"]).iter_errors(args), None)
            if error:
                raise ValueError(f"{error.json_path}: {error.message}")
            return self.handlers[name](self.home, **args)
