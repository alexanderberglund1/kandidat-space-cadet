"""The "Whole trip" view: callouts on the map and the trip plan beside it."""

import math

import pygame

import ui
from camera import draw_polyline, world_to_screen
from orbits import body_elements, conic_points
from trip import share, when
from units import fmt_duration_words, the

HERE = (120, 170, 255)
BURN = (255, 190, 90)
ORBIT = (44, 54, 70)
WIDTH = 350
ANGLES = 16


def draw_orbits(screen, scene, frame):
    """Faint orbits of the body we leave and the one we aim for."""
    centre = scene.planets[frame]
    bodies = (scene.earth, scene.via, scene.target) if scene.via is not None else scene.planets
    for b in bodies:
        if b is None or b is centre or scene.primaries.get(b) is not centre:
            continue
        pts = conic_points(body_elements(b, centre), centre.pos)
        draw_polyline(screen, ORBIT, [tuple(world_to_screen(pygame.Vector2(p), scene.camera_offset, scene.zoom))
                                      for p in pts], 1)


def draw_panel(screen, scene, events):
    """The trip as a list of steps from 0% to 100%, with the probe's place in it."""
    now = scene.sim.t
    x0, y0 = scene.w - WIDTH - 14, 124
    if not events:
        lines = scene.mission["outline"]
        rect = pygame.Rect(x0, y0, WIDTH, 118 + 24 * len(lines))
        ui.panel(screen, rect)
        x, y = rect.x + 16, rect.y + 14
        ui.text(screen, "TRIP PLAN", (x, y), 12, ui.ACCENT, "semibold")
        ui.text(screen, "No course yet. This is how it usually goes:", (x, y + 24), 13, ui.TEXT_DIM)
        for k, line in enumerate(lines):
            ui.text(screen, f"{k + 1}.  {line}", (x, y + 52 + 24 * k), 14, ui.TEXT)
        ui.text(screen, "Press Suggest a burn to plan it", (x, rect.bottom - 32), 13, ui.GOOD)
        return rect

    started = now >= events[0].t
    rows = [(e.t, e) for e in events]
    here = sum(e.t <= now for e in events)
    rows.insert(here, (now, None))
    rect = pygame.Rect(x0, y0, WIDTH, 82 + 42 * len(rows))
    ui.panel(screen, rect)
    x, y = rect.x + 16, rect.y + 14
    ui.text(screen, "TRIP PLAN", (x, y), 12, ui.ACCENT, "semibold")
    done = share(events, now)
    total = fmt_duration_words(events[-1].t - events[0].t)
    ui.text(screen, f"{total} in all", (rect.right - 16, y), 12, ui.TEXT_DIM, anchor="topright")
    ui.gauge(screen, pygame.Rect(x, y + 24, WIDTH - 32, 10), done, HERE)
    y += 54
    # The burn under way has started but isn't done.
    running = [e for e in events if e.kind == "burn" and e.t <= now][-1:] if scene.probe.burning else []

    line_x = x + 56
    pygame.draw.line(screen, ui.PANEL_EDGE, (line_x, y + 8), (line_x, y + 8 + 42 * (len(rows) - 1)), 1)
    for t, e in rows:
        dot = (line_x, y + 8)
        if e is None:
            ui.text(screen, f"{done:.0%}" if started else "now", (x + 42, y), 13, HERE, anchor="topright")
            pygame.draw.circle(screen, HERE, dot, 7)
            ui.text(screen, "You are here", (line_x + 16, y), 14, HERE)
            ui.text(screen, f"near {the(scene._primary())}" if not scene._primary().is_star else "between the planets",
                    (line_x + 16, y + 18), 12, ui.TEXT_DIM)
        else:
            past = t <= now and e not in running
            col = ui.TEXT_FAINT if past else {"burn": BURN, "swing": HERE, "goal": ui.GOOD, "warn": ui.WARN}.get(e.kind, ui.TEXT)
            ui.text(screen, f"{share(events, t):.0%}", (x + 42, y), 13, ui.TEXT_FAINT if past else ui.TEXT_DIM,
                    anchor="topright")
            pygame.draw.circle(screen, (13, 17, 19), dot, 5)
            pygame.draw.circle(screen, col, dot, 5, 0 if past or e.kind == "burn" else 1)
            title = e.title
            if e.kind == "burn":
                title = f"Burn {e.num}: {title}" if e.num else f"Burn: {title}"
            ui.text(screen, title, (line_x + 16, y), 14, col)
            ui.text(screen, f"{'engine on' if e in running else when(e, now)}  ·  {e.note}", (line_x + 16, y + 18), 12,
                    ui.TEXT_FAINT if past else ui.TEXT_DIM)
        y += 42
    return rect


class Callouts:
    """Labels with a thin line to the spot they explain, placed where they cover nothing."""

    def __init__(self):
        self._last = {}

    def draw(self, screen, spots, centre, blocked, path_points):
        """spots: [(screen point, text, colour)]. Spots close together share one label."""
        groups = []
        for p, text, col in spots:
            g = next((g for g in groups if (g[0] - p).length() < 34), None)
            if g is None:
                groups.append((p, [(text, col)]))
            else:
                g[1].append((text, col))

        taken = list(blocked)
        dots = [pygame.Rect(int(x) - 2, int(y) - 2, 5, 5) for x, y in path_points]
        last, self._last = self._last, {}
        font = ui.font(13)
        for p, lines in groups:
            away = p - centre
            if away.length() < 40:
                far = max((g[0] for g in groups), key=lambda q: (q - p).length())
                away = p - far
            want = math.atan2(away.y, away.x) if away.length() else math.pi / 2
            size = (max(font.size(s)[0] for s, _ in lines) + 6, 18 * len(lines))
            key = lines[0][0].split(",")[0]
            best = None
            for k in range(ANGLES):
                a = 2 * math.pi * k / ANGLES
                turn = abs((a - want + math.pi) % (2 * math.pi) - math.pi)
                for reach in (44, 80, 120):
                    tip = p + pygame.Vector2(math.cos(a), math.sin(a)) * reach
                    rect = pygame.Rect(0, 0, *size)
                    if math.cos(a) >= 0:
                        rect.midleft = (tip.x + 5, tip.y)
                    else:
                        rect.midright = (tip.x - 5, tip.y)
                    cost = 30 * turn + 0.4 * reach + 400 * len(rect.collidelistall(taken))
                    cost += 40 * min(5, len(rect.collidelistall(dots)))
                    if not screen.get_rect().contains(rect):
                        cost += 2000
                    if last.get(key) == (k, reach):
                        cost -= 45  # stay put unless another place is clearly better
                    if best is None or cost < best[0]:
                        best = (cost, (k, reach), tip, rect)
            _, self._last[key], tip, rect = best
            pygame.draw.line(screen, ui.TEXT_DIM, p + (tip - p).normalize() * 11, tip, 1)
            for n, (s, col) in enumerate(lines):
                side = "midleft" if tip.x >= p.x - 0.5 else "midright"
                tx = rect.left + 2 if side == "midleft" else rect.right - 2
                at = (tx, rect.y + 9 + 18 * n)
                ui.text(screen, s, (at[0] + 1, at[1] + 1), 13, (0, 0, 0), anchor=side)
                ui.text(screen, s, at, 13, col, anchor=side)
            taken.append(rect)
