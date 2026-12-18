"""Right-hand panel describing the selected body.

Default view speaks plainly. "Details" adds the full scientific readout.
In the sandbox it also offers speed kicks and an engine, both pointed along
the body's direction of travel (prograde), which is how real spacecraft are
steered.
"""

import math

import pygame

import ui
from orbits import body_elements, classify, circular_speed
from units import (
    fmt_distance, fmt_speed, fmt_kmh, fmt_accel, fmt_time, fmt_si,
    fmt_distance_words, fmt_duration_words, fmt_mass_words, describe_eccentricity,
)

KICK = 100.0          # m/s per click
ENGINE_STEP = 0.0005  # m/s^2 per click (0.5 mm/s^2; the Sun pulls Earth with about 6 mm/s^2)


def prograde(body, primary):
    """Unit vector along the body's velocity relative to its primary."""
    v = body.vel - primary.vel if primary is not None else pygame.Vector2(body.vel)
    if v.length_squared() == 0:
        return pygame.Vector2(1, 0)
    return v.normalize()


class InspectorPanel:
    def __init__(self, font=None, size=(1920, 1080)):
        self.w, self.h = size
        self.enabled = True
        self.selected = None
        self.mode = "demo"
        self.details = False
        self.show_arrows = True
        self._primaries = {}

        self.panel_w = 360
        self.pad = 18
        self._rect = pygame.Rect(0, 0, 0, 0)

        self.btn_close = ui.Button("×", size=20)
        self.btn_arrows = ui.Button("Arrows", size=13)
        self.btn_details = ui.Button("Details", size=13)
        self.btn_kick_minus = ui.Button(f"Slow down {KICK:.0f} m/s", size=13)
        self.btn_kick_plus = ui.Button(f"Speed up {KICK:.0f} m/s", size=13)
        self.btn_eng_minus = ui.Button("-", size=18)
        self.btn_eng_plus = ui.Button("+", size=18)
        self.btn_eng_off = ui.Button("Off", size=13)

    # Kept for the scene code that reads these flags.
    @property
    def show_velocity_vector(self):
        return self.show_arrows

    @property
    def show_acceleration_vector(self):
        return self.show_arrows

    def set_size(self, size):
        self.w, self.h = size

    def set_mode(self, mode):
        self.mode = mode

    def set_context(self, primaries):
        """Map of body -> the body it orbits (from orbits.find_primaries)."""
        self._primaries = primaries or {}

    def set_selected(self, body):
        self.selected = body

    def clear(self):
        self.selected = None

    def contains(self, pos):
        return self.selected is not None and self._rect.collidepoint(pos)

    def _controls_enabled(self, b):
        return self.mode == "sandbox" and not b.is_star

    def handle_event(self, event):
        if not self.enabled or self.selected is None:
            return False
        if event.type != pygame.MOUSEBUTTONDOWN or event.button != 1:
            return False

        b = self.selected
        if self.btn_close.hit(event):
            self.clear()
            return True
        if self.btn_arrows.hit(event):
            self.show_arrows = not self.show_arrows
            return True
        if self.btn_details.hit(event):
            self.details = not self.details
            return True

        if self._controls_enabled(b):
            primary = self._primaries.get(b)
            if self.btn_kick_plus.hit(event):
                b.vel += prograde(b, primary) * KICK
                return True
            if self.btn_kick_minus.hit(event):
                b.vel -= prograde(b, primary) * KICK
                return True
            if self.btn_eng_plus.hit(event):
                b.engine = round(getattr(b, "engine", 0.0) + ENGINE_STEP, 6)
                return True
            if self.btn_eng_minus.hit(event):
                b.engine = round(getattr(b, "engine", 0.0) - ENGINE_STEP, 6)
                return True
            if self.btn_eng_off.hit(event):
                b.engine = 0.0
                return True

        # Clicks anywhere on the panel belong to the panel.
        return self._rect.collidepoint(event.pos)

    # -- content -------------------------------------------------------------
    def _summary(self, b, primary, el):
        """(subtitle, status text, status colour, rows) in plain language."""
        pname = (primary.name or "its primary") if primary is not None else None
        the = "the " if pname in ("Sun", "Moon") else ""

        if primary is None:
            kind = "Star" if b.is_star else "Body"
            return f"{kind} · centre of the system", None, None, [
                ("Mass", fmt_mass_words(b.mass)),
                ("Radius", fmt_distance(b.radius, trim=True)),
            ]

        kind = b.kind or ("Star" if b.is_star else "Moon" if not primary.is_star else "Planet")
        subtitle = f"{kind} · orbits {the}{pname}"
        state = classify(el, primary.radius)
        status, colour = {
            "BOUND": ("Stable orbit", ui.GOOD),
            "ESCAPE": (f"Escaping {the}{pname}", ui.BAD),
            "IMPACT": (f"On course to hit {the}{pname}", ui.WARN),
        }.get(state, (None, None))

        craft = b.kind == "Spacecraft"
        if craft and state == "ESCAPE":
            # An open path is normal for a probe: say whether it is on its way in or out.
            subtitle = f"{kind} · near {the}{pname}"
            coming = (b.pos - primary.pos).dot(b.vel - primary.vel) < 0
            status, colour = (f"Approaching {the}{pname}", ui.GOOD) if coming else (f"Leaving {the}{pname}", ui.WARN)
        rows = [
            (f"Height above {the}{pname}", fmt_distance_words(el["r"] - primary.radius)) if craft
            else (f"Distance to {the}{pname}", fmt_distance_words(el["r"])),
            ("Speed", f"{fmt_speed(el['v'])}  ({fmt_kmh(el['v'])})"),
        ]
        if el["period"]:
            rows.append(("One orbit takes", fmt_duration_words(el["period"])))
        rows.append(("Orbit shape", describe_eccentricity(el["e"])))
        if craft:
            low = fmt_distance(el["rp"] - primary.radius, trim=True)
            high = fmt_distance(el["ra"] - primary.radius, trim=True) if el["ra"] is not None else "no limit"
            rows.append(("Lowest / highest", f"{low} / {high}"))
        elif el["ra"] is not None:
            rows.append(("Closest / farthest", f"{fmt_distance(el['rp'], trim=True)} / {fmt_distance(el['ra'], trim=True)}"))
        else:
            rows.append(("Closest approach", fmt_distance(el["rp"], trim=True)))
        rows.append(("Mass", fmt_mass_words(b.mass)))
        if not craft:
            rows.append(("Radius", fmt_distance(b.radius, trim=True)))
        return subtitle, status, colour, rows

    def _detail_rows(self, b, primary, el):
        rows = []
        rel_v = b.vel - primary.vel if primary is not None else b.vel
        rows.append(("Velocity x, y", f"{fmt_speed(rel_v.x)}, {fmt_speed(rel_v.y)}"))
        rows.append(("Acceleration", fmt_accel(b.last_acc.length())))
        if el is not None:
            ke = 0.5 * b.mass * el["v"] ** 2
            pe = -el["mu"] * b.mass / el["r"]
            rows += [
                ("Eccentricity e", f"{el['e']:.5f}"),
                ("Semi-major axis a", fmt_distance(el["a"])),
                ("Periapsis", fmt_distance(el["rp"])),
                ("Apoapsis", fmt_distance(el["ra"])),
                ("Period", fmt_time(el["period"])),
                ("Circular speed here", fmt_speed(circular_speed(el["mu"], el["r"]))),
                ("Kinetic energy", fmt_si(ke, "J")),
                ("Potential energy", fmt_si(pe, "J")),
                ("Total energy", fmt_si(ke + pe, "J")),
                ("Specific energy", fmt_si(el["eps"], "J/kg")),
            ]
        rows.append(("Mass", f"{b.mass:.4e} kg"))
        return rows

    # -- drawing ---------------------------------------------------------------
    def draw(self, screen):
        if not self.enabled or self.selected is None:
            return

        b = self.selected
        primary = self._primaries.get(b)
        el = body_elements(b, primary)
        subtitle, status, status_col, rows = self._summary(b, primary, el)
        detail_rows = self._detail_rows(b, primary, el) if self.details else []
        controls = self._controls_enabled(b)

        row_h = 24
        h = self.pad + 32 + 22 + (30 if status else 0) + 8
        h += len(rows) * row_h + 14 + 34
        if self.show_arrows:
            h += 22
        if detail_rows:
            h += 30 + len(detail_rows) * 21
        if controls:
            h += 30 + 36 + 8 + 36 + 20
        h += self.pad

        sw, sh = screen.get_size()
        self._rect = pygame.Rect(sw - self.panel_w - 14, 14, self.panel_w, min(h, sh - 28))
        ui.panel(screen, self._rect, radius=16)

        x = self._rect.x + self.pad
        right = self._rect.right - self.pad
        y = self._rect.y + self.pad - 4

        ui.text(screen, b.name or "Body", (x, y), 22, ui.TEXT, "semibold")
        self.btn_close.rect = pygame.Rect(self._rect.right - 44, self._rect.y + 12, 30, 30)
        self.btn_close.draw(screen)
        y += 32
        ui.text(screen, subtitle, (x, y), 13, ui.TEXT_DIM)
        y += 22

        if status:
            surf = ui.font(13, "semibold").render(status, True, status_col)
            pill = pygame.Rect(x, y, surf.get_width() + 20, 24)
            bg = pygame.Surface(pill.size, pygame.SRCALPHA)
            pygame.draw.rect(bg, (*status_col, 40), bg.get_rect(), border_radius=12)
            screen.blit(bg, pill.topleft)
            screen.blit(surf, (pill.x + 10, pill.y + 3))
            y += 30
        y += 8

        for label, value in rows:
            ui.text(screen, label, (x, y), 14, ui.TEXT_DIM)
            ui.text(screen, value, (right, y), 14, ui.TEXT, anchor="topright")
            y += row_h

        y += 14
        half = (self.panel_w - 2 * self.pad - 8) // 2
        self.btn_arrows.rect = pygame.Rect(x, y, half, 30)
        self.btn_details.rect = pygame.Rect(x + half + 8, y, half, 30)
        self.btn_arrows.active = self.show_arrows
        self.btn_details.active = self.details
        self.btn_details.label = "Hide details" if self.details else "Details"
        self.btn_arrows.draw(screen)
        self.btn_details.draw(screen)
        y += 34

        if self.show_arrows:
            lx = x
            for col, txt in ((ui.GOOD, "direction of travel"), (ui.BAD, "pull of gravity")):
                pygame.draw.line(screen, col, (lx, y + 9), (lx + 16, y + 9), 2)
                r = ui.text(screen, txt, (lx + 22, y), 12, ui.TEXT_DIM)
                lx = r.right + 16
            y += 22

        if detail_rows:
            y += 8
            ui.text(screen, "SCIENCE DETAILS", (x, y), 12, ui.ACCENT, "semibold")
            y += 22
            for label, value in detail_rows:
                ui.text(screen, label, (x, y), 13, ui.TEXT_DIM)
                ui.text(screen, value, (right, y), 13, ui.TEXT, anchor="topright")
                y += 21

        if controls:
            y += 8
            ui.text(screen, "CONTROL", (x, y), 12, ui.ACCENT, "semibold")
            y += 22
            self.btn_kick_minus.rect = pygame.Rect(x, y, half, 32)
            self.btn_kick_plus.rect = pygame.Rect(x + half + 8, y, half, 32)
            self.btn_kick_minus.draw(screen)
            self.btn_kick_plus.draw(screen)
            y += 40

            engine = getattr(b, "engine", 0.0)
            ui.text(screen, "Engine", (x, y + 8), 14, ui.TEXT_DIM)
            if engine == 0:
                eng_txt, eng_col = "off", ui.TEXT_FAINT
            else:
                eng_txt = f"{abs(engine) * 1000:g} mm/s² {'forward' if engine > 0 else 'backward'}"
                eng_col = ui.WARN
            bw = 32
            self.btn_eng_plus.rect = pygame.Rect(right - bw, y, bw, 32)
            self.btn_eng_minus.rect = pygame.Rect(right - 2 * bw - 6, y, bw, 32)
            self.btn_eng_off.rect = pygame.Rect(right - 2 * bw - 6 - 50, y, 44, 32)
            ui.text(screen, eng_txt, (self.btn_eng_off.rect.x - 10, y + 8), 13, eng_col, anchor="topright")
            for btn in (self.btn_eng_off, self.btn_eng_minus, self.btn_eng_plus):
                btn.draw(screen)
            y += 38
            ui.text(screen, "Pushes along the direction of travel.", (x, y), 12, ui.TEXT_FAINT)
