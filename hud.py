"""Top-left title card, top-centre time controls, and the help overlay."""

import pygame

import ui


class HUD:
    def __init__(self, font=None):
        self.show_help = False

    def toggle_help(self):
        self.show_help = not self.show_help

    def draw(self, screen, title, subtitle=None, extra_lines=()):
        lines = [(title, 17, ui.TEXT, "semibold")]
        if subtitle:
            lines.append((subtitle, 13, ui.TEXT_DIM, "regular"))
        for ln in extra_lines:
            lines.append((ln, 12, ui.TEXT_DIM, "regular"))
        lines.append(("Press H for help", 12, ui.TEXT_FAINT, "regular"))

        surfs = [ui.font(size, weight).render(t, True, col) for t, size, col, weight in lines]
        w = max(s.get_width() for s in surfs) + 28
        h = sum(s.get_height() for s in surfs) + 22 + 2 * (len(surfs) - 1)
        rect = pygame.Rect(14, 14, w, h)
        ui.panel(screen, rect)
        y = rect.y + 11
        for s in surfs:
            screen.blit(s, (rect.x + 14, y))
            y += s.get_height() + 2

    def draw_help(self, screen, groups):
        """groups: list of (heading, [(key, description), ...])."""
        if not self.show_help:
            return
        sw, sh = screen.get_size()
        dim = pygame.Surface((sw, sh), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 120))
        screen.blit(dim, (0, 0))

        col_w, row_h, key_w = 330, 26, 120
        cols = 2
        rows_per_col = []
        per = (len(groups) + cols - 1) // cols
        columns = [groups[i * per:(i + 1) * per] for i in range(cols)]
        for c in columns:
            rows_per_col.append(sum(2 + len(items) for _, items in c))
        h = 80 + max(rows_per_col) * row_h
        w = cols * col_w + 60
        rect = pygame.Rect((sw - w) // 2, (sh - h) // 2, w, h)
        ui.panel(screen, rect, radius=18)

        ui.text(screen, "Controls", (rect.x + 30, rect.y + 22), 22, ui.TEXT, "semibold")
        ui.text(screen, "Press H or Esc to close", (rect.right - 30, rect.y + 30), 13, ui.TEXT_FAINT, anchor="topright")

        for ci, column in enumerate(columns):
            x = rect.x + 30 + ci * col_w
            y = rect.y + 70
            for heading, items in column:
                ui.text(screen, heading.upper(), (x, y), 12, ui.ACCENT, "semibold")
                y += row_h
                for key, desc in items:
                    ui.text(screen, key, (x, y), 14, ui.TEXT, "semibold")
                    ui.text(screen, desc, (x + key_w, y), 14, ui.TEXT_DIM)
                    y += row_h
                y += row_h


class TimeBar:
    """Date plus slower / pause / faster buttons, centred at the top."""

    def __init__(self):
        self.btn_slower = ui.Button(icon=ui.icon_slower)
        self.btn_pause = ui.Button(icon=ui.icon_pause)
        self.btn_faster = ui.Button(icon=ui.icon_faster)
        self.rect = pygame.Rect(0, 0, 0, 0)

    def handle_event(self, event):
        if self.btn_slower.hit(event):
            return "SLOWER"
        if self.btn_pause.hit(event):
            return "PAUSE"
        if self.btn_faster.hit(event):
            return "FASTER"
        if event.type == pygame.MOUSEBUTTONDOWN and self.rect.collidepoint(event.pos):
            return "CONSUMED"
        return None

    def draw(self, screen, date_text, speed_text, paused, warning=None):
        sw = screen.get_width()
        w, h = 400, 64 if not warning else 84
        self.rect = pygame.Rect((sw - w) // 2, 14, w, h)
        ui.panel(screen, self.rect)

        bs = 34
        by = self.rect.y + 15
        bx = self.rect.x + 14
        for i, b in enumerate((self.btn_slower, self.btn_pause, self.btn_faster)):
            b.rect = pygame.Rect(bx + i * (bs + 6), by, bs, bs)
        self.btn_pause.icon = ui.icon_play if paused else ui.icon_pause
        self.btn_pause.active = paused
        for b in (self.btn_slower, self.btn_pause, self.btn_faster):
            b.draw(screen)

        tx = bx + 3 * (bs + 6) + 10
        ui.text(screen, date_text, (tx, self.rect.y + 10), 19, ui.TEXT, "semibold")
        if paused:
            ui.text(screen, "Paused", (tx, self.rect.y + 36), 13, ui.WARN)
        else:
            ui.text(screen, speed_text, (tx, self.rect.y + 36), 13, ui.TEXT_DIM)
        if warning:
            ui.text(screen, warning, (self.rect.centerx, self.rect.y + 60), 12, ui.WARN, anchor="midtop")
