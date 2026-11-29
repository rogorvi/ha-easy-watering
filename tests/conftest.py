"""Load the logic package without importing Home Assistant."""

import importlib.util
from pathlib import Path
import sys

LOGIC = Path(__file__).parents[1] / "custom_components" / "easy_watering" / "logic"

spec = importlib.util.spec_from_file_location(
    "logic", LOGIC / "__init__.py", submodule_search_locations=[str(LOGIC)]
)
module = importlib.util.module_from_spec(spec)
sys.modules["logic"] = module
spec.loader.exec_module(module)
