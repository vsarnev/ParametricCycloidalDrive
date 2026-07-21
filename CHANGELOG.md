# Changelog

## 0.8.3
- Removed the manual **Update Cycloidal Disc** button — the drive already
  rebuilds itself automatically when a driving parameter changes.

## 0.8.2
- Create dialog now sets a **minimum (and initial) size** so it can't shrink
  below the diagram (`setDialogMinimumSize` / `setDialogInitialSize`).

## 0.8.1
- Create dialog flattened to a **single page** of collapsible groups (tabs
  removed).
- Fixed a `'NoneType' … 'expression'` error when collapsing a group or opening
  the dialog: the validator no longer trips on inputs that aren't reachable yet.

## 0.8.0
- **Outer housing ring** (optional part). Its bore is auto-sized to clear the
  disc's maximum motion envelope (`R − Rr + 2E`) plus clearance; its wall wraps
  the ring pins by `housingWall`.
- **Tabbed, grouped create dialog** with a labelled diagram image per tab
  (placeholder PNGs in `resources/diagram/`), in the style of Fusion's own tools.
- **Fusion-native logging** via `Application.log()` to the Text Commands console
  (lifecycle, rebuilds, and errors with tracebacks); no more log file.
- Refactored for readability: data-driven dialog layout, shared part-builder
  registry, consolidated geometry helpers.

## 0.7.2
- New default parameter values (15:1, 2 mm ecc, 100 mm pitch, …).
- Print `clearance` now also loosens the centre bore and output holes, not just
  the mesh profile.
- Removed the file-based error log.

## 0.7.0
- **Explicit failure messages.** The create dialog now disables OK and shows a
  red reason (odd-ratio / geometry) as you type; auto-update and the manual
  Update button pop a message explaining *why* a change was skipped instead of
  failing silently.
- **Live-preview toggle** (checkbox in the create dialog) to disable the preview
  on weaker machines.

## 0.6.0
- **Mesh clearance parameter** (`clearance`) for printed fit — generates the
  profile as if the ring pins were `clearance` larger, so the real pins run with
  that gap. Default `0` (exact profile).
- **Ring pins and output rollers now span the full disc stack** (`n·thickness +
  (n−1)·gap`) instead of a single disc thickness.
- Removed the separate `pinLength` / `rollerLength` fields (now derived).

## 0.5.0
- **Multiple stacked discs** (1–6). Each disc is phased on the eccentric by
  `360°·k/n` and clocked by `−φ/(N−1)` to mesh, with output holes kept aligned to
  the shared rollers. Verified numerically for 1–4 discs.
- **Odd gear ratio enforced** at creation (even lobe counts rejected with a
  message).
- **Live viewport preview** (`executePreview`) while the create dialog is open.
- `discGap` parameter for axial spacing between discs.

## 0.4.0
- Optional **ring pins** and **output rollers** generation via checkboxes, each
  as its own component.
- Output-hole diameter now derived as `rollerBearingOD + 2·E` (was a manual
  field).

## 0.3.0
- Corrected sizing: `outerDia` is treated as the ring-pin **pitch** diameter, so
  the disc meshes against the pin inner surfaces (mean dia = pitch − pin dia).
- Disc offset by `E` into its true orbit position.
- Resolution changed to **points-per-lobe** (default 12), replacing a fixed 1500.

## 0.2.0
- Reworked from a Custom Feature to a **base feature + `commandTerminated`
  auto-update** (the Custom Feature compute sandbox forbids building splined
  geometry). Added a manual **Update** button.

## 0.1.0
- Initial Custom Feature prototype and verified cycloid math (`cycloid.py`).
