"""Shared look and widgets for the in-game UI: fonts, colours, panels, buttons."""

import pygame

TEXT = (236, 238, 245)
TEXT_DIM = (160, 166, 182)
TEXT_FAINT = (110, 116, 132)
ACCENT = (120, 180, 255)
GOOD = (120, 220, 160)
BAD = (255, 130, 120)
WARN = (255, 200, 90)

PANEL_BG = (12, 14, 24, 215)
PANEL_EDGE = (255, 255, 255, 38)
BTN_BG = (255, 255, 255, 14)
BTN_HOVER = (255, 255, 255, 34)
BTN_ACTIVE = (120, 180, 255, 60)

_cache = {}


def font(size, weight="regular"):
    """Segoe UI when available (Windows), pygame's default otherwise."""
    key = (size, weight)
    if key not in _cache:
        name = {"regular": "segoeui", "semibold": "segoeuisemibold", "light": "segoeuisemilight"}[weight]
        if name in pygame.font.get_fonts():
            _cache[key] = pygame.font.SysFont(name, size)
        else:
            _cache[key] = pygame.font.SysFont(None, int(size * 1.35), bold=(weight == "semibold"))
    return _cache[key]


def panel(screen, rect, radius=14, bg=PANEL_BG):
    surf = pygame.Surface((rect.w, rect.h), pygame.SRCALPHA)
    pygame.draw.rect(surf, bg, surf.get_rect(), border_radius=radius)
    pygame.draw.rect(surf, PANEL_EDGE, surf.get_rect(), width=1, border_radius=radius)
    screen.blit(surf, rect.topleft)


def text(screen, s, pos, size=15, color=TEXT, weight="regular", anchor="topleft"):
    surf = font(size, weight).render(s, True, color)
    r = surf.get_rect(**{anchor: pos})
    screen.blit(surf, r)
    return r


class Button:
    """A clickable rounded rectangle. Position it with .rect each frame, then draw()."""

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
        surf = pygame.Surface((self.rect.w, self.rect.h), pygame.SRCALPHA)
        pygame.draw.rect(surf, bg, surf.get_rect(), border_radius=9)
        pygame.draw.rect(surf, PANEL_EDGE, surf.get_rect(), width=1, border_radius=9)
        screen.blit(surf, self.rect.topleft)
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
