import math

import pygame

from bodies import Body
from camera import screen_to_world
from orbit_assist import KIND_COLORS, KIND_LABELS, draw_orbit
from orbits import primary_for_point, elements, classify, conic_points, circular_speed
from scenes.space_scene import SpaceScene
from units import G, AU, M_SUN, R_SUN, fmt_speed

PLANET_PRESETS = {
    1: {"name": "Mars-like", "mass": 6.417e23, "radius": 3.3895e6, "color": (255, 180, 140), "min_px": 4},
    2: {"name": "Earth-like", "mass": 5.9722e24, "radius": 6.371e6, "color": (160, 190, 255), "min_px": 5},
    3: {"name": "Jupiter-like", "mass": 1.89813e27, "radius": 6.9911e7, "color": (210, 190, 150), "min_px": 7},
}

MIN_DRAG_PX = 15
# Dragging half the distance to the primary launches at exactly circular speed.
DRAG_FOR_CIRCULAR = 0.5


def create_central_star():
    return Body((0, 0), (0, 0), mass=M_SUN, radius=R_SUN, color=(250, 220, 120),
                is_star=True, name="Sun", min_px=10)


def create_sandbox_demo():
    star = create_central_star()
    result = [star]
    for i, (dist_au, preset, angle_deg) in enumerate([(0.6, 1, 0), (1.0, 2, 120), (1.5, 3, 240)]):
        p = PLANET_PRESETS[preset]
        r = dist_au * AU
        ang = math.radians(angle_deg)
        pos = pygame.Vector2(r * math.cos(ang), r * math.sin(ang))
        v = circular_speed(G * (star.mass + p["mass"]), r)
        vel = pygame.Vector2(-math.sin(ang), math.cos(ang)) * v
        result.append(Body(pos, vel, p["mass"], p["radius"], p["color"], name=f"Planet {i + 1}", min_px=p["min_px"]))
    return result


class SandboxScene(SpaceScene):
    title = "SANDBOX"
    mode = "sandbox"

    def __init__(self, fonts, size):
        super().__init__(fonts, size, seed=1337)
        self.current_preset = 2
        self._spawned = 0

        self.dragging = False
        self.drag_start_world = None
        self.drag_current_world = None

        self.load([create_central_star()], view_radius=1.6 * AU)

    # -- launching --------------------------------------------------------
    def _launch_state(self):
        """Primary, launch velocity (absolute) and its two-body elements for the current drag."""
        p = PLANET_PRESETS[self.current_preset]
        start = self.drag_start_world
        primary = primary_for_point(start, p["mass"], self.bodies)
        direction = self.drag_current_world - start
        if primary is None:
            return None, direction / 86400.0, None

        rel = start - primary.pos
        mu = G * (primary.mass + p["mass"])
        r = rel.length()
        v_circ = circular_speed(mu, r)
        rel_vel = direction * (v_circ / (DRAG_FOR_CIRCULAR * r)) if r > 0 else direction * 0
        el = elements(rel, rel_vel, mu)
        return primary, primary.vel + rel_vel, el

    def handle_scene_event(self, event):
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_1, pygame.K_2, pygame.K_3):
                self.current_preset = {pygame.K_1: 1, pygame.K_2: 2, pygame.K_3: 3}[event.key]
                return True
            if event.key == pygame.K_r:
                self.load([create_central_star()], view_radius=1.6 * AU)
                return True
            if event.key == pygame.K_d:
                self.load(create_sandbox_demo(), view_radius=1.6 * AU)
                return True

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._pick_body_at_screen(event.pos) is not None:
                return False  # base class selects it
            self.inspector.clear()
            self._double_clicked(None)
            self.dragging = True
            self.drag_start_world = screen_to_world(pygame.Vector2(event.pos), self.camera_offset, self.zoom)
            self.drag_current_world = self.drag_start_world
            return True

        if event.type == pygame.MOUSEMOTION and self.dragging:
            self.drag_current_world = screen_to_world(pygame.Vector2(event.pos), self.camera_offset, self.zoom)
            self.hover_target = None
            return True

        if event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self.dragging:
            self.drag_current_world = screen_to_world(pygame.Vector2(event.pos), self.camera_offset, self.zoom)
            drag_px = (self.drag_current_world - self.drag_start_world).length() * self.zoom
            if drag_px >= MIN_DRAG_PX:
                _, vel, _ = self._launch_state()
                p = PLANET_PRESETS[self.current_preset]
                self._spawned += 1
                self.sim.add_body(Body(self.drag_start_world, vel, p["mass"], p["radius"], p["color"],
                                       name=f"Body {self._spawned}", min_px=p["min_px"]))
            self.dragging = False
            self.drag_start_world = None
            self.drag_current_world = None
            return True

        return False

    # -- drawing ------------------------------------------------------------
    def draw(self, screen):
        self.draw_world(screen)

        orbit_line = "Drag empty space to launch a body"
        if self.dragging and self.drag_start_world is not None:
            primary, vel, el = self._launch_state()
            if el is not None:
                kind = classify(el, primary.radius)
                pts = conic_points(el, primary.pos, r_max=20 * el["r"])
                draw_orbit(screen, self.orbit_overlay, pts, self.camera_offset, self.zoom, KIND_COLORS[kind], alpha=170)
                ratio = el["v"] / circular_speed(el["mu"], el["r"])
                orbit_line = (f"Orbit {KIND_LABELS[kind]} around {primary.name or 'body'}   "
                              f"v {fmt_speed(el['v'])} = {ratio:.2f}× circular (escape at 1.41×)")

            a = (self.drag_start_world - self.camera_offset) * self.zoom
            b = (self.drag_current_world - self.camera_offset) * self.zoom
            pygame.draw.line(screen, (200, 200, 200), a, b, 1)

        status = self.common_status() + [
            f"Preset {self.current_preset}: {PLANET_PRESETS[self.current_preset]['name']}   {orbit_line}",
        ]
        controls = (
            "LMB drag create / click inspect+follow   Doubleclick: center   RMB pan   Scroll zoom   "
            "1-3 preset   , . warp   SPACE pause   F cycle   C center   T trails   L labels   "
            "R reset   D demo   TAB help   ESC options"
        )
        self.draw_overlays(screen, status, controls)
