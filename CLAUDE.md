# Space Cadet

A 2D space sandbox in Python + Pygame. **Goal:** Kerbal Space Program, but with
real physics and real science, usable for school and science projects.

- Readme and in-game text are partly Swedish; the website and devlogs are English.

## Current status (2026-12-18, start here)

**v0.6 is NOT pushed and NOT released.** It exists only on this computer, as
local commits on branch `v0.6` (`1c61245`, `8db8955`, `b6518b6`, plus later fixes). `main` and GitHub
are still at v0.5.0. No v0.6 tag, exe, GitHub release, devlog or website update yet.
The fixes after the second playtest are a later commit on the same branch, also not pushed.

Done in v0.6:
- Four missions (raise orbit, orbit the Moon, fly past Mars, orbit Mars), burn planner, "Suggest a burn".
- After the user's first playtest (burns missed, camera flew away, Earth was a plain
  blue disc, UI not authentic): the probe now flies the exact path shown, the Moon
  arrival pauses and suggests the braking burn, the camera is tied to a body, planets
  have pictures, and the UI has a flight-console look.
- After the second playtest (Moon arrival looked buggy): paths near the Moon stay drawn
  around the Moon when zoomed out, an edge arrow points to an off-screen probe, labels
  no longer overlap there, the time bar shows the real speed while slowed down, trails
  fade in, and the step "Arrive at the Moon" is now "Enter the Moon's gravity".
- Then: speed readout says which body it is measured from and also shows km/h; the probe's
  trail is recorded from the exact path (`Flight._record_trail`), smooth at any time speed.
- Mars now completes at the closest point (not at 500 000 km on the way in), the view moves
  closer as you pass, and the probe is "Approaching" / "Leaving" instead of "Escaping".
- The user expected to brake into orbit at Mars; that mission is a fly-by and now says so.
- New fourth mission "Orbit Mars", asked for by the user, built on the Moon flow: missions
  with `"orbit": True` pause on arrival and suggest the braking burn. Bigger probe
  (5 500 kg fuel, 45 kN), ends with about 5% fuel (1.4 km/s). Not yet played by the user.
- Fixed: at 1 s = 1 year the probe flew past Mars, because scene and path measured the
  sphere of influence differently. In missions the probe's primary comes from `Flight.eph`.

Tested by script: all missions won with only "Suggest a burn"; plan and flight agree
within about 1 km for Moon and Mars at five time speeds each; no camera drift;
`main.py` ran in a real window at about 60 fps.

Not checked yet:
- The user has not played the new version. Ask whether the camera feels right and
  whether the console look is what they meant by "authentic" (KSP, Apollo, SpaceX?).
- Window resizing and F11 full screen have not been tried by hand.
- The exe has not been built with the planet pictures.

Known gaps: Earth has no clouds, planets get blurry very close up.

Next: get the user's feedback and fix it. Push and release only when the user says so.
Update or remove this section when that changes.

## Where things are

| What | Local folder | GitHub | Live |
|---|---|---|---|
| Game | `C:\Users\faide\Desktop\Space Cadet` | https://github.com/alexanderberglund1/kandidat-space-cadet | Releases: https://github.com/alexanderberglund1/kandidat-space-cadet/releases |
| Website | `C:\Users\faide\Desktop\spacecadetworld` | https://github.com/alexanderberglund1/spacecadetworld | https://spacecadet.world |

- Both repos use branch `main` and remote `origin`. Push works over HTTPS with
  the credentials stored in Git Credential Manager; no extra login needed.
- `gh` (GitHub CLI) is **not** installed. For GitHub API calls (releases), read
  the token with `git credential fill` inside a script and never print it.
- Game build output: `dist\Space Cadet.exe` (PyInstaller, from `Space Cadet.spec`).
  `build\` and `dist\` are git-ignored. Old exes are kept renamed, e.g.
  `dist\Space Cadet v0.4.0.exe`.

## How we work

- Claude picks priorities when asked ("tackle what's best") and works autonomously.
- Work on a branch (`vX.Y`), then fast-forward `main` when the user asks to push.
- **UI must be human-friendly:** plain words by default ("Orbits the Sun",
  "One orbit takes 365 days", "1 second = 1 day"). Science numbers go behind the
  Details toggle (key I). Prefer clickable buttons over key-only controls.
- **Physics must stay real:** SI units, no fudge factors. Validate against real
  data before claiming accuracy.

## Running and testing

- The user runs `main.py` from VS Code with `.venv` (pygame 2.6.1 installed there).
- System Python 3.11 (`C:\Users\faide\AppData\Local\Programs\Python\Python311\python.exe`)
  also has pygame, plus PyInstaller (the venv does not).
- No test suite. Test headless with `SDL_VIDEODRIVER=dummy`: build a scene, call
  `update(1/60)` and `draw(screen)`, post fake pygame events, save screenshots
  with `pygame.image.save` and look at them.
- Physics checks worth rerunning after physics changes: two-body energy drift
  (~1e-14 over 100 yr), Solar System drift (~1e-10 over 12 yr), inner planet
  periods within 0.05% of real, identical trajectory regardless of frame timing,
  and each mission still winnable using only "Suggest a burn".

## Code map

| File | What it does |
|---|---|
| `main.py` | Window (1920×1080), scene switching: menu, missions, sandbox, demo |
| `physics.py` | `Simulation`: kick-drift-kick leapfrog N-body, no softening. Step = `max_dt / 2^k` from shortest pairwise dynamical time (`eta=0.01`). Warp adds steps; CPU budget 8 ms/frame, reports achieved warp |
| `orbits.py` | Primaries via nested spheres of influence (Moon → Earth → Sun), osculating Kepler elements with mu = G(M+m), Bound/Escape/Impact, conic points |
| `bodies.py` | `Body` in SI (m, kg, m/s). `min_px` keeps tiny bodies visible. `engine` = m/s² along direction of travel. Huge discs drawn as visible arc |
| `sim.py` | Collisions (merge, conserve mass + momentum, heavier body edited in place), despawn |
| `spacecraft.py` | `Probe` (fuel, thrust, Isp) and `Burn`: finite burns with exact rocket-equation delta-v |
| `flight.py` | `Flight` replaces `Simulation` in missions. One trajectory only: the probe moves along the same `Path` the player sees, so plan and flight can't differ. Keep it that way |
| `planet_art.py`, `assets/planets/` | Planet pictures seen from above the north pole, real spin and day/night. Rebuilt with `tools/make_textures.py` (needs numpy + Pillow; the game doesn't). Sources in `assets/README.md` |
| `predict.py` | `Ephemeris` (planets' future, 1 h steps), `propagate` (probe path incl. burn), burn suggestions (Nelder-Mead). Long work is generators, spread over frames. Read a path's positions through `path.eph`, not the scene's newer one |
| `units.py` | Real constants (G, AU, M_SUN…), technical and plain-language formatters |
| `camera.py` | Coordinate helpers, zoom in px per metre, scale bar, clipped polylines (pygame can't draw huge coords) |
| `ui.py` | Shared look, flight-console style: Bahnschrift font (never fake bold), amber/green on dark metal, square panels, `gauge`, `Button`, drawn icons |
| `hud.py` | Title card, `TimeBar` (date + slower/pause/faster), help overlay (H) |
| `inspector.py` | Right panel: plain summary, Details (science values), sandbox speed kicks + engine |
| `scenes/space_scene.py` | Shared base for all scenes: sim, input, speeds, drawing, camera. The view is tied to a body (`anchor`) and moves with it; use `glide_to()`, never set `camera_offset` directly |
| `scenes/sandbox.py` | Real Sun, body presets (small rocky / Earth-sized / gas giant), drag-to-launch with hint |
| `scenes/demo.py` | Real Solar System at J2000 from JPL Keplerian elements, Moon split from Earth-Moon barycentre |
| `scenes/missions.py` | Missions (data in `MISSIONS`), burn planner UI, paths drawn relative to the body that fills the view, time slows near burns and arrivals |
| `scenes/menu.py`, `pause_menu.py`, `starfield.py` | Main menu, Esc overlay, wrapping background stars |

## History

| Version | Date | What |
|---|---|---|
| v0.1 / v0.2 | 2025-12-23 | First playable N-body prototype, orbit assist, inspector |
| v0.3.0 | 2025-12-25 | Menus, pause overlay, inspector, thrusters, Galaxy Demo |
| v0.4.0 | 2026-01-02 | Energy and orbital parameters in the inspector (game units) |
| v0.5.0 | 2026-12-17 | Real physics: SI units, leapfrog, honest time warp, real Solar System, SOI primaries, Kepler conic previews. New friendly UI, default speed 1 s = 1 day. Fixed: inspector +/- shared a hitbox, camera lost fast bodies, pause menu overflow |
| v0.6.0 | unreleased (branch `v0.6`) | Missions: raise orbit, orbit the Moon, fly past Mars, orbit Mars. Probe with real fuel, burn planner, N-body path preview, "Suggest a burn". Real planet pictures, flight-console UI, smooth body-anchored camera, resizable window. Menu uses `ui.py` fonts, Pluto is a dwarf planet |

Known limits after v0.6: 2D only (inclinations dropped), no relativity, Moon
starts circular at an arbitrary phase, very eccentric orbits drift ~2e-4 over
20 orbits (variable step size). Missions start in orbit: no launch pad, no atmosphere.
One planned burn at a time.

## Roadmap

1. **More missions:** Jupiter slingshot, launch from the ground (needs an
   atmosphere), several planned burns in a row.
2. **Science lab scenarios:** Kepler's third law, Lagrange points, binary stars,
   three-body chaos, asteroid belt and Jupiter; record data, graphs, CSV export.
3. **Sandbox tools:** editable masses, comets and asteroid swarms, moons around a
   selected planet, save and load.

## Git, build and publish

### Game: everyday work
1. Branch from main: `git checkout -b vX.Y`. Commit there.
2. When the user says push: `git push -u origin vX.Y`, then
   `git checkout main && git merge --ff-only vX.Y && git push origin main`.
   (All earlier releases went straight to main; keep main linear.)

### Game: releasing vX.Y.Z
1. Build with the **system** Python (the venv has no PyInstaller):
   `"C:\Users\faide\AppData\Local\Programs\Python\Python311\python.exe" -m PyInstaller --noconfirm "Space Cadet.spec"`.
   Rename the previous exe first so it isn't overwritten. The spec is git-ignored and must have
   `datas=[('assets/planets', 'assets/planets')]`, or planets become plain discs.
2. Smoke-test: start `dist\Space Cadet.exe`, check a window titled "Space Cadet"
   appears (the onefile exe runs as a child process), then close it.
3. Tag and push: `git tag -a vX.Y.Z <commit> -m "vX.Y.Z: topic"`, `git push origin vX.Y.Z`.
4. Create the release through the API (`POST /repos/alexanderberglund1/kandidat-space-cadet/releases`,
   then upload to its `upload_url` with `?name=Space.Cadet.exe`).
   Title style: "Space Cadet vX.Y.Z – Topic". Notes: short intro, download line,
   Added, Fixed, Notes, devlog link.

### Website: how it works
- Eleventy 2 static site. Edit `src/`, never `docs/` by hand.
  - `src/index.njk`: the terminal homepage. Panels are `<template id="tpl-...">`
    blocks (status, devlog, builds, contact). `footer_right` holds "BUILD: vX.Y.Z".
  - `src/assets/terminal.js`: boot screen, commands (help, status, devlog, builds,
    contact, clear), and the NEW BUILD lines printed at startup. `builds` fetches
    releases from the GitHub API live, so new releases appear automatically.
  - `src/assets/site.css`: all styling (pixel font, panels, colours).
  - `src/devlog/posts/*.md`: devlog posts. `src/devlog/index.njk` lists them,
    `src/devlog/latest.html` redirects to the newest.
  - `src/_includes/base.njk`, `post.njk`: page layouts.
  - `src/CNAME`: the spacecadet.world domain. The contact form posts to Formspree.
- `npm run build` writes the finished site into `docs/`. `node_modules/` and
  `_site/` are git-ignored. Run `npm ci` first if `node_modules` is missing.
- GitHub Pages serves `docs/` from `main` (no Actions workflow). The site is
  live about 60 seconds after a push. Browsers may cache `terminal.js`; check
  with a hard refresh (Ctrl+F5).

### Website: publishing a devlog / new build
1. Add `src/devlog/posts/YYYY-MM-DD-vX.Y.Z-topic.md` with front matter
   `layout: post.njk`, `title: "YYYY-MM-DD — vX.Y.Z: topic"`, `date: YYYY-MM-DD`.
   Style: short sections, plain language, a Release link, Known limits, What's next.
2. Update `src/index.njk` (status list, "Latest: vX.Y.Z released on GitHub.",
   `footer_right`) and the NEW BUILD lines in `src/assets/terminal.js`.
3. `npm run build`, then `git add src docs`, commit, `git push origin main`.
4. Verify live with curl after ~60 s (post URL, homepage "Latest:" line).

## Website ideas (not started)

The user likes the retro terminal look but finds it clunky. Ideas discussed
2026-12-17: one frame instead of nested borders, pixel font only for headings
and prompt with a readable mono font for body text, clickable command chips,
output printed inline instead of modal drawers, a "latest build" card at boot,
no duplicated dates in the devlog list, subtle CRT touches (scanlines, glow,
blinking cursor) and a tighter palette.
