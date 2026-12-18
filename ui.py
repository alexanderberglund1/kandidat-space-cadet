"""Shared look and widgets for the in-game UI: fonts, colours, panels, buttons."""

import pygame

# Flight-console look: dark metal, amber lettering, green readouts.
TEXT = (226, 230, 224)
TEXT_DIM = (150, 160, 158)
TEXT_FAINT = (104, 114, 114)
ACCENT = (255, 176, 64)
GOOD = (124, 226, 150)
BAD = (255, 104, 88)
WARN = (255, 206, 84)

PANEL_BG = (13, 17, 19, 238)
PANEL_EDGE = (66, 78, 82)
CORNER = (150, 166, 168)
BTN_BG = (30, 37, 40)
BTN_HOVER = (48, 58, 62)
BTN_ACTIVE = (74, 54, 22)

_cache = {}


def font(size, weight="regular"):
    """Bahnschrift (the lettering on road signs and instruments) on Windows, else Segoe UI or pygame's own."""
    key = (size, weight)
    if key not in _cache:
        name = {"regular": "segoeui", "semibold": "segoeuisemibold", "light": "segoeuisemilight"}[weight]
        if "bahnschrift" in pygame.font.get_fonts():
            # No bold: pygame can only smear this font. Size and colour set headings apart.
            _cache[key] = pygame.font.SysFont("bahnschrift", size + 1)
        elif name in pygame.font.get_fonts():
            _cache[key] = pygame.font.SysFont(name, size)
        else:
            _cache[key] = pygame.font.SysFont(None, int(size * 1.35), bold=(weight == "semibold"))
    return _cache[key]


def panel(screen, rect, radius=0, bg=PANEL_BG):
    """A console plate: thin frame with bright corner marks."""
    surf = pygame.Surface((rect.w, rect.h), pygame.SRCALPHA)
    surf.fill(bg)
    w, h = rect.w - 1, rect.h - 1
    pygame.draw.rect(surf, PANEL_EDGE, surf.get_rect(), width=1)
    n = 9
    for x, y, dx, dy in ((0, 0, n, n), (w, 0, -n, n), (0, h, n, -n), (w, h, -n, -n)):
        pygame.draw.line(surf, CORNER, (x, y), (x + dx, y), 2 if y == 0 else 1)
        pygame.draw.line(surf, CORNER, (x, y), (x, y + dy))
    screen.blit(surf, rect.topleft)


def gauge(screen, rect, share, color):
    """A segmented bar, like a tank gauge."""
    n = 20
    w = (rect.w + 2) / n
    lit = 0 if share <= 0.001 else max(1, round(share * n))
    for i in range(n):
        seg = pygame.Rect(round(rect.x + i * w), rect.y, round(w) - 2, rect.h)
        pygame.draw.rect(screen, color if i < lit else (38, 46, 49), seg)


def text(screen, s, pos, size=15, color=TEXT, weight="regular", anchor="topleft"):
    surf = font(size, weight).render(s, True, color)
    r = surf.get_rect(**{anchor: pos})
    screen.blit(surf, r)
    return r


class Button:
    """A clickable console key. Position it with .rect each frame, then draw()."""

    def __init__(self, label="", size=14, icon=None):
        self.rect = pygame.Rect(0, 0, 0, 0)
        self.label = label
        self.size = size
        self.icon = icon  # callable(screen, rect, color) for drawn icons
        self.active = False
        self.color = TEXT

    def hit(self, event):
        return (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and self.rect.collidepoint(event.pos)
        )

    def draw(self, screen):
        hovered = self.rect.collidepoint(pygame.mouse.get_pos())
        bg = BTN_ACTIVE if self.active else (BTN_HOVER if hovered else BTN_BG)
        pygame.draw.rect(screen, bg, self.rect)
        pygame.draw.rect(screen, ACCENT if self.active else CORNER if hovered else PANEL_EDGE, self.rect, width=1)
        if self.icon is not None:
            self.icon(screen, self.rect, self.color)
        if self.label:
            text(screen, self.label, self.rect.center, self.size, self.color, anchor="center")


# -- drawn icons (font glyphs for these are unreliable across systems) --------

def icon_play(screen, r, c):
    cx, cy = r.center
    pygame.draw.polygon(screen, c, [(cx - 4, cy - 6), (cx - 4, cy + 6), (cx + 6, cy)])


def icon_pause(screen, r, c):
    cx, cy = r.center
    pygame.draw.rect(screen, c, (cx - 5, cy - 6, 3, 12))
    pygame.draw.rect(screen, c, (cx + 2, cy - 6, 3, 12))


def icon_slower(screen, r, c):
    cx, cy = r.center
    for dx in (-5, 3):
        pygame.draw.polygon(screen, c, [(cx + dx + 4, cy - 5), (cx + dx + 4, cy + 5), (cx + dx - 3, cy)])


def icon_faster(screen, r, c):
    cx, cy = r.center
    for dx in (-5, 3):
        pygame.draw.polygon(screen, c, [(cx + dx - 2, cy - 5), (cx + dx - 2, cy + 5), (cx + dx + 5, cy)])
