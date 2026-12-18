import math

import pygame

from bodies import Body
from camera import screen_to_world
import ui
from orbit_assist import KIND_COLORS, draw_orbit
from orbits import primary_for_point, elements, classify, conic_points, circular_speed
from scenes.space_scene import SpaceScene, BASE_HELP
from units import G, AU, M_SUN, R_SUN, fmt_speed, fmt_duration_words

PLANET_PRESETS = {
    1: {"name": "Small rocky", "hint": "like Mars", "mass": 6.417e23, "radius": 3.3895e6, "color": (255, 180, 140), "min_px": 4, "art": "mars"},
    2: {"name": "Earth-sized", "hint": "like Earth", "mass": 5.9722e24, "radius": 6.371e6, "color": (160, 190, 255), "min_px": 5, "art": "earth"},
    3: {"name": "Gas giant", "hint": "like Jupiter", "mass": 1.89813e27, "radius": 6.9911e7, "color": (210, 190, 150), "min_px": 7, "art": "jupiter"},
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
        result[-1].art = p["art"]
    return result


SANDBOX_HELP = [("Sandbox", [
    ("Left-drag", "Launch a body (longer drag = faster)"),
    ("1  2  3", "Small rocky / Earth-sized / Gas giant"),
    ("D", "Load three example planets"),
    ("R", "Start over with just the Sun"),
])] + BASE_HELP


class SandboxScene(SpaceScene):
    title = "Sandbox"
    subtitle = "Build your own solar system"
    mode = "sandbox"

    def __init__(self, fonts, size):
        super().__init__(fonts, size, seed=1337)
        self.current_preset = 2
        self.preset_buttons = {k: ui.Button(size=14) for k in PLANET_PRESETS}
        self.toolbar_rect = pygame.Rect(0, 0, 0, 0)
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

    def help_groups(self):
        return SANDBOX_HELP

    def _over_ui(self, pos):
        return super()._over_ui(pos) or self.toolbar_rect.collidepoint(pos)

    def handle_scene_event(self, event):
        for key, btn in self.preset_buttons.items():
            if btn.hit(event):
                self.current_preset = key
                return True
        if event.type == pygame.MOUSEBUTTONDOWN and self.toolbar_rect.collidepoint(event.pos):
            return True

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
                self.bodies[-1].art = p["art"]
            self.dragging = False
            self.drag_start_world = None
            self.drag_current_world = None
            return True

        return False

    # -- drawing ------------------------------------------------------------
    def _draw_toolbar(self, screen):
        bw, bh, gap = 190, 52, 10
        n = len(self.preset_buttons)
        w = n * bw + (n - 1) * gap + 28
        h = bh + 46
        self.toolbar_rect = pygame.Rect((self.w - w) // 2, self.h - h - 14, w, h)
        ui.panel(screen, self.toolbar_rect)
        ui.text(screen, "Pick a body, then drag in empty space to launch it",
                (self.toolbar_rect.centerx, self.toolbar_rect.y + 10), 13, ui.TEXT_DIM, anchor="midtop")

        x = self.toolbar_rect.x + 14
        y = self.toolbar_rect.y + 34
        for key, btn in self.preset_buttons.items():
            p = PLANET_PRESETS[key]
            btn.rect = pygame.Rect(x, y, bw, bh)
            btn.active = key == self.current_preset
            btn.draw(screen)
            pygame.draw.circle(screen, p["color"], (x + 24, y + bh // 2), 3 + p["min_px"])
            ui.text(screen, p["name"], (x + 46, y + 8), 15, ui.TEXT, "semibold")
            ui.text(screen, f"{p['hint']}  ·  key {key}", (x + 46, y + 29), 12, ui.TEXT_DIM)
            x += bw + gap

    def _draw_launch_hint(self, screen, anchor, primary, el, kind):
        the = "the " if primary.name == "Sun" else ""
        pname = f"{the}{primary.name or 'body'}"
        head, col = {
            "BOUND": (f"Will orbit {pname}", ui.GOOD),
            "ESCAPE": (f"Too fast: escapes {pname}", ui.BAD),
            "IMPACT": (f"Will crash into {pname}", ui.WARN),
        }[kind]
        ratio = el["v"] / circular_speed(el["mu"], el["r"])
        lines = [(head, 15, col, "semibold"), (f"Launch speed {fmt_speed(el['v'])}", 13, ui.TEXT, "regular")]
        if kind == "BOUND" and el["period"]:
            lines.append((f"One orbit takes {fmt_duration_words(el['period'])}", 13, ui.TEXT_DIM, "regular"))
        if 0.95 <= ratio <= 1.05:
            lines.append(("Almost perfectly circular", 12, ui.TEXT_DIM, "regular"))
        elif kind != "ESCAPE" and ratio > 1.3:
            lines.append(("Close to escape speed", 12, ui.TEXT_DIM, "regular"))

        surfs = [ui.font(sz, wt).render(t, True, c) for t, sz, c, wt in lines]
        w = max(sf.get_width() for sf in surfs) + 24
        h = sum(sf.get_height() for sf in surfs) + 18
        rect = pygame.Rect(int(anchor.x) + 18, int(anchor.y) + 18, w, h)
        rect.clamp_ip(screen.get_rect().inflate(-20, -20))
        ui.panel(screen, rect, radius=10)
        y = rect.y + 9
        for sf in surfs:
            screen.blit(sf, (rect.x + 12, y))
            y += sf.get_height()

    def draw(self, screen):
        self.draw_world(screen)

        hint = None
        if self.dragging and self.drag_start_world is not None:
            primary, vel, el = self._launch_state()
            a = (self.drag_start_world - self.camera_offset) * self.zoom
            b = (self.drag_current_world - self.camera_offset) * self.zoom
            pygame.draw.line(screen, (200, 200, 200), a, b, 1)
            pygame.draw.circle(screen, PLANET_PRESETS[self.current_preset]["color"], (int(a.x), int(a.y)),
                               PLANET_PRESETS[self.current_preset]["min_px"])
            if el is not None and (b - a).length() >= MIN_DRAG_PX:
                kind = classify(el, primary.radius)
                pts = conic_points(el, primary.pos, r_max=20 * el["r"])
                draw_orbit(screen, self.orbit_overlay, pts, self.camera_offset, self.zoom, KIND_COLORS[kind], alpha=170)
                hint = (b, primary, el, kind)

        self._draw_toolbar(screen)
        self.draw_overlays(screen)
        if hint:
            self._draw_launch_hint(screen, *hint)
