# -*- coding: utf-8 -*-
"""
Parametric Cycloidal Disc  --  Autodesk Fusion add-in  (v0.7)
=============================================================

Creates a cycloidal-drive disc that **updates automatically when its driving
user parameters change** -- no button to press, no script to re-run.

Design note (why v0.2 does NOT use a Custom Feature)
----------------------------------------------------
v0.1 used the Custom Features API. That failed: Fusion runs a custom feature's
``customFeatureCompute`` event in a restricted sandbox that does **not** allow
creating sketches/extrudes, and a splined disc can't be built as a temporary
B-Rep body without them (``TemporaryBRepManager`` has no spline-extrude). So the
disc is now a plain **base feature**, and the rebuild is driven from a
``commandTerminated`` handler -- i.e. in normal command context, where creating
geometry is always allowed. On every command we cheaply re-evaluate the driving
expressions; if any value changed, we regenerate the body with
``BaseFeature.updateBody`` (which preserves body identity, so downstream
references/joints survive). A manual **Update Cycloidal Disc** button does the
same thing on demand, as a guaranteed fallback.

The cycloid math lives in ``cycloid.py`` (pure standard-library Python).

Units: Fusion internal length unit is the centimetre; every value below is cm.
License: MIT.
"""

import os
import sys
import re
import math
import traceback
import adsk.core
import adsk.fusion

_HERE = os.path.dirname(os.path.realpath(__file__))
if _HERE not in sys.path:
    sys.path.append(_HERE)
import cycloid  # noqa: E402


# ---------------------------------------------------------------------------
# Globals
# ---------------------------------------------------------------------------
_app = None
_ui = None
_handlers = []

_regenerating = False        # reentrancy guard for the auto-update hook
_last_signature = None       # tuple of evaluated driver values, to detect change
_cached_exprs = None         # {key: expression} for the current disc

CREATE_CMD_ID = 'cmdCreateCycloidalDisc'
UPDATE_CMD_ID = 'cmdUpdateCycloidalDisc'
PANEL_ID = 'SolidCreatePanel'
RES_FOLDER = 'resources/CycloidalDisc'

ATTR_GROUP = 'cycloidDisc'
ATTR_IS_DISC = 'isDisc'
ATTR_PART = 'part'
ATTR_DISC_INDEX = 'discIndex'
ATTR_NUM_DISCS = 'numDiscs'
DISC_COMP_NAME = 'Cycloidal Disc'
MAX_DISCS = 6
PREVIEW_INPUT_ID = 'enablePreview'
STATUS_INPUT_ID = 'statusMsg'

# key, label, unit ('' == unit-less), default preferred expression, fallback
PARAM_SPECS = [
    ('gearRatio',      'Gear ratio (N:1)',        '',   'Gear_Ratio',                       '9'),
    ('eccentricity',   'Eccentricity',            'mm', 'Eccentricity',                     '1.5 mm'),
    ('clearance',      'Mesh clearance (print)',  'mm', 'Cycloid_Clearance',                '0 mm'),
    ('ringPinDia',     'Ring pin diameter',       'mm', 'Ring_Pin_Dia',                     '7.2 mm'),
    ('outerDia',       'Ring-pin pitch dia',      'mm', 'Cycloid_Outer_Diameter',           '81.6 mm'),
    ('thickness',      'Disc thickness',          'mm', 'Disc_Thickness',                   '10 mm'),
    ('rollerPitchDia', 'Output-hole pitch dia',   'mm', 'Cycloid_Roller_Dia',               '42 mm'),
    ('numRollers',     'Output hole count',       '',   'Num_Rollers',                      '6'),
    ('rollerBearingOD','Output roller/bearing OD', 'mm', 'Roller_Bearing_Dia_Outer',        '10 mm'),
    ('centerBoreDia',  'Centre bore diameter',    'mm', 'Cam_Support_Bearing_Dia_Outer',    '22 mm'),
    ('discGap',        'Gap between discs',       'mm', '1 mm',                             '1 mm'),
    ('pointsPerLobe',  'Points per lobe',         '',   '12',                               '12'),
]
_KEYS = [s[0] for s in PARAM_SPECS]
_UNIT_OF = {s[0]: s[2] for s in PARAM_SPECS}
_FALLBACK = {s[0]: s[4] for s in PARAM_SPECS}

# Optional parts, toggled by checkboxes in the create dialog. The output-hole
# diameter is derived (bearing OD + 2*E), never a field the user maintains.
BOOL_SPECS = [
    ('genPins',    'Also generate ring pins',        False),
    ('genRollers', 'Also generate output rollers',   False),
]
PART_DISC, PART_PINS, PART_ROLLERS = 'disc', 'pins', 'rollers'


# ===========================================================================
# Logging
# ===========================================================================
def _log_error(context, exc_text):
    try:
        with open(os.path.join(_HERE, 'cycloid_last_error.log'), 'w') as f:
            f.write('[{}]\n{}\n'.format(context, exc_text))
    except Exception:
        pass


# ===========================================================================
# Expression evaluation
# ===========================================================================
_UNIT_TOKENS = {'mm', 'cm', 'm', 'in', 'ft', 'deg', 'rad'}


def _resolve_expr(design, preferred, fallback):
    """Use ``preferred`` if every identifier it references exists as a
    parameter in this design, else the literal ``fallback``."""
    try:
        idents = [i for i in re.findall(r'[A-Za-z_][A-Za-z0-9_]*', preferred)
                  if i not in _UNIT_TOKENS]
        if not idents:
            return preferred
        for name in idents:
            if design.allParameters.itemByName(name) is None:
                return fallback
        return preferred
    except Exception:
        return fallback


def _eval_expr(design, key, expr):
    """Evaluate one driver expression to a number.

    Length keys -> centimetres (Fusion internal). Unit-less keys -> raw number.
    Robust to plain literals, bare parameter names, and arithmetic.
    """
    if _UNIT_OF[key] == '':
        # unit-less
        try:
            return float(expr)
        except (TypeError, ValueError):
            pass
        p = design.allParameters.itemByName(expr.strip())
        if p is not None:
            return p.value
        # Last resort: evaluate treating bare numbers as unit-less.
        return design.unitsManager.evaluateExpression(expr, '')
    # length -> internal cm
    return design.unitsManager.evaluateExpression(expr)


def _eval_all(design, exprs):
    return {k: _eval_expr(design, k, exprs[k]) for k in _KEYS}


def _signature(vals):
    # round to avoid float jitter re-triggering
    return tuple(round(vals[k], 7) for k in _KEYS)


# ===========================================================================
# Geometry  (safe in normal command context; NOT inside a compute event)
# ===========================================================================
def build_disc_body(comp, vals, disc_index=0, num_discs=1):
    """Return one cycloidal disc as a temporary ``BRepBody``.

    For a stack of ``num_discs`` discs, disc ``disc_index`` (0-based) is:
      * placed at eccentric phase ``phi = 2*pi*index/num_discs`` (so the discs'
        eccentric offsets balance) -> centre at E-angle-phi,
      * clocked by ``-phi/(N-1)`` so its lobes mesh with the fixed pins at that
        phase (verified numerically for 1-4 discs),
      * stacked in Z by ``index * (thickness + discGap)``.

    Crucially the output-pin holes are placed at their STANDARD angular
    positions (translated with the disc centre but NOT clocked), so every disc's
    holes stay aligned with the single set of output rollers.
    """
    gearRatio = vals['gearRatio']; E = vals['eccentricity']
    ringPinDia = vals['ringPinDia']; outerDia = vals['outerDia']
    thickness = vals['thickness']; rollerPitchDia = vals['rollerPitchDia']
    numRollers = int(round(vals['numRollers']))
    centerBoreDia = vals['centerBoreDia']
    discGap = vals.get('discGap', 0.0)
    # Output hole = roller/bearing OD plus orbit clearance (E on every side).
    rollerHoleDia = vals['rollerBearingOD'] + 2.0 * E

    N = int(round(gearRatio)) + 1
    lobes = N - 1
    Rr = ringPinDia / 2.0
    R = outerDia / 2.0

    # Mesh clearance for printed fit: generate the profile as if the pins were
    # `clearance` larger, so the real (smaller) pins run with that gap. The
    # physical ring-pin bodies still use the true Rr.
    clearance = vals.get('clearance', 0.0)
    Rr_prof = Rr + clearance

    ppl = max(3, int(round(vals['pointsPerLobe'])))
    resolution = ppl * max(1, lobes)

    ok, msg = cycloid.is_valid(R, Rr_prof, E, N)
    if not ok:
        raise ValueError(msg)

    pts2d = cycloid.profile_points(R, Rr_prof, E, N, num_points=resolution)

    # Per-disc placement in the stack.
    n = max(1, int(round(num_discs)))
    phi = 2.0 * math.pi * disc_index / n
    lobe_rot = 0.0 if lobes <= 0 else (-phi / lobes)
    dx, dy = E * math.cos(phi), E * math.sin(phi)     # eccentric offset
    z_off = disc_index * (thickness + discGap)
    cL, sL = math.cos(lobe_rot), math.sin(lobe_rot)

    sketch = comp.sketches.add(comp.xYConstructionPlane)
    sketch.name = '__cycloid_scratch__'
    sketch.isComputeDeferred = True
    coll = adsk.core.ObjectCollection.create()
    for (x, y) in pts2d:
        # rotate the lobe profile by lobe_rot, then translate to the disc centre
        coll.add(adsk.core.Point3D.create(
            cL * x - sL * y + dx, sL * x + cL * y + dy, 0.0))
    spline = sketch.sketchCurves.sketchFittedSplines.add(coll)
    try:
        spline.isClosed = True
    except Exception:
        sketch.sketchCurves.sketchLines.addByTwoPoints(
            spline.endSketchPoint, spline.startSketchPoint)
    sketch.isComputeDeferred = False

    prof = None
    best = -1.0
    for p in sketch.profiles:
        try:
            a = p.areaProperties(
                adsk.fusion.CalculationAccuracy.LowCalculationAccuracy).area
        except Exception:
            a = 0.0
        if a > best:
            best = a
            prof = p
    if prof is None:
        sketch.deleteMe()
        raise RuntimeError('Cycloid spline produced no closed profile.')

    extrudes = comp.features.extrudeFeatures
    extInput = extrudes.createInput(
        prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    extInput.setDistanceExtent(
        False, adsk.core.ValueInput.createByReal(thickness))
    ext = extrudes.add(extInput)

    tbm = adsk.fusion.TemporaryBRepManager.get()
    disc = tbm.copy(ext.bodies.item(0))

    ext.deleteMe()
    sketch.deleteMe()

    eps = max(thickness, 1.0) * 0.05
    z0, z1 = -eps, thickness + eps

    def cut(cx, cy, radius):
        if radius <= 0:
            return
        cyl = tbm.createCylinderOrCone(
            adsk.core.Point3D.create(cx, cy, z0), radius,
            adsk.core.Point3D.create(cx, cy, z1), radius)
        tbm.booleanOperation(disc, cyl,
                             adsk.fusion.BooleanTypes.DifferenceBooleanType)

    # Centre bore and output holes travel with the disc centre (dx, dy) but are
    # NOT clocked, so they stay aligned with the shared output rollers.
    cut(dx, dy, centerBoreDia / 2.0)
    hole_r = rollerHoleDia / 2.0
    pitch_r = rollerPitchDia / 2.0
    for k in range(numRollers):
        a = 2.0 * math.pi * k / numRollers
        cut(dx + pitch_r * math.cos(a), dy + pitch_r * math.sin(a), hole_r)

    # Lift the disc to its layer in the stack.
    if z_off:
        mat = adsk.core.Matrix3D.create()
        mat.translation = adsk.core.Vector3D.create(0.0, 0.0, z_off)
        tbm.transform(disc, mat)

    return disc


def _cylinders_union(centers, radius, length):
    """Union a set of parallel cylinders (each (cx, cy), from z=0 to z=length)
    into one temporary ``BRepBody`` with one lump per cylinder."""
    if radius <= 0 or length <= 0 or not centers:
        return None
    tbm = adsk.fusion.TemporaryBRepManager.get()
    body = None
    for (cx, cy) in centers:
        cyl = tbm.createCylinderOrCone(
            adsk.core.Point3D.create(cx, cy, 0.0), radius,
            adsk.core.Point3D.create(cx, cy, length), radius)
        if body is None:
            body = cyl
        else:
            tbm.booleanOperation(body, cyl,
                                 adsk.fusion.BooleanTypes.UnionBooleanType)
    return body


def _stack_height(vals, num_discs):
    """Total axial height of a disc stack: n discs plus (n-1) gaps."""
    n = max(1, int(round(num_discs)))
    return n * vals['thickness'] + (n - 1) * vals.get('discGap', 0.0)


def build_pins_body(vals, num_discs=1):
    """Ring pins as one body: N cylinders on the pitch circle, centred on the
    ORIGIN (they belong to the fixed ring, not the orbiting disc). Length spans
    the whole disc stack."""
    N = int(round(vals['gearRatio'])) + 1
    Rr = vals['ringPinDia'] / 2.0
    R = vals['outerDia'] / 2.0
    centers = []
    for k in range(N):
        a = 2.0 * math.pi * k / N
        centers.append((R * math.cos(a), R * math.sin(a)))
    return _cylinders_union(centers, Rr, _stack_height(vals, num_discs))


def build_rollers_body(vals, num_discs=1):
    """Output rollers as one body: cylinders on the output pitch circle, centred
    on the ORIGIN (they belong to the output flange, not the disc). Length spans
    the whole disc stack."""
    n = int(round(vals['numRollers']))
    rr = vals['rollerBearingOD'] / 2.0
    pitch_r = vals['rollerPitchDia'] / 2.0
    centers = []
    for k in range(n):
        a = 2.0 * math.pi * k / n
        centers.append((pitch_r * math.cos(a), pitch_r * math.sin(a)))
    return _cylinders_union(centers, rr, _stack_height(vals, num_discs))


# Which builder + component name goes with each optional part.
_PART_BUILDERS = {
    PART_PINS: (build_pins_body, 'Ring Pins'),
    PART_ROLLERS: (build_rollers_body, 'Output Rollers'),
}


# ===========================================================================
# Disc discovery / regeneration
# ===========================================================================
def _find_all_parts(design, part_value):
    """Return all tagged base features for a part ('disc'/'pins'/'rollers')."""
    out = []
    try:
        for at in design.findAttributes(ATTR_GROUP, ATTR_PART):
            if at.value == part_value:
                parent = at.parent
                if parent is not None and parent.isValid:
                    out.append(parent)
    except Exception:
        pass
    return out


def _find_part(design, part_value):
    parts = _find_all_parts(design, part_value)
    return parts[0] if parts else None


def _find_disc_base_feature(design):
    return _find_part(design, PART_DISC)


def _int_attr(feat, name, default):
    at = feat.attributes.itemByName(ATTR_GROUP, name)
    try:
        return int(at.value) if at else default
    except (TypeError, ValueError):
        return default


def _read_exprs(baseFeat):
    exprs = {}
    for k in _KEYS:
        at = baseFeat.attributes.itemByName(ATTR_GROUP, k)
        exprs[k] = at.value if at else _FALLBACK[k]
    return exprs


def _swap_body(baseFeat, newBody):
    baseFeat.startEdit()
    try:
        baseFeat.updateBody(baseFeat.bodies.item(0), newBody)
    finally:
        baseFeat.finishEdit()


def _regenerate(design, force=False):
    """Rebuild the disc — and any generated pins/rollers — from the current
    parameter values.

    Returns ``(rebuilt, error)``: ``rebuilt`` is True if geometry was updated;
    ``error`` is a human-readable reason string when a change was attempted but
    could not be applied (invalid values or a build failure), else None. On any
    failure the current signature is recorded so we don't retry — and re-notify —
    the same bad values every subsequent command.
    """
    global _last_signature, _cached_exprs

    discFeats = _find_all_parts(design, PART_DISC)
    if not discFeats:
        _cached_exprs = None
        return (False, None)

    exprs = _read_exprs(discFeats[0])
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
        _last_signature = sig      # processed; wait for the next change
        return (False, msg)

    try:
        # Every disc in the stack (each knows its index + the total count).
        n_stack = _int_attr(discFeats[0], ATTR_NUM_DISCS, 1)
        for feat in discFeats:
            k = _int_attr(feat, ATTR_DISC_INDEX, 0)
            n = _int_attr(feat, ATTR_NUM_DISCS, n_stack)
            _swap_body(feat, build_disc_body(feat.parentComponent, vals, k, n))

        # Optional parts, rebuilt only if they were generated (span the stack).
        for part, (builder, _name) in _PART_BUILDERS.items():
            feat = _find_part(design, part)
            if feat is not None:
                body = builder(vals, n_stack)
                if body is not None:
                    _swap_body(feat, body)
    except Exception as e:
        _last_signature = sig
        _log_error('regenerate', traceback.format_exc())
        return (False, 'Cycloidal disc rebuild failed: %s'
                % (str(e) or type(e).__name__))

    _last_signature = sig
    return (True, None)


# ===========================================================================
# Validation + shared builders
# ===========================================================================
def _validate(vals):
    """Return (ok, message) for the current driver values."""
    ratio = int(round(vals['gearRatio']))
    if ratio < 2:
        return False, 'Gear ratio must be at least 2.'
    if ratio % 2 == 0:
        return False, (
            'Gear ratio must be ODD (you entered %d). An even lobe count does '
            'not produce a working cycloidal drive in practice — try %d or %d.'
            % (ratio, ratio - 1, ratio + 1))
    N = ratio + 1
    ok, msg = cycloid.is_valid(vals['outerDia'] / 2.0, vals['ringPinDia'] / 2.0,
                               vals['eccentricity'], N)
    return (ok, msg)


def _add_body_component(root, name, body, tags):
    """Create a named component holding ``body`` in a base feature, tagged with
    the given attribute dict."""
    occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    comp = occ.component
    comp.name = name
    bf = comp.features.baseFeatures.add()
    bf.startEdit()
    comp.bRepBodies.add(body, bf)
    bf.finishEdit()
    for k, v in tags.items():
        bf.attributes.add(ATTR_GROUP, k, v)
    return comp, bf


def _dialog_vals(design, inputs):
    exprs = {k: inputs.itemById(k).expression for k in _KEYS}
    return exprs, _eval_all(design, exprs)


def _dialog_validate(design, inputs):
    """(ok, message) for the current dialog state — tolerant of half-typed
    expressions while the user is editing."""
    try:
        _e, vals = _dialog_vals(design, inputs)
    except Exception as ex:
        return (False, 'Check the parameter values: %s' % ex)
    return _validate(vals)


def _set_status(inputs, message):
    """Show/clear the red validation message in the dialog's status box."""
    tb = inputs.itemById(STATUS_INPUT_ID)
    if tb is None:
        return
    if message:
        tb.formattedText = ('<div style="color:#c0392b"><b>Cannot create:</b> '
                            '%s</div>' % message)
    else:
        tb.formattedText = ''


# ===========================================================================
# Create command
# ===========================================================================
class CreateCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = adsk.core.Command.cast(args.command)
            design = adsk.fusion.Design.cast(_app.activeProduct)
            inputs = cmd.commandInputs
            for key, label, unit, def_expr, fb in PARAM_SPECS:
                expr = _resolve_expr(design, def_expr, fb)
                vi = adsk.core.ValueInput.createByString(expr)
                inputs.addValueInput(key, label, '' if unit == '' else unit, vi)
            inputs.addIntegerSpinnerCommandInput(
                'numDiscs', 'Number of cycloid discs', 1, MAX_DISCS, 1, 2)
            for bid, blabel, bdefault in BOOL_SPECS:
                inputs.addBoolValueInput(bid, blabel, True, '', bdefault)
            inputs.addBoolValueInput(
                PREVIEW_INPUT_ID, 'Live preview', True, '', True)
            # Read-only status line for validation messages.
            inputs.addTextBoxCommandInput(STATUS_INPUT_ID, '', '', 2, True)

            # Seed the status line from the starting values.
            ok, msg = _dialog_validate(design, inputs)
            _set_status(inputs, '' if ok else msg)

            onExec = CreateExecuteHandler()
            cmd.execute.add(onExec)
            _handlers.append(onExec)
            onPrev = CreatePreviewHandler()
            cmd.executePreview.add(onPrev)
            _handlers.append(onPrev)
            onValidate = CreateValidateHandler()
            cmd.validateInputs.add(onValidate)
            _handlers.append(onValidate)
            onChanged = CreateInputChangedHandler()
            cmd.inputChanged.add(onChanged)
            _handlers.append(onChanged)
        except Exception:
            _log_error('CreateCreated', traceback.format_exc())
            if _ui:
                _ui.messageBox('Create dialog failed:\n{}'
                               .format(traceback.format_exc()))


class CreateValidateHandler(adsk.core.ValidateInputsEventHandler):
    """Gate the OK button on validity (odd ratio, geometry)."""
    def notify(self, args):
        try:
            eventArgs = adsk.core.ValidateInputsEventArgs.cast(args)
            design = adsk.fusion.Design.cast(_app.activeProduct)
            eventArgs.areInputsValid = _dialog_validate(design, eventArgs.inputs)[0]
        except Exception:
            _log_error('CreateValidate', traceback.format_exc())


class CreateInputChangedHandler(adsk.core.InputChangedEventHandler):
    """Update the red status message as the user edits."""
    def notify(self, args):
        try:
            eventArgs = adsk.core.InputChangedEventArgs.cast(args)
            inputs = eventArgs.inputs
            design = adsk.fusion.Design.cast(_app.activeProduct)
            ok, msg = _dialog_validate(design, inputs)
            _set_status(inputs, '' if ok else msg)
        except Exception:
            _log_error('CreateInputChanged', traceback.format_exc())


class CreateExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        global _last_signature
        try:
            inputs = adsk.core.CommandEventArgs.cast(args).command.commandInputs
            design = adsk.fusion.Design.cast(_app.activeProduct)
            exprs, vals = _dialog_vals(design, inputs)

            ok, msg = _validate(vals)
            if not ok:
                if _ui:
                    _ui.messageBox(msg, 'Cycloidal Disc')
                return

            n = int(inputs.itemById('numDiscs').value)
            root = design.rootComponent

            # One component per disc in the stack. Store the driving expressions
            # (and this disc's index + the total) on every disc's base feature.
            for k in range(n):
                occ = root.occurrences.addNewComponent(
                    adsk.core.Matrix3D.create())
                comp = occ.component
                comp.name = DISC_COMP_NAME if n == 1 \
                    else '%s %d' % (DISC_COMP_NAME, k + 1)
                body = build_disc_body(comp, vals, k, n)
                bf = comp.features.baseFeatures.add()
                bf.startEdit()
                comp.bRepBodies.add(body, bf)
                bf.finishEdit()
                bf.attributes.add(ATTR_GROUP, ATTR_PART, PART_DISC)
                bf.attributes.add(ATTR_GROUP, ATTR_DISC_INDEX, str(k))
                bf.attributes.add(ATTR_GROUP, ATTR_NUM_DISCS, str(n))
                if k == 0:
                    bf.attributes.add(ATTR_GROUP, ATTR_IS_DISC, '1')
                for key in _KEYS:
                    bf.attributes.add(ATTR_GROUP, key, exprs[key])

            # Optional parts per the checkboxes (span the full stack).
            if inputs.itemById('genPins').value:
                b = build_pins_body(vals, n)
                if b is not None:
                    _add_body_component(root, 'Ring Pins', b,
                                        {ATTR_PART: PART_PINS})
            if inputs.itemById('genRollers').value:
                b = build_rollers_body(vals, n)
                if b is not None:
                    _add_body_component(root, 'Output Rollers', b,
                                        {ATTR_PART: PART_ROLLERS})

            _last_signature = _signature(vals)
        except Exception:
            _log_error('CreateExecute', traceback.format_exc())
            if _ui:
                _ui.messageBox('Could not create cycloidal disc:\n{}'
                               .format(traceback.format_exc()))


class CreatePreviewHandler(adsk.core.CommandEventHandler):
    """Live viewport preview while the dialog is open. Builds lightweight bodies
    in the root component; Fusion auto-discards them, then runs execute on OK.
    Wrapped so any failure just skips the preview without affecting commit."""
    def notify(self, args):
        try:
            inputs = adsk.core.CommandEventArgs.cast(args).command.commandInputs
            # Respect the live-preview toggle (off = lighter on weak machines).
            tog = inputs.itemById(PREVIEW_INPUT_ID)
            if tog is not None and not tog.value:
                return
            design = adsk.fusion.Design.cast(_app.activeProduct)
            _exprs, vals = _dialog_vals(design, inputs)
            if not _validate(vals)[0]:
                return

            # Cap resolution so dragging inputs stays responsive.
            pv = dict(vals)
            pv['pointsPerLobe'] = min(vals['pointsPerLobe'], 8)
            n = int(inputs.itemById('numDiscs').value)
            root = design.rootComponent

            bodies = [build_disc_body(root, pv, k, n) for k in range(n)]
            if inputs.itemById('genPins').value:
                bodies.append(build_pins_body(pv, n))
            if inputs.itemById('genRollers').value:
                bodies.append(build_rollers_body(pv, n))

            bf = root.features.baseFeatures.add()
            bf.startEdit()
            for b in bodies:
                if b is not None:
                    root.bRepBodies.add(b, bf)
            bf.finishEdit()
            # Leave isValidResult = False so Fusion discards this and runs
            # execute (which builds the real, named components) on OK.
        except Exception:
            _log_error('CreatePreview', traceback.format_exc())


# ===========================================================================
# Manual update command
# ===========================================================================
class UpdateCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = adsk.core.Command.cast(args.command)
            onExec = UpdateExecuteHandler()
            cmd.execute.add(onExec)
            _handlers.append(onExec)
        except Exception:
            _log_error('UpdateCreated', traceback.format_exc())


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
                _ui.messageBox('No cycloidal disc found to update. Create one '
                               'first with Solid > Create > Cycloidal Disc.',
                               'Cycloidal Disc')
        except Exception:
            _log_error('UpdateExecute', traceback.format_exc())
            if _ui:
                _ui.messageBox('Update failed:\n{}'.format(traceback.format_exc()))
        finally:
            _regenerating = False


# ===========================================================================
# Auto-update: regenerate whenever a driving value changes
# ===========================================================================
class CommandTerminatedHandler(adsk.core.ApplicationCommandEventHandler):
    def notify(self, args):
        global _regenerating, _cached_exprs
        if _regenerating:
            return
        try:
            design = adsk.fusion.Design.cast(_app.activeProduct)
            if design is None:
                return

            # Fast path: re-evaluate cached expressions; only hit disc discovery
            # + rebuild when the signature actually moved.
            exprs = _cached_exprs
            if exprs is None:
                baseFeat = _find_disc_base_feature(design)
                if baseFeat is None:
                    return
                exprs = _read_exprs(baseFeat)
                _cached_exprs = exprs

            vals = _eval_all(design, exprs)
            if _signature(vals) == _last_signature:
                return

            _regenerating = True
            try:
                _rebuilt, err = _regenerate(design)
            finally:
                _regenerating = False
            # Tell the user *why* a just-changed value didn't take. Fires once
            # per bad change (the signature is recorded so it won't repeat).
            if err and _ui:
                _ui.messageBox(
                    '%s\n\nThe cycloidal disc kept its previous geometry.'
                    % err, 'Cycloidal Disc — update skipped')
        except Exception:
            _log_error('CommandTerminated', traceback.format_exc())


# ===========================================================================
# Lifecycle
# ===========================================================================
def _add_button(cmdDefs, cmd_id, name, tooltip, created_handler, promote):
    existing = cmdDefs.itemById(cmd_id)
    if existing:
        existing.deleteMe()
    cdef = cmdDefs.addButtonDefinition(cmd_id, name, tooltip, RES_FOLDER)
    cdef.commandCreated.add(created_handler)
    _handlers.append(created_handler)
    panel = _ui.allToolbarPanels.itemById(PANEL_ID)
    if panel and not panel.controls.itemById(cmd_id):
        ctrl = panel.controls.addCommand(cdef)
        ctrl.isPromoted = promote
    return cdef


def run(context):
    global _app, _ui, _cached_exprs, _last_signature
    try:
        _app = adsk.core.Application.get()
        _ui = _app.userInterface
        cmdDefs = _ui.commandDefinitions

        _add_button(cmdDefs, CREATE_CMD_ID, 'Cycloidal Disc',
                    'Create a parametric cycloidal drive disc that auto-updates '
                    'from your user parameters.', CreateCreatedHandler(), True)
        _add_button(cmdDefs, UPDATE_CMD_ID, 'Update Cycloidal Disc',
                    'Rebuild the cycloidal disc from the current parameter '
                    'values.', UpdateCreatedHandler(), False)

        onTerm = CommandTerminatedHandler()
        _ui.commandTerminated.add(onTerm)
        _handlers.append(onTerm)

        # Prime the cached expressions if a disc already exists in this doc.
        design = adsk.fusion.Design.cast(_app.activeProduct)
        if design is not None:
            bf = _find_disc_base_feature(design)
            if bf is not None:
                _cached_exprs = _read_exprs(bf)
                # Prime the signature so a reload doesn't force a rebuild.
                _last_signature = _signature(_eval_all(design, _cached_exprs))
    except Exception:
        _log_error('run', traceback.format_exc())
        if _ui:
            _ui.messageBox('Add-in start failed:\n{}'.format(traceback.format_exc()))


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
    except Exception:
        _log_error('stop', traceback.format_exc())
        if _ui:
            _ui.messageBox('Add-in stop failed:\n{}'.format(traceback.format_exc()))
