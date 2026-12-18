import math
from collections import deque

import pygame

from camera import draw_polyline
from planet_art import draw_glow, draw_planet

TRAIL_POINTS = 400
ARROW_REF_PX = 70   # arrow length that means "1x reference"
ARROW_MAX_PX = 220


class Body:
    """A point mass with a physical radius, in SI units (m, kg, m/s).

    min_px keeps it visible when its real size is far below one pixel,
    which at solar-system scale is almost always.
    """

    kind = None  # what to call it, when it isn't simply a star, planet or moon
    art = None   # name of its picture (planet_art.py); plain disc without one

    def __init__(self, pos, vel, mass, radius, color, is_star=False, name=None, min_px=3):
        self.pos = pygame.Vector2(pos)
        self.vel = pygame.Vector2(vel)
        self.mass = float(mass)
        self.radius = float(radius)
        self.color = color
        self.is_star = is_star
        self.name = name
        self.min_px = min_px

        self.trail = deque(maxlen=TRAIL_POINTS)
        self._trail_t = None
        self.trail_ref = None  # when set, the trail is drawn as seen from this body

        self.acc = pygame.Vector2(0, 0)       # gravity only
        self.last_acc = pygame.Vector2(0, 0)  # gravity + thrusters
        self.user_acc = pygame.Vector2(0, 0)  # thrusters, m/s^2
        self.engine = 0.0                     # sandbox engine, m/s^2 along direction of travel

    def screen_radius(self, zoom):
        return max(self.min_px, self.radius * zoom)

    def record_trail(self, t, interval):
        if self._trail_t is None or t - self._trail_t >= interval or t < self._trail_t:
            ref = self.trail_ref
            self.trail.append((self.pos.x, self.pos.y) if ref is None
                              else (self.pos.x - ref.pos.x, self.pos.y - ref.pos.y))
            self._trail_t = t

    def clear_trail(self):
        self.trail.clear()
        self._trail_t = None

    def set_trail_ref(self, ref):
        if ref is not self.trail_ref:
            self.trail_ref = ref
            self.clear_trail()

    def _draw_trail(self, screen, camera_offset, zoom):
        if len(self.trail) < 2:
            return
        ox, oy = camera_offset.x, camera_offset.y
        pts = [((self.pos.x - ox) * zoom, (self.pos.y - oy) * zoom)]
        if self.trail_ref is not None:
            ox -= self.trail_ref.pos.x
            oy -= self.trail_ref.pos.y
        pts = [((x - ox) * zoom, (y - oy) * zoom) for x, y in self.trail] + pts
        # The oldest part fades in, so a trail never starts out of nowhere.
        n = len(pts) // 4
        for k in range(8):
            a, b = n * k // 8, n * (k + 1) // 8
            if b > a:
                draw_polyline(screen, tuple(int(c * (k + 0.5) / 8) for c in self.color), pts[a:b + 1], 1)
        draw_polyline(screen, self.color, pts[n:], 1)

    def draw(self, screen, camera_offset, zoom, draw_trail=True, t=0.0, sun=None, primary=None):
        ox, oy = camera_offset.x, camera_offset.y
        if draw_trail:
            self._draw_trail(screen, camera_offset, zoom)

        sx = (self.pos.x - ox) * zoom
        sy = (self.pos.y - oy) * zoom
        r = self.screen_radius(zoom)
        w, h = screen.get_size()
        if sx + r < 0 or sy + r < 0 or sx - r > w or sy - r > h:
            return
        if self.is_star:
            draw_glow(screen, sx, sy, r)
        elif self.art is not None and r >= 9:  # smaller, a half-lit disc is hard to see
            to_sun = sun.pos - self.pos if sun is not None else pygame.Vector2(1, 0)
            facing = None
            if self.art == "moon" and primary is not None:
                d = primary.pos - self.pos  # the same side always faces Earth
                facing = math.degrees(math.atan2(-d.y, d.x))
            if draw_planet(screen, self, sx, sy, r, t, math.degrees(math.atan2(-to_sun.y, to_sun.x)), facing):
                return
        if r > 3000:
            _draw_huge_disc(screen, self.color, sx, sy, r)
            return
        pygame.draw.circle(screen, self.color, (int(sx), int(sy)), max(1, int(r)))

    def _draw_arrow(self, screen, start, vec, color, width=2):
        length = vec.length()
        if length < 1e-6:
            return
        if length > ARROW_MAX_PX:
            vec = vec * (ARROW_MAX_PX / length)

        end = start + vec
        pygame.draw.line(screen, color, (int(start.x), int(start.y)), (int(end.x), int(end.y)), width)

        ang = vec.as_polar()[1]
        left = pygame.Vector2(12, 0).rotate(ang + 150)
        right = pygame.Vector2(12, 0).rotate(ang - 150)
        p1 = end + left
        p2 = end + right
        pygame.draw.line(screen, color, (int(end.x), int(end.y)), (int(p1.x), int(p1.y)), width)
        pygame.draw.line(screen, color, (int(end.x), int(end.y)), (int(p2.x), int(p2.y)), width)

    def draw_vectors(self, screen, camera_offset, zoom, show_vel, show_acc, rel_vel=None, v_ref=None, a_ref=None):
        """Arrows scaled against a physical reference, so they read the same at any zoom.

        Velocity: ARROW_REF_PX = circular speed around the primary.
        Acceleration: ARROW_REF_PX = the primary's gravity alone.
        """
        origin = (self.pos - camera_offset) * zoom
        if not (-1e5 < origin.x < 1e5 and -1e5 < origin.y < 1e5):
            return

        if show_vel:
            v = rel_vel if rel_vel is not None else self.vel
            if v.length() > 0:
                scale = ARROW_REF_PX / v_ref if v_ref else ARROW_REF_PX / v.length()
                self._draw_arrow(screen, origin, v * scale, (120, 220, 160))

        if show_acc and self.last_acc.length() > 0:
            a = self.last_acc
            scale = ARROW_REF_PX / a_ref if a_ref else ARROW_REF_PX / a.length()
            self._draw_arrow(screen, origin, a * scale, (255, 120, 120))


def _draw_huge_disc(screen, color, cx, cy, r):
    """Disc far larger than the screen: draw only the arc near the screen as a polygon."""
    w, h = screen.get_size()
    corners = [(0, 0), (w, 0), (0, h), (w, h)]
    if all((x - cx) ** 2 + (y - cy) ** 2 <= r * r for x, y in corners):
        screen.fill(color)
        return

    # Angular window that covers the screen, seen from the disc centre.
    mid = math.atan2(h / 2 - cy, w / 2 - cx)
    half = 0.0
    for x, y in corners:
        d = math.atan2(y - cy, x - cx) - mid
        d = (d + math.pi) % (2 * math.pi) - math.pi
        half = max(half, abs(d))
    half = min(math.pi, half * 1.2 + 1e-4)

    depth = 2 * (w + h)
    inner = max(0.0, r - depth)
    n = 96
    outer_pts, inner_pts = [], []
    for k in range(n + 1):
        a = mid - half + 2 * half * k / n
        ca, sa = math.cos(a), math.sin(a)
        outer_pts.append((cx + r * ca, cy + r * sa))
        inner_pts.append((cx + inner * ca, cy + inner * sa))
    poly = outer_pts + inner_pts[::-1]
    # Shift into a small coordinate range relative to the screen before handing to pygame.
    lim = 4 * (w + h)
    poly = [(max(-lim, min(lim, x)), max(-lim, min(lim, y))) for x, y in poly]
    pygame.draw.polygon(screen, color, poly)
