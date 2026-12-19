# SPDX-License-Identifier: MIT
#
# The GUI's other screens a button at a time: startup (disclaimer, unsupported
# firmware warnings), port info, the runtime manager, themes and colour schemes.

import json

import pytest
import sdl2

import harbourmaster

from test_gui_scenes import choose, press, push, select, top


pytestmark = pytest.mark.sdl


@pytest.fixture
def screen_gui(gui, online_hm, monkeypatch):
    from pugwash import scenes

    saved_scenes = list(gui.scenes)
    gui.hm = online_hm
    gui.boxes = []
    gui.answer = True
    gui.cancelled = []
    gui.scenes_mod = scenes

    def message_box(text, *args, **kwargs):
        gui.boxes.append(text)
        return gui.answer

    monkeypatch.setattr(gui, "message_box", message_box)
    monkeypatch.setattr(gui, "do_cancel", lambda: gui.cancelled.append(True))

    yield gui

    gui.scenes = saved_scenes
    gui.events.running = True
    gui.hm = None


def bar(scene):
    return [item[1] if isinstance(item, tuple) else item for item in scene.tags['button_bar'].bar]


################################################################################
## Startup warnings
def warnings_for(name, ram=4096, check_firmware=True):
    from pugwash.scenes.startup import get_startup_warnings
    return [keyword for keyword, reason, suggestion in
            get_startup_warnings({'name': name, 'ram': ram}, check_firmware=check_firmware)]


@pytest.mark.parametrize("name, level", [
    ("rocknix", 'full'), ("muos", 'full'), ("knulli", 'full'), ("amberelec", 'full'), ("darkos", 'full'),
    ("archr", 'full'), ("ArchR", 'full'),
    ("arkos", 'partial'), ("arkos wummle", 'partial'), ("ArkOS AeUX", 'partial'), ("spruce", 'partial'),
    ("unofficialos", 'partial'), ("jelos", 'partial'), ("darkosre", 'partial'), ("retrodeck", 'partial'),
    ## Everything else: firmware PortMaster doesn't know, or one it knows doesn't work well.
    ("batocera.linux", 'unknown'), ("trimui", 'unknown'), ("crossmix-os", 'unknown'), ("unknown", 'unknown'),
    ("", 'unknown'), (None, 'unknown'),
    ])
def test_support_level(pugwash, name, level):
    from pugwash.scenes.startup import support_level
    assert support_level(name) == level


@pytest.mark.parametrize("name, expected", [("muos", []), ("spruce", ["partial"]), ("crossmix-os", ["unknown"])])
def test_firmware_warnings(pugwash, name, expected):
    assert warnings_for(name) == expected


def test_partial_names_the_firmware(pugwash):
    from pugwash.scenes.startup import get_startup_warnings
    (keyword, reason, suggestion), = get_startup_warnings({'name': "arkos wummle", 'ram': 4096})
    assert reason == "ArkOS has partial PortMaster support."


def test_low_ram_warning_on_any_firmware(pugwash):
    assert warnings_for("muos", ram=512) == ["lowram"]
    assert warnings_for("spruce", ram=512) == ["partial", "lowram"]
    assert warnings_for("unknown", ram=512) == ["unknown", "lowram"]
    assert warnings_for("muos", ram=1024) == []


def test_development_checkout_skips_the_firmware(pugwash):
    ## A checkout's firmware is "unknown": only the RAM is checked.
    assert warnings_for("unknown", check_firmware=False) == []
    assert warnings_for("unknown", ram=512, check_firmware=False) == ["lowram"]


PARTIAL = ('partial', "Partial.", "Switch.")
UNKNOWN = ('unknown', "Unknown.", "Switch.")
LOWRAM = ('lowram', "Low RAM.", None)


@pytest.mark.parametrize("cfg, warnings, expected", [
    ## Nothing seen yet: all of them.
    ({}, [PARTIAL, LOWRAM], [PARTIAL, LOWRAM]),
    ## Partial support is told once, ever...
    ({'warnings_seen': ['partial']}, [PARTIAL], []),
    ## ...low RAM and unknown firmware every few days.
    ({'warnings_seen': ['partial'], 'warning_time': "2026-12-01"}, [PARTIAL, LOWRAM], [LOWRAM]),
    ({'warnings_seen': ['partial'], 'warning_time': "2026-12-09"}, [PARTIAL, LOWRAM], []),
    ({'warning_time': "2026-12-09"}, [PARTIAL, LOWRAM], [PARTIAL]),
    ({'warning_time': "2026-12-01"}, [UNKNOWN], [UNKNOWN]),
    ({'warning_time': "2026-12-02"}, [UNKNOWN], []),
    ])
def test_due_warnings(pugwash, cfg, warnings, expected):
    from pugwash.scenes.startup import due_warnings
    assert due_warnings(warnings, cfg, today="2026-12-02") == expected


def test_warnings_seen(pugwash):
    from pugwash.scenes.startup import warnings_seen

    cfg = {}
    warnings_seen(cfg, [PARTIAL])
    ## Only once-only warnings were shown: no next time to wait for.
    assert cfg == {'warnings_seen': ['partial']}

    warnings_seen(cfg, [PARTIAL, LOWRAM])
    assert cfg['warnings_seen'] == ['partial'] and cfg['warning_time'] > "2000"


def test_next_warning_time(pugwash):
    import datetime
    from pugwash.scenes.startup import get_next_warning_time

    ## Today before and after: at midnight the date changes in between.
    before = datetime.date.today()
    warning = datetime.date.fromisoformat(get_next_warning_time())
    after = datetime.date.today()
    assert {(warning - before).days, (warning - after).days} & {5, 7, 11, 13}


@pytest.fixture
def waited(screen_gui, monkeypatch):
    """The disclaimer and warning timers have run out."""
    monkeypatch.setattr(screen_gui.timers, "since", lambda name: 60_000)
    return screen_gui


def root_scene(gui):
    return gui.scenes[0][1][-1]


@pytest.mark.parametrize("cfg, warnings, expected", [
    ({}, [], "DisclaimerScene"),
    ({'disclaimer': True}, [], "MainMenuScene"),
    ({'disclaimer': True}, [('lowram', "Low RAM", None)], "StartupWarningScene"),
    ({'disclaimer': True, 'warning_time': "2999-01-01"}, [('lowram', "Low RAM", None)], "MainMenuScene"),
    ({'disclaimer': True, 'warning_time': "2000-01-01"}, [('lowram', "Low RAM", None)], "StartupWarningScene"),
    ({'disclaimer': True, 'warning_time': "2999-01-01"}, [('partial', "Partial", None)], "StartupWarningScene"),
    ({'disclaimer': True, 'warnings_seen': ['partial']}, [('partial', "Partial", None)], "MainMenuScene"),
    ])
def test_temp_menu_routes(screen_gui, monkeypatch, cfg, warnings, expected):
    from pugwash.scenes import startup
    monkeypatch.setattr(startup, "get_startup_warnings", lambda info, check_firmware=True: warnings)
    for key in ('disclaimer', 'warning_time', 'warnings_seen'):
        screen_gui.hm.cfg_data.pop(key, None)
    screen_gui.hm.cfg_data.update(cfg)

    screen_gui.scenes = [('root', [startup.TempMenuScene(screen_gui)])]
    screen_gui.do_loop(no_delay=True)

    assert type(root_scene(screen_gui)).__name__ == expected


@pytest.mark.parametrize("warnings, expected", [([], "MainMenuScene"), ([('lowram', "Low RAM", None)], "StartupWarningScene")])
def test_disclaimer_accept(waited, monkeypatch, warnings, expected):
    from pugwash.scenes import startup
    monkeypatch.setattr(startup, "get_startup_warnings", lambda info, check_firmware=True: warnings)
    waited.scenes = [('root', [startup.DisclaimerScene(waited)])]
    root_scene(waited).do_draw()

    assert "Accept" in bar(root_scene(waited))

    press(waited, monkeypatch, 'A')
    assert waited.hm.cfg_data['disclaimer'] is True
    assert type(root_scene(waited)).__name__ == expected


def test_disclaimer_must_wait(screen_gui, monkeypatch):
    from pugwash.scenes import startup
    monkeypatch.setattr(screen_gui.timers, "since", lambda name: 3_000)
    screen_gui.scenes = [('root', [startup.DisclaimerScene(screen_gui)])]
    root_scene(screen_gui).do_draw()

    assert bar(root_scene(screen_gui)) == ["Wait 12 seconds"]

    press(screen_gui, monkeypatch, 'A')
    assert 'disclaimer' not in screen_gui.hm.cfg_data
    assert type(root_scene(screen_gui)).__name__ == "DisclaimerScene"


@pytest.mark.parametrize("answer", [True, False])
def test_disclaimer_quit(waited, monkeypatch, answer):
    from pugwash.scenes import startup
    waited.answer = answer
    waited.scenes = [('root', [startup.DisclaimerScene(waited)])]

    press(waited, monkeypatch, 'B')
    assert waited.cancelled == ([True] if answer else [])


def test_warning_screen(waited, monkeypatch):
    from pugwash.scenes import startup
    for key in ('warning_time', 'warnings_seen'):
        waited.hm.cfg_data.pop(key, None)
    warnings = [PARTIAL, LOWRAM, ('other', "Other.", "Switch.")]
    waited.scenes = [('root', [startup.StartupWarningScene(waited, warnings)])]
    root_scene(waited).do_draw()

    text = root_scene(waited).tags['disclaimer_text'].text
    ## Each reason, then each suggestion once.
    assert text == "Partial.\nLow RAM.\nOther.\nMany ports will not work.\n\nSwitch."
    assert "I Understand" in bar(root_scene(waited))

    press(waited, monkeypatch, 'A')
    assert waited.hm.cfg_data['warning_time'] > "2000"
    assert waited.hm.cfg_data['warnings_seen'] == ['partial']
    assert type(root_scene(waited)).__name__ == "MainMenuScene"


def test_partial_support_alone_says_some_ports(waited):
    from pugwash.scenes import startup
    waited.scenes = [('root', [startup.StartupWarningScene(waited, [PARTIAL])])]
    root_scene(waited).do_draw()

    assert root_scene(waited).tags['disclaimer_text'].text == "Partial.\nSome ports may not work.\n\nSwitch."


def test_warning_screen_waits(screen_gui, monkeypatch):
    from pugwash.scenes import startup
    monkeypatch.setattr(screen_gui.timers, "since", lambda name: 0)
    screen_gui.scenes = [('root', [startup.StartupWarningScene(screen_gui, [('lowram', "Low RAM.", None)])])]
    root_scene(screen_gui).do_draw()

    assert bar(root_scene(screen_gui)) == ["Wait 10 seconds"]
    press(screen_gui, monkeypatch, 'A')
    assert type(root_scene(screen_gui)).__name__ == "StartupWarningScene"


@pytest.mark.parametrize("answer", [True, False])
def test_warning_screen_quit(waited, monkeypatch, answer):
    from pugwash.scenes import startup
    waited.answer = answer
    waited.scenes = [('root', [startup.StartupWarningScene(waited, [('lowram', "Low RAM.", None)])])]

    press(waited, monkeypatch, 'B')
    assert waited.cancelled == ([True] if answer else [])


################################################################################
## Port info
@pytest.fixture
def info(screen_gui):
    scenes = screen_gui.scenes_mod
    list_scene = push(screen_gui, 'ports', scenes.PortsListScene(screen_gui, {'mode': 'install', 'name': None}))
    scene = push(screen_gui, 'port_info', scenes.PortInfoScene(screen_gui, "2048plus.zip", 'install', list_scene))
    scene.list_scene = list_scene
    return scene


def test_port_info_install(screen_gui, info, monkeypatch):
    assert screen_gui.get_data('port_info.title') == "2048 Plus"
    assert "Install" in bar(info) and "Uninstall" not in bar(info)

    installs = []
    monkeypatch.setattr(screen_gui, "do_install", lambda name: installs.append(name))
    press(screen_gui, monkeypatch, 'A')

    assert installs == ["2048plus.zip"]
    assert top(screen_gui) is info.list_scene


def test_port_info_installed(screen_gui, monkeypatch):
    assert screen_gui.hm.install_port("2048plus.zip") == 0
    screen_gui.hm.load_ports()
    scenes = screen_gui.scenes_mod
    list_scene = push(screen_gui, 'ports', scenes.PortsListScene(screen_gui, {'mode': 'uninstall', 'base_filters': ['installed']}))
    info = push(screen_gui, 'port_info', scenes.PortInfoScene(screen_gui, "2048plus.zip", 'uninstall', list_scene))

    assert "Reinstall" in bar(info) and "Uninstall" in bar(info)

    uninstalls = []
    monkeypatch.setattr(screen_gui, "do_uninstall", lambda name: uninstalls.append(name))

    screen_gui.answer = False
    press(screen_gui, monkeypatch, 'Y')
    assert uninstalls == []
    assert "uninstall 2048 Plus" in screen_gui.boxes[-1]

    screen_gui.answer = True
    press(screen_gui, monkeypatch, 'Y')
    assert uninstalls == ["2048plus.zip"]
    assert top(screen_gui) is list_scene


def test_port_info_y_when_not_installed(screen_gui, info, monkeypatch):
    press(screen_gui, monkeypatch, 'Y')
    assert screen_gui.boxes == []
    assert top(screen_gui) is info


def test_port_info_back(screen_gui, info, monkeypatch):
    press(screen_gui, monkeypatch, 'B')
    assert top(screen_gui) is info.list_scene


def test_port_info_next_and_previous(screen_gui, info, monkeypatch):
    ## The default theme has a popup: LEFT and RIGHT move between ports.
    buttons = info.config['buttons']
    next_button = [button for button, action in buttons.items() if action == 'next_port'][0]
    prev_button = [button for button, action in buttons.items() if action == 'prev_port'][0]

    info.list_scene.tags['ports_list'].list_select(2)
    info.list_scene.last_port = 2

    press(screen_gui, monkeypatch, next_button)
    assert info.port_name == "sprout.zip"
    assert screen_gui.get_data('port_info.title') == "-SPROUT-"

    press(screen_gui, monkeypatch, prev_button)
    assert info.port_name == "2048plus.zip"


@pytest.fixture
def popup_theme(screen_gui, monkeypatch):
    """A theme with the port info popup (the default theme has none)."""
    monkeypatch.setitem(screen_gui.theme_data, 'port_info_popup', dict(screen_gui.theme_data['port_info']))
    return screen_gui


def popup_info(gui, port_name):
    scenes = gui.scenes_mod
    list_scene = push(gui, 'ports', scenes.PortsListScene(gui, {'mode': 'install', 'name': None}))
    info = push(gui, 'port_info', scenes.PortInfoScene(gui, port_name, 'install', list_scene))
    info.list_scene = list_scene
    return info


def test_port_info_popup(popup_theme, monkeypatch):
    screen_gui = popup_theme
    info = popup_info(screen_gui, "2048plus.zip")
    assert "Show Info" in bar(info)
    assert info.config['buttons']['LEFT'] == 'prev_port'

    press(screen_gui, monkeypatch, 'UP')
    popup = top(screen_gui)
    assert isinstance(popup, screen_gui.scenes_mod.PortInfoPopup)
    assert info.popup_shown
    assert "Hide Info" in bar(popup)

    ## Only one at a time.
    info.do_update(type("Events", (), {"was_pressed": lambda self, b: b == 'UP', "any_pressed": lambda self: True,
                                  "was_released": lambda self, b: False, "buttons": {}})())
    assert top(screen_gui) is popup

    press(screen_gui, monkeypatch, 'DOWN')
    assert top(screen_gui) is info
    assert not info.popup_shown




def test_port_instructions_on_select(screen_gui, monkeypatch):
    ## Select on port info: the instructions and description, full screen; B or Select goes back.
    info = popup_info(screen_gui, "2048plus.zip")
    assert "Instructions" in bar(info)

    for back in ('B', 'SELECT'):
        press(screen_gui, monkeypatch, 'SELECT')
        scene = top(screen_gui)
        assert isinstance(scene, screen_gui.scenes_mod.PortInstructionsScene)
        region = scene.tags['port_instructions']
        assert region.scrollable and region.text == screen_gui.get_data("port_instructions.text")
        assert "Back" in bar(scene)
        press(screen_gui, monkeypatch, back)
        assert top(screen_gui) is info


def buttons(gui, monkeypatch, *frames):
    """One frame per entry, each the buttons held then: the real was_pressed/was_released."""
    events = gui.events
    for held in frames:
        def handle_events(held=held):
            events.last_buttons.update(events.buttons)
            events.buttons.update({key: key in held for key in events.buttons})
        monkeypatch.setattr(events, "handle_events", handle_events)
        gui.do_loop(no_delay=True)
    monkeypatch.undo()


def test_port_instructions_on_a_controllers_select(screen_gui, monkeypatch):
    ## A controller's Select is BACK, and opens it when let go, on its own: Select + Y is
    ## a screenshot, not the instructions.
    info = popup_info(screen_gui, "2048plus.zip")
    shots = []
    monkeypatch.setattr(screen_gui, "create_screenshot", lambda: shots.append(1))

    buttons(screen_gui, monkeypatch, {'BACK'}, {'BACK', 'Y'}, {'BACK'}, set())
    assert top(screen_gui) is info and shots == [1]

    buttons(screen_gui, monkeypatch, {'BACK'}, {'BACK'})
    assert top(screen_gui) is info
    buttons(screen_gui, monkeypatch, set())
    assert isinstance(top(screen_gui), screen_gui.scenes_mod.PortInstructionsScene)

    buttons(screen_gui, monkeypatch, {'BACK'}, set())
    assert top(screen_gui) is info


def test_port_instructions_text():
    from pugwash.scenes.port_instructions import instructions_text
    assert instructions_text({'attr': {'inst': "Copy the files.", 'desc': "A game."}}) == \
        "Instructions\nCopy the files.\n\nDescription\nA game."
    assert instructions_text({'attr': {'inst': "", 'desc': "A game."}}) == "Description\nA game."
    assert instructions_text({'attr': {'inst': " Ready to run. "}}) == "Instructions\nReady to run."
    assert instructions_text(None) == instructions_text({}) == ""


def test_port_instructions_made_from_the_message_window():
    ## A theme without the section: its messages window's text, top left and scrolling,
    ## without the download's bar, its panel and progress text.
    from pugwash.theme import section_from_message_window
    section = section_from_message_window({
        "background": {"area": [0, 0, 1.0, 1.0], "fill": [0, 0, 0]},
        "message_text": {"area": [0.1, 0.1, 0.9, 0.8], "text": "", "align": "bottomleft", "autoscroll": "slide"},
        "progress_text": {"area": [0.1, 0.8, 0.9, 0.85], "text": "{system.progress_text}"},
        "bar": {"tag": "progress_bar", "area": [0.1, 0.85, 0.9, 0.9]},
        ## The bar's panel (Doom, Zelda, FF VII...), and what's drawn on it.
        "progress_bar_back": {"area": [0.05, 0.83, 0.95, 0.9], "image": "panel.png"},
        "hearts": {"area": [0, 0, 1.0, 1.0], "image": "hearts.png", "parent": "progress_bar_back"},
        "button_bar": {"area": [0, 0.9, 1.0, 1.0], "bar": []},
        })
    assert list(section) == ["background", "message_text", "button_bar"]
    text = section["message_text"]
    assert text["tag"] == "port_instructions" and text["text"] == "{port_instructions.text}"
    assert text["scrollable"] and text["text-wrap"] and text["align"] == "topleft" and "autoscroll" not in text
    assert section_from_message_window({"background": {}}) is None


def test_scrollable_text_scrolls_a_line_a_press(gui, monkeypatch):
    from pugwash import sdl
    region = sdl.Region(gui, {"area": [0, 0, 0.5, 0.2], "font": "DejaVuSans.ttf", "font-size": 20,
                              "text": "line\n" * 40, "text-wrap": True, "scrollable": True, "scroll-amount": 2})
    region.draw(region.area)
    line = int(region.texts.line_height(region.font, region.fontsize) * region.lineheight)
    assert region.scroll_max > 0
    monkeypatch.setattr(gui.events, "was_pressed", lambda button: button == 'DOWN')
    region.update()
    assert region.scroll_pos == min(2 * line, region.scroll_max)
    for _ in range(100):
        region.update()
    assert region.scroll_pos == region.scroll_max
    monkeypatch.setattr(gui.events, "was_pressed", lambda button: button == 'UP')
    for _ in range(100):
        region.update()
    assert region.scroll_pos == 0


def test_port_info_popup_follows_the_port(popup_theme, monkeypatch):
    screen_gui = popup_theme
    popup_info(screen_gui, "2048plus.zip")
    press(screen_gui, monkeypatch, 'UP')
    popup = top(screen_gui)
    screen_gui.set_data("port_info.name", "something else")
    screen_gui.do_loop(no_delay=True)

    assert popup.port_name == "something else"




def test_port_info_without_harbourmaster(screen_gui, info):
    screen_gui.hm = None
    info.ready = False
    info.update_port()
    assert info.ready is False


################################################################################
## Runtime manager
@pytest.fixture
def runtimes(screen_gui):
    return push(screen_gui, 'runtime-manager', screen_gui.scenes_mod.RuntimesScene(screen_gui))


def test_runtime_list(screen_gui, runtimes):
    options = runtimes.tags['runtime_list'].options

    ## aarch64 builds only, by name, then "Download All".
    assert [option for option in options if option] == ['ags_3.6.squashfs', 'dotnet-8.0.12.squashfs', 'gmtoolkit.squashfs', 'all']

    select(runtimes, 'dotnet-8.0.12.squashfs', tag='runtime_list')
    screen_gui.do_loop(no_delay=True)
    assert screen_gui.get_data('runtime_info.status') == "Not Installed"
    assert screen_gui.get_data('runtime_info.disk_size') == ""


def test_runtime_selection_details(screen_gui, monkeypatch):
    (screen_gui.hm.libs_dir / "gmtoolkit.squashfs").write_bytes(b"x" * 2048)
    scene = push(screen_gui, 'runtime-manager', screen_gui.scenes_mod.RuntimesScene(screen_gui))

    select(scene, 'gmtoolkit.squashfs', tag='runtime_list')
    screen_gui.do_loop(no_delay=True)

    assert screen_gui.get_data('runtime_info.name') == "GMToolkit"
    assert screen_gui.get_data('runtime_info.status') == "Installed"
    assert screen_gui.get_data('runtime_info.disk_size') == "2.00 KB"
    assert "Uninstall" in bar(scene)


def test_runtime_check(screen_gui, runtimes, monkeypatch):
    checked = []

    def check(name, in_install=False):
        checked.append((name, in_install))
        (screen_gui.hm.libs_dir / name).write_bytes(b"data")

    monkeypatch.setattr(screen_gui, "do_runtime_check", check)
    choose(screen_gui, monkeypatch, 'dotnet-8.0.12.squashfs', tag='runtime_list')

    assert checked == [('dotnet-8.0.12.squashfs', False)]
    assert runtimes.runtimes['dotnet-8.0.12.squashfs']['installed'] is True


def test_runtime_check_failed(screen_gui, runtimes, monkeypatch):
    monkeypatch.setattr(screen_gui, "do_runtime_check", lambda name, in_install=False: None)
    choose(screen_gui, monkeypatch, 'dotnet-8.0.12.squashfs', tag='runtime_list')

    assert runtimes.runtimes['dotnet-8.0.12.squashfs']['installed'] is False


def test_runtime_download_all(screen_gui, runtimes, monkeypatch):
    checked = []

    def check(name, in_install=False):
        checked.append(name)
        if name != 'ags_3.6.squashfs':
            (screen_gui.hm.libs_dir / name).write_bytes(b"data")

    monkeypatch.setattr(screen_gui, "do_runtime_check", check)

    screen_gui.answer = False
    choose(screen_gui, monkeypatch, 'all', tag='runtime_list')
    assert checked == []

    screen_gui.answer = True
    choose(screen_gui, monkeypatch, 'all', tag='runtime_list')
    assert sorted(checked) == ['ags_3.6.squashfs', 'dotnet-8.0.12.squashfs', 'gmtoolkit.squashfs']
    assert runtimes.runtimes['all']['installed'] is False


def test_runtime_uninstall(screen_gui, monkeypatch):
    runtime = screen_gui.hm.libs_dir / "gmtoolkit.squashfs"
    runtime.write_bytes(b"x")
    scene = push(screen_gui, 'runtime-manager', screen_gui.scenes_mod.RuntimesScene(screen_gui))

    select(scene, 'gmtoolkit.squashfs', tag='runtime_list')
    screen_gui.do_loop(no_delay=True)
    press(screen_gui, monkeypatch, 'Y')

    assert not runtime.exists()
    assert screen_gui.boxes[-1] == "Deleted runtime GMToolkit"

    ## Not installed: Y does nothing.
    press(screen_gui, monkeypatch, 'Y')
    assert len(screen_gui.boxes) == 1


def test_runtime_manager_shows_ports_using_them(screen_gui, monkeypatch):
    from conftest import port_files_with, write_port_zip
    zip_file = write_port_zip(screen_gui.hm.temp_dir / "rt.zip", port_files_with(name="rt", attr={"runtime": ["gmtoolkit.squashfs"], "title": "RT Port"}))
    monkeypatch.setattr(screen_gui.hm, "check_runtime", lambda *args, **kwargs: 0)
    assert screen_gui.hm.install_port(str(zip_file)) == 0
    screen_gui.hm.load_ports()
    screen_gui.hm._port_attrs_updated = True

    scene = push(screen_gui, 'runtime-manager', screen_gui.scenes_mod.RuntimesScene(screen_gui))
    select(scene, 'gmtoolkit.squashfs', tag='runtime_list')
    screen_gui.do_loop(no_delay=True)

    assert screen_gui.get_data('runtime_info.in_use') == "Used"
    assert screen_gui.get_data('runtime_info.ports') == "RT Port"


def test_runtime_manager_back(screen_gui, runtimes, monkeypatch):
    press(screen_gui, monkeypatch, 'B')
    assert top(screen_gui) is not runtimes


################################################################################
## Themes
@pytest.fixture
def themes(screen_gui, monkeypatch):
    monkeypatch.setattr(screen_gui.hm, "config", {**screen_gui.hm.config, 'offline': True, 'no-check': True})
    monkeypatch.setattr(screen_gui, "theme_downloader", None)
    return push(screen_gui, 'select-theme', screen_gui.scenes_mod.ThemesScene(screen_gui))


def test_themes_list(screen_gui, themes):
    region = themes.tags['themes_list']
    assert 'default_theme' in region.options
    assert any("(Selected)" in text for text in region.list)
    assert "Select" in bar(themes)


def test_themes_select(screen_gui, themes, monkeypatch):
    ## Applies straight away; a new theme starts on its own default colour scheme.
    reloads = []
    monkeypatch.setattr(screen_gui, "reload_theme", lambda then=None: reloads.append([name for name, _ in then]))
    screen_gui.hm.cfg_data['theme-scheme'] = "Night"

    choose(screen_gui, monkeypatch, 'default_theme', tag='themes_list')

    assert reloads == [['option', 'select-theme']]
    assert screen_gui.hm.cfg_data['theme'] == 'default_theme'
    assert screen_gui.hm.cfg_data['theme-scheme'] is None
    assert screen_gui.events.running is True


def test_themes_x_downloads(screen_gui, themes, monkeypatch):
    themes.themes['remote_theme'] = dict(themes.themes['default_theme'], name="Remote", status="Not Installed", url="https://example.com/remote.theme.zip")
    ## Still listed after the download reloads the list.
    listed = dict(themes.themes)
    monkeypatch.setattr(screen_gui.themes, "get_themes_list", lambda *args: listed)
    themes.tags['themes_list'].add_option('remote_theme', "Remote")

    installs = []
    monkeypatch.setattr(screen_gui, "do_install", lambda name, url: installs.append((name, url)))

    select(themes, 'remote_theme', tag='themes_list')
    screen_gui.do_loop(no_delay=True)
    assert "Download" in bar(themes) and "Select" not in bar(themes)

    press(screen_gui, monkeypatch, 'X')
    assert installs == [("Remote", "https://example.com/remote.theme.zip.md5")]


@pytest.fixture
def remote_theme(screen_gui, themes, monkeypatch):
    """A theme that isn't downloaded, selected; `installs` gets what was downloaded, `reloads` what was applied."""
    themes.themes['remote_theme'] = dict(themes.themes['default_theme'], name="Remote", status="Not Installed", url="https://example.com/remote.theme.zip")
    listed = {name: dict(info) for name, info in themes.themes.items()}
    monkeypatch.setattr(screen_gui.themes, "get_themes_list", lambda *args: {name: dict(info) for name, info in listed.items()})
    themes.tags['themes_list'].add_option('remote_theme', "Remote")

    remote_theme = type("Remote", (), {})()
    remote_theme.installs = []
    remote_theme.reloads = []
    remote_theme.listed = listed

    def do_install(name, url):
        remote_theme.installs.append((name, url))
        if remote_theme.works:
            listed['remote_theme']['status'] = "Installed"

    remote_theme.works = True
    monkeypatch.setattr(screen_gui, "do_install", do_install)
    monkeypatch.setattr(screen_gui, "reload_theme", lambda then=None: remote_theme.reloads.append([name for name, _ in then]))
    monkeypatch.setitem(screen_gui.hm.cfg_data, 'theme', 'default_theme')

    select(themes, 'remote_theme', tag='themes_list')
    screen_gui.do_loop(no_delay=True)
    return remote_theme


def test_themes_a_asks_to_download(screen_gui, themes, remote_theme, monkeypatch):
    ## A on a theme that isn't downloaded asks; yes downloads it, then uses it.
    press(screen_gui, monkeypatch, 'A')

    assert screen_gui.boxes == ["Theme Remote is not downloaded, would you like to download it?"]
    assert remote_theme.installs == [("Remote", "https://example.com/remote.theme.zip.md5")]
    assert screen_gui.hm.cfg_data['theme'] == 'remote_theme'
    assert remote_theme.reloads == [['option', 'select-theme']]


def test_themes_a_download_declined(screen_gui, themes, remote_theme, monkeypatch):
    screen_gui.answer = False
    press(screen_gui, monkeypatch, 'A')

    assert len(screen_gui.boxes) == 1
    assert remote_theme.installs == [] and remote_theme.reloads == []
    assert screen_gui.hm.cfg_data['theme'] == 'default_theme'


def test_themes_a_download_failed(screen_gui, themes, remote_theme, monkeypatch):
    ## Still not installed afterwards (failed, cancelled): the theme stays as it was.
    remote_theme.works = False
    press(screen_gui, monkeypatch, 'A')

    assert len(remote_theme.installs) == 1
    assert remote_theme.reloads == [] and screen_gui.hm.cfg_data['theme'] == 'default_theme'


def test_themes_a_without_a_url(screen_gui, themes, remote_theme, monkeypatch):
    ## Not installed and nowhere to download it from: nothing to ask.
    themes.themes['remote_theme']['url'] = None
    press(screen_gui, monkeypatch, 'A')
    assert screen_gui.boxes == [] and remote_theme.installs == []


def test_themes_x_without_a_url(screen_gui, themes, monkeypatch):
    installs = []
    monkeypatch.setattr(screen_gui, "do_install", lambda name, url: installs.append(name))

    press(screen_gui, monkeypatch, 'X')
    assert installs == []


def test_themes_back(screen_gui, themes, monkeypatch):
    press(screen_gui, monkeypatch, 'B')
    assert top(screen_gui) is not themes


@pytest.fixture
def schemes(screen_gui, monkeypatch):
    schemes = screen_gui.themes.get_theme_schemes_list()
    if len(schemes) < 2:
        pytest.skip("the default theme has one scheme")

    return push(screen_gui, 'select-scheme', screen_gui.scenes_mod.ThemeSchemeScene(screen_gui))


def test_schemes_list(screen_gui, schemes):
    region = schemes.tags['option_list']
    assert sum(1 for text in region.list if "(Selected)" in str(text)) == 1
    assert region.options[-1] == ('back', None)


def test_schemes_choose(screen_gui, schemes, monkeypatch):
    reloads = []
    monkeypatch.setattr(screen_gui, "reload_theme", lambda then=None: reloads.append([name for name, _ in then]))
    other = [option for option in schemes.tags['option_list'].options if isinstance(option, tuple) and option[0] == 'select-scheme'][0]

    choose(screen_gui, monkeypatch, other)

    assert screen_gui.hm.cfg_data['theme-scheme'] == other[1]
    assert reloads == [['option', 'select-scheme']]
    assert screen_gui.events.running is True


@pytest.fixture
def layouts(screen_gui, monkeypatch):
    return push(screen_gui, 'select-layout', screen_gui.scenes_mod.ThemeLayoutScene(screen_gui))


def test_layouts_list_and_choose(screen_gui, layouts, monkeypatch):
    ## The default theme has List and Grid: List selected, Grid to choose.
    region = layouts.tags['option_list']
    assert [str(text) for text in region.list if "(Selected)" in str(text)] == ["List (Selected)"]
    reloads = []
    monkeypatch.setattr(screen_gui, "reload_theme", lambda then=None: reloads.append([name for name, _ in then]))
    grid = [option for option in region.options if isinstance(option, tuple) and option[0] == 'select-layout'][0]
    assert grid == ('select-layout', "Grid")

    choose(screen_gui, monkeypatch, grid)

    assert screen_gui.hm.cfg_data['theme-layout'] == "Grid"
    assert reloads == [['option', 'select-layout']]
    screen_gui.hm.cfg_data['theme-layout'] = None


def test_options_offers_layouts(screen_gui, monkeypatch):
    options = push(screen_gui, 'option', screen_gui.scenes_mod.OptionScene(screen_gui))
    assert 'select-layout' in options.tags['option_list'].options


def test_schemes_back_and_blank(screen_gui, schemes, monkeypatch):
    region = schemes.tags['option_list']
    region.selected = region.options.index(None)
    press(screen_gui, monkeypatch, 'A')
    assert top(screen_gui) is schemes

    region.selected = region.options.index((None, ''))
    press(screen_gui, monkeypatch, 'A')
    assert top(screen_gui) is schemes

    choose(screen_gui, monkeypatch, ('back', None))
    assert top(screen_gui) is not schemes


def test_schemes_b(screen_gui, schemes, monkeypatch):
    press(screen_gui, monkeypatch, 'B')
    assert top(screen_gui) is not schemes


################################################################################
## Text from anyone's port.json
TEXTS = ["\n", "\n" * 50, " \n ", "\r", "\t", "\x00", "a\x00b", "\u200b", "\ufeff", "\u202e", "x" * 2000]


@pytest.mark.parametrize('text', TEXTS, ids=[repr(text[:8]) for text in TEXTS])
@pytest.mark.parametrize('width', [None, 300, 1])
def test_text_the_font_cant_draw(gui, text, width):
    ## sdl2.ext fails on these (nothing to draw, or narrower than a character).
    font = next(iter(gui.text.fonts.values()))

    surface = font.quick_render(text, 20, width=width)

    assert surface.w > 0
    sdl2.SDL_FreeSurface(surface)

