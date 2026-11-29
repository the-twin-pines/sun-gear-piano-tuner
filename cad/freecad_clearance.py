"""Run static clearance screens in the target-pin frame using native B-reps."""
import csv
from dataclasses import dataclass
import math
from pathlib import Path

import FreeCAD as App
import Part

from cad.adapter_geometry import STYLES
from cad.drive_geometry import STUDIES
from cad.freecad_drive import build_drive

FIELDNAMES = ('obstruction', 'source', 'x0_mm', 'y0_mm', 'z0_mm',
              'x1_mm', 'y1_mm', 'z1_mm', 'radius_mm', 'uncertainty_mm')


@dataclass(frozen=True)
class Obstruction:
    name: str
    source: str
    start: tuple
    end: tuple
    radius_mm: float
    uncertainty_mm: float

    def shape(self):
        dimensions = (*self.start, *self.end, self.radius_mm, self.uncertainty_mm)
        if not all(math.isfinite(value) for value in dimensions):
            raise ValueError('Obstruction dimensions must be finite')
        start, end = App.Vector(*self.start), App.Vector(*self.end)
        axis = end - start
        if (not self.name or not self.source or self.radius_mm <= 0
                or self.uncertainty_mm < 0 or axis.Length == 0):
            raise ValueError('Specify obstruction identity, source, axis, radius and uncertainty')
        return Part.makeCylinder(self.radius_mm, axis.Length, start, axis)


def read_obstructions(path):
    """Read observations of individual cylindrical spans, in millimetres."""
    with Path(path).open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream, delimiter='\t')
        if tuple(reader.fieldnames or ()) != FIELDNAMES:
            raise ValueError('Unexpected obstruction TSV columns')
        observations = []
        names = set()
        for row in reader:
            name, source = row['obstruction'], row['source']
            if None in row or any(value is None for value in row.values()) or name in names:
                raise ValueError(f'Incomplete or duplicate obstruction on line {reader.line_num}')
            values = [float(row[field]) for field in FIELDNAMES[2:]]
            observations.append(Obstruction(name.strip(), source.strip(),
                                            tuple(values[:3]), tuple(values[3:6]), *values[6:]))
            if not name or name != name.strip() or not source.strip():
                raise ValueError(f'Missing obstruction identity or source on line {reader.line_num}')
            names.add(name)
    return observations


def _package(layout):
    z = layout['support_z']
    height = layout['top_z'] - z
    radius = layout['casing_radius']
    if radius is not None:
        return Part.makeCylinder(radius, height, App.Vector(0, 0, z))
    xmin, xmax, ymin, ymax = layout['xy_bounds']
    return Part.makeBox(xmax - xmin, ymax - ymin, height, App.Vector(xmin, ymin, z))


def _compare(candidate, obstacle, uncertainty):
    # Guard against kernel roundoff at a shared face, edge or tangent point.
    distance = candidate.distToShape(obstacle)[0]
    common = candidate.common(obstacle)
    overlap = common.Volume if not common.isNull() else 0.0
    if overlap > 1e-6:  # cubic millimetres
        status = 'NOMINAL_OVERLAP'
    elif distance <= uncertainty + 1e-6:  # millimetres
        status = 'WITHIN_UNCERTAINTY'
    else:
        status = 'CLEAR_OF_OBSERVATION'
    return status, distance, overlap


def build_clearance_overlay(study, style, obstructions, rotation_deg=0.0, axial_offset_mm=0.0):
    """Return a posed native document and one result per modeled component/obstruction pair.

    The origin is the selected pin base, +Z points along the exposed pin,
    and positive rotation follows the right-hand rule about +Z.
    """
    if not math.isfinite(rotation_deg) or not math.isfinite(axial_offset_mm):
        raise ValueError('Pose must use a finite rotation and axial offset')
    obstacles = [(observation, observation.shape()) for observation in obstructions]
    doc, body, layout, references = build_drive(study, style)
    try:
        overlay = doc.addObject('App::DocumentObjectGroup', 'ClearanceOverlay')
        overlay.Label = 'Nominal static pose in the target-pin frame'
        for kind, name, value in [
            ('Angle', 'Rotation', rotation_deg),
            ('Distance', 'AxialOffset', axial_offset_mm),
            ('Distance', 'PackageAxialRemaining',
             layout['adapter'].box_depth - (layout['top_z'] + axial_offset_mm)),
        ]:
            overlay.addProperty('App::Property' + kind, name, 'Pose')
            setattr(overlay, name, value)
            overlay.setEditorMode(name, 1)

        def add_shape(name, label, shape, color, transparency):
            feature = doc.addObject('Part::Feature', name)
            feature.Label = label
            feature.Shape = shape
            overlay.addObject(feature)
            if App.GuiUp:
                feature.ViewObject.ShapeColor = color
                feature.ViewObject.Transparency = transparency

        if App.GuiUp:
            for feature in (body, doc.AxialEnvelopeGuide, doc.PinLengthGuide, *references.values()):
                feature.ViewObject.Visibility = False

        components = {'Socket': body.Shape.copy(), 'PackageEnvelope': _package(layout)}
        for name, shape in components.items():
            shape.rotate(App.Vector(), App.Vector(0, 0, 1), rotation_deg)
            shape.translate(App.Vector(0, 0, axial_offset_mm))
            add_shape('Posed' + name, name, shape, (0.6, 0.7, 0.8), 75)
        for observation, shape in obstacles:
            add_shape('Obstruction', observation.name, shape, (0.8, 0.3, 0.2), 15)
        doc.recompute()

        results = []
        for name, shape in components.items():
            if not obstacles:
                results.append((name, '', '', 'NO_OBSERVATIONS', '', '', ''))
            for observation, obstacle in obstacles:
                status, distance, overlap = _compare(shape, obstacle, observation.uncertainty_mm)
                results.append((name, observation.name, observation.source, status, distance,
                                overlap, observation.uncertainty_mm))
        return doc, results
    except Exception:
        App.closeDocument(doc.Name)
        raise


def export_clearance(directory, obstructions, rotation_deg=0.0, axial_offset_mm=0.0):
    """Write the six native overlays and their static clearance table."""
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    obstructions = tuple(obstructions)
    report = directory / 'clearance.tsv'
    with report.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(('study', 'socket', 'rotation_deg', 'axial_offset_mm',
                         'axial_remaining_mm', 'component', 'obstruction', 'source', 'result',
                         'distance_mm', 'overlap_mm3', 'uncertainty_mm'))
        for study in STUDIES:
            for socket in STYLES:
                doc, rows = build_clearance_overlay(study, socket, obstructions,
                                                    rotation_deg, axial_offset_mm)
                try:
                    doc.saveAs(str(directory / f'{study}_{socket}_clearance.FCStd'))
                    prefix = (study, socket, rotation_deg, axial_offset_mm,
                              doc.ClearanceOverlay.PackageAxialRemaining.Value)
                    writer.writerows((*prefix, *row) for row in rows)
                finally:
                    App.closeDocument(doc.Name)
    return report
