import sys
import pygame

from scenes.menu import MenuScene
from scenes.sandbox import SandboxScene
from scenes.demo import DemoScene
from scenes.missions import MissionScene

WIDTH = 1920
HEIGHT = 1080
FPS = 60


def main():
    pygame.init()
    # SCALED keeps the whole picture visible on screens and windows of any size.
    screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.SCALED | pygame.RESIZABLE)
    pygame.display.set_caption("Space Cadet")
    clock = pygame.time.Clock()

    fonts = {
        "title": pygame.font.SysFont(None, 64),
        "ui": pygame.font.SysFont(None, 20),
        "label": pygame.font.SysFont(None, 18),
    }

    menu = MenuScene(fonts, (WIDTH, HEIGHT))

    scenes = {"MISSIONS": MissionScene, "SANDBOX": SandboxScene, "DEMO": DemoScene}
    current = menu

    running = True
    while running:
        dt = clock.tick(FPS) / 1000.0

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
                break

            if event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
                pygame.display.toggle_fullscreen()
                continue

            action = current.handle_event(event)
            if action == "QUIT":
                running = False
                break
            if action == "MENU":
                current = menu
            elif action in scenes:
                current = scenes[action](fonts, (WIDTH, HEIGHT))

        if not running:
            break

        current.update(dt)
        current.draw(screen)

        pygame.display.flip()

    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()
