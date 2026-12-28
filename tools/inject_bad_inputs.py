"""P3-7 entry point, the same as `python -m glasshouse inject-bad-inputs --data <in> --out <out>`.

Usage: python tools/inject_bad_inputs.py --data ./data/coherent-clinical-data-csv --out ./data/coherent-bad-inputs
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from glasshouse.cli import app  # imported after the path is set

if __name__ == "__main__":
    app(["inject-bad-inputs", *sys.argv[1:]])
