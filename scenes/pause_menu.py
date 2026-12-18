import pygame

import ui


class PauseMenu:
    def __init__(self, fonts, size):
        self.font_title = ui.font(38, "semibold")
        self.font_ui = ui.font(16)
        self.w, self.h = size

        self.open = False

        self.panel_rect = pygame.Rect(0, 0, 0, 0)
        self.btn_resume = pygame.Rect(0, 0, 0, 0)
        self.btn_menu = pygame.Rect(0, 0, 0, 0)
        self.btn_quit = pygame.Rect(0, 0, 0, 0)

    def set_size(self, size):
        self.w, self.h = size

    def toggle(self):
        self.open = not self.open

    def close(self):
        self.open = False

    def handle_event(self, event):
        if not self.open:
            return None

        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self.close()
            return "RESUME"

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            p = event.pos
            if self.btn_resume.collidepoint(p):
                self.close()
                return "RESUME"
            if self.btn_menu.collidepoint(p):
                self.close()
                return "MENU"
            if self.btn_quit.collidepoint(p):
                self.close()
                return "QUIT"

        return None

    def _layout(self, screen):
        w, h = screen.get_width(), screen.get_height()
        cx, cy = w // 2, h // 2

        bh, gap, pad = 40, 14, 24
        title_top = 22
        buttons_top = title_top + self.font_title.get_height() + pad
        buttons_h = 3 * bh + 2 * gap

        # Width scales with the window; height always fits the content.
        pw = int(min(520, max(320, w * 0.45)))
        ph = buttons_top + buttons_h + pad
        self.panel_rect = pygame.Rect(cx - pw // 2, cy - ph // 2, pw, ph)

        bw = int(pw * 0.72)
        x = self.panel_rect.x + (pw - bw) // 2
        y = self.panel_rect.y + buttons_top

        self.btn_resume = pygame.Rect(x, y, bw, bh)
        self.btn_menu = pygame.Rect(x, y + (bh + gap), bw, bh)
        self.btn_quit = pygame.Rect(x, y + 2 * (bh + gap), bw, bh)

    def draw(self, screen, title="OPTIONS"):
        if not self.open:
            return

        self._layout(screen)

        w, h = screen.get_width(), screen.get_height()

        dim = pygame.Surface((w, h), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 140))
        screen.blit(dim, (0, 0))

        panel = pygame.Surface((self.panel_rect.w, self.panel_rect.h), pygame.SRCALPHA)
        pygame.draw.rect(panel, (0, 0, 0, 190), (0, 0, self.panel_rect.w, self.panel_rect.h), border_radius=18)
        pygame.draw.rect(panel, (255, 255, 255, 45), (0, 0, self.panel_rect.w, self.panel_rect.h), width=1, border_radius=18)

        t = self.font_title.render(title, True, (235, 235, 235))
        panel.blit(t, (self.panel_rect.w // 2 - t.get_width() // 2, 22))

        mx, my = pygame.mouse.get_pos()

        def draw_button(btn_rect, label):
            hovered = btn_rect.collidepoint((mx, my))
            local = btn_rect.move(-self.panel_rect.x, -self.panel_rect.y)

            bg_a = 30 if hovered else 18
            bd_a = 55 if hovered else 40

            pygame.draw.rect(panel, (255, 255, 255, bg_a), local, border_radius=12)
            pygame.draw.rect(panel, (255, 255, 255, bd_a), local, width=1, border_radius=12)

            s = self.font_ui.render(label, True, (235, 235, 235))
            panel.blit(s, (local.centerx - s.get_width() // 2, local.centery - s.get_height() // 2))

        draw_button(self.btn_resume, "Resume")
        draw_button(self.btn_menu, "Main Menu")
        draw_button(self.btn_quit, "Quit")

        screen.blit(panel, self.panel_rect.topleft)
