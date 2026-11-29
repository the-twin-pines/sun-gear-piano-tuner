"""Exercise the static comparison with independent synthetic observations."""
import csv
from pathlib import Path
import tempfile
import unittest

import FreeCAD as App

from cad.freecad_clearance import build_clearance_overlay, export_clearance, read_obstructions

FIXTURE = Path(__file__).parent / 'fixtures' / 'synthetic-clearance.tsv'


class ClearanceTests(unittest.TestCase):
    def get_pose(self, angle, offsets=0, observations=FIXTURE):
        doc, report = build_clearance_overlay('compound6', 'square',
                                              read_obstructions(observations) if observations else (),
                                              angle, offsets)
        self.addCleanup(App.closeDocument, doc.Name)
        return doc, {(row[0], row[1]): row for row in report}

    def test_rotation_moves_asymmetric_package_away_from_named_obstructions(self):
        _, normal = self.get_pose(0)
        self.assertEqual(normal['PackageEnvelope', 'pin-right'][3], 'NOMINAL_OVERLAP')
        self.assertGreater(normal['PackageEnvelope', 'pin-right'][5], 0)
        self.assertEqual(normal['PackageEnvelope', 'near-side'][3], 'WITHIN_UNCERTAINTY')
        self.assertGreater(normal['PackageEnvelope', 'near-side'][4], 0)
        self.assertEqual(normal['Socket', 'pin-right'][3], 'CLEAR_OF_OBSERVATION')
        # Release the named document before building the same candidate again.
        self.doCleanups()
        _, turned = self.get_pose(90)
        self.assertEqual(turned['PackageEnvelope', 'pin-right'][3], 'CLEAR_OF_OBSERVATION')
        self.assertGreater(turned['PackageEnvelope', 'pin-right'][4], 10)

    def test_axial_approach_pose_is_reported_and_no_observations_are_not_clear(self):
        doc, results = self.get_pose(0, 80, observations=None)
        self.assertTrue(all(row[3] == 'NO_OBSERVATIONS' for row in results.values()))
        self.assertAlmostEqual(doc.ClearanceOverlay.AxialOffset.Value, 80)
        self.assertLess(doc.ClearanceOverlay.PackageAxialRemaining.Value, 0)

    def test_export_saves_six_native_overlays_and_names_every_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            report = export_clearance(directory, read_obstructions(FIXTURE))
            with report.open() as stream:
                rows = list(csv.DictReader(stream, delimiter='\t'))
            self.assertEqual(len(rows), 24)
            self.assertEqual(len({(row['study'], row['socket']) for row in rows}), 6)
            self.assertTrue(all(row['source'] == 'synthetic test' for row in rows))
            exports = sorted(Path(directory).glob('*.FCStd'))
            self.assertEqual(len(exports), 6)
            for filename in exports:
                doc = App.openDocument(str(filename))
                try:
                    self.assertEqual(len(doc.ClearanceOverlay.Group), 4)
                    self.assertTrue(doc.PosedSocket.Shape.isValid())
                    self.assertTrue(doc.PosedPackageEnvelope.Shape.isValid())
                finally:
                    App.closeDocument(doc.Name)
