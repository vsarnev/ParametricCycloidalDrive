# Parametric Cycloidal Disc — Fusion Add-in
 
## What it is
 
A Fusion (360) add-in that generates a **cycloidal-drive disc**, and, optionally,
a balanced stack of discs plus the ring pins, output rollers, and outer housing
ring, straight from a set of parameters. Everything is driven by your Fusion
**user parameters**, so the geometry **rebuilds itself automatically** whenever
you change a value.

![An example of 2 different cycloidal drives generated using this addon](resources/renders/cycloidal_disc_example.PNG)
 
It exists because Fusion has no equation-driven curve tool, so a cycloidal disc
normally has to be made with a one-shot script that can't update. This add-in
allows live changes: change the ratio, eccentricity, or sizes and the drive
re-solves and redraws on its own.

## Parameters
 
Set these on the create dialog. Each links to the matching Fusion user parameter
when it exists, otherwise uses the listed default.

![Matplotlib Diagram of a what each parameter controls](resources/diagram/cycloid_diagram.png)
 
| Parameter | Default | What changing it does |
|-----------|---------|-----------------------|
| **Gear ratio (N:1)** | `15` | Reduction ratio = number of lobes (**must be odd**). More lobes = higher reduction, busier disc. Ring pins = ratio + 1. |
| **Eccentricity (E)** | `2 mm` | How far the disc centre is offset. Larger = deeper lobes / more torque per contact, but more vibration. |
| **Mesh clearance** | `0 mm` | Print fit. Loosens every disc wall (mesh, bore, holes). Use ~0.1–0.3 mm for a printed drive; 0 = exact. |
| **Ring pin diameter** | `10 mm` | Diameter of the fixed ring pins the disc rolls against. |
| **Ring-pin pitch dia** | `100 mm` | Circle the pin **centres** sit on — the main size driver. Disc mean diameter ≈ this − one pin diameter. |
| **Disc thickness** | `10 mm` | How thick each disc extrudes. |
| **Output-hole pitch dia** | `50 mm` | Circle the output holes/rollers sit on. |
| **Output hole count** | `6` | Number of output holes / rollers. |
| **Output roller/bearing OD** | `10 mm` | Output roller diameter. Each hole is auto-sized to `OD + 2·(E + clearance)` so it can orbit. |
| **Centre bore diameter** | `25 mm` | Central hole for the eccentric bearing. |
| **Gap between discs** | `1 mm` | Axial spacing between stacked discs. |
| **Housing wall thickness** | `5 mm` | Wall of the optional outer ring, outside the pins. Its bore auto-clears the disc's motion. |
| **Points per lobe** | `10` | Spline resolution. Higher = smoother curve, slower rebuild. |
 
Plus: **Number of cycloid discs** (1–6; 2+ stacks them 180°/120°… apart for
balance), checkboxes to also generate the **ring pins**, **output rollers**, and
**outer housing**, and a **Live preview** toggle. Invalid values (e.g. an even
ratio) disable OK with a reason.

| 1 Layer Cycloidal Drive | 2 Layer Cycloidal Drive | 
| - | - |
| ![Matplotlib Diagram of a 1-layer cycloidal drive](resources/renders/cycloid_preview.png) | ![Matplotlib Diagram of a 1-layer cycloidal drive](resources/renders/multidisc_preview.png) |
 
## Install & use
 
1. Download / clone this folder.
2. In Fusion: **Utilities → Add-Ins** (`Shift+S`) → **Add-Ins** tab → green **+**
   → pick this folder → **Run** (tick *Run on Startup* to keep it loaded).
3. **Solid → Create → Cycloidal Disc**, set the parameters, click OK.
4. To change the design later, just edit the driving user parameters
   (Modify → Change Parameters) — the drive rebuilds itself.
For a printed drive, set a **mesh clearance** of ~0.1–0.3 mm. Errors and events
are logged to Fusion's **Text Commands** console.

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

## License

MIT — see [LICENSE](LICENSE).
