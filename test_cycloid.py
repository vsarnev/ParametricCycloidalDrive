"""Validate cycloid.py against Stefan's parameters, with the corrected
sizing (pitch radius = outer-diameter/2) and eccentric offset, then render it."""
import math
import cycloid as cyc

# --- Stefan's parameters (mm) -------------------------------------------------
GEAR_RATIO = 10          # -> lobes = 10, N = 11 ring pins
ECCENTRICITY = 1.5       # E
RING_PIN_DIA = 7.2       # -> Rr = 3.6
PIN_PITCH_DIA = 81.6     # Cycloid_Outer_Diameter == ring-pin pitch diameter
CYCLOID_ROLLER_DIA = 42.0
NUM_ROLLERS = 6
ROLLER_BEARING_OD = 10.0
CENTER_BORE_DIA = 22.0

N = cyc.num_pins_from_ratio(GEAR_RATIO)
Rr = RING_PIN_DIA / 2.0
E = ECCENTRICITY
R = PIN_PITCH_DIA / 2.0                    # pin-circle (pitch) radius, direct
ok, msg = cyc.is_valid(R, Rr, E, N)

print("N (ring pins)         :", N)
print("lobes (== ratio)      :", N - 1)
print("pin pitch radius R    : %.4f mm  (pitch dia %.4f mm)" % (R, 2 * R))
print("Rr (ring pin radius)  : %.4f mm" % Rr)
print("valid?                :", ok, "-", msg)

pts = cyc.profile_points(R, Rr, E, N, num_points=12 * (N - 1))  # 12 pts/lobe
radii = [math.hypot(x, y) for (x, y) in pts]
r_max, r_min = max(radii), min(radii)
mean_dia = 2 * (R - Rr)

print("disc lobe-tip radius  : %.4f mm  (expect R-Rr+E = %.4f)"
      % (r_max, R - Rr + E))
print("disc valley radius    : %.4f mm  (expect R-Rr-E = %.4f)"
      % (r_min, R - Rr - E))
print("disc MEAN diameter    : %.4f mm  (pitch dia - pin dia = %.4f)"
      % (mean_dia, PIN_PITCH_DIA - RING_PIN_DIA))
print("pin inner-edge radius : %.4f mm  (R - Rr)" % (R - Rr))

# checks
assert ok
assert abs(r_max - (R - Rr + E)) < 1e-6
assert abs(r_min - (R - Rr - E)) < 1e-6
assert abs(mean_dia - (PIN_PITCH_DIA - RING_PIN_DIA)) < 1e-9
# output roller / hole clearance: hole = bearing OD + 2E, so radial gap == E
hole_dia = ROLLER_BEARING_OD + 2 * E
assert abs((hole_dia / 2.0) - (ROLLER_BEARING_OD / 2.0) - E) < 1e-9
print("output hole dia       : %.4f mm  (bearing OD %.1f + 2E) -> radial gap %.2f"
      % (hole_dia, ROLLER_BEARING_OD, E))
# lobe count
def count_lobes(radii):
    n = len(radii); c = 0
    for i in range(n):
        if radii[i] > radii[(i-1) % n] and radii[i] >= radii[(i+1) % n]:
            c += 1
    return c
assert count_lobes(radii) == N - 1, "lobe count"
print("\nALL CHECKS PASSED  (%d sample points)" % len(pts))

# --- render: pins about ORIGIN, disc offset by E ------------------------------
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle

fig, ax = plt.subplots(figsize=(8, 8))
dx, dy = E, 0.0  # eccentric offset of the whole disc

# disc (offset)
xs = [p[0] + dx for p in pts] + [pts[0][0] + dx]
ys = [p[1] + dy for p in pts] + [pts[0][1] + dy]
ax.fill(xs, ys, facecolor="#cfe8ff", edgecolor="#1f6feb", linewidth=2, zorder=2)

# ring pins about the ORIGIN (main axis)
for k in range(N):
    a = 2 * math.pi * k / N
    ax.add_patch(Circle((R * math.cos(a), R * math.sin(a)), Rr, fill=False,
                        edgecolor="#d1242f", linewidth=1.3, zorder=3))
# pin inner-edge reference circle (where disc mean sits)
ax.add_patch(Circle((0, 0), R - Rr, fill=False, edgecolor="#d1242f",
                    linestyle=":", linewidth=1, alpha=0.6, zorder=1))

# output holes (offset WITH the disc) and rollers (fixed, about ORIGIN)
hole_r = (ROLLER_BEARING_OD + 2 * E) / 2.0
roller_r = ROLLER_BEARING_OD / 2.0
hp_r = CYCLOID_ROLLER_DIA / 2.0
for k in range(NUM_ROLLERS):
    a = 2 * math.pi * k / NUM_ROLLERS
    # hole moves with disc (+E)
    ax.add_patch(Circle((dx + hp_r*math.cos(a), dy + hp_r*math.sin(a)), hole_r,
                        facecolor="white", edgecolor="#8250df", linewidth=1.5, zorder=4))
    # roller stays on the main axis (output flange)
    ax.add_patch(Circle((hp_r*math.cos(a), hp_r*math.sin(a)), roller_r,
                        facecolor="#ffe8a3", edgecolor="#9a6700", linewidth=1.2, zorder=5))
ax.add_patch(Circle((dx, dy), CENTER_BORE_DIA/2.0, facecolor="white",
                    edgecolor="#1a7f37", linewidth=1.5, zorder=4))

ax.plot(0, 0, "k+", markersize=12, label="origin (main axis)")
ax.plot(dx, dy, "b.", markersize=10, label="disc centre (+E)")
ax.set_aspect("equal")
ax.set_title("Corrected: ratio %d:1, %d lobes, disc offset E=%.1f, "
             "tips at pin inner edges" % (N-1, N-1, E))
ax.legend(loc="upper right", fontsize=8)
ax.grid(True, alpha=0.3)
lim = R + Rr + 4
ax.set_xlim(-lim, lim); ax.set_ylim(-lim, lim)
fig.tight_layout()
fig.savefig("cycloid_preview.png", dpi=120)
print("saved cycloid_preview.png")
