# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

PortMaster is a port manager for Linux handheld devices (ArkOS, ROCKNIX, muOS, Knulli, TrimUI, etc.). It has two halves:

- **Python app**: an SDL2 GUI (the `pugwash` package) plus a CLI (`harbourmaster.cli`), both built on the `harbourmaster` library. All of it lives in `PortMaster/pylibs/`. The device-facing entry points are the extension-less scripts `PortMaster/pugwash` and `PortMaster/harbourmaster`.
- **Device-side shell layer**: `PortMaster/PortMaster.sh`, `control.txt`, `device_info.txt`, `mod_<CFW>.txt`, `libgl_<CFW>.txt` and per-CFW folders (`muos/`, `trimui/`, `batocera/`, `knulli/`, `miyoo/`, `spruce/`, `retrodeck/`). Ports' own launch scripts `source` `control.txt` on the device, so changes here affect every installed port, not just the GUI. `funcs.txt` (sourced by ports for `pm_message` & co.) exports `PM_FUNCS_VERSION`: bump it whenever ports get something new to use, and note what in its comment (`tests/test_funcs.py`). `device_info.txt` caches what it works out in `device_info_<cfw>_<device>.env` and both it and `hardware.py` reuse that while `DEVICE_INFO_VERSION` matches, so any change to it needs a new version, or devices that ran the old one never see it (`test_device_info_changes_come_with_a_new_version` pins the version with a hash of the file).
- **Launchers**: `PortMaster/PortMaster.sh` and `<cfw>/PortMaster.txt` are stubs. They only set `$controlfolder`, then source `utils/pm_launch.txt`, the one shared launcher body: setup, autoinstall, the pugwash restart loop and the frontend refresh. A stub can name a CFW, and `<cfw>/launch_hooks.txt` then overrides that CFW's `pm_hook_*` functions. Platform hooks copy the stubs into place, so keep them tiny and put fixes in `pm_launch.txt` / `launch_hooks.txt`, which ship with every PortMaster.zip. Don't put hooks in `mod_<CFW>.txt`, because every port sources those. `tests/test_launchers.py` runs the launcher against a fake controlfolder.

Everything ships as a zip. Bundled binaries (`gptokeyb*`, `xdelta3*`, `7zzs.*`, `innoextract.*`, `sdl2imgshow.*`, ...) are prebuilt; `BUILDING_STUFF.md` documents how to rebuild some of them.

## Commands

There is no build step for the Python code. Code must stay compatible with **Python 3.7** (some CFWs still ship it); all runtime libraries are vendored, and dev tools come from `requirements-dev.txt`.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest                           # all tests except `network`-marked ones
.venv/bin/pytest -m "not sdl"              # skip tests that start SDL headless (dummy video driver)
.venv/bin/pytest tests/test_harbour.py -k install   # single file / test
.venv/bin/pytest --cov --cov-report=term-missing   # with coverage (.coveragerc); CI fails below the floor set in .github/workflows/tests.yaml
python3 PortMaster/pugwash                 # run the GUI locally (windowed)
python3 PortMaster/harbourmaster help      # CLI: list/ports/install/uninstall/runtime_list/device_info/...
flake8 --select=E9,F63,F7,F82,F811 PortMaster/pugwash PortMaster/harbourmaster PortMaster/pylibs/harbourmaster PortMaster/pylibs/pugwash PortMaster/pylibs/theme_server tests tools/test_suite tools/theme_server tools/i18n.py   # the lint CI enforces; full flake8 still reports lots of existing style issues
./do_release.sh test                       # a test build in dist/: version YYYY-MM-DD_XX69 (next free one today), checkout untouched
./do_release.sh testsuite                  # a test build + dist/pmtest.zip, the "PortMaster Test Suite" port for testers (see below)
./do_release.sh alpha|beta|stable [VER]    # a release in dist/ (+ version.json); stable (or MAKE_INSTALL=Y) also builds the makeself installers
./do_muos_release.sh [stable]              # dist/muos.portmaster.zip (likewise do_trimui_release.sh, do_x86_64_release.sh)
python3 -I tools/i18n.py extract           # after changing translatable strings: rewrite locales/strings*.json
python3 -I tools/i18n.py check             # language files: unused strings, lost {placeholders}
```

pugwash flags: `--quiet --no-check --debug --no-colour --force-colour --no-log --offline --no-harbour`.

To test on a device: `./do_release.sh test`, copy `dist/PortMaster.zip` over (stream it over ssh: `scp` has truncated files on some devices), then on the device run `./PortMaster/harbourmaster --no-check install ./PortMaster.zip` (the `./` prefix makes it install a local file). `harbourmaster install` also takes a URL: `<url>/X.zip.md5` fetches the md5 file and then `X.zip`, and `<url>/X.zip?md5=<hex>` checks the download against that md5 (the `md5` parameter isn't sent to the server). Given together, `<url>/X.zip.md5?md5=<hex>` downloads `X.zip` straight away and checks it against the link's md5, without fetching the md5 file; older PortMasters fetch the md5 file and then `X.zip`, so DeviceHub sends this form to every version (`raw_download` in `source/__init__.py`).

## Local-dev mode (HM_TESTING)

`harbourmaster/config.py` works out the tools/ports/scripts directories at import time by calling `detect_paths()`, which probes CFW-specific paths. If the cwd (or its parent, after a `chdir` up) contains `.git`, it sets `HM_TESTING=True`. In that mode the tools dir is the repo root, ports install into `./ports/`, the window is not fullscreen, and update checks are skipped. The `HM_TOOLS_DIR` / `HM_PORTS_DIR` / `HM_SCRIPTS_DIR` env vars override the detected directories. `detect_paths(root=...)` can be pointed at a fake filesystem, which is how `tests/test_config.py` covers each CFW.

The scripts skip extracting `pylibs.zip` when run from a git checkout. On a device, a release ships `pylibs.zip`, which the scripts extract over `pylibs/` and `exlibs/` on first launch. This replaces the old directories completely, so renamed modules never leave stale copies behind.

Device info comes from `harbourmaster.hardware.HardwareDetector`, which reads the env file written by the `device_info.txt` shell script, or uses the process environment directly if `DEVICE_NAME` / `DEVICE_CPU` / `CFW_NAME` are set. Set those env vars to emulate another device; the tests rely on this too. The result is memoised in `hardware._CACHED_DICT`.

The startup warning goes by that firmware name (`device_info()['name']`, CFW_NAME in lower case, its first word): `pugwash/scenes/startup.py` lists the firmware with full support (`FULL_SUPPORT`: no warning) and partial support (`PARTIAL_SUPPORT`: told once, `warnings_seen` in config.json); anything else is unsupported. Unsupported firmware and less than 1GB of RAM (on any firmware) come back every 5-13 days (`warning_time`). A development checkout (`HM_TESTING`) skips the firmware check.

## Tests

`tests/` (pytest, not shipped). `tests/conftest.py` sets the `HM_*_DIR` and device env vars **before** importing `harbourmaster`, because `config.py` resolves directories at import time. It also blocks `requests`, so no test touches the network; patch `harbourmaster.util.net` to fake downloads (all network calls in `harbourmaster.source` go through it). Key fixtures:
- `make_hm` / `hm`: an offline `HarbourMaster` in tmp dirs.
- `online_hm`: the PortMaster source loaded from `tests/data/ports.json`, with downloads served from generated zips.
- `RecordingCallback`: captures messages and message boxes.
- `pugwash`: the GUI modules (`PortMasterGUI`, scenes) for in-process GUI tests.
- `start_fifo_gui`: runs a `pugwash` script in `fifo_control` mode and drives it the way `PortMasterDialog.txt` does.
- `gui`: one headless `PortMasterGUI` for the whole session. SDL keeps class-level state (the default renderer), so a GUI can't be quit and made again in the same process.
- `log_errors`: loguru ERROR messages logged during a test (pytest's `caplog` doesn't see loguru).
- `port_files_with` / `write_raw_zip`: build broken or unusual port zips.

Installing is covered in `test_install.py` (bad data, layouts, rollback, runtimes, URLs, themes, artwork), `test_fifo_install.py` (fifo_control installs must always answer `OKAY`/`FAIL`, never stay on `WAIT`) and `test_gui_commands.py`.

A port installed from a source gets its metadata (title, description, genres, porters ...) from the source's `ports.json`, over the zip's own `port.json`, which can be older: PortMaster-New updates metadata without rebuilding a port (its PR #2703). What the zip decides (`runtime`, `arch`, `reqs`, `image`: `info.PORT_INFO_BUILD_ATTRS`) stays; local files and URLs keep their `port.json` (`info.port_info_metadata_update`).

Port info comes from hand-written files, so `info.port_info_load` (port.json and ports.json entries) and `hm_info.clean_ports_info` (ports_info) hand back the types everything else expects, dropping what they can't use. `tests/test_fuzz_port_json.py` fuzzes them through startup, sources, zip installs, ports_info.json/script signatures, the CLI and the GUI screens: nothing may raise, and no delete or write may leave the test's tmp dir. A short fixed-seed run is part of the suite; `PM_FUZZ_N=20000 PM_FUZZ_SEED=<n>` runs a long one.

Guard tests for restructuring:
- `test_release_layout.py` runs both scripts from a `pylibs.zip` layout with no `.git`, which is the on-device bootstrap path.
- `test_api_snapshot.py` checks that every public name in `tests/data/api_snapshot.json` is still reachable. Update its `AREAS` table when code moves.
- `test_i18n.py` checks that the translatable strings in the code match `locales/strings.json` (`tools/i18n.py extract` updates it).
- `test_theme_docs.py` checks `THEME.md`, the theme reference, names every region key, screen, tag and `#` section the theme editor's schema reads from the code, and that its pictures (`docs/theme/`, made by `tools/theme_docs.py` from theme server renders; it needs Pillow) are there. A new theme key fails it until it's documented. The step-by-step guide, CREATING_A_THEME.md, is in PortMaster-Themes.

**PortMaster Test Suite** (`tools/test_suite/`, built by `./do_release.sh testsuite` into `dist/pmtest.zip`): a port testers drop into `autoinstall/`. It installs the test build it carries, then runs, on the device:
- the pytest suite (from its own copy of `tests/`, `tools/` and the code, with pytest 7.4 in `pmtest/site/`)
- the GUI tests, on the real screen when SDL has no dummy driver
- an online install/uninstall with harbourmaster as the plain platform (CFW hooks such as muOS's catalogue write outside the ports folder)
- button and portmsg checks

It shows the results with pugwash's fifo dialogs (`pmtest/fifo.py`) and writes `pmtest/reports/<CFW>-<device>-<date>.zip`, scrubbed of MAC/private IP addresses, serials, Wi-Fi names and the hostname (`suite.scrub`). The tester's own `pugwash.txt`/`harbourmaster.txt`/`log.txt` are set aside in `pmtest/saved-logs/` for the run and put back afterwards (or by the next run after a crash), so a report only holds the run's logs. pugwash and the GUI tests run in the environment the installed launcher gives the GUI (`pm_launch.txt` with `PM_LAUNCH_ENV_ONLY=Y`). The build lists `tree/` and `site/` in `pmtest/files.txt`, and the suite removes anything else there when it starts (`suite.prune_stale`): installing over an older suite keeps its files. The build also writes `dist/pmtest.zip.md5`, for `harbourmaster install <url>/pmtest.zip.md5`. `python3 -I tools/test_suite/matrix.py <folder of reports> --out DIR` turns collected reports into `matrix.json` and a self-contained `matrix.html` coverage page, starting with a device × CFW release heat map. `tools/test_suite/devices.py` names the hardware behind each CFW's device string (`DEVICES`, `FAMILIES`) and reads a vendored copy of PortMaster-Info's `device_info.json` (`--refresh` updates it) for supported-but-untested cells; a report it can't place is printed and listed under Other; it and `receive.py` must keep running on Python 3.7 with only the standard library. A build made with `PM_PMTEST_UPLOAD=http://<host>:8770/` carries `pmtest/upload.txt` and, if the tester agrees on the start screen, POSTs each finished report there, where `python3 -I tools/test_suite/receive.py <folder>` saves it on the LAN. The public endpoint is the `pmtest-reports` Cloudflare Worker (its own repo, with `collect.py` to download reports); HTTPS uses PortMaster's certifi bundle. Builds without the variable send nothing. Tested in `tests/test_test_suite.py` and `tests/test_build.py`.

Running the suite on DeviceHub's devices (`devhub`): to test a release build rather than a local one, put that release's `PortMaster.zip` into `pmtest.zip` as `pmtest/PortMaster.zip` (the suite reads the version from the zip). Stop the front end, then start `PortMaster Test Suite.sh` from the ports folder with `nohup ... < /dev/null &` (AmberELEC has no `setsid`). On Knulli/TrimUI, pugwash opens only the built-in controller, so DeviceHub's virtual pad does nothing there; its virtual keyboard works everywhere (pugwash: `z` = A, `x` = B, through `/api/devices/<dev>/input/event`). Every dialog waits for a press: A on the start screen, B (Skip) on the button test, which only means something with real hands, and A on the summary. pugwash in `fifo_control` ignores SIGTERM, so a stuck one needs `kill -9`. When you check for `suite.py` over ssh, use `grep "[s]uite"`: `pgrep -f suite.py` matches its own shell.

**Theme preview server** (`PortMaster/pylibs/theme_server/`, run from a checkout with `tools/theme_server/serve.py`; documented in `THEME.md`):
- `serve.py` serves a page showing every screen rendered with a theme, at any resolution, color scheme and language, and exports PNGs with `--export`.
- Each render process, `worker.py`, is a headless pugwash for one screen size (SDL allows one GUI per process, and the size is fixed at start). Its `load` command switches the theme, color scheme and language in place with `reload_language()`/`reload_theme()`, about a second; `serve.py` sends it whenever a render needs another theme version (a saved file), scheme or language (or saved translations). `tests/test_theme_server.py` checks a switched renderer draws the same as a new one.
  - Renderers are forked from a zygote (`worker.py --zygote`), which imports pugwash once: `serve.py` sends it a request with the renderer's end of a socket pair attached (`SCM_RIGHTS`), and the renderer talks on that socket. Each renderer's HarbourMaster has its own tools folder (`Renderer(tools_dir=...)`), the zygote's holds the theme links. Without a zygote (it failed to start) each renderer is a `worker.py` of its own. No threads in the zygote: it forks.
  - It pretends to be a device: the `device_info.txt` screen rules, and `PM_PRETEND_RESOLUTION`, which pugwash honours in `HM_TESTING` mode or headless.
  - The page's Layout choice (a theme's `#layouts`) and `--layouts all` (a `<layout>` folder in the export) force the renderer's layout (`PortMasterGUI(force_layout=...)`); without them it's the theme's default. Renders, renderers' `load` and the zygote's spawn carry it next to the scheme.
  - It draws with no window (`PM_HEADLESS=Y`): SDL's software renderer on a surface, with no video or controller subsystem. So it needs no dummy video driver, and it runs on a device next to the GUI that owns the screen (muOS's SDL has only `mali`).
  - It takes the ports from a PortMaster config folder (`--ports-config`): the cache's (`~/.cache/portmaster-theme-server`, filled by `worker.py --prepare-cache`) or, on a device, PortMaster's own. It copies the files and links the screenshot folders, so that folder is never changed.
  - `serve.py` unpacks the Chinese/Japanese/Korean fonts (`NotoSans.tar.xz`) at start, as the `PortMaster/pugwash` script does: the workers don't run that script.
- `shots.py` holds the screen catalogue: one builder per screen, pushing scenes with real port data.
  - The screenshot's frame is drawn under `DrawnRecorder`, which notes what each region drew where (text with the scale it was drawn at, images, list pointers); renders report it as each region's `drawn`. `layout.py` turns that into problems (two regions' content overlapping, content off screen or outside its region, scaled text as a warning), and `serve.py --export OUT --check` runs it. `test_default_theme_layout` checks the default theme at `LAYOUT_SIZES`, so a layout change that clips at some screen size fails.
  - It records which translatable strings each render looked up, for the editor.
- **Translate view:** a translation editor. `/api/strings` lists a language's strings, and `/api/translate` saves one into the language files, in `strings.json` order. It only accepts requests from the page itself: they need the `X-Theme-Server` header.
  - Renderers are keyed by the theme and the language files together, so a saved translation re-renders.
- `translations.py` is the language-file code (`tools/i18n.py` runs its `extract`/`check`).
- **Edit view:** a `theme.json` editor (CodeMirror 5, vendored as `static/codemirror/` with its MIT `LICENSE`, served from a fixed list, `STATIC_FILES`). The page code is `static/editor.js`.
  - `editor.py` (`ThemeEditor`) reads and saves `theme.json` (`/api/theme_file`; the old file becomes `theme.json.bak`, and a stale version is refused with 409). It also makes drafts (`/api/theme_draft`: the unsaved text in a copy of the theme made of links, `<theme>~draft` in `Themes.drafts`, rendered like any theme but never listed) and copies themes into `--themes` (`/api/theme_copy`). The built-in default theme is never writable.
  - `schema.py` (`/api/schema`) reads what the suggestions and checks need from pugwash's code with `ast`/regexes, never importing it: region keys and types from `Region`'s `_verify_*` calls, sections from the default theme and `load_regions`, `{tags}` from `set_data`, and capabilities from the themes.
  - Tested in `tests/test_theme_editor.py` and `test_theme_server_http.py`.
- **On a device:** Options → Theme Editor (`pugwash/scenes/theme_server.py`) runs `python3 -m theme_server.serve --managed` on a port from the dynamic range (49152-65535, where no CFW service listens): random the first time, then kept in config.json as `theme_server_port` so the address stays the same; if it's taken, the next free one or any (`--try-ports`, `--any-port`), which is kept instead, with as many workers as `MemAvailable` allows. The screen shows the address as text and as a QR code (`"image": "qr:{theme_server.url}"`, the default theme's `theme_server` section, or a plain fallback). `--managed` reports `{"ok": true, "port": N}` on stdout and stops when stdin closes, so B, or pugwash dying, stops it. Its log is `PortMaster/theme_server.txt`.
- Tested in `tests/test_theme_server.py`.

Known bugs are pinned as `xfail(strict=True)`, so a test fails once its bug is fixed and the marker should then be removed. pugwash's `main()` is wrapped in `logger.catch`, so it exits 0 even after a crash; check its output for tracebacks rather than relying on the exit code.

## Architecture

**Import setup**: the scripts prepend `pylibs/` and `exlibs/` to `sys.path`. `exlibs/` holds vendored third-party packages (loguru, requests, urllib3, certifi, `sdl2`, `png`, `qrcode`, ...), and `pylibs/` holds the project packages. A theme `image` of `qr:<text>` is a QR code (`sdl/images.py`, `tests/test_qr.py`). X on the port info screen opens `scenes/port_links.py`: the port's website page and its `port.json` stores (`app_ports.port_links()`, which tidies the hand-typed store names), each as a QR code (`tests/test_port_links.py`). Themes made before it, or before the theme editor, get those sections made from their `themes_list` at load time (`theme.section_from_themes_list()`), so custom themes on devices keep their look. Don't edit vendored code unless that's the point of the change. There are no star imports and no injected builtins: import names explicitly.

**`harbourmaster` library** (`pylibs/harbourmaster/`):
- `harbour.py`: `HarbourMaster`, the engine both the GUI and CLI drive. It holds `__init__`, config, sources and GCD modes. Its other methods live in mixins grouped by job:
  - `hm_info.py`: PortMaster-Info files (`porters.json`, `port_stats.json`, `port_trends.json`), each fetched from raw.githubusercontent.com every 6 hours (`INFO_CHECK_INTERVAL`) with its ETag (`net.fetch_data_if_changed`, kept in config.json's `info-validators`), so an unchanged file is a 304. Not the GitHub API: 60 requests an hour per IP, and a 304 still counts. A file that fails keeps its old copy; only when all fail does the session go offline. `ports_info` (scripts and port.json data for ports from before port.json files) is bundled as `ports_info_data.py`, imported only when a script or port.json needs it.
  - `hm_ports.py`: scanning, filtering and listing ports
  - `hm_featured.py`: featured ports and the Discover screen. PortMaster-Info's `tools/port_trends.py` writes `port_trends.json` (each port's 7/30-day downloads, total, trending and new scores, and the `shelves`), read by `hm_info.port_trends()`; it's also behind the Trending / Downloads This Month sorts. `discover_shelves(mode)` ranks each shelf's ports this device can run (built-in shelves without fresh charts). Themes with a `discover` section (the default theme, Hi Viz) get `scenes/discover.py` on the main menu; others keep the Featured Ports screens, which `featured_ports()` fills from the same shelves (genres in a Genres menu, each list's top screenshot as its picture). PortMaster-Info's hand-made `featured_ports.json` and its banners are no longer fetched (`load_info` deletes old copies); only older PortMasters read them (`tests/test_hm_featured.py`).
  - `hm_install.py`: install / uninstall
  - `hm_runtimes.py`
- `source/`: where ports come from. `PortMasterV3` (`source/portmaster.py`) is the only source API, registered in `HM_SOURCE_APIS`. It reads a `ports.json` release asset (only downloaded when it changed: the last download's ETag / Last-Modified go back, kept as `validators` in the source file, and GitHub answers 304; `net.fetch_json_if_changed`) and keeps port screenshots up to date, incrementally from `images.NNN.zip` where possible and otherwise from `images.zip`. Each `*.source.json` in the config dir is one source, holding the url, `last_checked` and `validators`; its ports are cached next to it in `*.cache.json` (source version 3), written (indented, for reading) only when a new ports.json is downloaded, so a 304 rewrites a few hundred bytes, not 4 MB. A version 2 source file (ports inside it) is moved over at start without a download; older PortMasters see version 3 and download again; `load_sources` upgrades old official V1/V2 source files to V3. `raw_download` (`source/__init__.py`) installs from a plain URL, and is also how themes install. `BaseSource` (`source/base.py`) holds the shared caching and update-frequency logic, which `pugwash.theme.ThemeDownloader` also uses for the theme list. The theme list is the latest PortMaster-Themes release's `themes.json` (`ThemeDownloader.RELEASE_URL`, with its ETag), not the GitHub API; the theme zips' urls are next to it. PortMaster's own update check (`pugwash/update.py`) fetches `version.json` with its ETag too, keeping the last copy in config.json's `update_cache`.
- `platform/`: per-CFW hooks, one module per CFW family. These are `PlatformBase` subclasses registered in `HM_PLATFORMS` (in `platform/__init__.py`), keyed by lowercase CFW name, and they handle gamelist.xml updates, moving scripts, ES refresh and similar. A new CFW needs:
  - a module here
  - an entry in `HM_PLATFORMS`
  - a `mod_<CFW>.txt`
  - possibly changes in `control.txt` and `config.detect_paths()`
- `util/`:
  - `callback.py`: the `Callback` progress interface, `CancelEvent`
  - `net.py`: fetch and download
  - `proxy.py`: `setup_proxy()`, called by both `main()`s after sudo, adds EmulationStation's HTTP proxy (es_settings.cfg, ArkOS4Clone's Wi-Fi settings) to the environment for requests, unless a proxy is set already
  - `text.py`, `files.py`, `data.py`

  Every name is re-exported from `harbourmaster.util`.
- Also: `hardware.py` (device capabilities, used by `match_requirements`), `info.py` (port.json loading: `port_info_load`/`port_info_merge`), `captain.py` (port zip validation), `config.py`, `console.py` (`cprint`) and `cli.py` (the CLI).

**`pugwash` GUI package** (`pylibs/pugwash/`):
- `__init__.py`: `PYLIB_PATH` and the version info. The `PortMaster/pugwash` script owns the version block and passes it in through `set_version_info()` **before** importing anything else from `pugwash`.
- `main.py`: `main()`, argument parsing and logging.
- `lang.py`: language setup (runs on import); `lang.DEFAULT_LANG`/`lang.CURRENT_LANG`.
- `update.py`: the PortMaster self-update check.
- `util.py`: small helpers.
- `app.py`: `PortMasterGUI`, covering init, the main loop, drawing and the scene stack. It subclasses the mixins in `app_callbacks.py` (the thread-aware `harbourmaster.Callback` implementation and `run_task`), `app_commands.py` (install/uninstall/update front ends), `app_fifo.py` (fifo_control) and `app_ports.py` (port info/size for templates), plus `sdl.GUI` and `harbourmaster.Callback`.
- `scenes/`: screens as `BaseScene` subclasses, one module per screen or group of screens. `scenes/base.py` imports no other scene, which keeps the modules free of import cycles.
- `theme.py`: theme loading. Themes are JSON describing per-scene elements; `pylibs/default_theme/theme.json` is the built-in one, PortMaster New (the portmaster.games look; the theme before it is PortMaster Classic in the PortMaster-Themes repo). A theme's `#styles` are named sets of region keys that a region, element or `#base` starts from with `"style"` (`theme.theme_styled()`). Its `#layouts` (the default theme: List and Grid) are chosen in Options › Select Layout (`ThemeLayoutScene`, config `theme-layout`); the chosen one is the capability `layout_<name>` (`theme.LAYOUT_CAPABILITIES`), which only the theme engine sees, like `font_scale_auto`. Its own files (Roboto, images) are only found while it's the current theme, so `scenes/base.py` `plain_font()` names its font by full path for other themes' fallback screens. See `THEME.md` for the element/scene spec, inheritance order and text-template tags.
  - Choosing a theme, color scheme or language applies at once: `PortMasterGUI.reload_theme(then=...)` drops what the old theme loaded (images, fonts and text textures, sounds, animations, pallet, element rects, its resource path), loads the configured theme again and rebuilds the screens from the main menu up. `reload_language()` also swaps `lang.CURRENT_LANG`, the translations and the language capability (the theme's `font[ja_JP]` & co). Anything a theme loads into the GUI has to be undone there; `tests/test_reload.py` checks a screen is pixel-identical after switching away and back.
- `tasks.py`: threading helpers (dispatcher, `Task`, `DirectoryScanner`, `FifoReader`, `FrameStats`). It doesn't import SDL.
- `sdl/`: the low-level SDL2 widget and rendering layer. It's pySDL2gui (port_gui), split by class group; `Region` in `sdl/region.py` is the themeable widget.

**FIFO control**: `pugwash fifo_control` and `harbourmaster fifo_control` let shell scripts (e.g. `PortMasterDialog.txt`, used by `PortMaster.sh` for autoinstall) drive dialogs, progress, installs and runtime checks through a named pipe. See `pugwash/app_fifo.py`; a `tasks.FifoReader` thread reads the pipe. Autoinstall is the fifo command `autoinstall <dir>...` (`pugwash/autoinstall.py`). It installs PortMaster.zip, then runtimes, squashfs and ports, then shows a summary page (a `selection_list_description` scene) and answers `OKAY`, `FAIL` or `NONE`.

## Threading model (GUI)

- **Main thread only:** SDL calls, scenes, `push_scene`/`pop_scene` and `set_data`. Worker threads hand work to the main thread through `gui.dispatcher` (`tasks.MainThreadDispatcher`): `post()` for fire-and-forget, `call()` when they need the result. `do_update()` drains it every frame.
- **Slow work goes through `gui.run_task(fn, ...)`.** It runs `fn` on a worker while the main loop keeps rendering, then returns the result or re-raises in the caller, so scene code stays synchronous. All HarbourMaster work (install, uninstall, update, runtime checks, startup) goes through it.
  - Only one task runs at a time, because HarbourMaster isn't thread-safe.
  - `run_task` called from the worker just runs inline.
  - Calling it on the main thread while a task is running raises an error.
- **`PortMasterGUI` is `hm.callback`, and its callbacks are thread-aware:**
  - `message`, `progress`, `messages_begin` and `messages_end` are forwarded from the worker. Progress is coalesced to one update per frame.
  - `message_box` blocks the worker until the user answers.
  - Cancel (`do_cancel`) sets a flag on the task. The worker raises `CancelEvent` at its next `progress`/`message`, and only if `gui.cancellable` is true.
- **While a task runs:** only the `messages`/`message_box` layers get input, and lower layers receive their `update_data` after the task. New scene code mustn't read `gui.hm` from the draw path.
- **Other background threads:**
  - `tasks.DirectoryScanner` works out installed port sizes.
  - `ImageManager.enable_async` (`sdl/images.py`) decodes port screenshots (absolute paths) and returns a `PendingImage` until the main thread uploads the texture. Theme images load synchronously.
  - Theme images (found by name: `#resources`, a region's `image`/`pointer`, animation frames) stay loaded until the theme reloads. Data images (absolute paths, `qr:`) live in a cache of the `max_images` most recent; one a region still holds after it's dropped loads itself again on its next draw (`Image.alive()`, `tests/test_image_cache.py`).
- **`quit()` order:** it destroys textures, the renderer and the window before `sdl2.ext.quit()`. Garbage collection after `SDL_Quit` segfaults on muOS/Mali.
- **Profiling:** `PM_PERF=1` logs fps and every gap between frames over 50 ms to `pugwash.txt` (`tasks.FrameStats`). Run it on a real device to measure lag.

## Where did it go (Stage 3 restructure)

Use this table to port upstream patches made against the old layout:

| Old | New |
|---|---|
| `PortMaster/pugwash`: `PortMasterGUI` | `pugwash/app.py` and the `app_callbacks.py` / `app_commands.py` / `app_fifo.py` / `app_ports.py` mixins |
| `PortMaster/pugwash`: `main`, languages, `portmaster_check_update`, helpers | `pugwash/main.py`, `lang.py`, `update.py`, `util.py` |
| `PortMaster/harbourmaster` (commands, `ConsoleCallback`, `main`) | `harbourmaster/cli.py` |
| `pylibs/pugscene.py` | `pugwash/scenes/<screen>.py` (`TempMenuScene` is in `startup.py`) |
| `pylibs/pugtheme.py`, `pylibs/pugtask.py` | `pugwash/theme.py`, `pugwash/tasks.py` |
| `pylibs/pySDL2gui.py` | `pugwash/sdl/<group>.py` |
| `pylibs/utility.py` | `harbourmaster/console.py` |
| `harbourmaster/harbour.py` | `harbour.py` plus the `hm_*.py` mixins |
| `harbourmaster/source.py`, `platform.py`, `util.py` | the `source/`, `platform/`, `util/` packages |
| `PortMasterV1`/`V2`, `GitHubRepoV1`, `GitHubRawReleaseV1` | removed. Only `PortMasterV3` remains; `ThemeDownloader` subclasses `BaseSource` directly |
| builtins `PYLIB_PATH`, `PORTMASTER_DEBUG`, `DEFAULT_LANG`, `CURRENT_LANG` | `pugwash.PYLIB_PATH`, `harbourmaster.config.HM_DEBUG`, `pugwash.lang.*` |

## Versioning and releases

The version lives in the `## -- BEGIN PORTMASTER INFO --` block at the top of the `PortMaster/pugwash` script (and the `HARBOURMASTER INFO` block in `harbourmaster/__init__.py`). `tools/pm_release.py` rewrites that block. `do_release.sh` builds from a copy of the sources in a temp dir (from a checkout: the files `git ls-files` lists, tracked and new-but-not-ignored), stamps the copy, and writes everything to `dist/`; the checkout's pugwash keeps its placeholder. Release versions are `YYYY.MM.DD-HHMM` (UTC), test builds `YYYY-MM-DD_XX69`. Releases are built by the one manually triggered `.github/workflows/release.yaml` (pick alpha/beta/stable); its CFW bundles are always made from the latest stable. `do_beta.sh` / `do_stable.sh` stamp the version in the checkout and commit. `tests/test_build.py` runs the real build; `tests/test_installer.py` runs `tools/installer.sh` (Install.PortMaster.sh, a factory reset that `Restore.PortMaster.zip` relies on, used on ArkOS, ROCKNIX, AmberELEC and older Batocera/knulli) against fake filesystems and checks its detection matches `config.detect_paths()`. On muOS it refuses and changes nothing: muOS has its own restore and `muos.portmaster.zip`, and on releases using exfat-fuse (Banana, Jacaranda) deleting a running script crashes the SD card driver.

## Translations

Wrap user-facing strings in `_()` from `harbourmaster.i18n`. Translations live in `PortMaster/pylibs/locales` as plain JSON, two files per language: `<lang>.json` for the code's strings and `<lang>.themes.json` for themes' `"text"` values (`{"English": "translation"}`; a missing string shows in English).
- `strings.json` and `strings.themes.json` list every English string and where it's used.
- `tools/i18n.py extract` rewrites both lists from the code and the themes. Pass `--themes DIR` to rescan other themes too; themes it doesn't scan keep their strings.
- `tests/test_i18n.py` fails when the code's strings and `strings.json` differ, so run `extract` after changing strings on purpose.
- A theme can carry its own translations in a `#translations` section of `theme.json` (`{lang: {text: translation}}`), which win over PortMaster's.
- `pugwash.lang` picks the language on import and loads it with `harbourmaster.i18n.load_language`.
- There's no gettext, `.po`/`.mo` or Crowdin any more: translators edit the language files, for example with the theme server's translation editor.

## Style

Follow `.flake8`: long lines are fine, `##` comments are the house style, and aligned `=` is allowed. Use explicit imports, not star imports.
