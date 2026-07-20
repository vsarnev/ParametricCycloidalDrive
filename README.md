# Parametric Cycloidal Disc — Fusion Add-in

A Fusion (360) add-in that generates a cycloidal-drive disc (optionally a stack
of them, plus the ring pins and output rollers) that **recomputes automatically
when the user parameters that drive it change**. Edit `Eccentricity`,
`Gear_Ratio`, `Cycloid_Outer_Diameter`, … in the Parameters dialog and the
geometry regenerates on its own — no script to re-run, no button to press — and a
**live viewport preview** shows the result as you fill in the create dialog.

![cycloid preview](docs/cycloid_preview.png)

## Why this exists

Fusion has **no native equation-driven curve tool**, so the usual way to draw a
cycloidal disc is a *script* (e.g.
[woodenCaliper/CycloidalDrive](https://github.com/woodenCaliper/CycloidalDrive)).
A script runs once and drops a static, fitted spline into a sketch — it has no
memory of the equation, so changing a parameter can't move it. And you can't
"fix" that after the fact: the parametric relationship only ever lived inside the
script.

You also can't build the true profile from stock features. The disc outline is
the *envelope* of the ring pins as the disc rolls, and that rolling is a
**two-component motion** — the disc centre orbits the ring centre *and* the disc
spins about its own centre, about two different centres, at once. No single
Fusion pattern (circular = one axis of rotation, rectangular = translation only)
reproduces it, so a hand-built boolean envelope either needs an equation-driven
path (unsupported) or a script to place the cuts.

### Why not a Custom Feature? (v0.1 → v0.2)

v0.1 used Fusion's Custom Features API. It failed at `customFeatures.add()`:
Fusion runs a custom feature's `customFeatureCompute` event in a **restricted
sandbox that forbids creating sketches/extrudes**, and a splined disc can't be
built as a temporary B-Rep body without them (`TemporaryBRepManager` has no
spline-extrude). So the geometry rebuild threw, and the feature wouldn't commit.

**v0.2 runs the rebuild in normal command context instead**, where creating
geometry is always allowed:

* The disc is a plain **base feature** (a B-Rep body Fusion can swap in place
  with `updateBody`, which preserves identity so downstream joints/references
  survive).
* An **auto-update hook** (`UserInterface.commandTerminated`) fires after every
  command. It cheaply re-evaluates the driving expressions; only when a value
  actually changed does it rebuild the body. Net effect: edit a user parameter,
  and the disc updates on its own.
* A **manual "Update Cycloidal Disc" button** does the same rebuild on demand —
  a guaranteed fallback if the automatic hook ever misbehaves on your setup.

## What it does

* Adds **Cycloidal Disc** (create) and **Update Cycloidal Disc** buttons to the
  *Solid → Create* panel.
* On create, builds each disc (cycloid outline + centre bore + output-pin holes)
  as a base-feature body in its own component, tagged with the driving
  **expressions** (each linked to your user parameters when they exist).
* Treats `Cycloid_Outer_Diameter` as the **ring-pin pitch diameter** and derives
  the whole profile from it plus the ring-pin diameter — so the disc and the
  generated pins stay consistent by construction.

## Parameter mapping

On the create dialog, each field defaults to the matching user parameter (so it
*links*), and falls back to a literal value if that parameter isn't in your
document. Defaults were chosen to match a typical cycloidal-reducer parameter set:

| Driver              | Default expression (links to)                 | Fallback | Meaning |
|---------------------|-----------------------------------------------|----------|---------|
| `gearRatio`         | `Gear_Ratio`                                  | `15`     | Reduction N:1 (**must be odd**). Lobes = ratio; ring pins = ratio + 1 |
| `eccentricity`      | `Eccentricity`                                | `2 mm`   | Disc-centre offset `E` |
| `clearance`         | `Cycloid_Clearance`                           | `0 mm`   | Print clearance applied to **all disc walls** — mesh profile, centre bore and output holes. Try 0.1–0.3 mm |
| `ringPinDia`        | `Ring_Pin_Dia`                                | `10 mm`  | Outer-ring lobe (pin) diameter; `Rr = dia/2` |
| `outerDia`          | `Cycloid_Outer_Diameter`                      | `100 mm` | **Ring-pin pitch diameter** (circle through the pin *centres*). `R = this/2` |
| `thickness`         | `Disc_Thickness`                              | `10 mm`  | Extrusion depth |
| `rollerPitchDia`    | `Cycloid_Roller_Dia`                          | `50 mm`  | Pitch circle of the output-pin holes |
| `numRollers`        | `Num_Rollers`                                 | `6`      | Number of output-pin holes / rollers |
| `rollerBearingOD`   | `Roller_Bearing_Dia_Outer`                    | `10 mm`  | Output roller (or roller-bearing) OD. **Hole dia is derived = this + 2·(E + clearance)** |
| `centerBoreDia`     | `Cam_Support_Bearing_Dia_Outer`               | `25 mm`  | Central eccentric-bearing bore |
| `discGap`           | `1 mm`                                        | `1 mm`   | Axial gap between stacked discs |
| `housingWall`       | `Housing_Wall`                                | `5 mm`   | Wall thickness of the optional outer housing ring, outside the ring pins |
| `pointsPerLobe`     | `10`                                          | `10`     | Spline points per lobe (total = this × lobes) |

The create dialog is a single page of **collapsible groups** with a labelled
**diagram** on top (the diagram PNG lives in
[`resources/diagram/`](resources/diagram) — replace it with your own). It also
has a **Number of cycloid discs** spinner (1–6), three part checkboxes, and a
**Live preview** toggle (uncheck to disable the preview on weaker machines). An
invalid entry disables OK with a red message explaining why; when a live
parameter change can't be applied, a dialog says why rather than failing silently.

Three checkboxes — **Also generate ring pins**, **output rollers**, and **outer
housing** — build those parts as their own components (see below). The output-hole
diameter is not a field you set: it's computed as `rollerBearingOD + 2·(E +
clearance)`, so the roller always gets its orbit clearance automatically.

> **`outerDia` is the ring-pin PITCH diameter** — the circle the pin *centres*
> sit on — not the disc's outer size. The disc profile is generated to mesh
> against the pins' inner surfaces, so its **mean diameter = pitch − one ring-pin
> diameter** (lobe tips reach `R − Rr + E`, valleys `R − Rr − E`). The whole disc
> (profile, centre bore, output holes) is then translated by **`E`** (in the
> per-disc eccentric direction) so it sits in its true orbit position relative to
> ring pins centred on the origin.
>
> Confirm `centerBoreDia` and `rollerBearingOD` match your bearing stack before OK.

## Generated parts

Ticking the checkboxes builds up to four components, each its own base feature
that auto-updates with your parameters:

* **Cycloidal Disc** — the disc, offset by `E` into its orbit position.
* **Ring Pins** (optional) — `N = ratio + 1` cylinders of diameter `ringPinDia`
  on the pitch circle, centred on the **origin** (they belong to the fixed ring,
  not the orbiting disc).
* **Output Rollers** (optional) — `numRollers` cylinders of diameter
  `rollerBearingOD` on the output pitch circle, centred on the **origin** (they
  belong to the output flange). The disc's holes ride over these with `E`
  clearance.
* **Housing Ring** (optional) — an outer ring (annulus). Its **bore is
  auto-sized to clear the disc's maximum motion envelope** — `R − Rr + 2E`, the
  exact farthest the disc reaches from the axis — plus the print clearance. Its
  outer wall wraps the ring pins (`R + Rr`) by `housingWall`. So the ring pins
  protrude from the wall into the bore to mesh, while the disc never touches the
  housing.

The ring pins, output rollers and housing are all automatically sized to **span
the full disc stack** (`n · thickness + (n−1) · gap`), so they pass through every
disc.

To add or remove parts after the fact, delete the disc and re-run Create with
different checkboxes.

## Logging

The add-in logs lifecycle events, rebuilds and errors (with tracebacks) to
Fusion's own log via `Application.log()` — open **Text Commands** (right-click the
data panel area, or the `⌄` at the bottom) to see them. Nothing is written to a
separate file.

## 3D printing

Set **`clearance`** (mesh clearance) to loosen the disc-against-pin fit for a
printed drive — it generates the profile as if the pins were `clearance` larger,
so the real pins run with that gap. `0.1–0.3 mm` is a typical starting point
depending on printer and material; `0` gives the exact mathematical profile.
This is separate from slicer bore-compensation, which you may still want on the
centre bore and output holes.

## Stacking multiple discs

Real cycloidal drives use 2–3 discs to balance the eccentric load and cut
vibration. Set **Number of cycloid discs** and the add-in builds a stack
(*Cycloidal Disc 1*, *2*, …), each auto-updating:

![2-disc stack](docs/multidisc_preview.png)

For `n` discs, disc `k` is:

* **phased** on the eccentric by `φ = 360°·k/n` (so 2 discs sit 180° apart, 3 at
  120°, …) — its centre is at `E∠φ`, balancing the rotating mass;
* **clocked** by `−φ/(N−1)` so its lobes actually mesh with the fixed pins at
  that phase (this is the non-obvious part — a plain 180° "flip" does *not* mesh;
  verified numerically for 1–4 discs);
* **stacked** in Z by `k·(thickness + discGap)`.

The output-pin holes are deliberately **not** clocked — only translated to the
disc centre — so every disc's holes stay aligned with the single set of output
rollers passing through the stack. (This makes each disc a slightly different
part: the lobe pattern is clocked relative to the holes.)

> Changing the *number* of discs requires deleting and re-creating (the count is
> fixed at build time); changing any other value updates the existing stack live.

## Odd gear ratios only

The gear ratio (= lobe count) is **forced odd**. An even lobe count doesn't
produce a working drive in practice, so the create dialog refuses an even ratio
with a message pointing you to the nearest odd values. `9:1` (9 lobes, 10 pins)
is the validated reference here; `10:1` is rejected.

## The math

The reduced cycloidal disc profile (disc body frame), with `N` ring pins, pitch
radius `R`, pin radius `Rr`, eccentricity `E`, and `t ∈ [0, 2π)`:

```
ψ(t) = atan2( sin((1−N)·t),  (R / (E·N)) − cos((1−N)·t) )
x(t) = R·cos(t) − Rr·cos(t + ψ) − E·cos(N·t)
y(t) = −R·sin(t) + Rr·sin(t + ψ) + E·sin(N·t)
```

The disc gets `N − 1` lobes; for a fixed-ring single-stage reducer the reduction
ratio equals the lobe count. `R` here is the **ring-pin pitch radius**
(`= outerDia / 2`), so the profile's mean radius is `R − Rr`, its lobe tips reach
`R − Rr + E`, and its valleys `R − Rr − E`. The constraint `E·N < R` keeps the
profile from self-intersecting (checked at runtime). This lives in
[`cycloid.py`](cycloid.py) — pure standard-library Python, no dependencies, so it
imports unchanged inside Fusion's CPython. It is unit-tested by
[`test_cycloid.py`](test_cycloid.py), which also renders `cycloid_preview.png`.

## Install

1. Download / clone this folder.
2. In Fusion: **Utilities → Add-Ins → Scripts and Add-Ins** (or `Shift+S`).
3. On the **Add-Ins** tab, click the green **+** and pick this folder.
4. Select **ParametricCycloidalDisc** and click **Run** (tick *Run on Startup*
   to load it every session).
5. Use **Solid → Create → Cycloidal Disc**. Change your parameters (Modify →
   Change Parameters) and the disc rebuilds itself; or click **Update Cycloidal
   Disc** to rebuild on demand.

Requires Fusion in design/parametric mode.

## How auto-update works

The add-in registers a `commandTerminated` handler. After *any* command
finishes, it re-evaluates the driving expressions (fast) and compares them
to the last built values; if nothing changed it does nothing, and if something
changed it rebuilds the body with `BaseFeature.updateBody`. Because the rebuild
happens in normal command context — not inside a feature-compute sandbox — it is
free to build the profile with a scratch sketch + extrude, copy the solid to a
temporary body, delete the scratch, and cut the holes with `TemporaryBRepManager`
cylinder booleans. The driving expressions are stored as attributes on the base
feature, so the link to your user parameters survives save/reload.

## Status — what's verified, what needs testing

**v0.7.** Being upfront, because it matters:

* ✅ **Core generation works in Fusion** — confirmed by you: single disc, disc +
  ring pins + output rollers all generate and mesh correctly.
* ✅ **The cycloid math + multi-disc clocking are verified** numerically. The
  profile meshes (tangent to every pin, no penetration), and the stacking law
  (phase `360°·k/n`, clock `−φ/(N−1)`, holes kept aligned) was checked to mesh
  for 1–4 discs. `test_cycloid.py` covers the single-disc case.
* ✅ **API calls cross-checked against the official docs** — `BaseFeature`,
  `TemporaryBRepManager` (`copy`, `createCylinderOrCone`, `booleanOperation`,
  `transform`), the closed fitted spline, `Design.findAttributes`,
  `UnitsManager.evaluateExpression`, `addIntegerSpinnerCommandInput`.
* ⚠️ **New in v0.5, please test:** the multi-disc stack, and the **live preview**
  (`executePreview`). The preview builds lightweight bodies in the root component
  and is wrapped so any failure just skips the preview — it can't block the
  commit. If it's laggy with 2–3 discs, raise `Points per lobe` awareness (it
  previews at ≤8/lobe) or tell me and I'll add a preview toggle.
* Any rebuild error writes a full traceback to `cycloid_last_error.log` in the
  add-in folder.

If anything misbehaves, send `cycloid_last_error.log` plus your Fusion version.

## License

MIT — see [LICENSE](LICENSE).
