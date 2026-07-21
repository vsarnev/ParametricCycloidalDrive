"""Generate a blank, transparent cycloidal-drive diagram (no axes, no labels),
including the outer housing ring. Add your own labels afterwards.
Tweak the geometry constants below and re-run.
"""
import math

import matplotlib

import cycloid as cyc

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Annulus, Circle

N = 9                       # ring pins -> 9 lobes
R, Rr, E = 100, 15, 5   # pitch radius, pin radius, eccentricity
BORE_D = 40
OUT_N, OUT_PITCH, OUT_HOLE = 6, 50, 15
HOUSING_WALL = 3.0           # ring thickness beyond the pins
HOUSING_GAP = 1.0           # visual clearance between disc and housing bore
dx = E                       # disc pushed to its orbit position
 
pts = cyc.profile_points(R, Rr, E, N, 12 * (N - 1))
bore_r = (R - Rr + 2 * E) + HOUSING_GAP      # bore clears the disc's motion
outer_r = (R + Rr) + HOUSING_WALL            # wall wraps the ring pins
 
fig, ax = plt.subplots(figsize=(7, 7))
 
# outer housing ring (annulus), drawn behind everything
ax.add_patch(Annulus((0, 0), outer_r, outer_r - bore_r,
                     facecolor="#e6e9ec", edgecolor="#8a9199",
                     linewidth=1.6, zorder=1))
# cycloid disc
xs = [p[0] + dx for p in pts] + [pts[0][0] + dx]
ys = [p[1] for p in pts] + [pts[0][1]]
ax.fill(xs, ys, facecolor="#cfe8ff", edgecolor="#1f6feb", linewidth=2.2, zorder=2)
# ring pins (about origin, straddling the housing bore)
for k in range(N):
    a = 2 * math.pi * k / N
    ax.add_patch(Circle((R * math.cos(a), R * math.sin(a)), Rr,
                        facecolor="#ffe8e8", edgecolor="#d1242f", linewidth=1.6, zorder=3))
# output holes + centre bore (move with disc)
for k in range(OUT_N):
    a = 2 * math.pi * k / OUT_N
    # Cycloid output holes
    ax.add_patch(Circle((dx + OUT_PITCH * math.cos(a), OUT_PITCH * math.sin(a)),
                        OUT_HOLE, facecolor="white", edgecolor="#1f6feb",
                        linewidth=1.6, zorder=4))
    # output bearings
    ax.add_patch(Circle((OUT_PITCH * math.cos(a), OUT_PITCH * math.sin(a)),
                        OUT_HOLE-E, facecolor="#ffe8ff", edgecolor="#8250df",
                        linewidth=1.6, zorder=4))
ax.add_patch(Circle((dx, 0), BORE_D / 2, facecolor="white",
                    edgecolor="#1a7f37", linewidth=1.8, zorder=4))

# Center point
ax.add_patch(Circle((0, 0), 1, facecolor="white",
                    edgecolor="#222222", linewidth=1.8, zorder=4))
# Cycloid center point
ax.add_patch(Circle((dx, 0), 1, facecolor="white",
                    edgecolor="#222222", linewidth=1.8, zorder=4))
 
ax.set_aspect("equal")
ax.axis("off")
lim = outer_r + 2
ax.set_xlim(-lim, lim)
ax.set_ylim(-lim, lim)
fig.savefig("resources/diagram/cycloid_blank.png", dpi=200, transparent=True,
            bbox_inches="tight", pad_inches=0.0)
print("saved resources/diagram/cycloid_blank.png (with housing ring)")