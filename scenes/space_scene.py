"""Shared base for scenes that run the N-body simulation (Sandbox, Solar System).

Units: world coordinates are metres, zoom is pixels per metre, sim time is seconds.
"""

import math

import pygame

import ui
from camera import (
    ZOOM_STEP,
    world_to_screen,
    screen_to_world,
    clamp_zoom,
    desired_camera_offset_for_target,
    smooth_follow,
    scale_bar,
)
from hud import HUD, TimeBar
from inspector import InspectorPanel, prograde
from orbit_assist import KIND_COLORS, draw_orbit
from orbits import find_primaries, body_elements, classify, conic_points, circular_speed
from physics import Simulation
from scenes.pause_menu import PauseMenu
from sim import merge_pair, remove_far_bodies
from starfield import Starfield
from units import AU, DAY, HOUR, YEAR, fmt_distance, fmt_time, fmt_duration_words

DOUBLECLICK_MS = 320
SKY_MAX_PX_PER_FRAME = 40.0

# (sim seconds per real second, how to say it)
SPEEDS = [
    (1, "Real time"),
    (10, "1 second = 10 seconds"),
    (60, "1 second = 1 minute"),
    (600, "1 second = 10 minutes"),
    (HOUR, "1 second = 1 hour"),
    (6 * HOUR, "1 second = 6 hours"),
    (DAY, "1 second = 1 day"),
    (3 * DAY, "1 second = 3 days"),
    (7 * DAY, "1 second = 1 week"),
    (YEAR / 12, "1 second = 1 month"),
    (YEAR / 4, "1 second = 3 months"),
    (YEAR, "1 second = 1 year"),
]

BASE_HELP = [
    ("Camera", [
        ("Click", "Select a body and follow it"),
        ("Double-click", "Centre on it"),
        ("Scroll", "Zoom"),
        ("Right-drag", "Move the view"),
        ("F", "Follow the next body"),
        ("C", "Centre on the followed body"),
    ]),
    ("Time", [
        ("Space", "Pause / resume"),
        (", and .", "Slower / faster"),
    ]),
    ("View", [
        ("T", "Trails on / off"),
        ("L", "Names on / off"),
        ("I", "Science details on / off"),
        ("H", "This help"),
        ("Esc", "Menu"),
    ]),
]


class SpaceScene:
    title = "SPACE"
    subtitle = None
    mode = "demo"
    zoom_bounds = (1e-12, 1e-3)   # px per metre: ~13 000 AU across a 1920 px screen, down to 1 px = 1 km
    default_speed = DAY
    despawn_distance = 1000 * AU
    max_dt = DAY

    def __init__(self, fonts, size, seed=1337):
        self.fonts = fonts
        self.w, self.h = size

        self.starfield = Starfield(self.w, self.h, count=300, seed=seed)
        self.hud = HUD()
        self.timebar = TimeBar()
        self.inspector = InspectorPanel(size=(self.w, self.h))
        self.inspector.set_mode(self.mode)
        self.pause_menu = PauseMenu(fonts, (self.w, self.h))
        self._paused_before_menu = False

        self.sim = Simulation([], max_dt=self.max_dt, on_collision=merge_pair)
        self.speed_index = [s for s, _ in SPEEDS].index(self.default_speed)

        self.camera_offset = pygame.Vector2(0, 0)
        self.zoom = 1e-9
        self.sky_pan = pygame.Vector2(0, 0)
        self._prev_center = None

        self.orbit_overlay = pygame.Surface((self.w, self.h), pygame.SRCALPHA)
        self.primaries = {}

        self.show_labels = True
        self.show_trails = True
        self.follow_target = None
        self._follow_ref = None
        self.hover_target = None
        self.paused = False

        self.panning = False
        self.pan_start_screen = None
        self.pan_start_offset = None

        self._last_click_ms = 0
        self._last_click_body = None

    # -- state ------------------------------------------------------------
    @property
    def bodies(self):
        return self.sim.bodies

    @property
    def warp(self):
        return SPEEDS[self.speed_index][0]

    def load(self, bodies, view_radius):
        """Replace the world and frame it so view_radius metres fit on screen."""
        self.sim.set_bodies(bodies)
        self.sim.reset_clock()
        self.follow_target = None
        self.hover_target = None
        self.inspector.clear()
        self.primaries = find_primaries(self.bodies)
        self.zoom = clamp_zoom(0.45 * min(self.w, self.h) / view_radius, *self.zoom_bounds)
        center = max(bodies, key=lambda b: b.mass).pos if bodies else pygame.Vector2(0, 0)
        self._center_on_point(center)

    def date_text(self):
        return f"Elapsed: {fmt_duration_words(self.sim.t)}" if self.sim.t > 0 else "Start"

    def help_groups(self):
        return BASE_HELP

    # -- camera helpers -----------------------------------------------------
    def _center_on_point(self, pos):
        self.camera_offset = desired_camera_offset_for_target(pos, (self.w, self.h), self.zoom)

    def _center_on_target(self, target):
        if target is not None:
            self._center_on_point(target.pos)

    def _follow_candidates(self):
        planets = [b for b in self.bodies if not b.is_star]
        return planets if planets else list(self.bodies)

    def _cycle_follow(self):
        candidates = self._follow_candidates()
        if not candidates:
            self.follow_target = None
            return
        if self.follow_target not in candidates:
            self.follow_target = candidates[0]
        else:
            i = candidates.index(self.follow_target)
            self.follow_target = candidates[(i + 1) % len(candidates)]
        self.inspector.set_selected(self.follow_target)

    def _pick_body_at_screen(self, screen_pos):
        """Body under the cursor. When several overlap on screen (Earth and Moon zoomed out), take the heaviest."""
        p = pygame.Vector2(screen_pos)
        hits = []
        for b in self.bodies:
            sp = world_to_screen(b.pos, self.camera_offset, self.zoom)
            d = (sp - p).length()
            if d <= max(10, b.screen_radius(self.zoom) + 8):
                hits.append((d, b))
        if not hits:
            return None
        nearest = min(d for d, _ in hits)
        return max((b for d, b in hits if d <= nearest + 6), key=lambda b: b.mass)

    def _double_clicked(self, body):
        now = pygame.time.get_ticks()
        ok = body is not None and self._last_click_body is body and (now - self._last_click_ms) <= DOUBLECLICK_MS
        self._last_click_ms = now
        self._last_click_body = body
        return ok

    def _open_pause_menu(self):
        self._paused_before_menu = self.paused
        self.pause_menu.open = True
        self.paused = True

    def _close_pause_menu(self):
        self.pause_menu.close()
        self.paused = self._paused_before_menu

    def _over_ui(self, pos):
        return self.timebar.rect.collidepoint(pos) or self.inspector.contains(pos)

    # -- input ----------------------------------------------------------------
    def handle_scene_event(self, event):
        """Scene-specific input. Return True if consumed."""
        return False

    def handle_event(self, event):
        if self.hud.show_help:
            if event.type == pygame.KEYDOWN and event.key in (pygame.K_h, pygame.K_TAB, pygame.K_ESCAPE):
                self.hud.show_help = False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                self.hud.show_help = False
            return None

        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            if self.pause_menu.open:
                self._close_pause_menu()
            else:
                self._open_pause_menu()
            return None

        if self.pause_menu.open:
            action = self.pause_menu.handle_event(event)
            if action in ("RESUME", "MENU", "QUIT"):
                self._close_pause_menu()
            return action if action in ("MENU", "QUIT") else None

        action = self.timebar.handle_event(event)
        if action == "SLOWER":
            self.speed_index = max(0, self.speed_index - 1)
        elif action == "FASTER":
            self.speed_index = min(len(SPEEDS) - 1, self.speed_index + 1)
        elif action == "PAUSE":
            self.paused = not self.paused
        if action:
            return None

        if self.inspector.handle_event(event):
            # Velocity or engine edits are outside gravity: re-baseline the integrator.
            self.sim.invalidate()
            return None

        if self.handle_scene_event(event):
            return None

        if event.type == pygame.KEYDOWN:
            k = event.key
            if k in (pygame.K_h, pygame.K_TAB):
                self.hud.toggle_help()
            elif k == pygame.K_i:
                self.inspector.details = not self.inspector.details
            elif k == pygame.K_SPACE:
                self.paused = not self.paused
            elif k == pygame.K_l:
                self.show_labels = not self.show_labels
            elif k == pygame.K_t:
                self.show_trails = not self.show_trails
            elif k in (pygame.K_RIGHTBRACKET, pygame.K_PERIOD):
                self.speed_index = min(len(SPEEDS) - 1, self.speed_index + 1)
            elif k in (pygame.K_LEFTBRACKET, pygame.K_COMMA):
                self.speed_index = max(0, self.speed_index - 1)
            elif k == pygame.K_f:
                self._cycle_follow()
            elif k == pygame.K_c:
                target = self.follow_target
                if target is None and self.bodies:
                    target = max(self.bodies, key=lambda b: b.mass)
                self._center_on_target(target)

        if event.type == pygame.MOUSEWHEEL:
            mouse_screen = pygame.Vector2(pygame.mouse.get_pos())
            before = screen_to_world(mouse_screen, self.camera_offset, self.zoom)
            if event.y > 0:
                self.zoom *= ZOOM_STEP
            elif event.y < 0:
                self.zoom /= ZOOM_STEP
            self.zoom = clamp_zoom(self.zoom, *self.zoom_bounds)
            after = screen_to_world(mouse_screen, self.camera_offset, self.zoom)
            self.camera_offset += before - after

        if event.type == pygame.MOUSEMOTION:
            self.hover_target = None if self._over_ui(event.pos) else self._pick_body_at_screen(event.pos)
            if self.panning:
                delta = pygame.Vector2(event.pos) - self.pan_start_screen
                self.camera_offset = self.pan_start_offset - delta / self.zoom

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            picked = self._pick_body_at_screen(event.pos)
            if picked is not None:
                dbl = self._double_clicked(picked)
                self.follow_target = picked
                self.inspector.set_selected(picked)
                if dbl:
                    self._center_on_target(picked)

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
            self.panning = True
            self.pan_start_screen = pygame.Vector2(event.pos)
            self.pan_start_offset = self.camera_offset.copy()
            self.follow_target = None
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 3:
            self.panning = False

        return None

    # -- simulation -------------------------------------------------------------
    def _apply_engines(self):
        for b in self.bodies:
            if b.engine:
                b.user_acc = prograde(b, self.primaries.get(b)) * b.engine
            elif b.user_acc.x or b.user_acc.y:
                b.user_acc.update(0, 0)

    def update(self, dt):
        ui_dt = max(0.0, min(1 / 30, dt))

        if not self.paused:
            self._apply_engines()
            self.sim.advance(dt, self.warp)

            if self.despawn_distance:
                kept = remove_far_bodies(self.bodies, self.despawn_distance)
                if len(kept) != len(self.bodies):
                    self.sim.set_bodies(kept)

        if self.follow_target is not None and self.follow_target not in self.bodies:
            self.follow_target = None
        if self.inspector.selected is not None and self.inspector.selected not in self.bodies:
            self.inspector.clear()
        if self.hover_target is not None and self.hover_target not in self.bodies:
            self.hover_target = None

        self.primaries = find_primaries(self.bodies)
        self.inspector.set_context(self.primaries)

        if not self.paused:
            for b in self.bodies:
                el = body_elements(b, self.primaries.get(b))
                # 150 points per turn at the current distance: dense where the path curves most.
                turn = 2 * math.pi * math.sqrt(el["r"] ** 3 / el["mu"]) if el else None
                b.record_trail(self.sim.t, turn / 150.0 if turn else self.max_dt)

        if self.follow_target is not None:
            # Move rigidly with the target, then ease out any remaining offset.
            # Pure easing lags behind fast bodies at high speed and loses them when zoomed in.
            if self._follow_ref is not None and self._follow_ref[0] is self.follow_target:
                self.camera_offset += self.follow_target.pos - self._follow_ref[1]
            self._follow_ref = (self.follow_target, self.follow_target.pos.copy())
            self.camera_offset = smooth_follow(
                self.camera_offset, self.follow_target.pos, (self.w, self.h), self.zoom, ui_dt, strength=12.0
            )

        return None

    # -- drawing ------------------------------------------------------------------
    def _update_sky(self):
        center = self.camera_offset + pygame.Vector2(self.w / 2, self.h / 2) / self.zoom
        if self._prev_center is not None:
            d = (center - self._prev_center) * self.zoom
            if d.length() > SKY_MAX_PX_PER_FRAME:
                d.scale_to_length(SKY_MAX_PX_PER_FRAME)
            self.sky_pan += d
        self._prev_center = center

    def _draw_labels(self, screen):
        if not self.show_labels:
            return
        f = ui.font(13, "semibold")
        for body in self.bodies:
            if not body.name:
                continue
            sp = world_to_screen(body.pos, self.camera_offset, self.zoom)
            if not (-50 < sp.x < self.w + 50 and -50 < sp.y < self.h + 50):
                continue
            primary = self.primaries.get(body)
            if primary is not None and (body.pos - primary.pos).length() * self.zoom < 20:
                continue  # would sit on top of its primary's label
            r = min(body.screen_radius(self.zoom), 2000)
            selected = body is self.inspector.selected or body is self.follow_target
            gap = 12 if selected else 4
            col = ui.TEXT if (selected or body is self.hover_target) else ui.TEXT_DIM
            label = f.render(body.name, True, col)
            shadow = f.render(body.name, True, (0, 0, 0))
            x = int(sp.x - label.get_width() // 2)
            y = int(sp.y - r - gap - label.get_height())
            screen.blit(shadow, (x + 1, y + 1))
            screen.blit(label, (x, y))

    def _draw_selected_orbit(self, screen):
        b = self.inspector.selected
        if b is None:
            return
        primary = self.primaries.get(b)
        el = body_elements(b, primary)
        if el is None:
            return
        kind = classify(el, primary.radius)
        pts = conic_points(el, primary.pos, r_max=20 * el["r"])
        draw_orbit(screen, self.orbit_overlay, pts, self.camera_offset, self.zoom, KIND_COLORS[kind], alpha=110)

    def _draw_scale_bar(self, screen):
        length_m = scale_bar(self.zoom)
        px = length_m * self.zoom
        x0, y0 = 24, self.h - 26
        col = ui.TEXT_DIM
        pygame.draw.line(screen, col, (x0, y0), (x0 + px, y0), 1)
        pygame.draw.line(screen, col, (x0, y0 - 5), (x0, y0 + 5), 1)
        pygame.draw.line(screen, col, (x0 + px, y0 - 5), (x0 + px, y0 + 5), 1)
        ui.text(screen, fmt_distance(length_m, trim=True), (x0 + px + 10, y0), 13, col, anchor="midleft")

    def _draw_ring(self, screen, body, extra, color, width):
        if body.screen_radius(self.zoom) > 40:
            return  # big enough to see, and a ring would look like an orbit
        sp = world_to_screen(body.pos, self.camera_offset, self.zoom)
        if -1e4 < sp.x < 1e4 and -1e4 < sp.y < 1e4:
            r = int(min(body.screen_radius(self.zoom), 5000) + extra)
            pygame.draw.circle(screen, color, (int(sp.x), int(sp.y)), r, width)

    def _trail_visible(self, body):
        return self.show_trails

    def draw_world(self, screen):
        self._update_sky()
        screen.fill((5, 5, 15))
        self.starfield.draw(screen, self.sky_pan, 1.0)

        self._draw_selected_orbit(screen)

        for body in self.bodies:
            body.draw(screen, self.camera_offset, self.zoom, draw_trail=self._trail_visible(body))

        self._draw_labels(screen)

        if self.hover_target is not None and self.hover_target is not self.follow_target:
            self._draw_ring(screen, self.hover_target, 8, (180, 180, 180), 1)
        if self.follow_target is not None:
            self._draw_ring(screen, self.follow_target, 7, (240, 240, 240), 2)

        sel = self.inspector.selected
        if sel is not None and self.inspector.show_arrows:
            primary = self.primaries.get(sel)
            rel_vel = v_ref = a_ref = None
            el = body_elements(sel, primary)
            if el is not None:
                rel_vel = sel.vel - primary.vel
                v_ref = circular_speed(el["mu"], el["r"])
                a_ref = el["mu"] / (el["r"] ** 2)
            sel.draw_vectors(
                screen, self.camera_offset, self.zoom, show_vel=True, show_acc=True,
                rel_vel=rel_vel, v_ref=v_ref, a_ref=a_ref,
            )

        self._draw_scale_bar(screen)

    def science_lines(self):
        drift = self.sim.energy_drift()
        if drift is None:
            drift_txt = "n/a while engines run" if any(b.engine for b in self.bodies) else "n/a"
        else:
            drift_txt = f"{drift:+.1e}"
        return [
            f"Step {fmt_time(self.sim.last_dt)}  ·  {len(self.bodies)} bodies",
            f"Energy drift {drift_txt}",
        ]

    def speed_warning(self):
        if self.sim.cpu_limited and not self.paused:
            return f"Computer can't keep up: running at about 1 s = {fmt_duration_words(self.sim.achieved_warp)}"
        return None

    def draw_overlays(self, screen):
        extra = self.science_lines() if self.inspector.details else ()
        self.hud.draw(screen, self.title, self.subtitle, extra)

        self.timebar.draw(screen, self.date_text(), SPEEDS[self.speed_index][1], self.paused, self.speed_warning())

        self.inspector.draw(screen)
        self.hud.draw_help(screen, self.help_groups())
        self.pause_menu.draw(screen, title="OPTIONS")
