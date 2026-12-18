"""Missions: fly a probe with real fuel limits, plan burns, reach goals."""

import math

import pygame

import ui
from camera import clamp_zoom, draw_polyline, world_to_screen
from orbits import circular_speed
from predict import (
    Ephemeris, Node, node_axes, node_burn, predict_node, propagate, suggest_correction, suggest_transfer,
)
from scenes.demo import DemoScene, create_solar_system
from scenes.space_scene import BASE_HELP, SPEEDS, SpaceScene
from spacecraft import Probe
from units import AU, DAY, G, HOUR, MINUTE, R_EARTH, fmt_duration_words, fmt_speed

PARKING_ALTITUDE = 400e3       # about where the International Space Station flies
DRAG_DV = 0.05                 # m/s per pixel^2 when dragging a burn: gentle near the centre
PATH_COLOR = (120, 170, 255)
PLAN_COLOR = (255, 190, 90)

MISSIONS = [
    {
        "key": "raise", "name": "Raise your orbit", "tag": "First flight",
        "brief": ["You start 400 km above Earth.", "Climb until every part of your", "orbit is 2 000 km up or higher."],
        "steps": ["Lift one side above 2 000 km", "Lift the other side too"],
        "target": None, "start_day": 0, "trip": 2.2e7, "horizon": 10 * DAY,
    },
    {
        "key": "moon", "name": "Orbit the Moon", "tag": "Like Apollo 8, 1968",
        "brief": ["Fly 384 000 km to the Moon,", "then brake so its gravity", "can catch you."],
        "steps": ["Set a course for the Moon", "Arrive at the Moon", "Brake into orbit around it"],
        "target": "Moon", "start_day": 0, "trip": 4.6e8, "horizon": 12 * DAY,
    },
    {
        "key": "mars", "name": "Reach Mars", "tag": "Launch window of April 2001",
        "brief": ["Leave Earth behind and cross", "to another planet. It takes", "more than half a year."],
        "steps": ["Set a course for Mars", "Leave Earth's gravity behind", "Pass within 500 000 km of Mars"],
        # 7 April 2001, the day NASA launched Mars Odyssey.
        "target": "Mars", "start_day": 461.5, "trip": 1.9 * AU, "horizon": 330 * DAY,
    },
]

MISSION_HELP = [("Flying", [
    ("Click your path", "Plan a burn there"),
    ("Drag the burn", "Set direction and strength"),
    ("Enter", "Do the planned burn"),
    ("Delete", "Remove it"),
])] + BASE_HELP


def the(body):
    return f"the {body.name}" if body.name in ("Sun", "Moon") else body.name


def km(m):
    """Distances people compare with each other, always in km."""
    k = m / 1e3
    if k >= 1e6:
        return f"{k / 1e6:.1f} million km"
    return f"{k:,.0f} km".replace(",", " ")


def near_screen(p):
    return abs(p.x) < 1e4 and abs(p.y) < 1e4


class MissionScene(SpaceScene):
    title = "Missions"
    subtitle = "Choose where to go"
    mode = "mission"
    max_dt = 8 * HOUR
    default_speed = MINUTE

    def __init__(self, fonts, size):
        super().__init__(fonts, size, seed=77)
        self.inspector.show_arrows = False
        self.mission = None
        self.index = 0
        self.probe = None
        self.target = None
        self.eph = None
        self._slowed = None
        self._resume_after = False

        self.choosing = True
        self.card_buttons = [ui.Button() for _ in MISSIONS]
        self.btn_suggest = ui.Button("Suggest a burn", size=14)
        self.btn_restart = ui.Button("Start over", size=13)
        self.btn_choose = ui.Button("All missions", size=13)
        self.view_buttons = {}
        self.btn_do = ui.Button("Do this burn", size=14)
        self.btn_remove = ui.Button("Remove", size=14)
        self.btn_next = ui.Button("Next mission", size=14)
        self.btn_retry = ui.Button("Try again", size=14)
        self.steppers = []
        self.panels = {}
        self._reset_flight()

    def _reset_flight(self):
        self.path = None          # where we are heading
        self.plan = None          # where the planned burn would take us
        self.plan_burn = None
        self.node = None
        self.drag = False
        self._path_job = self._plan_job = self._search_job = None
        self._path_dirty = True
        self._plan_dirty = False
        self._path_age = 0.0
        self._had_burn = False
        self._near_target = False
        self.done_steps = 0
        self.result = None        # None, "WON" or "LOST"
        self.result_text = ""
        self.message = None       # [text, seconds left]
        self.panels = {}

    def start(self, index):
        self.index = index
        self.mission = m = MISSIONS[index]
        bodies = create_solar_system()
        t0 = m["start_day"] * DAY
        if t0:
            # Let gravity carry the planets to the launch date.
            eph = Ephemeris(bodies, 0.0)
            for i, b in enumerate(bodies):
                x, y, vx, vy = eph.state(i, t0)
                b.pos.update(x, y)
                b.vel.update(vx, vy)

        self.earth = next(b for b in bodies if b.name == "Earth")
        self.target = next((b for b in bodies if b.name == m["target"]), None)
        r = R_EARTH + PARKING_ALTITUDE
        v = circular_speed(G * self.earth.mass, r)
        self.probe = Probe(self.earth.pos + pygame.Vector2(r, 0), self.earth.vel + pygame.Vector2(0, -v))
        self.eph = Ephemeris(bodies, t0)
        self._reset_flight()

        self.load(bodies + [self.probe], view_radius=1.4 * r)
        self.sim.t = t0
        self.title, self.subtitle = m["name"], m["tag"]
        self.speed_index = [s for s, _ in SPEEDS].index(self.default_speed)
        self.paused = False
        self.choosing = False
        self.view_buttons = {"ORBIT": ui.Button("My orbit", size=13)}
        if self.target is not None:
            self.view_buttons["TARGET"] = ui.Button(self.target.name, size=13)
            self.view_buttons["TRIP"] = ui.Button("Whole trip", size=13)
        self.set_view("ORBIT")

    # -- small helpers ------------------------------------------------------
    def date_text(self):
        return DemoScene.date_text(self)

    def help_groups(self):
        return MISSION_HELP

    def say(self, text, seconds=6.0):
        self.message = [text, seconds]

    def _state(self):
        p = self.probe
        return (self.sim.t, p.pos.x, p.pos.y, p.vel.x, p.vel.y)

    @property
    def flying(self):
        return self.probe is not None and self.probe in self.bodies

    @property
    def planets(self):
        return self.eph.bodies

    @property
    def target_index(self):
        return self.planets.index(self.target) if self.target is not None else None

    def _primary(self):
        return self.primaries.get(self.probe)

    def set_view(self, which):
        if which == "ORBIT":
            follow = self._primary() or self.earth
            i = self.planets.index(follow)
            el = self.eph.elements(self._state(), i)
            far = el["ra"] if el["ra"] and el["ra"] < self.eph.soi[i] else 2 * el["r"]
            radius = 1.7 * max(far, 1.3 * follow.radius)  # leaves room for the burn planner
        elif which == "TRIP":
            follow = self.earth if self.target.name == "Moon" else self.planets[self.eph.soi.index(math.inf)]
            radius = self.mission["trip"]
        else:
            follow = self.target
            radius = 1.2e7 if follow.name == "Moon" else 4e8
        self.zoom = clamp_zoom(0.45 * min(self.w, self.h) / radius, *self.zoom_bounds)
        self.follow_target = follow
        self._follow_ref = None
        self._center_on_point(follow.pos)

    def _frame(self):
        """Body the paths are drawn around: the smallest sphere of influence that fills the view."""
        half = 0.5 * min(self.w, self.h) / self.zoom
        centre = self.camera_offset + pygame.Vector2(self.w, self.h) / (2 * self.zoom)
        best = self.eph.soi.index(math.inf)
        for i, b in enumerate(self.planets):
            soi = self.eph.soi[i]
            if half < soi < self.eph.soi[best] and (b.pos - centre).length() < soi:
                best = i
        return best

    def _to_screen(self, path, state, frame):
        """Screen position of a state on a path, drawn relative to the frame body.

        Uses the path's own forecast: self.eph may be newer and not worked out that far yet.
        """
        px, py, _, _ = path.eph.state(frame, state[0])
        world = self.planets[frame].pos + pygame.Vector2(state[1] - px, state[2] - py)
        return world_to_screen(world, self.camera_offset, self.zoom)

    # -- time ----------------------------------------------------------------
    @property
    def warp(self):
        """Chosen speed, held back near burns and arrivals so they aren't over in a blink."""
        w = SPEEDS[self.speed_index][0]
        self._slowed = None
        if not self.flying:
            return w
        burn = self.probe.burn
        cap, reason = math.inf, None
        if burn is not None:
            left = burn.t_start - self.sim.t
            cap = max(10.0, 1.5 * left) if left > 0 else max(1.0, burn.duration / 5.0)
            reason = "Slowing down for the burn"
        elif self.target is not None and self._primary() is not self.target:
            d = (self.target.pos - self.probe.pos).length()
            if d < 3 * self.eph.soi[self.target_index]:
                v = (self.target.vel - self.probe.vel).length()
                cap = max(600.0, 0.5 * d / max(v, 1.0))
                reason = f"Slowing down near {the(self.target)}"
        if cap < w:
            self._slowed = reason
            return cap
        return w

    def speed_warning(self):
        return super().speed_warning() or (self._slowed if not self.paused else None)

    # -- planning --------------------------------------------------------------
    def _can_plan(self):
        return (self.flying and self.path is not None and self.probe.burn is None
                and self._search_job is None and self.result != "LOST")

    def _set_node(self, node):
        self.node = node
        self.plan = self.plan_burn = None
        self._plan_job = None
        self._plan_dirty = node is not None
        self.drag = False
        if node is not None:
            self.paused = True

    def _node_changed(self):
        self.node.t = min(max(self.node.t, self.sim.t), self.path.times[-1])
        self._plan_dirty = True
        self.plan_burn = node_burn(self.probe, self.path, self.node)

    def _burn_problem(self):
        if self.node.dv < 0.05:
            return "Drag the burn marker, or use the buttons"
        burn = self.plan_burn
        if burn is None:
            return "Working it out..."
        if burn.fuel > self.probe.fuel:
            return "Not enough fuel for this burn"
        if burn.t_start < self.sim.t:
            return "Too soon: move the burn later"
        return None

    def commit(self):
        if self.node is None or self._burn_problem():
            return
        self.probe.burn = self.plan_burn
        self._set_node(None)
        self._path_job = None
        self._path_dirty = True
        self.paused = False

    def remove_burn(self):
        if self.probe is not None and self.probe.burn is not None:
            self.probe.burn = None
            self.probe.burning = False
            self._path_job = None
            self._path_dirty = True
        self._set_node(None)

    def suggest(self):
        if not self._can_plan():
            return
        self._set_node(None)
        self._resume_after = self.paused
        self.paused = True
        self._path_job = None
        self._path_dirty = True       # search from exactly where we are now
        self._search_job = self._suggestion()

    def _suggestion(self):
        """Generator: returns (Node or None, explanation)."""
        while self._path_dirty or self._path_job is not None:
            yield
        path, probe, now, eph = self.path, self.probe, self.sim.t, self.eph
        here = self._primary()
        hi = self.planets.index(here)
        el = eph.elements(path.states[0], hi)

        if self.target is None:
            goal = R_EARTH + 2.1e6
            if el["period"] is None or here is not self.earth:
                return None, "You have left Earth. Start over to try again."
            if el["rp"] >= R_EARTH + 2e6:
                return None, "Your whole orbit is already high enough."
            if el["ra"] < goal - 5e4:
                t = now + 10 * MINUTE
                e2 = eph.elements(path.state_at(t), hi)
                dv = math.sqrt(eph.gms[hi] * (2 / e2["r"] - 2 / (e2["r"] + goal))) - e2["v"]
                return Node(t, dv), "Speeding up here lifts the opposite side of your orbit."
            return self._burn_at_top(path, hi, now), "Speeding up at the highest point lifts the lowest point."

        ti = self.target_index
        target = self.target
        moon = target.name == "Moon"

        arriving = (path.closest is not None and path.closest[1] > now
                    and target.radius * 1.02 < path.closest[0] < 0.5 * eph.soi[ti])
        if here is target or arriving:
            if not moon:
                return None, "You are on course for Mars. Speed up time and enjoy the ride."
            t = max(path.closest[1], now + 5 * MINUTE)
            e2 = eph.elements(path.state_at(t), ti)
            return (Node(t, circular_speed(eph.gms[ti], e2["r"]) - e2["v"]),
                    "Braking at the closest point lets the Moon's gravity catch you.")

        aim, tol = (target.radius + 2e6, 1e6) if moon else (4e7, 2e7)
        if here is self.earth and el["period"] and el["period"] < DAY:
            found = yield from suggest_transfer(probe, path, ti, aim, tol)
            why = f"Speeding up here swings you out to meet {the(target)} when it arrives."
        else:
            lead = 30 * MINUTE if here is self.earth else 6 * HOUR
            found = yield from suggest_correction(probe, path, ti, aim, tol, lead, self.mission["horizon"])
            why = f"A small push now corrects your course for {the(target)}."
        if found is None or found[1] > 0.5 * eph.soi[ti]:
            return None, f"Couldn't find a burn that reaches {the(target)} from here."
        return found[0], why

    def _burn_at_top(self, path, hi, now):
        """Burn that makes the orbit round at its next highest point."""
        top = None
        for s in path.states:
            if s[0] < now + 3 * MINUTE:
                continue
            r = self.eph.relative(s, hi)[0].length()
            if top is None or r > top[0] + 1e3:
                top = (r, s)
        el = self.eph.elements(top[1], hi)
        return Node(top[1][0], circular_speed(self.eph.gms[hi], el["r"]) - el["v"])

    def _work(self, real_dt):
        """Run background calculations for a few milliseconds."""
        self._path_age += real_dt
        if self._path_job is None and self.node is None:
            if self._path_dirty or (not self.paused and self._path_age > 0.5):
                if not self.eph.matches(self.sim.t, self._primary()):
                    self.eph = Ephemeris([b for b in self.bodies if b is not self.probe], self.sim.t)
                self._path_job = propagate(self.eph, self._state(), self.probe.burn,
                                           target=self.target_index, horizon=self.mission["horizon"])
                self._path_dirty = False
                self._path_age = 0.0
        if self._plan_job is None and self._plan_dirty and self.path is not None:
            self._plan_dirty = False
            self.plan_burn = node_burn(self.probe, self.path, self.node)
            if self.plan_burn.fuel < self.probe.fuel and self.node.dv >= 0.05:
                self._plan_job = predict_node(self.probe, self.path, self.node,
                                              target=self.target_index, horizon=self.mission["horizon"])
            else:
                self.plan = None

        end = pygame.time.get_ticks() + (10 if self.paused else 3)
        while pygame.time.get_ticks() < end:
            name = next((n for n in ("_path_job", "_plan_job", "_search_job") if getattr(self, n) is not None), None)
            if name is None:
                return
            try:
                next(getattr(self, name))
            except StopIteration as stop:
                setattr(self, name, None)
                if name == "_path_job":
                    self.path = stop.value
                elif name == "_plan_job":
                    self.plan = stop.value
                else:
                    node, why = stop.value
                    self.say(why, 14.0)
                    self.paused = self._resume_after
                    if node is not None:
                        self._set_node(node)
                        self._node_changed()
                    return

    # -- progress ---------------------------------------------------------------
    def _step_done(self, k):
        primary = self._primary()
        if primary is None:
            return False
        i = self.planets.index(primary)
        el = self.eph.elements(self._state(), i)
        bound = el["ra"] is not None and el["ra"] < 0.8 * self.eph.soi[i]
        key = self.mission["key"]
        if key == "raise":
            return primary is self.earth and bound and (el["ra"] if k == 0 else el["rp"]) >= R_EARTH + 2e6

        if k == 0:
            limit = 0.5 * self.eph.soi[self.target_index] if key == "moon" else 5e8
            near = self.path.closest if self.path is not None else None
            return primary is self.target or (near is not None and near[0] < limit)
        if key == "moon":
            # The Moon's grip is weak far out, so ask for an orbit that will last.
            return primary is self.target and (k == 1 or (
                bound and el["ra"] < 0.6 * self.eph.soi[i] and el["rp"] > 1.005 * self.target.radius))
        if k == 1:
            return primary is not self.earth and primary.name != "Moon"
        return (self.probe.pos - self.target.pos).length() < 5e8

    def _check_progress(self):
        if self.result is not None or self.probe.burning:
            return
        steps = self.mission["steps"]
        while self.done_steps < len(steps) and self._step_done(self.done_steps):
            self.done_steps += 1
        if self.done_steps == len(steps):
            self.result = "WON"
            left = self.probe.fuel / self.probe.fuel_capacity
            took = self.sim.t - self.mission["start_day"] * DAY
            self.result_text = f"Took {fmt_duration_words(took)}, with {left:.0%} of the fuel left."

    def update(self, dt):
        if self.choosing:
            return
        if self.message is not None:
            self.message[1] -= dt
            if self.message[1] <= 0:
                self.message = None

        before = self._primary()
        super().update(dt)

        if not self.flying:
            if self.result != "LOST":
                where = the(before) if before is not None else "something"
                self.result, self.result_text = "LOST", f"The probe hit {where}."
                self._set_node(None)
                self.path = self._path_job = self._search_job = None
            return

        # Trails are kept relative to what each body orbits, so they close into loops.
        for b in self.bodies:
            b.set_trail_ref(self.primaries.get(b))

        burn = self.probe.burn
        if burn is not None:
            self.probe.heading = pygame.Vector2(burn.ux, burn.uy)
        else:
            v = self.probe.vel - self._primary().vel
            if v.length_squared():
                self.probe.heading = v.normalize()
        if self._had_burn and burn is None:
            self._path_dirty = True
        self._had_burn = burn is not None

        if self.target is not None and self._primary() is self.target and not self._near_target:
            self._near_target = True
            self.speed_index = min(self.speed_index, [s for s, _ in SPEEDS].index(600))
            self.say(f"You have arrived at {the(self.target)}. Time slowed down.", 8.0)
            self.set_view("TARGET")

        if self.node is not None and not self.paused and self.plan_burn and self.plan_burn.t_start < self.sim.t:
            self._set_node(None)
            self.say("The planned burn was missed, so it was removed.")

        self._work(dt)
        self._check_progress()

    # -- input ---------------------------------------------------------------------
    def handle_event(self, event):
        if self.choosing:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                if self.mission is None:
                    return "MENU"
                self.choosing = False
                return None
            for i, b in enumerate(self.card_buttons):
                if b.hit(event) or (event.type == pygame.KEYDOWN and event.key == pygame.K_1 + i):
                    self.start(i)
                    break
            return None
        return super().handle_event(event)

    def _over_ui(self, pos):
        return super()._over_ui(pos) or any(r.collidepoint(pos) for r in self.panels.values())

    def _path_hit(self, pos):
        """Time on the path under the cursor, or None."""
        frame = self._frame()
        ox, oy = self.planets[frame].pos - self.camera_offset
        z = self.zoom
        pts = self.path.relative_points(frame)
        times = self.path.times
        best, when = 10.0 ** 2, None
        x0, y0 = (pts[0][0] + ox) * z - pos[0], (pts[0][1] + oy) * z - pos[1]
        for k in range(1, len(pts)):
            x1, y1 = (pts[k][0] + ox) * z - pos[0], (pts[k][1] + oy) * z - pos[1]
            dx, dy = x1 - x0, y1 - y0
            length2 = dx * dx + dy * dy
            u = min(1.0, max(0.0, -(x0 * dx + y0 * dy) / length2)) if length2 else 0.0
            d = (x0 + u * dx) ** 2 + (y0 + u * dy) ** 2
            if d < best - 1.0:  # on overlapping loops, take the first pass
                best = d
                when = times[k - 1] + u * (times[k] - times[k - 1])
            x0, y0 = x1, y1
        return when

    def _on_disc(self, pos):
        for b in self.planets:
            p = world_to_screen(b.pos, self.camera_offset, self.zoom)
            if (p - pygame.Vector2(pos)).length() < b.screen_radius(self.zoom) + 3:
                return True
        return False

    def _node_screen(self):
        return self._to_screen(self.path, self.path.state_at(self.node.t), self._frame())

    def handle_scene_event(self, event):
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.commit()
                return True
            if event.key in (pygame.K_DELETE, pygame.K_BACKSPACE):
                self.remove_burn()
                return True
            return False

        if event.type == pygame.MOUSEMOTION and self.drag and self.node is not None:
            d = pygame.Vector2(event.pos) - self._node_screen()
            _, _, fwd, out = node_axes(self.path, self.node.t)
            dv = d * (DRAG_DV * d.length())
            self.node.forward, self.node.outward = dv.dot(fwd), dv.dot(out)
            self._node_changed()
            return True
        if event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self.drag:
            self.drag = False
            return True

        if event.type != pygame.MOUSEBUTTONDOWN or event.button != 1:
            return False
        if self._click_button(event):
            return True
        if any(r.collidepoint(event.pos) for r in self.panels.values()):
            return True
        return self._can_plan() and self._click_path(pygame.Vector2(event.pos))

    def _click_button(self, event):
        if self.btn_choose.hit(event):
            self.choosing = True
        elif self.btn_restart.hit(event) or (self.result == "LOST" and self.btn_retry.hit(event)):
            self.start(self.index)
        elif self.result == "WON" and self.btn_next.hit(event):
            if self.index + 1 < len(MISSIONS):
                self.start(self.index + 1)
            else:
                self.choosing = True
        elif self.btn_suggest.hit(event):
            self.suggest()
        elif (self.node is not None or self.probe.burn is not None) and self.btn_remove.hit(event):
            self.remove_burn()
        elif self.node is not None and self.btn_do.hit(event):
            self.commit()
        else:
            for key, b in self.view_buttons.items():
                if b.hit(event) and self.flying:
                    self.set_view(key)
                    return True
            if self.node is not None:
                for b, attr, step in self.steppers:
                    if b.hit(event):
                        setattr(self.node, attr, getattr(self.node, attr) + step)
                        self._node_changed()
                        return True
            return False
        return True

    def _click_path(self, pos):
        if self.node is not None:
            base = self._node_screen()
            if min((pos - base).length(), (pos - base - self._arrow()).length()) < 14:
                self.drag = True
                return True
        probe_at = world_to_screen(self.probe.pos, self.camera_offset, self.zoom)
        if (probe_at - pos).length() <= 12 or self._on_disc(pos):
            return False
        t = self._path_hit(pos)
        if t is None:
            return False
        self._set_node(Node(t))
        self._node_changed()
        self.drag = True
        return True

    # -- drawing -----------------------------------------------------------------------
    def _arrow(self):
        _, _, fwd, out = node_axes(self.path, self.node.t)
        dv = fwd * self.node.forward + out * self.node.outward
        length = dv.length()
        return dv * (math.sqrt(length / DRAG_DV) / length) if length > 0 else pygame.Vector2(0, 0)

    def _trail_visible(self, body):
        return self.show_trails and body.trail_ref is self.planets[self._frame()]

    def _draw_path(self, screen, path, frame, color, name_target):
        origin = self.planets[frame].pos - self.camera_offset
        z = self.zoom
        pts = [((x + origin.x) * z, (y + origin.y) * z) for x, y in path.relative_points(frame)]
        draw_polyline(screen, color, pts, 2)

        if path.impact is not None:
            p = self._to_screen(path, path.end, frame)
            if near_screen(p):
                for s in (-1, 1):
                    pygame.draw.line(screen, ui.BAD, p + (-7, -7 * s), p + (7, 7 * s), 3)

        # Where the target will be when we pass it.
        i = self.target_index
        if name_target and i != frame and path.closest and path.closest[0] < 3 * self.eph.soi[i]:
            t = path.closest[1]
            tx, ty, _, _ = path.eph.state(i, t)
            p = self._to_screen(path, (t, tx, ty), frame)
            if near_screen(p):
                r = max(7, int(min(self.target.screen_radius(z), 3000)))
                pygame.draw.circle(screen, color, p, r, 1)
                ui.text(screen, f"{self.target.name} when you get there", (p.x, p.y + r + 4), 12, color, anchor="midtop")

    def _draw_selected_orbit(self, screen):
        """Called before bodies are drawn, so paths go underneath them."""
        if self.inspector.selected is not self.probe:
            super()._draw_selected_orbit(screen)
        if not self.flying or self.path is None:
            return
        frame = self._frame()
        planning = self.node is not None
        has_target = self.target is not None
        self._draw_path(screen, self.path, frame, tuple(c // 2 for c in PATH_COLOR) if planning else PATH_COLOR,
                        name_target=has_target and self.plan is None)
        if planning and self.plan is not None:
            self._draw_path(screen, self.plan, frame, PLAN_COLOR, name_target=has_target)

    def _draw_marker(self, screen):
        burn = self.probe.burn
        if self.node is None:
            if burn is not None and not self.probe.burning and burn.t_start >= self.path.times[0]:
                p = self._to_screen(self.path, self.path.state_at(burn.t_start), self._frame())
                if near_screen(p):
                    pygame.draw.circle(screen, PLAN_COLOR, p, 6, 2)
            return
        p = self._node_screen()
        if not near_screen(p):
            return
        if self.node.dv >= 0.05:
            tip = p + self._arrow()
            pygame.draw.line(screen, PLAN_COLOR, p, tip, 2)
            pygame.draw.circle(screen, PLAN_COLOR, tip, 6)
        pygame.draw.circle(screen, (20, 22, 34), p, 8)
        pygame.draw.circle(screen, PLAN_COLOR, p, 8, 3)

    def _describe(self, path):
        """Plain sentence about where a path leads, and its colour."""
        eph = path.eph
        if path.impact is not None:
            return f"Crashes into {the(self.planets[path.impact])}", ui.BAD
        p = eph.primary(*path.end[:3])
        if self.target is not None and path.closest is not None:
            d, t = path.closest
            i = self.target_index
            if d < eph.soi[i] and p != i:
                return (f"Passes {km(max(0.0, d - self.target.radius))} above {the(self.target)} "
                        f"in {fmt_duration_words(max(0.0, t - self.sim.t))}", ui.GOOD)
        el = eph.elements(path.end, p)
        b = self.planets[p]
        if b.is_star:
            extra = ""
            if self.target is not None and path.closest is not None:
                extra = f", misses {the(self.target)} by {km(path.closest[0])}"
            return f"Orbits the Sun{extra}", ui.WARN
        if el["ra"] is None or el["ra"] > eph.soi[p]:
            return f"Escapes from {the(b)}", ui.WARN
        return f"Orbits {the(b)}, {km(el['rp'] - b.radius)} to {km(el['ra'] - b.radius)} up", ui.GOOD

    def _draw_mission_panel(self, screen):
        m = self.mission
        x, y, w = 14, 124, 350
        if self.inspector.details:
            y += 40  # the title card is taller with science details on
        h = 300 + 26 * len(m["steps"]) + (24 if self.inspector.details else 0)
        rect = self.panels["mission"] = pygame.Rect(x, y, w, h)
        ui.panel(screen, rect)
        x += 16
        y += 14
        inner = w - 32

        ui.text(screen, "GOAL", (x, y), 12, ui.ACCENT, "semibold")
        y += 22
        for k, step in enumerate(m["steps"]):
            cx, cy = x + 7, y + 10
            current = k == self.done_steps
            if k < self.done_steps:
                pygame.draw.circle(screen, ui.GOOD, (cx, cy), 7)
                pygame.draw.lines(screen, (12, 14, 24), False, [(cx - 3, cy), (cx - 1, cy + 3), (cx + 4, cy - 3)], 2)
                col = ui.TEXT_DIM
            else:
                col = ui.TEXT if current else ui.TEXT_FAINT
                pygame.draw.circle(screen, col, (cx, cy), 7, 1)
            ui.text(screen, step, (x + 22, y), 14, col)
            y += 26

        y += 10
        share = self.probe.fuel / self.probe.fuel_capacity
        ui.text(screen, "Fuel", (x, y), 14, ui.TEXT_DIM)
        ui.text(screen, f"{share:.0%}", (x + inner, y), 14, ui.TEXT, "semibold", anchor="topright")
        y += 24
        pygame.draw.rect(screen, (45, 50, 66), (x, y, inner, 8), border_radius=4)
        if share > 0.004:
            col = ui.GOOD if share > 0.3 else ui.WARN if share > 0.1 else ui.BAD
            pygame.draw.rect(screen, col, (x, y, int(inner * share), 8), border_radius=4)
        y += 18
        if self.inspector.details:
            ui.text(screen, "Delta-v left", (x, y), 13, ui.TEXT_DIM)
            ui.text(screen, fmt_speed(self.probe.delta_v), (x + inner, y), 13, ui.TEXT, anchor="topright")
            y += 24

        ui.text(screen, "Your path now", (x, y), 14, ui.TEXT_DIM)
        y += 21
        if self.path is not None and self.flying:
            txt, col = self._describe(self.path)
            ui.text(screen, txt, (x, y), 13, col)
        y += 32

        self.btn_suggest.label = "Calculating..." if self._search_job is not None else "Suggest a burn"
        self.btn_suggest.color = ui.TEXT if self._can_plan() else ui.TEXT_FAINT
        self.btn_suggest.rect = pygame.Rect(x, y, inner, 36)
        self.btn_suggest.draw(screen)
        y += 48

        n = len(self.view_buttons)
        bw = (inner - 8 * (n - 1)) // n
        ui.text(screen, "VIEW", (x, y), 12, ui.ACCENT, "semibold")
        y += 20
        for i, b in enumerate(self.view_buttons.values()):
            b.rect = pygame.Rect(x + i * (bw + 8), y, bw, 30)
            b.draw(screen)
        y += 42
        half = (inner - 8) // 2
        self.btn_restart.rect = pygame.Rect(x, y, half, 30)
        self.btn_choose.rect = pygame.Rect(x + half + 8, y, half, 30)
        self.btn_restart.draw(screen)
        self.btn_choose.draw(screen)

    def _draw_burn_panel(self, screen):
        self.panels.pop("burn", None)
        self.steppers = []
        if not self.flying or self.result == "LOST":
            return
        if self.node is not None:
            self._draw_planner(screen)
        elif self.probe.burn is not None:
            self._draw_countdown(screen, self.probe.burn)
        elif self._can_plan():
            ui.text(screen, "Click anywhere on your blue path to plan a burn", (self.w // 2, self.h - 34), 14,
                    ui.TEXT_DIM, anchor="midbottom")

    def _draw_countdown(self, screen, burn):
        w, h = 440, 70
        rect = self.panels["burn"] = pygame.Rect((self.w - w) // 2, self.h - h - 14, w, h)
        ui.panel(screen, rect)
        if self.probe.burning:
            head = "Engine burning"
            sub = f"{fmt_duration_words(round(max(0.0, burn.t_end - self.sim.t)))} left"
        else:
            head = "Burn planned"
            sub = f"Starts in {fmt_duration_words(round(max(0.0, burn.t_start - self.sim.t)))}"
        ui.text(screen, head, (rect.x + 18, rect.y + 12), 17, PLAN_COLOR, "semibold")
        ui.text(screen, sub, (rect.x + 18, rect.y + 38), 13, ui.TEXT_DIM)
        self.btn_remove.label = "Stop engine" if self.probe.burning else "Cancel"
        self.btn_remove.rect = pygame.Rect(rect.right - 128, rect.y + 17, 110, 36)
        self.btn_remove.draw(screen)

    def _draw_planner(self, screen):
        node = self.node
        w, h = 660, 226
        rect = self.panels["burn"] = pygame.Rect((self.w - w) // 2, self.h - h - 14, w, h)
        ui.panel(screen, rect)
        x, y = rect.x + 18, rect.y + 12
        ui.text(screen, "Planned burn", (x, y), 17, PLAN_COLOR, "semibold")
        if self.paused:
            ui.text(screen, "Time is paused while you plan", (rect.right - 18, y + 4), 12, ui.TEXT_FAINT, anchor="topright")
        y += 34

        around_sun = self.eph.soi[self.path.eph.primary(*self.path.state_at(node.t)[:3])] == math.inf
        times = ((HOUR, "1 h"), (DAY, "1 day"), (10 * DAY, "10 days")) if around_sun else (
            (1, "1 s"), (10, "10 s"), (5 * MINUTE, "5 min"))
        speeds = ((1, "1"), (10, "10"), (100, "100"))
        f, o = node.forward, node.outward
        rows = [
            ("t", "When", f"in {fmt_duration_words(node.t - self.sim.t)}", times),
            ("forward", "Speed up" if f >= 0 else "Slow down", f"{abs(f):,.0f} m/s".replace(",", " "), speeds),
            ("outward", "Push outward" if o >= 0 else "Push inward", f"{abs(o):,.0f} m/s".replace(",", " "), speeds),
        ]
        bw, gap = 62, 5
        for attr, label, value, sizes in rows:
            bx = rect.right - 18 - 6 * bw - 5 * gap
            ui.text(screen, label, (x, y + 4), 14, ui.TEXT_DIM)
            ui.text(screen, value, (bx - 12, y + 4), 14, ui.TEXT, "semibold", anchor="topright")
            for sign, seq in ((-1, sizes[::-1]), (1, sizes)):
                for step, name in seq:
                    b = ui.Button(f"{'+' if sign > 0 else '-'}{name}", size=12)
                    b.rect = pygame.Rect(bx, y, bw, 28)
                    b.draw(screen)
                    self.steppers.append((b, attr, sign * step))
                    bx += bw + gap
            y += 34

        y += 6
        problem = self._burn_problem()
        if problem:
            ui.text(screen, problem, (x, y), 14, ui.WARN)
        elif self.plan is not None:
            txt, col = self._describe(self.plan)
            ui.text(screen, txt, (x, y), 14, col, "semibold")
        if self.plan_burn is not None and node.dv >= 0.05:
            share = self.plan_burn.fuel / self.probe.fuel_capacity
            ui.text(screen, f"Uses {share:.0%} of a full tank  ·  engine on for {fmt_duration_words(self.plan_burn.duration)}",
                    (x, y + 26), 13, ui.TEXT_DIM)

        self.btn_remove.label = "Remove"
        self.btn_do.rect = pygame.Rect(rect.right - 138, y + 8, 120, 36)
        self.btn_remove.rect = pygame.Rect(rect.right - 226, y + 8, 80, 36)
        self.btn_do.color = ui.TEXT_FAINT if problem else ui.TEXT
        self.btn_do.active = not problem
        self.btn_do.draw(screen)
        self.btn_remove.draw(screen)

    def _draw_banner(self, screen):
        self.panels.pop("banner", None)
        cx = self.w // 2
        if self.result is not None:
            won = self.result == "WON"
            w, h = 480, 78
            rect = self.panels["banner"] = pygame.Rect(cx - w // 2, 108, w, h)
            ui.panel(screen, rect)
            ui.text(screen, "Mission complete!" if won else "Mission over", (rect.x + 18, rect.y + 12), 20,
                    ui.GOOD if won else ui.BAD, "semibold")
            ui.text(screen, self.result_text, (rect.x + 18, rect.y + 44), 13, ui.TEXT_DIM)
            btn = self.btn_next if won else self.btn_retry
            if won:
                btn.label = "Next mission" if self.index + 1 < len(MISSIONS) else "All missions"
            btn.rect = pygame.Rect(rect.right - 138, rect.y + 21, 120, 36)
            btn.draw(screen)
        elif self.message is not None:
            surf = ui.font(14).render(self.message[0], True, ui.TEXT)
            rect = pygame.Rect(0, 0, surf.get_width() + 36, 38)
            rect.midtop = (cx, 108)
            ui.panel(screen, rect)
            screen.blit(surf, surf.get_rect(center=rect.center))

    def _draw_chooser(self, screen):
        screen.fill((5, 5, 15))
        self.starfield.draw(screen, self.sky_pan, 1.0)
        cx = self.w // 2
        top = self.h // 2 - 290
        ui.text(screen, "Missions", (cx, top), 40, ui.TEXT, "semibold", anchor="midtop")
        ui.text(screen, "Real gravity, real distances, a limited tank of fuel.", (cx, top + 58), 16,
                ui.TEXT_DIM, anchor="midtop")
        w, h, gap = 330, 270, 24
        x = cx - (len(MISSIONS) * w + (len(MISSIONS) - 1) * gap) // 2
        y = top + 130
        for i, (m, b) in enumerate(zip(MISSIONS, self.card_buttons)):
            b.rect = pygame.Rect(x, y, w, h)
            b.draw(screen)
            ui.text(screen, f"MISSION {i + 1}", (x + 24, y + 24), 12, ui.ACCENT, "semibold")
            ui.text(screen, m["name"], (x + 24, y + 46), 24, ui.TEXT, "semibold")
            ui.text(screen, m["tag"], (x + 24, y + 84), 13, ui.TEXT_FAINT)
            for k, line in enumerate(m["brief"]):
                ui.text(screen, line, (x + 24, y + 126 + 25 * k), 16, ui.TEXT_DIM)
            ui.text(screen, "Click to start", (x + 24, y + 230), 14, ui.GOOD, "semibold")
            x += w + gap
        ui.text(screen, "Esc to go back", (cx, y + h + 40), 13, ui.TEXT_FAINT, anchor="midtop")

    def draw(self, screen):
        if self.choosing:
            self._draw_chooser(screen)
            return
        self.draw_world(screen)
        if self.flying and self.path is not None:
            self._draw_marker(screen)
        self._draw_mission_panel(screen)
        self._draw_burn_panel(screen)
        self._draw_banner(screen)
        self.draw_overlays(screen)
