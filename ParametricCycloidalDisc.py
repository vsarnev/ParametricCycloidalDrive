# -*- coding: utf-8 -*-
"""
Parametric Cycloidal Disc  --  Autodesk Fusion add-in  (v0.8.2)
==============================================================

Generates a cycloidal-drive disc (optionally a balanced stack, plus ring pins,
output rollers and an outer housing ring) that updates automatically when its
driving user parameters change.

The cycloid math lives in cycloid.py. Units: Fusion's internal length unit is the
centimetre; every value below is cm. License: MIT.
"""

import math
import os
import re
import sys
import traceback

import adsk.core
import adsk.fusion

_HERE = os.path.dirname(os.path.realpath(__file__))
if _HERE not in sys.path:
    sys.path.append(_HERE)
import cycloid  # noqa: E402

# ---------------------------------------------------------------------------
# Globals & constants
# ---------------------------------------------------------------------------
_app = None
_ui = None
_handlers = []

_regenerating = False        # reentrancy guard for the auto-update hook
_last_signature = None       # last-built driver values, to detect real changes
_cached_exprs = None         # {key: expression} for the current disc

CREATE_CMD_ID = 'cmdCreateCycloidalDisc'
UPDATE_CMD_ID = 'cmdUpdateCycloidalDisc'
PANEL_ID = 'SolidCreatePanel'
RES_FOLDER = 'resources/CycloidalDisc'

ATTR_GROUP = 'cycloidDisc'
ATTR_PART = 'part'
ATTR_DISC_INDEX = 'discIndex'
ATTR_NUM_DISCS = 'numDiscs'
DISC_COMP_NAME = 'Cycloidal Disc'
MAX_DISCS = 6
PREVIEW_INPUT_ID = 'enablePreview'
STATUS_INPUT_ID = 'statusMsg'
DISCS_INPUT_ID = 'numDiscs'

# Command-dialog sizing (pixels). Minimum stops it shrinking below the diagram;
# initial only applies the first time (Fusion then remembers user resizes).
DIALOG_MIN_W, DIALOG_MIN_H = 360, 380
DIALOG_INIT_W, DIALOG_INIT_H = 360, 680

PART_DISC, PART_PINS, PART_ROLLERS, PART_HOUSING = 'disc', 'pins', 'rollers', 'housing'

# Driver parameters:  key, label, unit ('' == unit-less), linked-expr, fallback.
PARAM_SPECS = [
    ('gearRatio',      'Gear ratio (N:1)',         '',   'Gear_Ratio',                   '15'),
    ('eccentricity',   'Eccentricity',             'mm', 'Eccentricity',                 '2 mm'),
    ('clearance',      'Mesh clearance (print)',   'mm', 'Cycloid_Clearance',            '0 mm'),
    ('ringPinDia',     'Ring pin diameter',        'mm', 'Ring_Pin_Dia',                 '10 mm'),
    ('outerDia',       'Ring-pin pitch dia',       'mm', 'Cycloid_Outer_Diameter',       '100 mm'),
    ('thickness',      'Disc thickness',           'mm', 'Disc_Thickness',               '10 mm'),
    ('rollerPitchDia', 'Output-hole pitch dia',    'mm', 'Cycloid_Roller_Dia',           '50 mm'),
    ('numRollers',     'Output hole count',        '',   'Num_Rollers',                  '6'),
    ('rollerBearingOD', 'Output roller/bearing OD', 'mm', 'Roller_Bearing_Dia_Outer',    '10 mm'),
    ('centerBoreDia',  'Centre bore diameter',     'mm', 'Cam_Support_Bearing_Dia_Outer', '25 mm'),
    ('discGap',        'Gap between discs',        'mm', '1 mm',                         '1 mm'),
    ('housingWall',    'Housing wall thickness',   'mm', 'Housing_Wall',                 '5 mm'),
    ('pointsPerLobe',  'Points per lobe',          '',   '10',                           '10'),
]
_KEYS = [s[0] for s in PARAM_SPECS]
_LABEL = {s[0]: s[1] for s in PARAM_SPECS}
_UNIT_OF = {s[0]: s[2] for s in PARAM_SPECS}
_PREF = {s[0]: s[3] for s in PARAM_SPECS}
_FALLBACK = {s[0]: s[4] for s in PARAM_SPECS}

# Optional parts, toggled by checkboxes:  id, label, default.
BOOL_SPECS = [
    ('genPins',    'Also generate ring pins',       False),
    ('genRollers', 'Also generate output rollers',  False),
    ('genHousing', 'Also generate outer housing',   False),
]
_BOOL_LABEL = {b[0]: b[1] for b in BOOL_SPECS}
_BOOL_DEFAULT = {b[0]: b[2] for b in BOOL_SPECS}


# ===========================================================================
# Logging  (uses Fusion's own log -> Text Commands console)
# ===========================================================================
def _log(message, level='error'):
    """Write to Fusion's log. level in {'info','warning','error'}."""
    try:
        levels = {
            'info': adsk.core.LogLevels.InfoLogLevel,
            'warning': adsk.core.LogLevels.WarningLogLevel,
            'error': adsk.core.LogLevels.ErrorLogLevel,
        }
        _app.log('[Cycloidal Disc] ' + str(message),
                 levels.get(level, adsk.core.LogLevels.ErrorLogLevel),
                 adsk.core.LogTypes.ConsoleLogType)
    except Exception:
        pass


def _log_exc(context):
    """Log the current exception with a context label."""
    _log('%s\n%s' % (context, traceback.format_exc()), 'error')


# ===========================================================================
# Expression evaluation
# ===========================================================================
_UNIT_TOKENS = {'mm', 'cm', 'm', 'in', 'ft', 'deg', 'rad'}


def _resolve_expr(design, preferred, fallback):
    """Use ``preferred`` if every parameter it references exists, else the
    literal ``fallback`` (so defaults link to the user's params when present)."""
    try:
        idents = [i for i in re.findall(r'[A-Za-z_][A-Za-z0-9_]*', preferred)
                  if i not in _UNIT_TOKENS]
        if idents and any(design.allParameters.itemByName(n) is None
                          for n in idents):
            return fallback
        return preferred
    except Exception:
        return fallback


def _eval_all(design, exprs):
    """Evaluate every driver expression to a number (length -> internal cm,
    unit-less -> raw number)."""
    um = design.unitsManager
    vals = {}
    for k in _KEYS:
        expr = exprs[k]
        if _UNIT_OF[k] == '':
            try:
                vals[k] = float(expr)
            except (TypeError, ValueError):
                p = design.allParameters.itemByName(expr.strip())
                vals[k] = p.value if p is not None else um.evaluateExpression(expr, '')
        else:
            vals[k] = um.evaluateExpression(expr)
    return vals


def _signature(vals):
    return tuple(round(vals[k], 7) for k in _KEYS)


# ===========================================================================
# Geometry  (safe in normal command context; NOT inside a compute event)
# ===========================================================================
def _pt(x, y, z):
    return adsk.core.Point3D.create(x, y, z)


def build_disc_body(comp, vals, disc_index=0, num_discs=1):
    """Return one cycloidal disc of the stack as a temporary BRep body.

    Disc ``disc_index`` of ``num_discs`` is placed at eccentric phase
    ``phi = 2*pi*index/n`` (offsets balance), clocked by ``-phi/(N-1)`` so its
    lobes mesh with the fixed pins at that phase, and lifted in Z by
    ``index*(thickness+gap)``. Output holes are translated with the disc centre
    but NOT clocked, so every disc's holes stay aligned to the shared rollers.
    """
    clearance = vals['clearance']
    E = vals['eccentricity']
    thickness = vals['thickness']
    N = int(round(vals['gearRatio'])) + 1
    lobes = N - 1
    Rr = vals['ringPinDia'] / 2.0
    R = vals['outerDia'] / 2.0
    Rr_prof = Rr + clearance                       # inflate pins -> mesh gap

    # Holes carry the print clearance too (looser fit on every wall).
    centre_bore_r = vals['centerBoreDia'] / 2.0 + clearance
    hole_r = vals['rollerBearingOD'] / 2.0 + E + clearance
    pitch_r = vals['rollerPitchDia'] / 2.0

    ok, msg = cycloid.is_valid(R, Rr_prof, E, N)
    if not ok:
        raise ValueError(msg)

    ppl = max(3, int(round(vals['pointsPerLobe'])))
    pts2d = cycloid.profile_points(R, Rr_prof, E, N, num_points=ppl * max(1, lobes))

    # Placement of this disc in the stack.
    n = max(1, int(round(num_discs)))
    phi = 2.0 * math.pi * disc_index / n
    lobe_rot = 0.0 if lobes <= 0 else (-phi / lobes)
    dx, dy = E * math.cos(phi), E * math.sin(phi)
    z_off = disc_index * (thickness + vals['discGap'])
    cL, sL = math.cos(lobe_rot), math.sin(lobe_rot)

    # Draw the (clocked, offset) profile in a scratch sketch and extrude it.
    sketch = comp.sketches.add(comp.xYConstructionPlane)
    sketch.name = '__cycloid_scratch__'
    sketch.isComputeDeferred = True
    coll = adsk.core.ObjectCollection.create()
    for (x, y) in pts2d:
        coll.add(_pt(cL * x - sL * y + dx, sL * x + cL * y + dy, 0.0))
    spline = sketch.sketchCurves.sketchFittedSplines.add(coll)
    try:
        spline.isClosed = True
    except Exception:
        sketch.sketchCurves.sketchLines.addByTwoPoints(
            spline.endSketchPoint, spline.startSketchPoint)
    sketch.isComputeDeferred = False

    prof = max((p for p in sketch.profiles), key=_profile_area, default=None)
    if prof is None:
        sketch.deleteMe()
        raise RuntimeError('Cycloid spline produced no closed profile.')

    ext = comp.features.extrudeFeatures
    ext_in = ext.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    ext_in.setDistanceExtent(False, adsk.core.ValueInput.createByReal(thickness))
    feature = ext.add(ext_in)

    tbm = adsk.fusion.TemporaryBRepManager.get()
    disc = tbm.copy(feature.bodies.item(0))
    feature.deleteMe()
    sketch.deleteMe()

    # Cut the centre bore and the output holes.
    eps = max(thickness, 1.0) * 0.05
    _cut_hole(tbm, disc, dx, dy, centre_bore_r, -eps, thickness + eps)
    for k in range(int(round(vals['numRollers']))):
        a = 2.0 * math.pi * k / max(1, int(round(vals['numRollers'])))
        _cut_hole(tbm, disc, dx + pitch_r * math.cos(a), dy + pitch_r * math.sin(a),
                  hole_r, -eps, thickness + eps)

    if z_off:
        m = adsk.core.Matrix3D.create()
        m.translation = adsk.core.Vector3D.create(0.0, 0.0, z_off)
        tbm.transform(disc, m)
    return disc


def _profile_area(prof):
    try:
        return prof.areaProperties(
            adsk.fusion.CalculationAccuracy.LowCalculationAccuracy).area
    except Exception:
        return 0.0


def _cut_hole(tbm, body, cx, cy, radius, z0, z1):
    if radius <= 0:
        return
    cyl = tbm.createCylinderOrCone(_pt(cx, cy, z0), radius, _pt(cx, cy, z1), radius)
    tbm.booleanOperation(body, cyl, adsk.fusion.BooleanTypes.DifferenceBooleanType)


def _cylinders_union(centers, radius, length):
    """Union parallel cylinders (each (cx, cy), z=0..length) into one body."""
    if radius <= 0 or length <= 0 or not centers:
        return None
    tbm = adsk.fusion.TemporaryBRepManager.get()
    body = None
    for (cx, cy) in centers:
        cyl = tbm.createCylinderOrCone(_pt(cx, cy, 0.0), radius, _pt(cx, cy, length), radius)
        if body is None:
            body = cyl
        else:
            tbm.booleanOperation(body, cyl, adsk.fusion.BooleanTypes.UnionBooleanType)
    return body


def _ring_of_centers(count, pitch_radius):
    return [(pitch_radius * math.cos(2.0 * math.pi * k / count),
             pitch_radius * math.sin(2.0 * math.pi * k / count))
            for k in range(max(1, count))]


def _stack_height(vals, num_discs):
    n = max(1, int(round(num_discs)))
    return n * vals['thickness'] + (n - 1) * vals['discGap']


def build_pins_body(vals, num_discs=1):
    """Fixed ring pins: N cylinders on the pitch circle, centred on the origin,
    spanning the whole disc stack."""
    N = int(round(vals['gearRatio'])) + 1
    return _cylinders_union(_ring_of_centers(N, vals['outerDia'] / 2.0),
                            vals['ringPinDia'] / 2.0, _stack_height(vals, num_discs))


def build_rollers_body(vals, num_discs=1):
    """Output rollers on the output pitch circle, centred on the origin,
    spanning the whole disc stack."""
    n = int(round(vals['numRollers']))
    return _cylinders_union(_ring_of_centers(n, vals['rollerPitchDia'] / 2.0),
                            vals['rollerBearingOD'] / 2.0, _stack_height(vals, num_discs))


def build_housing_body(vals, num_discs=1):
    """Outer housing ring (annulus) spanning the stack.

    Its bore is sized to just clear the cycloid's maximum motion envelope,
    ``R - Rr + 2E`` (verified: the disc reaches exactly that far from the axis),
    plus the print clearance. Its outer wall wraps the ring pins (outer edge
    ``R + Rr``) by ``housingWall``. So the pins protrude from the wall into the
    bore to mesh, while the disc never touches the housing.
    """
    wall = vals['housingWall']
    height = _stack_height(vals, num_discs)
    if wall <= 0 or height <= 0:
        return None
    R = vals['outerDia'] / 2.0
    Rr = vals['ringPinDia'] / 2.0
    E = vals['eccentricity']
    bore_r = (R - Rr + 2.0 * E) + vals['clearance']
    outer_r = (R + Rr) + wall
    if outer_r <= bore_r:
        outer_r = bore_r + max(wall, 0.1)

    tbm = adsk.fusion.TemporaryBRepManager.get()
    eps = max(height, 1.0) * 0.05
    ring = tbm.createCylinderOrCone(_pt(0, 0, 0), outer_r, _pt(0, 0, height), outer_r)
    bore = tbm.createCylinderOrCone(_pt(0, 0, -eps), bore_r, _pt(0, 0, height + eps), bore_r)
    tbm.booleanOperation(ring, bore, adsk.fusion.BooleanTypes.DifferenceBooleanType)
    return ring


# Optional parts:  part-tag -> (builder, component-name).
_PART_BUILDERS = {
    PART_PINS: (build_pins_body, 'Ring Pins'),
    PART_ROLLERS: (build_rollers_body, 'Output Rollers'),
    PART_HOUSING: (build_housing_body, 'Housing Ring'),
}
# Which checkbox switches on which part.
_PART_TOGGLES = {'genPins': PART_PINS, 'genRollers': PART_ROLLERS,
                 'genHousing': PART_HOUSING}


# ===========================================================================
# Validation
# ===========================================================================
def _validate(vals):
    """Return (ok, message) for the current driver values."""
    ratio = int(round(vals['gearRatio']))
    if ratio < 2:
        return False, 'Gear ratio must be at least 2.'
    if ratio % 2 == 0:
        return False, ('Gear ratio must be ODD (you entered %d). An even lobe '
                       'count does not make a working drive — try %d or %d.'
                       % (ratio, ratio - 1, ratio + 1))
    return cycloid.is_valid(vals['outerDia'] / 2.0, vals['ringPinDia'] / 2.0,
                            vals['eccentricity'], ratio + 1)


# ===========================================================================
# Component discovery / regeneration
# ===========================================================================
def _find_all_parts(design, part_value):
    out = []
    try:
        for at in design.findAttributes(ATTR_GROUP, ATTR_PART):
            if at.value == part_value and at.parent is not None and at.parent.isValid:
                out.append(at.parent)
    except Exception:
        pass
    return out


def _find_part(design, part_value):
    parts = _find_all_parts(design, part_value)
    return parts[0] if parts else None


def _int_attr(feat, name, default):
    at = feat.attributes.itemByName(ATTR_GROUP, name)
    try:
        return int(at.value) if at else default
    except (TypeError, ValueError):
        return default


def _read_exprs(feat):
    return {k: (feat.attributes.itemByName(ATTR_GROUP, k).value
                if feat.attributes.itemByName(ATTR_GROUP, k) else _FALLBACK[k])
            for k in _KEYS}


def _swap_body(feat, body):
    feat.startEdit()
    try:
        feat.updateBody(feat.bodies.item(0), body)
    finally:
        feat.finishEdit()


def _regenerate(design, force=False):
    """Rebuild the disc(s) and any generated parts from current values.

    Returns (rebuilt, error): ``error`` is a human-readable reason when a change
    was attempted but couldn't be applied. On failure the signature is recorded
    so the same bad values aren't retried (and re-reported) every command.
    """
    global _last_signature, _cached_exprs

    discs = _find_all_parts(design, PART_DISC)
    if not discs:
        _cached_exprs = None
        return (False, None)

    exprs = _read_exprs(discs[0])
    _cached_exprs = exprs
    try:
        vals = _eval_all(design, exprs)
    except Exception as e:
        return (False, 'Could not evaluate the cycloid parameters: %s' % e)

    sig = _signature(vals)
    if not force and sig == _last_signature:
        return (False, None)

    ok, msg = _validate(vals)
    if not ok:
        _last_signature = sig
        return (False, msg)

    try:
        n_stack = _int_attr(discs[0], ATTR_NUM_DISCS, 1)
        for feat in discs:
            k = _int_attr(feat, ATTR_DISC_INDEX, 0)
            _swap_body(feat, build_disc_body(feat.parentComponent, vals, k, n_stack))
        for part, (builder, _name) in _PART_BUILDERS.items():
            feat = _find_part(design, part)
            if feat is not None:
                body = builder(vals, n_stack)
                if body is not None:
                    _swap_body(feat, body)
    except Exception as e:
        _last_signature = sig
        _log_exc('regenerate')
        return (False, 'Cycloidal disc rebuild failed: %s' % (str(e) or type(e).__name__))

    _last_signature = sig
    _log('rebuilt drive (%d disc(s))' % len(discs), 'info')
    return (True, None)


def _add_body_component(root, name, body, part):
    occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    comp = occ.component
    comp.name = name
    bf = comp.features.baseFeatures.add()
    bf.startEdit()
    comp.bRepBodies.add(body, bf)
    bf.finishEdit()
    bf.attributes.add(ATTR_GROUP, ATTR_PART, part)
    return bf


# ===========================================================================
# Create-dialog construction (tabs + groups + diagram images)
# ===========================================================================
# Single-page layout: a diagram image on top, then collapsible groups.
# Items are param keys, checkbox ids, DISCS_INPUT_ID or PREVIEW_INPUT_ID.
DIAGRAM_IMAGE = 'resources/diagram/cycloid.png'
DIALOG_GROUPS = [
    ('grpReduction', 'Reduction & profile',
        ['gearRatio', 'eccentricity', 'clearance', 'pointsPerLobe']),
    ('grpRing', 'Ring pins', ['outerDia', 'ringPinDia']),
    ('grpDisc', 'Disc body', ['thickness', 'centerBoreDia']),
    ('grpStack', 'Disc stack', [DISCS_INPUT_ID, 'discGap']),
    ('grpOutput', 'Output holes & rollers',
        ['rollerPitchDia', 'numRollers', 'rollerBearingOD', 'genRollers']),
    ('grpPins', 'Ring pin bodies', ['genPins']),
    ('grpHousing', 'Outer housing ring', ['housingWall', 'genHousing']),
    ('grpPreview', 'Preview', [PREVIEW_INPUT_ID]),
]


def _add_dialog_item(inputs, key, design):
    if key in _KEYS:
        unit = _UNIT_OF[key]
        vi = adsk.core.ValueInput.createByString(
            _resolve_expr(design, _PREF[key], _FALLBACK[key]))
        inputs.addValueInput(key, _LABEL[key], '' if unit == '' else unit, vi)
    elif key == DISCS_INPUT_ID:
        inputs.addIntegerSpinnerCommandInput(
            DISCS_INPUT_ID, 'Number of cycloid discs', 1, MAX_DISCS, 1, 2)
    elif key == PREVIEW_INPUT_ID:
        inputs.addBoolValueInput(PREVIEW_INPUT_ID, 'Live preview', True, '', True)
    elif key in _BOOL_LABEL:
        inputs.addBoolValueInput(key, _BOOL_LABEL[key], True, '', _BOOL_DEFAULT[key])


def _build_dialog(cmd, design):
    inputs = cmd.commandInputs
    # Validation banner, then the diagram image (absolute path required; PNG only).
    inputs.addTextBoxCommandInput(STATUS_INPUT_ID, '', '', 2, True)
    full = os.path.join(_HERE, DIAGRAM_IMAGE)
    if os.path.exists(full):
        try:
            inputs.addImageCommandInput('diagram', '', full)
        except Exception:
            _log('diagram image failed: %s' % DIAGRAM_IMAGE, 'warning')
    for grp_id, grp_title, items in DIALOG_GROUPS:
        grp = inputs.addGroupCommandInput(grp_id, grp_title)
        grp.isExpanded = True
        for item in items:
            _add_dialog_item(grp.children, item, design)


def _dialog_vals(design, inputs):
    """Return (exprs, vals), or (None, None) if any input isn't available yet
    (e.g. a group is collapsed or the dialog is still building)."""
    exprs = {}
    for k in _KEYS:
        inp = inputs.itemById(k)
        if inp is None:
            return None, None
        exprs[k] = inp.expression
    return exprs, _eval_all(design, exprs)


def _dialog_validate(design, inputs):
    """(ok, message) — tolerant of half-typed expressions or inputs that aren't
    reachable yet."""
    try:
        exprs, vals = _dialog_vals(design, inputs)
        if exprs is None:
            return (True, None)          # not ready — don't flag an error
    except Exception as ex:
        return (False, 'Check the parameter values: %s' % ex)
    return _validate(vals)


def _set_status(inputs, message):
    tb = inputs.itemById(STATUS_INPUT_ID)
    if tb is not None:
        tb.formattedText = (('<div style="color:#c0392b"><b>Cannot create:</b> '
                             '%s</div>' % message) if message else '')


# ===========================================================================
# Command handlers
# ===========================================================================
class CreateCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = adsk.core.Command.cast(args.command)
            design = adsk.fusion.Design.cast(_app.activeProduct)
            _build_dialog(cmd, design)
            try:
                cmd.setDialogMinimumSize(DIALOG_MIN_W, DIALOG_MIN_H)
                cmd.setDialogInitialSize(DIALOG_INIT_W, DIALOG_INIT_H)
            except Exception:
                _log('dialog sizing not applied', 'warning')
            ok, msg = _dialog_validate(design, cmd.commandInputs)
            _set_status(cmd.commandInputs, '' if ok else msg)

            for event, handler in ((cmd.execute, CreateExecuteHandler()),
                                   (cmd.executePreview, CreatePreviewHandler()),
                                   (cmd.validateInputs, CreateValidateHandler()),
                                   (cmd.inputChanged, CreateInputChangedHandler())):
                event.add(handler)
                _handlers.append(handler)
        except Exception:
            _log_exc('CreateCreated')
            if _ui:
                _ui.messageBox('Create dialog failed:\n%s' % traceback.format_exc())


class CreateValidateHandler(adsk.core.ValidateInputsEventHandler):
    def notify(self, args):
        try:
            e = adsk.core.ValidateInputsEventArgs.cast(args)
            design = adsk.fusion.Design.cast(_app.activeProduct)
            e.areInputsValid = _dialog_validate(design, e.inputs)[0]
        except Exception:
            _log_exc('CreateValidate')


class CreateInputChangedHandler(adsk.core.InputChangedEventHandler):
    def notify(self, args):
        try:
            e = adsk.core.InputChangedEventArgs.cast(args)
            design = adsk.fusion.Design.cast(_app.activeProduct)
            ok, msg = _dialog_validate(design, e.inputs)
            _set_status(e.inputs, '' if ok else msg)
        except Exception:
            _log_exc('CreateInputChanged')


class CreateExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        global _last_signature
        try:
            inputs = adsk.core.CommandEventArgs.cast(args).command.commandInputs
            design = adsk.fusion.Design.cast(_app.activeProduct)
            exprs, vals = _dialog_vals(design, inputs)
            if exprs is None:
                return

            ok, msg = _validate(vals)
            if not ok:
                if _ui:
                    _ui.messageBox(msg, 'Cycloidal Disc')
                return

            n = int(inputs.itemById(DISCS_INPUT_ID).value)
            root = design.rootComponent

            for k in range(n):
                occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
                comp = occ.component
                comp.name = DISC_COMP_NAME if n == 1 else '%s %d' % (DISC_COMP_NAME, k + 1)
                bf = comp.features.baseFeatures.add()
                bf.startEdit()
                comp.bRepBodies.add(build_disc_body(comp, vals, k, n), bf)
                bf.finishEdit()
                bf.attributes.add(ATTR_GROUP, ATTR_PART, PART_DISC)
                bf.attributes.add(ATTR_GROUP, ATTR_DISC_INDEX, str(k))
                bf.attributes.add(ATTR_GROUP, ATTR_NUM_DISCS, str(n))
                for key in _KEYS:
                    bf.attributes.add(ATTR_GROUP, key, exprs[key])

            for toggle, part in _PART_TOGGLES.items():
                if inputs.itemById(toggle).value:
                    body = _PART_BUILDERS[part][0](vals, n)
                    if body is not None:
                        _add_body_component(root, _PART_BUILDERS[part][1], body, part)

            _last_signature = _signature(vals)
            _log('created drive: ratio %d, %d disc(s)'
                 % (int(round(vals['gearRatio'])), n), 'info')
        except Exception:
            _log_exc('CreateExecute')
            if _ui:
                _ui.messageBox('Could not create cycloidal disc:\n%s'
                               % traceback.format_exc())


class CreatePreviewHandler(adsk.core.CommandEventHandler):
    """Live viewport preview; builds lightweight bodies Fusion auto-discards.
    Any failure just skips the preview without affecting commit."""
    def notify(self, args):
        try:
            inputs = adsk.core.CommandEventArgs.cast(args).command.commandInputs
            tog = inputs.itemById(PREVIEW_INPUT_ID)
            if tog is not None and not tog.value:
                return
            design = adsk.fusion.Design.cast(_app.activeProduct)
            _e, vals = _dialog_vals(design, inputs)
            if vals is None or not _validate(vals)[0]:
                return

            vals = dict(vals)
            vals['pointsPerLobe'] = min(vals['pointsPerLobe'], 8)  # snappier preview
            n = int(inputs.itemById(DISCS_INPUT_ID).value)
            root = design.rootComponent

            bodies = [build_disc_body(root, vals, k, n) for k in range(n)]
            for toggle, part in _PART_TOGGLES.items():
                if inputs.itemById(toggle).value:
                    bodies.append(_PART_BUILDERS[part][0](vals, n))

            bf = root.features.baseFeatures.add()
            bf.startEdit()
            for b in bodies:
                if b is not None:
                    root.bRepBodies.add(b, bf)
            bf.finishEdit()
        except Exception:
            _log_exc('CreatePreview')


class UpdateCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            handler = UpdateExecuteHandler()
            adsk.core.Command.cast(args.command).execute.add(handler)
            _handlers.append(handler)
        except Exception:
            _log_exc('UpdateCreated')


class UpdateExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        global _regenerating
        try:
            design = adsk.fusion.Design.cast(_app.activeProduct)
            if design is None:
                return
            _regenerating = True
            rebuilt, err = _regenerate(design, force=True)
            if err and _ui:
                _ui.messageBox(err, 'Cycloidal Disc — update failed')
            elif not rebuilt and _ui:
                _ui.messageBox('No cycloidal disc found to update. Create one first '
                               'with Solid > Create > Cycloidal Disc.', 'Cycloidal Disc')
        except Exception:
            _log_exc('UpdateExecute')
            if _ui:
                _ui.messageBox('Update failed:\n%s' % traceback.format_exc())
        finally:
            _regenerating = False


class CommandTerminatedHandler(adsk.core.ApplicationCommandEventHandler):
    """Auto-update: after any command, rebuild if a driving value changed."""
    def notify(self, args):
        global _regenerating, _cached_exprs
        if _regenerating:
            return
        try:
            design = adsk.fusion.Design.cast(_app.activeProduct)
            if design is None:
                return

            exprs = _cached_exprs
            if exprs is None:
                feat = _find_part(design, PART_DISC)
                if feat is None:
                    return
                exprs = _cached_exprs = _read_exprs(feat)

            if _signature(_eval_all(design, exprs)) == _last_signature:
                return

            _regenerating = True
            try:
                _rebuilt, err = _regenerate(design)
            finally:
                _regenerating = False
            if err and _ui:
                _ui.messageBox('%s\n\nThe cycloidal disc kept its previous geometry.'
                               % err, 'Cycloidal Disc — update skipped')
        except Exception:
            _log_exc('CommandTerminated')


# ===========================================================================
# Lifecycle
# ===========================================================================
def _add_button(cmd_defs, cmd_id, name, tooltip, handler, promote):
    existing = cmd_defs.itemById(cmd_id)
    if existing:
        existing.deleteMe()
    cdef = cmd_defs.addButtonDefinition(cmd_id, name, tooltip, RES_FOLDER)
    cdef.commandCreated.add(handler)
    _handlers.append(handler)
    panel = _ui.allToolbarPanels.itemById(PANEL_ID)
    if panel and not panel.controls.itemById(cmd_id):
        panel.controls.addCommand(cdef).isPromoted = promote


def run(context):
    global _app, _ui, _cached_exprs, _last_signature
    try:
        _app = adsk.core.Application.get()
        _ui = _app.userInterface
        cmd_defs = _ui.commandDefinitions

        _add_button(cmd_defs, CREATE_CMD_ID, 'Cycloidal Disc',
                    'Create a parametric cycloidal drive that auto-updates from '
                    'your user parameters.', CreateCreatedHandler(), True)
        _add_button(cmd_defs, UPDATE_CMD_ID, 'Update Cycloidal Disc',
                    'Rebuild the cycloidal drive from the current parameter values.',
                    UpdateCreatedHandler(), False)

        onTerm = CommandTerminatedHandler()
        _ui.commandTerminated.add(onTerm)
        _handlers.append(onTerm)

        # Prime caches if a disc already exists in this document.
        design = adsk.fusion.Design.cast(_app.activeProduct)
        if design is not None:
            feat = _find_part(design, PART_DISC)
            if feat is not None:
                _cached_exprs = _read_exprs(feat)
                _last_signature = _signature(_eval_all(design, _cached_exprs))
        _log('add-in loaded', 'info')
    except Exception:
        _log_exc('run')
        if _ui:
            _ui.messageBox('Add-in start failed:\n%s' % traceback.format_exc())


def stop(context):
    global _handlers
    try:
        panel = _ui.allToolbarPanels.itemById(PANEL_ID)
        for cid in (CREATE_CMD_ID, UPDATE_CMD_ID):
            if panel:
                ctrl = panel.controls.itemById(cid)
                if ctrl:
                    ctrl.deleteMe()
            d = _ui.commandDefinitions.itemById(cid)
            if d:
                d.deleteMe()
        _handlers = []
        _log('add-in stopped', 'info')
    except Exception:
        _log_exc('stop')
        if _ui:
            _ui.messageBox('Add-in stop failed:\n%s' % traceback.format_exc())
