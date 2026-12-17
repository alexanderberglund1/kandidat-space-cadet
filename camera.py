import math

import pygame

# Zoom is pixels per metre. Real distances span ~1e3 m to ~1e14 m, so
# scenes pass their own bounds.
ZOOM_STEP = 1.2
SAFE = 1e6  # pygame needs drawing coordinates that fit comfortably in a C int


def world_to_screen(pos, camera_offset, zoom):
    return (pos - camera_offset) * zoom


def screen_to_world(pos, camera_offset, zoom):
    return pos / zoom + camera_offset


def clamp_zoom(z, lo, hi):
    return max(lo, min(z, hi))


def desired_camera_offset_for_target(target_pos, screen_size, zoom):
    w, h = screen_size
    half = pygame.Vector2(w / (2.0 * zoom), h / (2.0 * zoom))
    return pygame.Vector2(target_pos) - half


def smooth_follow(camera_offset, target_pos, screen_size, zoom, dt, strength=10.0):
    desired = desired_camera_offset_for_target(target_pos, screen_size, zoom)
    alpha = 1.0 - math.exp(-strength * max(0.0, dt))
    return camera_offset + (desired - camera_offset) * alpha


def scale_bar(zoom, target_px=120, au=1.495978707e11):
    """A distance in metres, round in the unit it will be shown in (AU or m), about target_px wide."""
    raw = target_px / zoom
    unit = au if raw >= 0.01 * au else 1.0
    raw_u = raw / unit
    mag = 10 ** math.floor(math.log10(raw_u))
    for m in (1, 2, 5, 10):
        if m * mag >= raw_u * 0.6:
            return m * mag * unit
    return 10 * mag * unit


def draw_polyline(surface, color, points, width=1):
    """Draw screen-space points, clipping segments so huge coordinates are safe."""
    if len(points) < 2:
        return
    if all(-SAFE < x < SAFE and -SAFE < y < SAFE for x, y in points):
        pygame.draw.lines(surface, color, False, points, width)
        return

    rect = surface.get_clip() or surface.get_rect()
    rect = rect.inflate(4, 4)
    prev = points[0]
    for cur in points[1:]:
        x1, y1 = prev
        x2, y2 = cur
        prev = cur
        if (x1 < rect.left and x2 < rect.left) or (x1 > rect.right and x2 > rect.right):
            continue
        if (y1 < rect.top and y2 < rect.top) or (y1 > rect.bottom and y2 > rect.bottom):
            continue
        seg = _clip_segment(x1, y1, x2, y2, rect)
        if seg:
            pygame.draw.line(surface, color, seg[0], seg[1], width)


def _clip_segment(x1, y1, x2, y2, rect):
    """Liang-Barsky clip in float, so it works for any coordinate magnitude."""
    dx = x2 - x1
    dy = y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - rect.left), (dx, rect.right - x1), (-dy, y1 - rect.top), (dy, rect.bottom - y1)):
        if p == 0:
            if q < 0:
                return None
            continue
        t = q / p
        if p < 0:
            if t > t1:
                return None
            t0 = max(t0, t)
        else:
            if t < t0:
                return None
            t1 = min(t1, t)
    return (x1 + t0 * dx, y1 + t0 * dy), (x1 + t1 * dx, y1 + t1 * dy)
