"""Actual FreeCAD PartDesign builder: square and star socket alternatives.

This module MUST run inside FreeCAD. There are no mocks or proxy CAD objects.
Build each socket in a separate native document; gear coupling remains unspecified.
"""
from pathlib import Path
import math
import FreeCAD as App
import Part
import Sketcher

from cad.adapter_geometry import AdapterSpec, DEFAULT, STYLES, outline_points


def _profile(body, name, label, style, width, width_expression, height, height_expression):
    sketch = body.newObject('Sketcher::SketchObject', name)
    sketch.Label = label
    sketch.Placement.Base = App.Vector(0, 0, height)
    sketch.setExpression('Placement.Base.z', height_expression)
    unit_points = outline_points(style, 1.0)
    points = [(width*x, width*y) for x, y in unit_points]
    for index, a in enumerate(points):
        b = points[(index + 1) % len(points)]
        sketch.addGeometry(Part.LineSegment(
            App.Vector(a[0], a[1], 0), App.Vector(b[0], b[1], 0)), False)
    for index, (x, y) in enumerate(unit_points):
        sketch.addConstraint(Sketcher.Constraint(
            'Coincident', index, 2, (index + 1) % len(points), 1))
        for axis, coefficient, axis_geometry in [('X', x, -2), ('Y', y, -1)]:
            if abs(coefficient) < 1e-12:
                sketch.addConstraint(Sketcher.Constraint('PointOnObject', index, 1, axis_geometry))
            else:
                dimension = sketch.addConstraint(Sketcher.Constraint(
                    'Distance' + axis, index, 1, width*coefficient))
                sketch.setExpression(f'Constraints[{dimension}]',
                                     f'{coefficient!r} * {width_expression}')
    return sketch


def _circle(body, name, label, diameter, diameter_expression, height, height_expression):
    sketch = body.newObject('Sketcher::SketchObject', name)
    sketch.Label = label
    sketch.Placement.Base = App.Vector(0, 0, height)
    sketch.setExpression('Placement.Base.z', height_expression)
    sketch.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), diameter/2), False)
    sketch.addConstraint(Sketcher.Constraint('Coincident', 0, 3, -1, 1))
    dimension = sketch.addConstraint(Sketcher.Constraint('Diameter', 0, diameter))
    sketch.setExpression(f'Constraints[{dimension}]', diameter_expression)
    return sketch


def _length(object_, name, value, expression=None):
    object_.addProperty('App::PropertyLength', name, 'Dimensions')
    setattr(object_, name, value)
    if expression:
        object_.setExpression(name, expression)
        object_.setEditorMode(name, 1)


def _parameters(doc, spec):
    parameters = doc.addObject('App::DocumentObjectGroup', 'AdapterParameters')
    parameters.Label = 'Adapter parameters (editable, fit unverified)'
    for prop, value in [
        ('BoxDepth', spec.box_depth),
        ('ExposedPinLength', spec.exposed_pin_length),
        ('TargetEngagement', spec.target_engagement),
        ('BarrelDiameter', spec.barrel_diameter),
        ('PilotDiameter', spec.pilot_diameter),
        ('MouthAcrossFlatsUnverified', spec.mouth_across_flats),
        ('CavityDepth', spec.cavity_depth),
    ]:
        _length(parameters, prop, value)
    parameters.addProperty('App::PropertyAngle', 'WallDraft', 'Dimensions')
    parameters.WallDraft = spec.wall_draft_degrees
    _length(parameters, 'SeatedBottom', spec.seated_bottom, 'ExposedPinLength - TargetEngagement')
    _length(parameters, 'RoofAcrossFlatsUnverified', spec.roof_across_flats,
            'MouthAcrossFlatsUnverified - 2 * CavityDepth * tan(WallDraft)')
    return parameters


def _references(doc, spec):
    references = doc.addObject('App::DocumentObjectGroup', 'ReferenceEnvelope')
    references.Label = 'Reference envelope and design checks'
    p = 'AdapterParameters.'
    for prop, value, expression in [
        ('BoxDepth', spec.box_depth, p + 'BoxDepth'),
        ('ExposedPinLength', spec.exposed_pin_length, p + 'ExposedPinLength'),
        ('TargetEngagement', spec.target_engagement, p + 'TargetEngagement'),
        ('AdapterBottom', spec.seated_bottom, p + 'SeatedBottom'),
        ('AdapterTop', spec.seated_top, 'AdapterBottom + Barrel.Length + Pilot.Length'),
        ('RemainingDepthAboveAdapter', spec.remaining_axial_depth, 'BoxDepth - AdapterTop'),
        ('MouthAcrossFlatsUnverified', spec.mouth_across_flats, p + 'MouthAcrossFlatsUnverified'),
        ('RoofAcrossFlatsUnverified', spec.roof_across_flats, p + 'RoofAcrossFlatsUnverified'),
        ('BlindRoofThickness', spec.barrel_length - spec.cavity_depth, 'Barrel.Length - ' + p + 'CavityDepth'),
        ('SocketWallAtMouth', spec.barrel_diameter/2 - spec.mouth_across_flats/math.sqrt(2),
         p + 'BarrelDiameter / 2 - MouthAcrossFlatsUnverified / sqrt(2)'),
    ]:
        _length(references, prop, value, expression)
    references.addProperty('App::PropertyAngle', 'WallDraft', 'Dimensions')
    references.setExpression('WallDraft', p + 'WallDraft')
    references.setEditorMode('WallDraft', 1)
    # A native, read-only limit report survives moving the FCStd away from
    # this repository. Keep these design checks in step with AdapterSpec.validate().
    references.addProperty('App::PropertyBool', 'WithinDesignLimits', 'Checks')
    conditions = [
        'BoxDepth > 0 mm', 'ExposedPinLength > 0 mm', 'TargetEngagement > 0 mm',
        'AdapterBottom >= 0 mm', p + 'BarrelDiameter > 0 mm', 'Barrel.Length > 0 mm',
        p + 'PilotDiameter > 0 mm', p + 'PilotDiameter <= ' + p + 'BarrelDiameter',
        'Pilot.Length > 0 mm', p + 'CavityDepth > TargetEngagement',
        'BlindRoofThickness > 0 mm', 'WallDraft > 0 deg', 'WallDraft < 20 deg',
        'RoofAcrossFlatsUnverified > 0 mm', 'SocketWallAtMouth >= 1.5 mm',
        'RemainingDepthAboveAdapter >= 0 mm',
    ]
    references.setExpression('WithinDesignLimits', ' * '.join(f'({c} ? 1 : 0)' for c in conditions))
    references.setEditorMode('WithinDesignLimits', 1)
    for prop, value in [
        ('FitStatus', 'PROVISIONAL. Square/star cavity fit and tolerances await real tuning-pin measurements.'),
        ('GearCoupling', 'NOT CHOSEN; upper pilot is not a torque coupling.'),
        ('EnvelopeXY', 'UNKNOWN: only axial bounding dimension specified.'),
    ]:
        references.addProperty('App::PropertyString', prop, 'Notes')
        setattr(references, prop, value)
        references.setEditorMode(prop, 1)
    for name, label, offset, parameter in [
        ('AxialEnvelopeGuide', 'Available axial depth', 19.0, 'BoxDepth'),
        ('PinLengthGuide', 'Exposed pin', 15.0, 'ExposedPinLength'),
    ]:
        guide = doc.addObject('Part::Line', name)
        guide.Label = label
        guide.X1 = guide.X2 = offset
        guide.Y1 = guide.Y2 = guide.Z1 = 0
        guide.setExpression('Z2', p + parameter)
        references.addObject(guide)
    return references


def validate_adapter(doc):
    """Recompute and return the exportable solid of a current native document."""
    doc.recompute()
    if not doc.ReferenceEnvelope.WithinDesignLimits:
        raise ValueError('Adapter is outside its design limits')
    for feature in (doc.SocketMouth, doc.SocketRoof, doc.TaperedSocket, doc.SocketAdapter):
        if not feature.isValid():
            raise RuntimeError('FreeCAD could not recompute ' + feature.Name)
    body, cut = doc.SocketAdapter, doc.TaperedSocket
    for feature in (cut, body):
        shape = feature.Shape
        if shape.isNull() or not shape.isValid() or len(shape.Solids) != 1:
            raise RuntimeError('FreeCAD failed to generate one valid solid for ' + feature.Name)
    return body


def build_adapter(style, spec=DEFAULT, document_name=None):
    """Return (doc, body, final PartDesign subtractive loft).

    The cavity runs from the stock bottom plane to its blind roof.
    Millimetre z=0 denotes base plane below the exposed tuning pin.
    """
    if style not in STYLES:
        raise ValueError('Unsupported socket style')
    spec.validate()
    name = document_name or ('SunGear_' + style)
    if name in App.listDocuments():
        raise ValueError('Document exists; choose a new document_name')
    doc = App.newDocument(name)
    try:
        _parameters(doc, spec)
        p = 'AdapterParameters.'
        body = doc.addObject('PartDesign::Body', 'SocketAdapter')
        body.Label = style.capitalize() + ' tapered socket — unverified fit'
        barrel_profile = _circle(body, 'BarrelProfile', 'Outside barrel',
                                 spec.barrel_diameter, p + 'BarrelDiameter',
                                 spec.seated_bottom, p + 'SeatedBottom')
        doc.recompute()
        barrel = body.newObject('PartDesign::Pad', 'Barrel')
        barrel.Profile = barrel_profile
        barrel.Length = spec.barrel_length
        doc.recompute()

        pilot_profile = _circle(body, 'PilotProfile', 'Provisional coupling pilot',
                                spec.pilot_diameter, p + 'PilotDiameter',
                                spec.seated_bottom + spec.barrel_length,
                                p + 'SeatedBottom + Barrel.Length')
        doc.recompute()
        pilot = body.newObject('PartDesign::Pad', 'Pilot')
        pilot.Profile = pilot_profile
        pilot.Length = spec.pilot_length
        doc.recompute()

        # The loft starts exactly on the stock's bottom plane. FreeCAD 0.19
        # includes a 0.02-mm lead-in beyond this plane in the body's BBox,
        # so the former overrun failed the axial positioning acceptance test.
        mouth = _profile(body, 'SocketMouth', style + ' socket mouth',
                         style, spec.mouth_across_flats, p + 'MouthAcrossFlatsUnverified',
                         spec.seated_bottom, p + 'SeatedBottom')
        roof = _profile(body, 'SocketRoof', style + ' blind socket roof',
                        style, spec.roof_across_flats, p + 'RoofAcrossFlatsUnverified',
                        spec.seated_bottom + spec.cavity_depth, p + 'SeatedBottom + ' + p + 'CavityDepth')
        doc.recompute()
        cut = body.newObject('PartDesign::SubtractiveLoft', 'TaperedSocket')
        cut.Label = 'Tapered ' + style + ' cavity'
        cut.Profile = mouth
        cut.Sections = [roof]
        cut.Ruled = True
        body.Tip = cut
        _references(doc, spec)
        validate_adapter(doc)
        if App.GuiUp:
            for obj in [barrel_profile, barrel, pilot_profile, pilot, mouth, roof]:
                obj.ViewObject.Visibility = False
            cut.ViewObject.Visibility = True
            body.ViewObject.Visibility = True
            cut.ViewObject.ShapeColor = (0.73,0.78,0.84)
        return doc, body, cut
    except Exception:
        App.closeDocument(doc.Name)
        raise


def export_adapter(style, directory, spec=DEFAULT):
    """Write a native FreeCAD project and STEP, return file paths."""
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    doc, body, _ = build_adapter(style, spec)
    try:
        native = directory / ('sun_gear_adapter_' + style + '_v1.FCStd')
        step = directory / ('sun_gear_adapter_' + style + '_v1.step')
        validate_adapter(doc)
        doc.saveAs(str(native))
        # Only the adapter body, not reference guide-lines, belongs in STEP.
        Part.export([body], str(step))
        return str(native), str(step)
    finally:
        App.closeDocument(doc.Name)
