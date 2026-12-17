"""Drawing helpers for predicted orbits.

Predictions are the exact two-body (Kepler) orbit about the body's primary,
computed in orbits.py. They show where gravity from the primary alone would
take the body; other bodies will perturb it over time.
"""

from camera import draw_polyline

KIND_COLORS = {
    "BOUND": (120, 220, 160),
    "ESCAPE": (255, 130, 120),
    "IMPACT": (255, 200, 90),
    "UNKNOWN": (120, 140, 255),
}

KIND_LABELS = {"BOUND": "Bound", "ESCAPE": "Escape", "IMPACT": "Impact", "UNKNOWN": "-"}


def draw_orbit(screen, overlay, world_pts, camera_offset, zoom, color, alpha=150, width=1):
    if len(world_pts) < 2:
        return
    ox, oy = camera_offset.x, camera_offset.y
    pts = [((x - ox) * zoom, (y - oy) * zoom) for x, y in world_pts]
    overlay.fill((0, 0, 0, 0))
    draw_polyline(overlay, (color[0], color[1], color[2], alpha), pts, width)
    screen.blit(overlay, (0, 0))
