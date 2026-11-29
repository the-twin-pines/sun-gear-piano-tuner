"""Build clearance screens. See docs/drive_tradeoffs.md for input and output."""
import os
from pathlib import Path
import sys

root = Path(os.environ.get('SUN_GEAR_ROOT', str(Path(__file__).resolve().parents[1])))
sys.path.insert(0, str(root))
from cad.freecad_clearance import export_clearance, read_obstructions

observations = os.environ.get('SUN_GEAR_OBSTRUCTIONS')
pose = float(os.environ.get('SUN_GEAR_ROTATION_DEG', '0'))
offset = float(os.environ.get('SUN_GEAR_AXIAL_OFFSET_MM', '0'))
directory = os.environ.get('SUN_GEAR_CLEARANCE_DIR', str(root / 'build' / 'clearance'))
report = export_clearance(directory, read_obstructions(observations) if observations else (),
                          pose, offset)
print('Clearance report', report)
