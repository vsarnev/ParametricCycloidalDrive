"""
cycloid.py
==========

Pure-Python geometry generator for a cycloidal-drive disc profile.

This module has **no third-party dependencies** (standard-library ``math`` only)
so it can be imported unchanged inside Autodesk Fusion's bundled CPython.

All lengths returned by this module are in the *same unit you feed in*.
The Fusion add-in works in centimetres internally (Fusion's internal unit),
but this module is unit-agnostic: give it millimetres and you get millimetres
back.

Coordinate system
-----------------
The profile is returned in the disc's own body frame, centred on the disc
centre, lying in the XY plane. Point 0 and point ``N-1`` are distinct
(the caller closes the loop), so the returned list is suitable for a
closed fitted spline.

Nomenclature
------------
    N   number of ring pins (a.k.a. rollers on the fixed ring)
    R   pin-circle (pitch) radius -- radius of the circle the ring-pin
        centres sit on, measured from the ring centre
    Rr  ring-pin radius (half of Ring_Pin_Dia)
    E   eccentricity (offset of the disc centre from the ring centre)

The generated disc has ``N - 1`` lobes, which equals the drive's reduction
ratio for a fixed-ring single-stage cycloidal reducer.

Reference for the parametric form:
    Omar / "How to design a cycloidal drive" derivation, matching the output
    of the woodenCaliper/CycloidalDrive Fusion script.
"""

import math

__all__ = [
    "num_pins_from_ratio",
    "profile_points",
    "max_radius",
    "solve_pin_circle_radius",
    "is_valid",
]


def num_pins_from_ratio(gear_ratio):
    """Ring-pin count N for a desired reduction ``gear_ratio``.

    lobes == gear_ratio, and N == lobes + 1.
    """
    return int(round(gear_ratio)) + 1


def _psi(t, R, E, N):
    """Contact-angle term psi(t)."""
    # atan2 keeps the branch correct across the full 0..2*pi sweep, which a
    # plain atan(sin/cos) would not.
    denom = (R / (E * N)) - math.cos((1 - N) * t)
    numer = math.sin((1 - N) * t)
    return math.atan2(numer, denom)


def _point(t, R, Rr, E, N):
    """Single profile point (x, y) at parameter ``t`` (radians)."""
    psi = _psi(t, R, E, N)
    x = R * math.cos(t) - Rr * math.cos(t + psi) - E * math.cos(N * t)
    y = -R * math.sin(t) + Rr * math.sin(t + psi) + E * math.sin(N * t)
    return (x, y)


def profile_points(R, Rr, E, N, num_points=1500):
    """Return a list of ``num_points`` (x, y) tuples tracing the disc profile.

    The list does **not** repeat the first point at the end; feed it to a
    closed spline.

    Parameters
    ----------
    R, Rr, E : float
        Pin-circle radius, ring-pin radius, eccentricity (same unit).
    N : int
        Number of ring pins. Disc gets ``N - 1`` lobes.
    num_points : int
        Sampling resolution. 1500 is smooth for ratios up to ~30. Higher
        values give a cleaner spline at the cost of Fusion rebuild time.
    """
    if N < 2:
        raise ValueError("N (ring-pin count) must be >= 2")
    pts = []
    step = 2.0 * math.pi / num_points
    for i in range(num_points):
        pts.append(_point(i * step, R, Rr, E, N))
    return pts


def max_radius(R, Rr, E, N, num_points=2000):
    """Maximum radial distance of the profile from the disc centre.

    Used to size the disc so its outer diameter matches a target.
    """
    step = 2.0 * math.pi / num_points
    best = 0.0
    for i in range(num_points):
        x, y = _point(i * step, R, Rr, E, N)
        r = math.hypot(x, y)
        if r > best:
            best = r
    return best


def solve_pin_circle_radius(target_outer_diameter, Rr, E, N,
                            tol=1e-6, max_iter=200):
    """Back-solve the pin-circle radius ``R`` so the disc's outer diameter
    equals ``target_outer_diameter``.

    The outer radius is monotonically increasing in ``R`` for fixed
    ``Rr, E, N``, so a bisection is robust and fast.

    Returns
    -------
    float
        The pin-circle radius R (same unit as the inputs).
    """
    target_r = target_outer_diameter / 2.0

    # Bracket: R must exceed E*N for a valid profile (see is_valid). Start the
    # low bracket just above that limit and grow the high bracket until it
    # over-shoots the target radius.
    lo = E * N * 1.0001
    hi = max(target_r * 1.2, lo * 2.0)
    # Expand hi until it definitely overshoots.
    for _ in range(60):
        if max_radius(hi, Rr, E, N) >= target_r:
            break
        hi *= 1.5

    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        r = max_radius(mid, Rr, E, N)
        if abs(r - target_r) < tol:
            return mid
        if r < target_r:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def is_valid(R, Rr, E, N):
    """Cheap design sanity check.

    Returns (ok, message). The classic constraint for a non-self-intersecting
    reduced cycloid is E*N < R. We also flag a ring pin so large it would be
    trimmed away (Rr comparable to the lobe spacing).
    """
    if E * N >= R:
        return (False,
                "Eccentricity too large: need E * N < R "
                "(E*N = %.4f, R = %.4f). Reduce Eccentricity or "
                "increase the disc diameter." % (E * N, R))
    # Approximate spacing between adjacent ring pins along the pitch circle.
    pin_spacing = 2.0 * math.pi * R / N
    if 2.0 * Rr >= pin_spacing:
        return (False,
                "Ring pins overlap: Ring_Pin_Dia (%.4f) exceeds the pin "
                "spacing (%.4f). Reduce Ring_Pin_Dia or ring-pin count."
                % (2.0 * Rr, pin_spacing))
    return (True, "ok")
