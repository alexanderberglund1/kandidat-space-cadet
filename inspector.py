import math
import pygame

from orbits import body_elements, classify
from units import fmt_distance, fmt_speed, fmt_accel, fmt_time, fmt_si


class InspectorPanel:
    def __init__(self, font, size):
        self.font = font
        self.w, self.h = size

        self.enabled = True
        self.selected = None

        self.show_velocity_vector = True
        self.show_acceleration_vector = True

        self.panel_w = 320
        self.pad = 14

        self.mode = "demo"
        self._primaries = {}

        self._rect = pygame.Rect(self.w - self.panel_w - 14, 14, self.panel_w, 10)
        self._btn_vel = pygame.Rect(0, 0, 0, 0)
        self._btn_acc = pygame.Rect(0, 0, 0, 0)
        self._btn_close = pygame.Rect(0, 0, 0, 0)

        # One Rect object per button. Chained assignment would make minus and plus
        # the same object, so both would sit in the same spot.
        self._vx_minus, self._vx_plus = pygame.Rect(0, 0, 0, 0), pygame.Rect(0, 0, 0, 0)
        self._vy_minus, self._vy_plus = pygame.Rect(0, 0, 0, 0), pygame.Rect(0, 0, 0, 0)
        self._tx_minus, self._tx_plus = pygame.Rect(0, 0, 0, 0), pygame.Rect(0, 0, 0, 0)
        self._ty_minus, self._ty_plus = pygame.Rect(0, 0, 0, 0), pygame.Rect(0, 0, 0, 0)
        self._reset_tweaks = pygame.Rect(0, 0, 0, 0)

        self.vel_step = 100.0   # m/s per click
        self.acc_step = 0.001   # m/s^2 per click (1 mm/s^2; the Sun pulls Earth with ~6 mm/s^2)

        self._row_h = 32
        self._toggle_h = 34
        self._gap = 10

    def set_size(self, size):
        self.w, self.h = size
        self._rect.x = self.w - self.panel_w - 14
        self._rect.y = 14
        self._rect.width = self.panel_w

    def set_mode(self, mode):
        self.mode = mode

    def set_context(self, primaries):
        """Map of body -> the body it orbits (from orbits.find_primaries)."""
        self._primaries = primaries or {}

    def set_selected(self, body):
        self.selected = body

    def clear(self):
        self.selected = None

    def _has_tweaks(self, body):
        return hasattr(body, "user_acc") and not getattr(body, "is_star", False)

    def handle_event(self, event):
        if not self.enabled or self.selected is None:
            return False

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            p = event.pos

            if self._btn_close.collidepoint(p):
                self.clear()
                return True

            if self._btn_vel.collidepoint(p):
                self.show_velocity_vector = not self.show_velocity_vector
                return True

            if self._btn_acc.collidepoint(p):
                self.show_acceleration_vector = not self.show_acceleration_vector
                return True

            b = self.selected
            if self.mode == "sandbox" and self._has_tweaks(b):
                if self._vx_minus.collidepoint(p):
                    b.vel.x -= self.vel_step
                    return True
                if self._vx_plus.collidepoint(p):
                    b.vel.x += self.vel_step
                    return True
                if self._vy_minus.collidepoint(p):
                    b.vel.y -= self.vel_step
                    return True
                if self._vy_plus.collidepoint(p):
                    b.vel.y += self.vel_step
                    return True

                if self._tx_minus.collidepoint(p):
                    b.user_acc.x -= self.acc_step
                    return True
                if self._tx_plus.collidepoint(p):
                    b.user_acc.x += self.acc_step
                    return True
                if self._ty_minus.collidepoint(p):
                    b.user_acc.y -= self.acc_step
                    return True
                if self._ty_plus.collidepoint(p):
                    b.user_acc.y += self.acc_step
                    return True

                if self._reset_tweaks.collidepoint(p):
                    b.user_acc.update(0, 0)
                    return True

        return False

    def _text(self, s, color=(230, 230, 230)):
        return self.font.render(s, True, color)

    def _panel_bg(self, surf):
        pygame.draw.rect(
            surf,
            (0, 0, 0, 165),
            (0, 0, surf.get_width(), surf.get_height()),
            border_radius=16,
        )
        pygame.draw.rect(
            surf,
            (255, 255, 255, 45),
            (0, 0, surf.get_width(), surf.get_height()),
            width=1,
            border_radius=16,
        )

    def _draw_toggle(self, screen, rect, label, on):
        pygame.draw.rect(screen, (0, 0, 0, 160), rect, border_radius=10)
        pygame.draw.rect(screen, (255, 255, 255, 40), rect, width=1, border_radius=10)
        tag = "ON" if on else "OFF"
        c = (120, 220, 160) if on else (190, 190, 190)
        t = self._text(f"{label}: {tag}", c)
        screen.blit(t, (rect.x + 12, rect.y + 7))

    def _draw_icon_button(self, screen, rect, symbol):
        pygame.draw.rect(screen, (0, 0, 0, 160), rect, border_radius=9)
        pygame.draw.rect(screen, (255, 255, 255, 40), rect, width=1, border_radius=9)
        t = self._text(symbol, (230, 230, 230))
        screen.blit(t, (rect.centerx - t.get_width() // 2, rect.centery - t.get_height() // 2))

    def _draw_value_row(self, screen, y_local, label, value_text, minus_rect, plus_rect):
        x = self._rect.x + self.pad
        right_x = self._rect.x + self.panel_w - self.pad
        bw = 28

        t = self._text(label, (210, 210, 210))
        screen.blit(t, (x, self._rect.y + y_local + 7))

        v = self._text(value_text, (230, 230, 230))
        screen.blit(v, (x + 110, self._rect.y + y_local + 7))

        minus_rect.update(right_x - (bw * 2 + 10), self._rect.y + y_local + 2, bw, self._row_h - 4)
        plus_rect.update(right_x - bw, self._rect.y + y_local + 2, bw, self._row_h - 4)

        self._draw_icon_button(screen, minus_rect, "-")
        self._draw_icon_button(screen, plus_rect, "+")

        return y_local + self._row_h

    def _rows(self, b):
        """Text rows for the panel: (text, colour, is_header)."""
        H = (255, 255, 255)
        T = (210, 210, 210)
        rows = []

        def head(t):
            rows.append(("", T, "gap"))
            rows.append((t, H, True))

        def line(t, c=T):
            rows.append((t, c, False))

        primary = self._primaries.get(b)
        rows.append(("Selected", H, True))
        rows.append((b.name or "Body", (230, 230, 230), False))
        line(f"Mass {b.mass:.3e} kg   Radius {fmt_distance(b.radius)}")

        if primary is not None:
            rel_v = b.vel - primary.vel
            rel_r = b.pos - primary.pos
            head(f"Motion relative to {primary.name or 'primary'}")
        else:
            rel_v = b.vel
            rel_r = None
            head("Motion (system barycentre frame)")

        speed = rel_v.length()
        heading = (math.degrees(math.atan2(-rel_v.y, rel_v.x)) + 360.0) % 360.0 if speed > 0 else 0.0
        line(f"Speed:      {fmt_speed(speed)}")
        line(f"Velocity:   {fmt_speed(rel_v.x)}, {fmt_speed(rel_v.y)}")
        line(f"Heading:    {heading:.1f}°")
        if rel_r is not None:
            line(f"Distance:   {fmt_distance(rel_r.length())}")

        acc = b.last_acc
        head("Acceleration")
        line(f"Total:      {fmt_accel(acc.length())}")
        line(f"Components: {fmt_accel(acc.x)}, {fmt_accel(acc.y)}")
        if b.user_acc.length_squared() > 0:
            line(f"Thrusters:  {fmt_accel(b.user_acc.length())}", (255, 200, 90))

        el = body_elements(b, primary)
        if el is not None:
            # Two-body energies of this body relative to its primary.
            m = b.mass
            ke = 0.5 * m * speed * speed
            pe = -el["mu"] * m / el["r"]
            bound = el["eps"] < 0
            head("Energy (two-body)")
            line(f"Kinetic:    {fmt_si(ke, 'J')}")
            line(f"Potential:  {fmt_si(pe, 'J')}")
            line(f"Total:      {fmt_si(ke + pe, 'J')}")
            line(f"Specific:   {fmt_si(el['eps'], 'J/kg')}")
            line(f"Status:     {'BOUND' if bound else 'UNBOUND'}", (120, 220, 160) if bound else (255, 130, 120))

            kind = classify(el, primary.radius)
            head("Orbit (osculating)")
            line(f"Eccentricity: {el['e']:.5f}")
            line(f"Semi-major a: {fmt_distance(el['a'])}")
            line(f"Periapsis:    {fmt_distance(el['rp'])}")
            line(f"Apoapsis:     {fmt_distance(el['ra'])}")
            line(f"Period:       {fmt_time(el['period'])}")
            if kind == "IMPACT":
                line(f"Hits {primary.name or 'primary'} surface", (255, 200, 90))

        return rows

    def draw(self, screen):
        if not self.enabled or self.selected is None:
            return

        b = self.selected
        rows = self._rows(b)
        has_tweaks = self.mode == "sandbox" and self._has_tweaks(b)

        text_h = sum(6 if hdr == "gap" else (22 if hdr else 20) for _, _, hdr in rows)
        base_h = self.pad * 2 + text_h + 10
        toggles_h = self._toggle_h * 2 + self._gap * 2
        tweaks_h = 22 + (self._row_h * 4) + self._gap + self._toggle_h + 14 if has_tweaks else 0

        self._rect.height = base_h + toggles_h + tweaks_h
        self._rect.x = self.w - self.panel_w - 14

        panel = pygame.Surface((self._rect.width, self._rect.height), pygame.SRCALPHA)
        self._panel_bg(panel)

        y = self.pad
        for text, col, hdr in rows:
            if hdr == "gap":
                y += 6
                continue
            panel.blit(self._text(text, col), (self.pad, y))
            y += 22 if hdr else 20

        screen.blit(panel, self._rect.topleft)

        self._btn_close = pygame.Rect(self._rect.x + self.panel_w - 34, self._rect.y + 10, 24, 24)
        pygame.draw.circle(screen, (255, 255, 255), self._btn_close.center, 10, 1)
        x1, y1 = self._btn_close.centerx - 4, self._btn_close.centery - 4
        x2, y2 = self._btn_close.centerx + 4, self._btn_close.centery + 4
        pygame.draw.line(screen, (255, 255, 255), (x1, y1), (x2, y2), 1)
        pygame.draw.line(screen, (255, 255, 255), (x1, y2), (x2, y1), 1)

        y_screen = self._rect.y + y + 10
        self._btn_vel = pygame.Rect(self._rect.x + self.pad, y_screen, self.panel_w - self.pad * 2, self._toggle_h)
        self._btn_acc = pygame.Rect(
            self._rect.x + self.pad,
            y_screen + self._toggle_h + self._gap,
            self.panel_w - self.pad * 2,
            self._toggle_h,
        )
        self._draw_toggle(screen, self._btn_vel, "Velocity vector", self.show_velocity_vector)
        self._draw_toggle(screen, self._btn_acc, "Acceleration vector", self.show_acceleration_vector)

        y_screen = y_screen + (self._toggle_h * 2) + self._gap + 14

        if has_tweaks:
            screen.blit(self._text("Sandbox tweaks", (255, 255, 255)), (self._rect.x + self.pad, y_screen))
            y_local = (y_screen - self._rect.y) + 22
            ua = b.user_acc
            y_local = self._draw_value_row(screen, y_local, "Velocity X", fmt_speed(b.vel.x), self._vx_minus, self._vx_plus)
            y_local = self._draw_value_row(screen, y_local, "Velocity Y", fmt_speed(b.vel.y), self._vy_minus, self._vy_plus)
            y_local = self._draw_value_row(screen, y_local, "Thruster X", fmt_accel(ua.x), self._tx_minus, self._tx_plus)
            y_local = self._draw_value_row(screen, y_local, "Thruster Y", fmt_accel(ua.y), self._ty_minus, self._ty_plus)

            reset_y = self._rect.y + y_local + self._gap
            self._reset_tweaks = pygame.Rect(self._rect.x + self.pad, reset_y, self.panel_w - self.pad * 2, self._toggle_h)

            pygame.draw.rect(screen, (0, 0, 0, 160), self._reset_tweaks, border_radius=10)
            pygame.draw.rect(screen, (255, 255, 255, 40), self._reset_tweaks, width=1, border_radius=10)
            rt = self._text("Reset thruster", (230, 230, 230))
            screen.blit(rt, (self._reset_tweaks.centerx - rt.get_width() // 2, self._reset_tweaks.centery - rt.get_height() // 2))
