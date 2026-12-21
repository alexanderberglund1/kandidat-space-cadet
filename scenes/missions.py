"""Missions: fly a probe with real fuel limits, plan burns, reach goals."""

import math

import pygame

import ui
from camera import draw_polyline, world_to_screen
from orbits import circular_speed
from flight import Flight
from plan import MIN_DV, Plan
from predict import Ephemeris, Node, node_axes, node_burn, suggest_correction, suggest_transfer
from scenes.demo import DemoScene, create_solar_system
from scenes.space_scene import BASE_HELP, SPEEDS, SpaceScene
from slingshot import suggest_aim, suggest_departure, suggest_swing
from scenes.trip_view import Callouts, draw_orbits, draw_panel
from spacecraft import Probe
from trip import FLYBY, SWING, trip_events
from units import AU, DAY, G, HOUR, MINUTE, R_EARTH, YEAR, fmt_duration_words, fmt_kmh, fmt_speed, km, the

SATURN_PASS = 3e8              # m from the centre, well outside the rings (they end at 1.4e8 m)
PARKING_ALTITUDE = 400e3       # about where the International Space Station flies
DRAG_DV = 0.05                 # m/s per pixel^2 when dragging a burn: gentle near the centre
# How a trip is paced, so that zoom and time move together.
WATCH = 1.25                   # spheres of influence, start watching a planet this far out
LEAVE_VIEW = 8e8               # m, show the whole trip to another planet when this far from Earth
ZOOM_PACE = 3.5                # doublings per second
SPEED_UP = 3.0                 # time speed grows at most e^3 times per second
FLOWN_GAP = DAY                # between points on the drawn line behind the probe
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
        "outline": ["Speed up to leave Earth", "Coast for a few days, engine off", "Brake when you are closest to the Moon"],
        "steps": ["Set a course for the Moon", "Enter the Moon's gravity", "Brake into orbit around it"],
        "target": "Moon", "start_day": 0, "trip": 6.5e8, "horizon": 12 * DAY,
        "orbit": True,   # the goal is to stay, so a braking burn is needed
    },
    {
        "key": "mars", "name": "Reach Mars", "tag": "Launch window of April 2001",
        "brief": ["Leave Earth behind and cross", "to fly past another planet.", "It takes over half a year."],
        "outline": ["Speed up to leave Earth", "Coast for over half a year, engine off", "Fly past Mars without stopping"],
        "steps": ["Set a course for Mars", "Leave Earth's gravity behind", "Fly past Mars, within 500 000 km"],
        # 7 April 2001, the day NASA launched Mars Odyssey.
        "target": "Mars", "start_day": 461.5, "trip": 1.95 * AU, "horizon": 330 * DAY,
    },
    {
        "key": "mars_orbit", "name": "Orbit Mars", "tag": "Like Mars Odyssey, 2001",
        "brief": ["Pass low over Mars, then brake", "hard so it can catch you. You", "get a bigger rocket this time."],
        "outline": ["Speed up to leave Earth", "Coast for over half a year, engine off", "Brake hard when you are closest to Mars"],
        "steps": ["Set a course for Mars", "Enter Mars's gravity", "Brake into orbit around it"],
        "target": "Mars", "start_day": 461.5, "trip": 1.95 * AU, "horizon": 330 * DAY,
        "orbit": True,
        # Leaving Earth and stopping at Mars takes about 6.5 km/s, twice the fly-by.
        "probe": {"fuel": 5500.0, "thrust": 45e3},
    },
    {
        "key": "slingshot", "name": "Swing to Saturn", "tag": "Like Voyager 1, 1977",
        "brief": ["Steal some speed from Jupiter", "and let it throw you on to", "Saturn, almost for free."],
        "outline": ["Speed up to leave Earth", "Coast to Jupiter and correct your aim",
                    "Jupiter bends your path and speeds you up", "Fly past Saturn without stopping"],
        "steps": ["Set a course for Jupiter", "Swing past Jupiter", "Fly past Saturn, within 500 000 km"],
        # 5 September 1977, the day NASA launched Voyager 1. Jupiter and Saturn line up like this
        # about every 20 years.
        "why": "Why 1977? Jupiter and Saturn only line up for this about every 20 years. Voyager 1 left on this day.",
        "target": "Saturn", "via": "Jupiter", "start_day": -8152.96, "trip": 11 * AU, "horizon": 1500 * DAY,
        "probe": {"fuel": 5000.0, "thrust": 45e3},
    },
]

MISSION_HELP = [("Flying", [
    ("Click your path", "Plan a burn there"),
    ("Click the planned path", "Add another burn"),
    ("Drag the burn", "Set direction and strength"),
    ("Enter", "Do the planned burns"),
    ("Delete", "Remove the selected burn"),
])] + BASE_HELP


def near_screen(p):
    return abs(p.x) < 1e4 and abs(p.y) < 1e4


class MissionScene(SpaceScene):
    title = "Missions"
    subtitle = "Choose where to go"
    mode = "mission"
    default_speed = MINUTE
    despawn_distance = None

    def __init__(self, fonts, size):
        super().__init__(fonts, size, seed=77)
        self.inspector.show_arrows = False
        self.mission = None
        self.index = 0
        self.probe = None
        self.target = None
        self.via = None           # planet to swing past on the way to the target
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
        self.btn_change = ui.Button("Change", size=14)
        self.btn_next = ui.Button("Next mission", size=14)
        self.btn_retry = ui.Button("Try again", size=14)
        self.steppers = []
        self.tabs = []            # one button per planned burn
        self.panels = {}
        self._reset_flight()

    def _reset_flight(self):
        self.plan = None          # the burns being planned, set when the flight starts
        self.ordered = []         # the nodes behind the burns the probe will make
        self.trip = []            # what happens on the ordered path, past and future
        self._plan_trip = None    # (planned legs, path from now on, its trip), so it isn't worked out every frame
        self.callouts = Callouts()
        self._drawn = []          # screen points of the paths drawn this frame
        self.drag = False
        self._search_job = None
        self.view = None          # the view button in use, None once the player moves the camera
        self._view_primary = None
        self._departing = False   # the camera follows the probe away from Earth
        self._was_burning = False
        self._near_target = False
        self._nearest = {}        # body: closest we have been to it, m
        self._settled = False     # caught in orbit around the target
        self._swinging = False    # near the planet we swing past
        self._leaving_glide = None  # the camera move from the probe to the whole trip
        self._offered = set()     # moments when a correction has been suggested without asking
        self._reminded = None     # the planned burn we have stopped time for
        self._calm_warp = 1.0     # time speed now, on its way to the chosen one
        self._auto_speed = None   # speed the game picked, None once the player picks one
        self._flown = []          # (seconds, x, y) from the Sun
        self._came = {}           # body: [(x, y)] the way we came, as seen from it
        self._frames = None       # [frame body, the one before, share of the change done]
        self._swung = False       # past the closest point to it
        self.done_steps = 0
        self.result = None        # None, "WON" or "LOST"
        self.result_text = ""
        self.message = None       # [text, seconds left]
        self.panels = {}

    def start(self, index):
        self.index = index
        self.mission = m = MISSIONS[index]
        t0 = m["start_day"] * DAY
        # Before 2000 the planets are placed for the launch day itself.
        bodies = create_solar_system(min(0.0, m["start_day"]))
        if t0 > 0:
            # Let gravity carry the planets to the launch date.
            eph = Ephemeris(bodies, 0.0)
            for i, b in enumerate(bodies):
                x, y, vx, vy = eph.state(i, t0)
                b.pos.update(x, y)
                b.vel.update(vx, vy)

        self.earth = next(b for b in bodies if b.name == "Earth")
        self.target = next((b for b in bodies if b.name == m["target"]), None)
        self.via = next((b for b in bodies if b.name == m.get("via")), None)
        self.zoom_pace = ZOOM_PACE
        r = R_EARTH + PARKING_ALTITUDE
        v = circular_speed(G * self.earth.mass, r)
        self.probe = Probe(self.earth.pos + pygame.Vector2(r, 0), self.earth.vel + pygame.Vector2(0, -v),
                           **m.get("probe", {}))
        self._reset_flight()

        self.load(bodies + [self.probe], view_radius=1.4 * r)
        target = bodies.index(self.target) if self.target is not None else None
        self.sim = Flight(bodies, self.probe, t0, target, m["horizon"])
        self.plan = Plan(self.sim, m["horizon"])
        self.title, self.subtitle = m["name"], m["tag"]
        self.speed_index = [s for s, _ in SPEEDS].index(self.default_speed)
        self.paused = False
        self.choosing = False
        self.view_buttons = {"PROBE": ui.Button("Probe", size=12), "ORBIT": ui.Button("My orbit", size=12)}
        if self.target is not None:
            if self.via is not None:
                self.view_buttons["VIA"] = ui.Button(self.via.name, size=12)
            self.view_buttons["TARGET"] = ui.Button(self.target.name, size=12)
            self.view_buttons["TRIP"] = ui.Button("Whole trip", size=12)
        self.set_view("ORBIT", jump=True)
        if m.get("why"):
            self.say(m["why"], 14.0)

    # -- small helpers ------------------------------------------------------
    def date_text(self):
        return DemoScene.date_text(self)

    def help_groups(self):
        return MISSION_HELP

    def say(self, text, seconds=6.0):
        self.message = [text, seconds]

    @property
    def eph(self):
        return self.sim.eph

    @property
    def path(self):
        """Where we are heading."""
        return self.sim.path

    @property
    def node(self):
        """The planned burn being edited, or None."""
        return self.plan.node if self.plan is not None else None

    @property
    def flying(self):
        return self.probe is not None and self.probe in self.bodies

    @property
    def planets(self):
        return self.sim.planets

    @property
    def target_index(self):
        return self.planets.index(self.target) if self.target is not None else None

    @property
    def via_index(self):
        return self.planets.index(self.via) if self.via is not None else None

    def _away(self, body):
        """Distance from the probe to the centre of a body."""
        return (self.probe.pos - body.pos).length()

    @property
    def stopping(self):
        """True when the goal is an orbit around the target, not just a pass."""
        return self.mission.get("orbit", False)

    def _find_primaries(self):
        """The probe's primary comes from the same forecast as its path. Measured any other way, the two
        disagree for a while about when it has arrived, and at high speed it sails past the target."""
        primaries = super()._find_primaries()
        if self.flying:
            p = self.probe.pos
            primaries[self.probe] = self.planets[self.eph.primary(self.sim.t, p.x, p.y)]
        return primaries

    def _primary(self):
        return self.primaries.get(self.probe)

    def glide_to(self, body, zoom=None, seconds=None):
        super().glide_to(body, zoom, seconds)
        self.view = None  # set_view fills it in

    def _probe_zoom(self):
        """Wide enough to keep the body the probe is near in the picture."""
        away = (self.probe.pos - self._primary().pos).length()
        return 0.45 * min(self.w, self.h) / (1.25 * away)

    def _follow_probe(self):
        """Pull back as the probe leaves, then show the whole trip. Ends when the player moves the camera."""
        if self.view == "TRIP" and self._leaving_glide is not None and self._glide is self._leaving_glide:
            # The probe flies on while the camera pulls back from it: pull back from where it is now.
            self._glide[2] = self.probe.pos - self.anchor.pos
        if self.view != "PROBE":
            self._departing = False
            return
        if self._primary() is not self._view_primary:
            self.set_view("PROBE")  # another body to keep in view: glide, don't jump
            return
        if self._glide is None:
            self._zoom_goal, self._zoom_pivot = self._probe_zoom(), None
        burn = self.probe.burn
        far = self._away(self.earth) > self._leave_view()
        if self._departing and far and (burn is None or burn.t_start - self.sim.t > HOUR):
            self._departing = False
            self.set_view("TRIP")
            self._leaving_glide = self._glide

    def _tell(self, before):
        """Say what just happened on the way."""
        now, burning = self.sim.t, self.probe.burning
        coming = next((e for e in self.trip if e.t > now), None)
        for e in self.trip:
            if not before < e.t <= now:
                continue
            if e.kind == "burn":
                quick = not burning  # over within one picture
                self.say(f"{'Short burn done' if quick else 'Engine on'}: {e.title}.", 8.0)
            elif e.kind == "leave":
                self.say(f"You have left {the(self.earth)}'s gravity. From here the Sun steers you.", 8.0)
            elif e.kind == "swing":
                self.say(f"Closest to {the(self.via)} now: {e.note}. Its gravity does the work, your engine is off.", 9.0)
            elif e.kind == "half":
                self.say("Halfway there. The engine is off and you are on course.", 8.0)
        if self._was_burning and not burning and self.result is None and coming is not None:
            self.say(f"Engine off, now you coast. Next: {coming.title[0].lower()}{coming.title[1:]}, "
                     f"in {fmt_duration_words(coming.t - now)}.",
                     12.0)
        self._was_burning = burning

    def set_view(self, which, jump=False):
        if which == "PROBE":
            follow, radius = self.probe, None
            self._view_primary = self._primary()
        elif which == "ORBIT":
            follow = self._primary() or self.earth
            i = self.planets.index(follow)
            el = self.eph.elements(self.sim.state(), i)
            far = el["ra"] if el["ra"] and el["ra"] < self.eph.soi[i] else 2 * el["r"]
            radius = 1.7 * max(far, 1.3 * follow.radius)  # leaves room for the burn planner
        elif which == "TRIP":
            follow = self.earth if self.target.name == "Moon" else self.planets[self.eph.soi.index(math.inf)]
            self.inspector.clear()  # the trip plan goes there
            radius = self.mission["trip"]
        else:
            follow = self.via if which == "VIA" else self.target
            radius = self._planet_radius(follow)
        zoom = self._probe_zoom() if radius is None else 0.45 * min(self.w, self.h) / radius
        self.glide_to(follow, zoom, seconds=1e-6 if jump else None)
        self.view = which

    def _watch(self, body):
        """Distance at which to start watching a body."""
        return WATCH * self.eph.soi[self.planets.index(body)]

    def _leave_view(self):
        """Distance from Earth at which to show the whole trip."""
        return 10 * R_EARTH if self.target is None or self.target.name == "Moon" else LEAVE_VIEW

    def _planet_radius(self, body):
        """How much to show around a planet: the probe too while it is passing, unless we plan a burn there."""
        near = 1.5e9 if body is self.via else 9e8 if self.via is not None else (
            1.2e7 if body.name == "Moon" else 1.8e7 if self.stopping else 1e8)
        away = self._away(body)
        planning = self.node is not None and self.stopping
        return max(near, 1.25 * away if away < 1.1 * self._watch(body) and not planning else 0.0)

    @property
    def overview(self):
        """True when zoomed out far enough to see the whole trip."""
        return (self.target is not None and self.flying
                and self._zoom_goal < 2.5 * 0.45 * min(self.w, self.h) / self.mission["trip"])

    @property
    def close_up(self):
        """The planet we are watching the probe pass or reach, or None."""
        if not self.flying or self.view not in ("VIA", "TARGET"):
            return None
        b = self.via if self.view == "VIA" else self.target
        return b if self._away(b) < 1.1 * self._watch(b) else None

    def _update_trip(self):
        """Work out again what happens on the path we are flying."""
        self.trip = trip_events(self.path, self.probe.burns, self.ordered[len(self.ordered) - len(self.probe.burns):],
                                self.planets.index(self.earth), self.stopping, self.sim.t, self.trip, self.via_index)

    def _events(self):
        """(path, what happens on it) as planned, or as flown if nothing is being planned."""
        whole = self.plan.whole
        if whole is None:
            return self.path, self.trip
        if self._plan_trip is None or self._plan_trip[0] is not whole:
            n = len(self.plan.legs)
            path = self.path.joined(whole, whole.times[0])
            self._plan_trip = (whole, path, trip_events(path, self.plan.burns[:n], self.plan.nodes[:n],
                                                        self.planets.index(self.earth), self.stopping,
                                                        self.sim.t, self.trip, self.via_index))
        return self._plan_trip[1:]

    def _frame_body(self):
        """Near the target, keep drawing around it even when zoomed out: seen from Earth, an orbit
        around the moving Moon is a row of loops beside it."""
        b = self.close_up
        if b is not None and 0.5 * min(self.w, self.h) / self.zoom < min(40 * self._watch(b), 0.3 * self.mission["trip"]):
            return b  # its own point of view from the start: seen from the Sun, we seem to fly away from it
        b = self._primary() if self.flying else None
        if b is not None and b is self.target and b is self.anchor and self.stopping:
            half = 0.5 * min(self.w, self.h) / self.zoom
            near = self._glide is not None or (b.pos - self._view_centre()).length() < half + self.soi[b]
            if near and half < 12 * self.soi[b]:
                return b
        return super()._frame_body()

    def _blend_frames(self, dt):
        """When paths change from being drawn around one body to another, let them bend over smoothly."""
        now = self._frame()
        if self._frames is None:
            self._frames = [now, now, 1.0]
        elif self._frames[0] != now:
            self._frames = [now, self._frames[0], 0.0]
        self._frames[2] = min(1.0, self._frames[2] + dt / 0.8)

    def _mix(self, frame):
        """(frame body before, share of the new one) while the change is going on, else None."""
        f = self._frames
        if f is None or f[0] != frame or f[2] >= 1.0:
            return None
        return f[1], f[2] * f[2] * (3 - 2 * f[2])

    def _frame(self):
        """Index of the body the paths are drawn around."""
        b = self._frame_body()
        return self.planets.index(b) if b in self.planets else self.eph.soi.index(math.inf)

    def _to_screen(self, path, state, frame):
        """Screen position of a state on a path, drawn relative to the frame body.

        Uses the path's own forecast: self.eph may be newer and not worked out that far yet.
        """
        def seen(f):
            px, py, _, _ = path.eph.state(f, state[0])
            return self.planets[f].pos + pygame.Vector2(state[1] - px, state[2] - py)

        world, mix = seen(frame), self._mix(frame)
        if mix is not None:
            world = seen(mix[0]).lerp(world, mix[1])
        return world_to_screen(world, self.camera_offset, self.zoom)

    def _capture_time(self, path):
        return path.captured_at(self.sim.t)

    def _spot(self, path, t, shown=None):
        """Screen position of a moment on a path. `shown` is the path as drawn, if that is a longer one.

        An orbit around the target is drawn where the target is on arrival, so its burns go there too.
        """
        frame, i = self._frame(), self.target_index
        s = path.state_at(t)
        c = self._capture_time(shown or path) if frame != i else None
        if c is not None and t > c:
            (x, y, _, _), (cx, cy, _, _) = path.eph.state(i, t), path.eph.state(i, c)
            s = (c, s[1] - x + cx, s[2] - y + cy)
        return self._to_screen(path, s, frame)

    # -- time ----------------------------------------------------------------
    @property
    def warp(self):
        """Chosen speed, held back near burns and arrivals so they aren't over in a blink."""
        w = self._held_warp()
        return min(w, self._calm_warp)

    def _calm_time(self, dt):
        """Let time gather speed instead of jumping. Slowing down is already smooth."""
        self._calm_warp = max(1.0, min(self._held_warp(), self._calm_warp * math.exp(SPEED_UP * dt)))

    def _held_warp(self):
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
            if burn.duration < 10 and self._primary().is_star:
                cap = max(2 * HOUR, 3 * left)  # over in a moment: no need to stand still for it
            elif self._glide is not None and left > 0:
                cap = min(cap, max(1.0, left / (1.5 + self._glide[1] * (1 - self._glide[0]))))  # camera first
        elif self.node is not None and self.plan.burns[0] is not None:
            cap = max(MINUTE, 3 * (self.plan.burns[0].t_start - self.sim.t))  # don't rush past a planned burn
            reason = "Slowing down: a planned burn is near"
        if self.target is not None:
            # A planet's gravity reaches far, and the pass itself is quick. Slow down smoothly by how
            # long it takes to cover the distance left, both on the way in and out.
            for b in (self.earth, self.via, self.target):
                if b is None:
                    continue
                if self._primary() is b:
                    i = self.planets.index(b)
                    ra = self.eph.elements(self.sim.state(), i)["ra"]
                    if ra is not None and ra < (0.2 if b is self.earth else 0.6) * self.eph.soi[i]:
                        continue  # in orbit, not passing
                rel, vel = self.probe.pos - b.pos, self.probe.vel - b.vel
                share = 0.5 if b is not self.earth and rel.dot(vel) < 0 else 1.0
                pace = max(MINUTE, share * rel.length() / max(1.0, vel.length()))
                if pace < cap:
                    cap = pace
                    reason = (f"Slowing down: {'leaving' if b is self.earth else 'close to'} {the(b)}"
                              if rel.length() < self._watch(b) else None)
        if cap < w:
            self._slowed = reason
            return cap
        return w

    def speed_text(self):
        """The speed we really run at, when it is held back."""
        w = self.warp
        if self._slowed is None:
            return super().speed_text()
        if w < 1.5:
            return "Real time"
        unit = next(u for u in (DAY, HOUR, MINUTE, 1) if w >= u)
        if w >= 10 * unit:
            unit *= 10  # it changes all the time: keep the numbers calm
        return f"1 second = {fmt_duration_words(round(w / unit) * unit)}"

    def speed_warning(self):
        return super().speed_warning() or (self._slowed if not self.paused else None)

    # -- planning --------------------------------------------------------------
    def _can_plan(self):
        return (self.flying and self.probe.burn is None
                and self._search_job is None and self.result != "LOST")

    def _add_node(self, node):
        self.plan.add(node)
        self.drag = False
        self.paused = True

    def _clear_plan(self):
        self.plan.reset()
        self.drag = False

    def _node_changed(self):
        self.plan.changed(self.plan.selected)

    def _burn_problem(self):
        """Why the plan can't be flown, naming the burn if it isn't the one being edited."""
        found = self.plan.first_trouble()
        if found is None:
            return None
        k, why = found
        return why if k == self.plan.selected else f"Burn {k + 1}: {why[0].lower()}{why[1:]}"

    def commit(self):
        if self.node is None or self._search_job is not None:
            return
        self.plan.finish()
        if self.plan.first_trouble() is not None:
            return
        self.sim.order_burns(self.plan.burns, self.plan.whole)
        self.ordered = self.plan.nodes
        self._clear_plan()
        self._update_trip()
        first = self._primary() is self.earth
        if self.target is not None:
            if self._near_target:
                self.set_view("TARGET")
            elif not first or self._away(self.earth) > self._leave_view():
                self.set_view("TRIP")  # a small correction far out: nothing to see up close
            else:
                self.set_view("PROBE")  # this is where things happen now
                self._departing = True
            if self._auto_speed is None and self.speed_index == [s for s, _ in SPEEDS].index(self.default_speed):
                self._pick_speed(DAY if self.target.name == "Moon" else YEAR / 12)
        self._calm_warp = 1.0
        self.say("Burn ordered. The countdown is at the bottom." if self.target is None or not first or self._near_target else
                 "Off we go. Time speeds up by itself after the burn, and the buttons at the top change it.", 7.0)
        self.paused = False

    def _pick_speed(self, speed):
        self.speed_index = self._auto_speed = [s for s, _ in SPEEDS].index(speed)

    def remove_burn(self):
        """Remove the burn being edited, or cancel the burns on their way."""
        if not self.flying or self._search_job is not None:
            return
        if self.probe.burn is not None:
            if self.probe.burning and len(self.probe.burns) > 1:
                self.say("Engine stopped. The burns after this one were removed too.")
            self.sim.cancel_burns()
            self._update_trip()
        elif self.node is not None:
            self.plan.remove(self.plan.selected)
        self.drag = False

    def change_plan(self):
        """Open the burns that haven't started yet for editing again."""
        if not self.flying or self.probe.burn is None or self.probe.burning:
            return
        nodes = self.ordered[-len(self.probe.burns):]
        self.sim.cancel_burns(at_least=nodes[0].t + 2.0)
        self._update_trip()
        self.plan.reset(nodes)
        self.paused = True

    def suggest(self):
        """Suggest the next burn: from here, or from where the plan so far leaves off."""
        if not self._can_plan():
            return
        if self.node is not None and self.node.dv < MIN_DV:
            self.plan.remove(self.plan.selected)
        self.drag = False
        self._resume_after = self.paused
        self.paused = True
        self._search_job = self._suggestion()

    def _suggestion(self):
        """Generator: returns (Node or None, explanation, view to show it in)."""
        while not self.sim.look_ahead():
            yield  # a search on half an orbit would miss the best place to burn
        while self.plan.busy:
            yield
        planned = len(self.plan) > 0
        if self._burn_problem():
            return None, "Fix or remove the burn that doesn't work first.", None
        path, now, probe = self.plan.end()
        if path.impact is not None and path.times[-1] <= now:
            return None, "The plan ends in a crash. Change or remove the last burn.", None
        path = path.from_time(now)
        eph = path.eph
        hi = eph.primary(*path.states[0][:3])
        here = self.planets[hi]
        start_over = "Change or remove a burn." if planned else "Press Start over to try again."
        el = eph.elements(path.states[0], hi)

        if self.target is None:
            goal = R_EARTH + 2.1e6
            if el["period"] is None or here is not self.earth:
                return None, (f"This plan leaves Earth. {start_over}" if planned
                              else f"You have left Earth. {start_over}"), None
            if el["rp"] >= R_EARTH + 2e6:
                return None, ("This plan already lifts your whole orbit high enough." if planned
                              else "Your whole orbit is already high enough."), None
            if el["ra"] < goal - 5e4:
                t = now + 10 * MINUTE
                e2 = eph.elements(path.state_at(t), hi)
                dv = math.sqrt(eph.gms[hi] * (2 / e2["r"] - 2 / (e2["r"] + goal))) - e2["v"]
                return Node(t, dv), "Speeding up here lifts the opposite side of your orbit.", "ORBIT"
            return self._burn_at_top(path, hi, now), "Speeding up at the highest point lifts the lowest point.", "ORBIT"

        ti = self.target_index
        target = self.target

        if not self.stopping and self.target is not None and self.result == "WON":
            return None, f"You have flown past {the(target)}, so this mission is done. It doesn't stop there.", None

        pass_d, pass_t = path.closest()
        safe = pass_d > target.radius * 1.02
        close = min(0.5 * eph.soi[ti], 0.9 * FLYBY)
        if (here is target and safe and self.via is None) or (pass_t > now and safe and pass_d < close):
            if not self.stopping:
                return None, (f"{'This plan is' if planned else 'You are'} on course. This mission flies past {the(target)} "
                              "without stopping, so no braking burn is needed."), "TRIP"
            el = eph.elements(path.states[0], ti) if here is target else None
            if el is not None and el["ra"] is not None and el["ra"] < 0.6 * eph.soi[ti]:
                return None, (f"This plan already ends in orbit around {the(target)}." if planned
                              else f"You are already in orbit around {the(target)}."), "TARGET"
            if here is target and eph.relative(path.states[0], ti)[0].length() > 0.5 * eph.soi[ti] and pass_t <= now + MINUTE:
                return None, (f"This plan flies past {the(target)}. {start_over}" if planned
                              else f"You have flown past {the(target)}. {start_over}"), None
            t, node = max(pass_t, now + MINUTE), None
            for _ in range(3):  # leave time for the first half of the burn
                node = self._round_orbit(path, t, ti)
                if node is None:
                    break
                burn = node_burn(probe, path, node)
                if burn.t_start > now + 10:
                    break
                t = now + 30 + 1.2 * (node.t - burn.t_start)
            if node is None or burn.fuel >= probe.fuel:
                return None, f"Not enough fuel left to stop at {the(target)}. {start_over}", None
            if here is target and pass_t <= now + 1 and not planned:
                return node, f"You are past the closest point. Brake as soon as you can, before {the(target)} lets go.", "TARGET"
            return node, f"Brake here, at the closest point, and {the(target)}'s gravity catches you.", "TARGET"

        if self.via is not None:
            return (yield from self._suggest_swing(probe, path, now, el, planned, start_over))

        aim, tol = (target.radius + 2e6, 1e6) if self.stopping else (4e7, 2e7)
        if here is self.earth and el["period"] and el["period"] < DAY:
            found = yield from suggest_transfer(probe, path, ti, aim, tol)
            why = f"Speeding up here swings you out to meet {the(target)} when it arrives."
        else:
            lead = 30 * MINUTE if here is self.earth else 6 * HOUR
            found = yield from suggest_correction(probe, path, ti, aim, tol, lead, self.mission["horizon"])
            why = f"A small push now corrects your course for {the(target)}."
        if found is None or found[1] > 0.5 * eph.soi[ti]:
            return None, f"{target.name} is out of reach with the fuel left. {start_over}", None
        return found[0], why, "TARGET" if here is target else "TRIP"

    def _suggest_swing(self, probe, path, now, el, planned, start_over):
        """The next burn of a trip by way of another planet."""
        eph, vi, ti = path.eph, self.via_index, self.target_index
        via, target = the(self.via), the(self.target)
        here = self.planets[eph.primary(*path.states[0][:3])]
        if here is self.earth and el["period"] and el["period"] < DAY:
            found = yield from suggest_departure(probe, path, vi, ti)
            if found is None or found[1] > SWING:
                return None, f"{via} can't throw you to {target} from here with this much fuel. {start_over}", None
            return found[0], f"This takes you to {via} just as it is in the right place to throw you on to {target}.", "TRIP"

        d, t = path.closest(i=vi)
        if d < eph.soi[vi] and t > now + HOUR:
            lead = min(max(0.5 * (t - now), HOUR), 0.9 * (t - now))
            found = yield from suggest_swing(probe, path, vi, ti, SATURN_PASS, lead)
            why = f"{{}} here moves where you pass {via}, and that decides where it throws you."
        elif self._swung or here is self.via or (d < SWING and t <= now + HOUR):
            found = yield from suggest_aim(probe, path, ti, SATURN_PASS, 6 * HOUR)
            why = f"{{}} now corrects your course for {target}. Before {via} it would have cost much less."
        else:
            return None, f"You are not on course for {via}. {start_over}", None
        if found is None or found[1] > 0.3 * FLYBY:
            return None, f"{target} is out of reach from here. {start_over}", None
        if node_burn(probe, path, found[0]).fuel >= probe.fuel:
            return None, f"Not enough fuel left to reach {target}. {start_over}", None
        push = "A tiny push" if found[0].dv < 20 else f"A push of {found[0].dv:,.0f} m/s".replace(",", " ")
        return found[0], why.format(push), "TRIP"

    def _round_orbit(self, path, t, i):
        """Burn at time t that turns the path into a circle around body i."""
        s, p, fwd, out = node_axes(path, t)
        if p != i:
            return None
        rel, vel = path.eph.relative(s, i)
        around = pygame.Vector2(-rel.y, rel.x).normalize()
        if around.dot(vel) < 0:
            around = -around
        dv = around * circular_speed(self.eph.gms[i], rel.length()) - vel
        return Node(t, dv.dot(fwd), dv.dot(out))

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

    def _work(self):
        """Run background calculations for a few milliseconds."""
        self.sim.look_ahead()
        end = pygame.time.get_ticks() + (10 if self.paused else 3)
        while pygame.time.get_ticks() < end:
            if self.plan.step():
                continue
            if self._search_job is None:
                return
            try:
                next(self._search_job)
            except StopIteration as stop:
                self._search_job = None
                node, why, view = stop.value
                self.say(why, 14.0)
                self.paused = self._resume_after
                if node is not None:
                    self._add_node(node)
                if view is not None:
                    self.set_view(view)
                return

    # -- progress ---------------------------------------------------------------
    def _step_done(self, k):
        primary = self._primary()
        if primary is None:
            return False
        i = self.planets.index(primary)
        el = self.eph.elements(self.sim.state(), i)
        bound = el["ra"] is not None and el["ra"] < 0.8 * self.eph.soi[i]
        key = self.mission["key"]
        if key == "raise":
            return primary is self.earth and bound and (el["ra"] if k == 0 else el["rp"]) >= R_EARTH + 2e6

        if self.via is not None and k < 2:
            return self._swung or (k == 0 and (self._away(self.via) < SWING
                                               or self.path.closest(self.sim.t, self.via_index)[0] < SWING))
        if k == 0:
            limit = 0.5 * self.eph.soi[self.target_index] if self.stopping else 5e8
            near = self.path.closest(self.sim.t)
            return primary is self.target or near[0] < limit
        if self.stopping:
            # The target's grip is weak far out, so ask for an orbit that will last.
            return primary is self.target and (k == 1 or (
                bound and el["ra"] < 0.6 * self.eph.soi[i] and el["rp"] > 1.005 * self.target.radius))
        if k == 1:
            return primary is not self.earth and primary.name != "Moon"
        # Done at the closest point, not before: the pass itself is the thing to see.
        rel, vel = self.probe.pos - self.target.pos, self.probe.vel - self.target.vel
        return rel.length() < 5e8 and rel.dot(vel) >= 0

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

        before = self.sim.t
        if self._search_job is not None:
            self.paused = True  # the answer is for this moment, so time waits for it
        if self.flying:
            if self.paused:
                self._calm_warp = 1.0
            else:
                self._calm_time(min(dt, 1 / 30))
        super().update(dt)
        self._blend_frames(dt)
        if self.flying:
            self._record_flown(before)
            for b in (self.via, self.target):
                if b is not None:
                    self._nearest[b] = min(self._away(b), self._nearest.get(b, math.inf))
                    if self._away(b) < 1.5 * self._watch(b) and not (b is self.target and self._settled):
                        rel = self.probe.pos - b.pos
                        came = self._came.setdefault(b, [])
                        if not came or (rel - came[-1]).length() > 0.02 * rel.length():
                            came.append(rel)

        if not self.flying:
            if self.result != "LOST":
                self.result, self.result_text = "LOST", f"The probe hit {the(self.sim.crashed_into)}."
                self._clear_plan()
                self._search_job = None
            return

        # Trails are kept relative to what each body orbits, so they close into loops.
        for b in self.bodies:
            b.set_trail_ref(self.primaries.get(b))

        burn = self.probe.burn
        if burn is not None and burn.t_start - self.sim.t < HOUR:
            self.probe.heading = pygame.Vector2(burn.ux, burn.uy)
        else:
            v = self.probe.vel - self._primary().vel
            if v.length_squared():
                self.probe.heading = v.normalize()

        if self.via is not None:
            self._follow_swing()
        if self.target is not None:
            self._follow_arrival()
        self._guard_course()

        if self.node is not None and not self.paused and self.plan.burns[0] and self.plan.burns[0].t_start < self.sim.t:
            many = len(self.plan) > 1
            self._clear_plan()
            if "again" not in self._offered:
                self._offered.add("again")
                self._offered.discard("before")  # offer a new one, but only once: don't nag
                if self._near_target and self.stopping:
                    self.suggest()
            self.say("The first burn was missed, so the plan was removed." if many
                     else "The planned burn was missed, so it was removed.")

        self._work()
        self._check_progress()
        self._tell(before)
        self._follow_probe()

    def _follow_swing(self):
        """Show each planet as we pass it, and the whole trip in between."""
        rel, vel = self.probe.pos - self.via.pos, self.probe.vel - self.via.vel
        near = rel.length() < self._watch(self.via)
        if near and not self._swinging and not self._swung:
            self._swinging = True
            self.set_view("VIA")  # the high point of the trip: show it once, whatever the camera was doing
            self.say(f"Getting close to {the(self.via)}. Watch its gravity bend your path.", 8.0)
        if self._swinging and rel.length() < SWING and rel.dot(vel) >= 0:
            self._swung = True
        if self._swinging and not near:
            self._swinging = False
            if self.view == "VIA":
                self.set_view("TRIP")
            if self._auto_speed == self.speed_index:
                self._pick_speed(YEAR / 4)  # the longest stretch, with nothing to do

    def _follow_arrival(self):
        """Show the target as we come close, and the whole trip again after we have flown past."""
        b = self.target
        away = self._away(b)
        if not self._near_target and away < self._watch(b):
            self._near_target = True
            self.set_view("TARGET")
            if self.stopping and self.probe.burn is None and self.node is None:
                # Easy to sail straight past: stop the clock and show the burn that's needed.
                self.suggest()
            else:
                self.say(f"Getting close to {the(b)}.", 8.0)
        elif self._near_target and self.view == "TARGET" and self.node is None and away > 1.05 * self._watch(b):
            self.set_view("TRIP")
        if self._near_target and not self._settled and self._primary() is b and not self.probe.burning:
            i = self.planets.index(b)
            ra = self.eph.elements(self.sim.state(), i)["ra"]
            if ra is not None and ra < 0.6 * self.eph.soi[i]:
                self._settled = True  # an orbit takes hours: a trip's time speed would make it a blur
                self.speed_index = min(self.speed_index, [s for s, _ in SPEEDS].index(600))

        for view, body in (("VIA", self.via), ("TARGET", b)):
            if self.view == view:
                # Zoom in as the probe comes closer and out as it leaves, so both stay in the picture.
                goal = 0.45 * min(self.w, self.h) / self._planet_radius(body)
                heading_for = self.zoom if self._glide is None else self._glide[4]
                if self._glide is not None and abs(math.log(goal / heading_for)) <= 1.0:
                    self._zoom_goal = self._glide[4] = goal  # the probe moves on while the camera is on its way
                elif abs(math.log(goal / heading_for)) > 1.0:
                    self.set_view(view)  # a big change, such as a burn removed from the plan: go there calmly
                else:
                    self._zoom_goal, self._zoom_pivot = goal, None

    def _guard_course(self):
        """Time runs fast on this trip, so stop and say so when something is about to go wrong."""
        now = self.sim.t
        if self.result is not None or self._search_job is not None or self.probe.burn is not None:
            return
        if self.node is not None:
            # Planned but never ordered: stop just before it is too late.
            burn = self.plan.burns[0]
            near = 2 * MINUTE if self._primary() is self.earth else HOUR
            if (not self.paused and burn is not None and burn.t_start - now < near
                    and self._reminded is not self.plan.nodes[0]):
                self._reminded = self.plan.nodes[0]
                self.paused = True
                self.say("This burn is only planned. Press Do this burn to fly it, or Remove to skip it.", 14.0)
            return
        if self.target is None or self._settled:
            return
        near, meet = self.path.closest(now)
        limit = 0.5 * self.eph.soi[self.target_index] if self.stopping else FLYBY
        name = the(self.target)

        if self.stopping and self._near_target and self._primary() is not self.target and meet <= now + 1:
            # Out on the other side without having braked.
            self._lose(f"You flew past {name} without stopping, so it couldn't catch you.")
            return
        if self._away(self.earth) < self._leave_view() or near <= limit:
            return
        if self.via is not None and not self._swung:
            _, t = self.path.closest(now, self.via_index)
            if t <= now + 1 and self._away(self.via) > SWING:
                self._lose(f"You missed {the(self.via)} by {km(self._nearest[self.via])}. It can't throw you on.")
                return
        elif meet <= now + 1 and self._primary().is_star and (self.via is None or "after" in self._offered):
            self._lose(f"You missed {name} by {km(self._nearest[self.target])}. The goal is {km(limit)}.")
            return

        # Correcting is cheapest early, so offer it as soon as we are on our way, and once more after a swing.
        moment = "before"
        if self._swung:
            if self._away(self.via) < 3e9:
                return
            moment = "after"
        if moment not in self._offered and self._can_plan() and not self._primary() is self.earth:
            self._offered.add(moment)
            self.suggest()

    def _lose(self, why):
        self.result, self.result_text = "LOST", why

    def _record_flown(self, before):
        """Remember the way we came. Ordinary trails start over at each planet."""
        sun = self.eph.soi.index(math.inf)
        for s in self.path.states[self.path.index(before):]:
            if s[0] > self.sim.t:
                break
            if not self._flown or s[0] - self._flown[-1][0] >= FLOWN_GAP:
                x, y, _, _ = self.path.eph.state(sun, s[0])
                self._flown.append((s[0], s[1] - x, s[2] - y))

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
        speed = self.speed_index
        camera = (self.view, self.anchor, self._anchor_pos, self.follow_target, self._glide, self._zoom_goal)
        out = super().handle_event(event)
        if (camera[0] is not None and event.type == pygame.MOUSEBUTTONDOWN
                and self.view is None and self.follow_target is self.probe):
            # Clicking the probe shows its panel. The view already follows it, so leave the camera be.
            self.view, self.anchor, self._anchor_pos, self.follow_target, self._glide, self._zoom_goal = camera
        if self.speed_index != speed and not self.choosing:
            self._auto_speed = -1  # the player decides from here
        if event.type == pygame.MOUSEWHEEL or (event.type == pygame.MOUSEMOTION and self.panning):
            self.view = None
        return out

    def _over_ui(self, pos):
        return super()._over_ui(pos) or any(r.collidepoint(pos) for r in self.panels.values())

    def _path_hit(self, pos):
        """Time under the cursor on the path we would fly, or None."""
        best, when = 10.0 ** 2, None
        shown = self.plan.whole
        parts = [(self.path, self.sim.t, shown.times[0] if shown else math.inf)]
        if shown:
            parts.append((shown, shown.times[0], math.inf))
        for path, t0, t1 in parts:
            best, when = self._nearest_on(path, t0, t1, pos, best, when)
        return when

    def _nearest_on(self, path, t0, t1, pos, best, when):
        frame, i = self._frame(), self.target_index
        ox, oy = self.planets[frame].pos - self.camera_offset
        z = self.zoom
        pts, times = path.relative_points(frame), path.times
        c = self._capture_time(path) if frame != i else None
        if c is not None:
            # The orbit around the target is drawn where the target is on arrival.
            (x, y, _, _), (fx, fy, _, _) = path.eph.state(i, c), path.eph.state(frame, c)
            k = times.index(c)
            pts = pts[:k] + [(px + x - fx, py + y - fy) for px, py in path.relative_points(i)[k:]]
        x0, y0 = (pts[0][0] + ox) * z - pos[0], (pts[0][1] + oy) * z - pos[1]
        for k in range(1, len(pts)):
            x1, y1 = (pts[k][0] + ox) * z - pos[0], (pts[k][1] + oy) * z - pos[1]
            dx, dy = x1 - x0, y1 - y0
            length2 = dx * dx + dy * dy
            u = min(1.0, max(0.0, -(x0 * dx + y0 * dy) / length2)) if length2 else 0.0
            d = (x0 + u * dx) ** 2 + (y0 + u * dy) ** 2
            if d < best - 1.0:  # on overlapping loops, take the first pass
                t = times[k - 1] + u * (times[k] - times[k - 1])
                if t0 <= t <= t1:
                    best, when = d, t
            x0, y0 = x1, y1
        return best, when

    def _on_disc(self, pos):
        for b in self.planets:
            p = world_to_screen(b.pos, self.camera_offset, self.zoom)
            if (p - pygame.Vector2(pos)).length() < b.screen_radius(self.zoom) + 3:
                return True
        return False

    def _node_path(self):
        """The path the burn being edited is made on."""
        return self.plan.before(self.plan.selected) or self.plan.whole or self.path

    def _node_screen(self, k=None):
        k = self.plan.selected if k is None else k
        path = self.plan.before(k)
        return None if path is None else self._spot(path, self.plan.nodes[k].t, self.plan.whole)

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
            base = self._node_screen()
            if base is None:
                return True
            d = pygame.Vector2(event.pos) - base
            _, _, fwd, out = node_axes(self._node_path(), self.node.t)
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
        elif self.probe.burn is not None and self.btn_change.hit(event):
            self.change_plan()
        elif self.node is not None and self.btn_do.hit(event):
            self.commit()
        else:
            for key, b in self.view_buttons.items():
                if b.hit(event) and self.flying:
                    self.set_view(key)
                    return True
            if self.node is not None and self._can_plan():
                for k, b in enumerate(self.tabs):
                    if b.hit(event):
                        self.plan.selected = k
                        return True
                for b, attr, step in self.steppers:
                    if b.hit(event):
                        setattr(self.node, attr, getattr(self.node, attr) + step)
                        self._node_changed()
                        return True
            return False
        return True

    def _click_path(self, pos):
        for k in range(len(self.plan)):
            base = self._node_screen(k)
            if base is not None and k != self.plan.selected and (pos - base).length() < 12:
                self.plan.selected = k
                return True
        base = self._node_screen() if self.node is not None else None
        if base is not None and self._arrow_makes_sense():
            if min((pos - base).length(), (pos - base - self._arrow()).length()) < 14:
                self.drag = True
                return True
        probe_at = world_to_screen(self.probe.pos, self.camera_offset, self.zoom)
        if (probe_at - pos).length() <= 12 or self._on_disc(pos):
            return False
        t = self._path_hit(pos)
        if t is None:
            return False
        self._add_node(Node(t))
        self.drag = self._arrow_makes_sense()
        return True

    # -- drawing -----------------------------------------------------------------------
    def _arrow(self):
        _, _, fwd, out = node_axes(self._node_path(), self.node.t)
        dv = fwd * self.node.forward + out * self.node.outward
        length = dv.length()
        return dv * (math.sqrt(length / DRAG_DV) / length) if length > 0 else pygame.Vector2(0, 0)

    def _arrow_makes_sense(self):
        """Zoomed far out, the direction around a tiny orbit says nothing about where the trip goes."""
        path = self._node_path()
        s, p, _, _ = node_axes(path, self.node.t)
        return path.eph.soi[p] == math.inf or path.eph.relative(s, p)[0].length() * self.zoom > 40

    def _has_label(self, body):
        return super()._has_label(body) and not (body is self.probe and (self.overview or self.close_up))  # "You are here" says it

    def _draw_flown(self, screen, frame):
        """The way we came, around the Sun."""
        if self.show_trails and len(self._flown) > 1 and self.eph.soi[frame] == math.inf and self._mix(frame) is None:
            origin, z = self.planets[frame].pos - self.camera_offset, self.zoom
            pts = [((x + origin.x) * z, (y + origin.y) * z) for _, x, y in self._flown]
            pts.append(tuple((self.probe.pos - self.camera_offset) * z))
            draw_polyline(screen, (105, 116, 128), pts, 1)

    def _draw_came(self, screen, frame):
        """The way we came to the planet that fills the view."""
        b = self.planets[frame]
        came = self._came.get(b)
        if self.show_trails and came and len(came) > 1 and self._mix(frame) is None:
            pts = [tuple((b.pos + p - self.camera_offset) * self.zoom) for p in came]
            if not (b is self.target and self._settled):
                pts.append(tuple((self.probe.pos - self.camera_offset) * self.zoom))
            draw_polyline(screen, (105, 116, 128), pts, 1)

    def _trail_visible(self, body):
        if body is not self.probe and self.via is None and self.overview:
            return False  # Earth's blue and Mars's red trails look like flight paths: thin orbits instead
        if body is self.probe and self.planets[self._frame()] in self._came and not (
                self._settled and self.planets[self._frame()] is self.target):
            return False  # _draw_came draws it
        if body is self.probe and self.eph.soi[self._frame()] == math.inf:
            return False  # _draw_flown draws all of it
        return self.show_trails and body.trail_ref is self.planets[self._frame()]

    def _draw_path(self, screen, path, frame, color, name_target):
        origin = self.planets[frame].pos - self.camera_offset
        z = self.zoom
        first = path.index(self.sim.t) + 1
        last = None
        if self.close_up is self.planets[frame]:
            # Far beyond the planet, a path seen from it makes no sense.
            far, dists = 4 * self._watch(self.close_up), path.distances(frame)
            k0 = path.index(path.closest(self.sim.t, frame)[1])
            last = next((k for k in range(k0, len(dists)) if dists[k] > far), None)
        pts = [((x + origin.x) * z, (y + origin.y) * z) for x, y in path.relative_points(frame)[first:last]]
        mix = self._mix(frame)
        if mix is not None:
            old = self.planets[mix[0]].pos - self.camera_offset
            u = mix[1]
            pts = [((x + old.x) * z * (1 - u) + px * u, (y + old.y) * z * (1 - u) + py * u)
                   for (x, y), (px, py) in zip(path.relative_points(mix[0])[first:], pts)]
        if path is self.path:
            pts.insert(0, tuple((self.probe.pos - self.camera_offset) * z))
            first -= 1
        near = path.closest(self.sim.t)
        hits_target = near is not None and near[0] < self.eph.soi[self.target_index]
        if hits_target and frame != self.target_index:
            # What happens after the meeting depends on the next burn, so keep it faint.
            k = max(1, path.index(near[1]) + 2 - first)
            if not self._draw_capture(screen, path, frame, color):
                draw_polyline(screen, tuple(int(c * 0.3) for c in color), pts[k - 1:], 1)
            pts = pts[:k]
        draw_polyline(screen, color, pts, 2)
        self._drawn += pts[::max(1, len(pts) // 150)]

        if path.impact is not None:
            p = self._to_screen(path, path.end, frame)
            if near_screen(p):
                for s in (-1, 1):
                    pygame.draw.line(screen, ui.BAD, p + (-7, -7 * s), p + (7, 7 * s), 3)

        if self.via is not None and name_target and self.via_index != frame and not self.overview and self._glide is None:
            d, t = path.closest(self.sim.t, self.via_index)
            if d < SWING and t > self.sim.t + 1:
                x, y, _, _ = path.eph.state(self.via_index, t)
                p = self._to_screen(path, (t, x, y), frame)
                if near_screen(p):
                    r = max(7, int(min(self.via.screen_radius(z), 3000)))
                    pygame.draw.circle(screen, color, p, r, 1)
                    ui.text(screen, f"{self.via.name} when you get there", (p.x + r + 8, p.y), 12, color, anchor="midleft")

        # Where the target will be when we pass it.
        i = self.target_index
        if name_target and i != frame and near is not None and near[0] < 3 * self.eph.soi[i]:
            t = near[1]
            tx, ty, _, _ = path.eph.state(i, t)
            p = self._to_screen(path, (t, tx, ty), frame)
            if near_screen(p):
                r = max(7, int(min(self.target.screen_radius(z), 3000)))
                pygame.draw.circle(screen, color, p, r, 1)
                if self._primary() is self.target or self.overview:
                    return  # the callouts say it, or we are nearly there: the name would only cover the probe and the target
                # Write on the free side: away from the burn marker, or from where the path comes in.
                other = self._node_screen() if self.node is not None else None
                if other is None or (other - p).length() > 150:
                    other = self._to_screen(path, path.states[max(0, path.index(t) - 20)], frame)
                side = 1 if other.x <= p.x else -1
                ui.text(screen, f"{self.target.name} when you get there", (p.x + side * (r + 8), p.y), 12, color,
                        anchor="midleft" if side > 0 else "midright")

    def _draw_capture(self, screen, path, frame, color):
        """The orbit we end up in around the target, drawn where the target will be when we arrive.

        Returns False if the path doesn't end in such an orbit.
        """
        i = self.target_index
        t = self._capture_time(path)
        if t is None:
            return False
        k = path.times.index(t)
        tx, ty, _, _ = path.eph.state(i, t)
        c = self._to_screen(path, (t, tx, ty), frame)
        z = self.zoom
        draw_polyline(screen, color, [(c.x + x * z, c.y + y * z) for x, y in path.relative_points(i)[k:]], 2)
        return True

    def _draw_selected_orbit(self, screen):
        """Called before bodies are drawn, so paths go underneath them."""
        if self.inspector.selected is not self.probe:
            super()._draw_selected_orbit(screen)
        if not self.flying:
            return
        frame = self._frame()
        planning = self.node is not None
        self._drawn = []
        if self.overview:
            draw_orbits(screen, self, frame)
        self._draw_flown(screen, frame)
        self._draw_came(screen, frame)
        has_target = self.target is not None
        self._draw_path(screen, self.path, frame, tuple(c // 2 for c in PATH_COLOR) if planning else PATH_COLOR,
                        name_target=has_target and self.plan.whole is None)
        if self.plan.whole is not None:
            self._draw_path(screen, self.plan.whole, frame, PLAN_COLOR, name_target=has_target)

    def _draw_probe_pointer(self, screen):
        """When the probe is outside the view, an arrow at the edge shows where it is."""
        p = world_to_screen(self.probe.pos, self.camera_offset, self.zoom)
        if -10 < p.x < self.w + 10 and -10 < p.y < self.h + 10:
            return
        c = pygame.Vector2(self.w, self.h) / 2
        d = p - c
        # Stay clear of the panels.
        left, right = c.x - 400, c.x - (340 if self.inspector.selected is not None else 60)
        top, bottom = c.y - 180, c.y - 270
        k = min((right if d.x > 0 else left) / max(abs(d.x), 1e-9), (bottom if d.y > 0 else top) / max(abs(d.y), 1e-9))
        at = c + d * k
        u = d.normalize()
        n = pygame.Vector2(-u.y, u.x)
        pygame.draw.polygon(screen, PATH_COLOR, [at + u * 12, at - u * 6 + n * 8, at - u * 6 - n * 8])
        away = (self.probe.pos - self._primary().pos).length() - self._primary().radius
        side = -1 if d.x > 0 else 1
        ui.text(screen, f"Probe, {km(away)} from {the(self._primary())}", (at.x + side * 20, at.y), 13, PATH_COLOR,
                anchor="midleft" if side > 0 else "midright")

    def _draw_marker(self, screen):
        if self.node is None:
            first = len(self.ordered) - len(self.probe.burns)
            for k, burn in enumerate(self.probe.burns):
                if burn.t_start < self.sim.t:
                    continue
                p = self._spot(self.path, burn.t_start)
                if near_screen(p):
                    pygame.draw.circle(screen, PLAN_COLOR, p, 6, 2)
                    if len(self.ordered) > 1 and not self.overview:
                        ui.text(screen, str(first + k + 1), (p.x, p.y + 9), 12, PLAN_COLOR, anchor="midtop")
            return
        for k in range(len(self.plan)):
            p = self._node_screen(k)
            if p is None or k == self.plan.selected or not near_screen(p):
                continue
            pygame.draw.circle(screen, (20, 22, 34), p, 7)
            pygame.draw.circle(screen, PLAN_COLOR, p, 7, 1)
            if not self.overview:
                ui.text(screen, str(k + 1), (p.x, p.y + 10), 12, PLAN_COLOR, anchor="midtop")
        p = self._node_screen()
        if p is None or not near_screen(p):
            return
        if not self._arrow_makes_sense():
            if not self.overview:
                ui.text(screen, f"Burn {self.plan.selected + 1} here" if len(self.plan) > 1 else "Burn here", (p.x + 16, p.y), 13, PLAN_COLOR, anchor="midleft")
        elif self.node.dv >= 0.05:
            tip = p + self._arrow()
            pygame.draw.line(screen, PLAN_COLOR, p, tip, 2)
            pygame.draw.circle(screen, PLAN_COLOR, tip, 6)
        pygame.draw.circle(screen, (20, 22, 34), p, 8)
        pygame.draw.circle(screen, PLAN_COLOR, p, 8, 3)

    def _draw_trip(self, screen):
        """You are here, what happens on the way, and where it ends."""
        self.panels.pop("trip", None)
        close = self.close_up if not self.overview else None
        if not self.overview and close is None:
            return
        (shown, events), now = self._events(), self.sim.t
        if self.inspector.selected is None:
            self.panels["trip"] = draw_panel(screen, self, events)
        if not self.show_labels or self._glide is not None:
            return

        here = world_to_screen(self.probe.pos, self.camera_offset, self.zoom)
        if self.probe.burning:
            pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() * 0.008)
            pygame.draw.circle(screen, PLAN_COLOR, here, round(10 + 8 * pulse), 2)
        pygame.draw.circle(screen, PATH_COLOR, here, 9, 2)
        spots = [(here, "You are here, engine on" if self.probe.burning else "You are here", PATH_COLOR)]
        end = None
        for e in events:
            if close is not None:
                # Only what happens near this planet.
                rel, _ = shown.eph.relative(shown.state_at(e.t), self._frame()) if e.t > now else (None, None)
                if rel is None or rel.length() > 1.5 * self._watch(close) or self.planets[self._frame()] is not close:
                    continue
                name = {"burn": "Brake here" if self.stopping else "Burn here", "swing": "Closest point"}.get(e.kind)
                if e.kind == "goal" and not self.stopping:
                    name = "Closest point"
                p = self._spot(shown, e.t) if name else None
                if p is not None:
                    if e.kind != "burn":
                        pygame.draw.circle(screen, PATH_COLOR, p, 5, 2)
                    spots.append((p, f"{name}, in {fmt_duration_words(e.t - now)}",
                                  PLAN_COLOR if e.kind == "burn" else ui.GOOD))
                continue
            if e.t <= now:
                continue
            wait = fmt_duration_words(e.t - now)
            if e.kind == "burn":
                k = (e.num or 1) - 1
                p = self._node_screen(k) if self.plan.whole else self._spot(self.path, e.t)
                if p is not None:
                    spots.append((p, f"Burn {e.num}, in {wait}", PLAN_COLOR))
            elif e.kind == "half":
                p = self._spot(shown, e.t)
                pygame.draw.circle(screen, ui.TEXT, p, 4)
                spots.append((p, f"Halfway, in {wait}", ui.TEXT))
            elif e.kind == "swing":
                p = self._spot(shown, e.t)
                pygame.draw.circle(screen, PATH_COLOR, p, 5, 2)
                spots.append((p, f"{e.title}, in {wait}", PATH_COLOR))
            elif e.kind in ("goal", "warn"):
                end = e
        near = shown.closest(now)
        if close is not None:
            pass  # the planet itself is right here
        elif end is not None and shown.impact is None and near[0] < 3 * self.eph.soi[self.target_index]:
            t = self._capture_time(shown) or near[1]
            x, y, _, _ = shown.eph.state(self.target_index, t)
            p = self._to_screen(shown, (t, x, y), self._frame())
            spots.append((p, f"Going here: {self.target.name}, in {fmt_duration_words(max(0.0, t - now))}", ui.GOOD))
        elif self._primary() is not self.target:
            p = world_to_screen(self.target.pos, self.camera_offset, self.zoom)
            spots.append((p, "Your goal", ui.GOOD))
        area = screen.get_rect().inflate(-20, -20)
        spots = [s for s in spots if area.collidepoint(s[0])]

        blocked = [r for r in self.panels.values()] + [self.timebar.rect]
        if self.inspector.selected is not None:
            blocked.append(pygame.Rect(self.w - 360, 0, 360, self.h))
        for b in self.planets:
            p = world_to_screen(b.pos, self.camera_offset, self.zoom)
            if near_screen(p):
                r = min(b.screen_radius(self.zoom), 2000)
                tw = ui.font(13).size(b.name)[0]
                blocked.append(pygame.Rect(int(p.x - tw / 2) - 4, int(p.y - r) - 32, tw + 8, int(2 * r) + 34))
        centre = world_to_screen(self.planets[self._frame()].pos, self.camera_offset, self.zoom)
        self.callouts.draw(screen, spots, centre, blocked, self._drawn)

    def _describe(self, path):
        """Plain sentence about where a path leads, and its colour."""
        eph = path.eph
        if path.impact is not None:
            return f"Crashes into {the(self.planets[path.impact])}", ui.BAD
        p = eph.primary(*path.end[:3])
        near = path.closest(self.sim.t)
        if near is not None:
            d, t = near
            i = self.target_index
            if self.via is not None and d > FLYBY:
                swing = path.closest(self.sim.t, self.via_index)
                if swing[0] < SWING and swing[1] > self.sim.t + 30:
                    return f"Misses {the(self.target)} by {km(d)} after {the(self.via)}", ui.WARN
            elif d < eph.soi[i] and p != i and t > self.sim.t + 30:
                return (f"Passes {km(max(0.0, d - self.target.radius))} above {the(self.target)} "
                        f"in {fmt_duration_words(max(0.0, t - self.sim.t))}", ui.GOOD)
        el = eph.elements(path.end, p)
        b = self.planets[p]
        if b.is_star:
            extra = ""
            if near is not None and near[1] > self.sim.t + 30:
                extra = f", misses {the(self.target)} by {km(near[0])}"
            return f"{'Orbits the Sun' if el['ra'] is not None else 'Leaves the Solar System'}{extra}", ui.WARN
        if el["ra"] is None or el["ra"] > eph.soi[p]:
            return f"Escapes from {the(b)}", ui.WARN
        return f"Orbits {the(b)}, {km(el['rp'] - b.radius)} to {km(el['ra'] - b.radius)} up", ui.GOOD

    def _draw_mission_panel(self, screen):
        m = self.mission
        x, y, w = 14, 124, 350
        if self.inspector.details:
            y += 40  # the title card is taller with science details on
        h = 300 + (36 if len(self.view_buttons) > 4 else 0) + 26 * len(m["steps"]) + (24 if self.inspector.details else 0)
        rect = self.panels["mission"] = pygame.Rect(x, y, w, h)
        ui.panel(screen, rect)
        x += 16
        y += 14
        inner = w - 32

        ui.text(screen, "GOAL", (x, y), 12, ui.ACCENT, "semibold")
        y += 22
        for k, step in enumerate(m["steps"]):
            cx, cy = x + 7, y + 8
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
        ui.gauge(screen, pygame.Rect(x, y, inner, 10), share,
                 ui.GOOD if share > 0.3 else ui.WARN if share > 0.1 else ui.BAD)
        y += 22
        if self.inspector.details:
            ui.text(screen, "Delta-v left", (x, y), 13, ui.TEXT_DIM)
            ui.text(screen, fmt_speed(self.probe.delta_v), (x + inner, y), 13, ui.TEXT, anchor="topright")
            y += 24

        ui.text(screen, "Your path now", (x, y), 14, ui.TEXT_DIM)
        y += 21
        if self.flying:
            txt, col = self._describe(self.path)
            ui.text(screen, txt, (x, y), 13, col)
        y += 28

        self.btn_suggest.label = "Calculating..." if self._search_job is not None else (
            "Suggest the next burn" if self.node is not None and self.node.dv >= MIN_DV else "Suggest a burn")
        self.btn_suggest.color = ui.TEXT if self._can_plan() else ui.TEXT_FAINT
        self.btn_suggest.rect = pygame.Rect(x, y, inner, 36)
        self.btn_suggest.draw(screen)
        y += 48

        n = len(self.view_buttons) if len(self.view_buttons) < 5 else 3  # five need two rows
        bw = (inner - 8 * (n - 1)) // n
        ui.text(screen, "VIEW", (x, y), 12, ui.ACCENT, "semibold")
        y += 20
        for i, b in enumerate(self.view_buttons.values()):
            b.rect = pygame.Rect(x + i % n * (bw + 8), y + 36 * (i // n), bw, 30)
            b.active = list(self.view_buttons)[i] == self.view
            b.draw(screen)
        y += 42 + 36 * ((len(self.view_buttons) - 1) // n)
        half = (inner - 8) // 2
        self.btn_restart.rect = pygame.Rect(x, y, half, 30)
        self.btn_choose.rect = pygame.Rect(x + half + 8, y, half, 30)
        self.btn_restart.draw(screen)
        self.btn_choose.draw(screen)

    def _draw_burn_panel(self, screen):
        self.panels.pop("burn", None)
        self.panels.pop("instruments", None)
        self.steppers = []
        self.tabs = []
        if not self.flying or self.result == "LOST":
            return
        if self.node is not None:
            self._draw_planner(screen)
            return
        self._draw_instruments(screen)
        if self.probe.burn is not None:
            self._draw_countdown(screen, self.probe.burn)
        elif self._can_plan() and (self.target is None or self.result is None and self.path.closest(self.sim.t)[0] > FLYBY):
            ui.text(screen, "Click your blue path to plan a burn, or press Suggest a burn", (self.w // 2, self.h - 108), 14,
                    ui.TEXT_DIM, anchor="midbottom")

    def _draw_instruments(self, screen):
        """Live readouts along the bottom: height, speed, and the orbit's lowest and highest point."""
        primary = self._primary()
        i = self.planets.index(primary)
        el = self.eph.elements(self.sim.state(), i)
        low = el["rp"] - primary.radius
        high = km(el["ra"] - primary.radius) if el["ra"] is not None and el["ra"] < self.eph.soi[i] else "escaping"
        rel, vel = self.eph.relative(self.sim.state(), i)
        if high == "escaping" and rel.dot(vel) > 0:
            lowest = ("LOWEST POINT", "passed", ui.TEXT_DIM, "")
        elif high == "escaping" and el["ra"] is None:
            high = "flying past"
            lowest = ("LOWEST POINT", km(low) if low > 0 else "hits surface", ui.GOOD if low > 0 else ui.BAD, "")
        else:
            lowest = ("LOWEST POINT", km(low) if low > 0 else "hits surface", ui.GOOD if low > 0 else ui.BAD, "")
        # Speed only means something compared with a body, and that body changes along the way.
        cells = [
            (f"HEIGHT ABOVE {the(primary).upper()}", km(el["r"] - primary.radius), ui.GOOD, ""),
            (f"SPEED SEEN FROM {the(primary).upper()}", f"{el['v'] / 1e3:.2f} km/s", ui.GOOD, fmt_kmh(el["v"])),
            lowest,
            ("HIGHEST POINT", high, ui.GOOD if el["ra"] is not None else ui.WARN, ""),
        ]
        cw, h = 190, 82
        rect = self.panels["instruments"] = pygame.Rect((self.w - cw * len(cells)) // 2, self.h - h - 14, cw * len(cells), h)
        ui.panel(screen, rect)
        for k, (label, value, col, note) in enumerate(cells):
            x = rect.x + k * cw
            if k:
                pygame.draw.line(screen, ui.PANEL_EDGE, (x, rect.y + 10), (x, rect.bottom - 10))
            ui.text(screen, label, (x + cw // 2, rect.y + 10), 11, ui.TEXT_DIM, anchor="midtop")
            ui.text(screen, value, (x + cw // 2, rect.y + 29), 20, col, anchor="midtop")
            if note:
                ui.text(screen, note, (x + cw // 2, rect.y + 57), 12, ui.TEXT_DIM, anchor="midtop")

    def _draw_countdown(self, screen, burn):
        total = len(self.ordered)
        which = f"Burn {total - len(self.probe.burns) + 1} of {total}" if total > 1 else ""
        w, h = 440, 70
        rect = self.panels["burn"] = pygame.Rect((self.w - w) // 2, self.h - h - 106, w, h)
        ui.panel(screen, rect)
        if self.probe.burning:
            head = f"{which}: engine burning" if which else "Engine burning"
            sub = f"{fmt_duration_words(round(max(0.0, burn.t_end - self.sim.t)))} left"
        else:
            head = f"{which} is next" if which else "Burn planned"
            sub = f"Starts in {fmt_duration_words(round(max(0.0, burn.t_start - self.sim.t)))}"
        ui.text(screen, head, (rect.x + 18, rect.y + 10), 17, PLAN_COLOR, "semibold")
        ui.text(screen, sub, (rect.x + 18, rect.y + 34), 13, ui.TEXT_DIM)
        if self.probe.burning:
            ui.gauge(screen, pygame.Rect(rect.x + 18, rect.y + 55, 270, 7),
                     (self.sim.t - burn.t_start) / burn.duration, PLAN_COLOR)
        self.btn_remove.label = "Stop engine" if self.probe.burning else "Cancel"
        self.btn_remove.rect = pygame.Rect(rect.right - 128, rect.y + 17, 110, 36)
        self.btn_remove.draw(screen)
        self.btn_change.rect = pygame.Rect(0, 0, 0, 0)
        if not self.probe.burning:
            self.btn_change.rect = pygame.Rect(rect.right - 226, rect.y + 17, 90, 36)
            self.btn_change.draw(screen)

    def _draw_planner(self, screen):
        node = self.node
        many = len(self.plan) > 1
        burn, path = self.plan.burn, self._node_path()
        w, h = 660, 226 + (40 if many else 0)
        rect = self.panels["burn"] = pygame.Rect((self.w - w) // 2, self.h - h - 14, w, h)
        ui.panel(screen, rect)
        x, y = rect.x + 18, rect.y + 12
        ui.text(screen, f"Planned burn {self.plan.selected + 1} of {len(self.plan)}" if many else "Planned burn", (x, y), 17, PLAN_COLOR, "semibold")
        if self.paused:
            ui.text(screen, "Time is paused while you plan", (rect.right - 18, y + 4), 12, ui.TEXT_FAINT, anchor="topright")
        else:
            ui.text(screen, "Only planned: it won't happen until you order it", (rect.right - 18, y + 4), 12, ui.WARN,
                    anchor="topright")
        y += 34
        if many:
            n = len(self.plan)
            tw = min(150, (w - 36 - 190 - 6 * (n - 1)) // n)  # the fuel figure goes to the right
            for k, other in enumerate(self.plan.nodes):
                start = self.plan.burns[k].t_start if self.plan.burns[k] is not None else other.t
                wait = fmt_duration_words(start - self.sim.t)
                b = ui.Button(f"{k + 1}: in {wait}" if tw >= 120 else str(k + 1), size=12)
                b.rect = pygame.Rect(x + k * (tw + 6), y, tw, 28)
                b.active = k == self.plan.selected
                b.draw(screen)
                self.tabs.append(b)
            if self.plan.first_trouble() is None:
                left = self.plan.fuel_left() / self.probe.fuel_capacity
                ui.text(screen, f"{left:.0%} fuel left after all burns", (rect.right - 18, y + 7), 13,
                        ui.TEXT_DIM if left > 0.1 else ui.WARN, anchor="topright")
            y += 40

        around_sun = self.eph.soi[path.eph.primary(*path.state_at(node.t)[:3])] == math.inf
        times = ((HOUR, "1 h"), (DAY, "1 day"), (10 * DAY, "10 days")) if around_sun else (
            (1, "1 s"), (10, "10 s"), (5 * MINUTE, "5 min"))
        speeds = ((1, "1"), (10, "10"), (100, "100"))
        f, o = node.forward, node.outward
        rows = [
            ("t", "When", f"in {fmt_duration_words((burn.t_start if burn is not None else node.t) - self.sim.t)}", times),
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
        elif self.plan.leg is not None:
            txt, col = self._describe(self.plan.leg)
            ui.text(screen, txt, (x, y), 14, col, "semibold")
        if burn is not None and node.dv >= MIN_DV:
            share = burn.fuel / self.probe.fuel_capacity
            long = fmt_duration_words(burn.duration) if burn.duration >= 1 else "less than a second"
            ui.text(screen, f"Uses {share:.0%} of a full tank  ·  engine on for {long}",
                    (x, y + 26), 13, ui.TEXT_DIM)

        self.btn_remove.label = "Remove"
        self.btn_do.label = ("Do both burns" if len(self.plan) == 2 else f"Do all {len(self.plan)} burns") if many else "Do this burn"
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
            w, h = max(480, ui.font(13).size(self.result_text)[0] + 186), 78  # room for the button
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
        if self.flying:
            self._draw_marker(screen)
            self._draw_probe_pointer(screen)
        self._draw_mission_panel(screen)
        self._draw_burn_panel(screen)
        self._draw_trip(screen)
        self._draw_banner(screen)
        self.draw_overlays(screen)
