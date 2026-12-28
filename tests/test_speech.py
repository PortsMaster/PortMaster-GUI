# SPDX-License-Identifier: MIT

from types import SimpleNamespace

import pytest

from pugwash.speech import MenuSpeech
from pugwash.speech import add_reader_options, change_reader_option


def test_speech_parameters_follow_inherited_and_local_values(monkeypatch):
    reader = MenuSpeech(enabled=True, rate=400, pitch=73, volume=62, punctuation=1)
    reader.command = "/usr/bin/espeak"
    requests = []

    def play(arguments, stdin, **kwargs):
        requests.append((arguments, stdin.read()))
        return SimpleNamespace(poll=lambda: 0)

    monkeypatch.setattr("pugwash.speech.subprocess.Popen", play)
    reader.say("Zażółć @", "pl_PL")
    args, text = requests[-1]
    assert args[1:] == ["-b", "1", "-v", "pl", "-s", "400", "-p", "73", "-a", "62", "--stdin", r"--punct=@#%&*/\_+=<>"]
    assert text.decode() == "Zażółć @"

    reader.config = {"screen-reader-volume": 90, "screen-reader-punctuation": 0}
    reader.say("!", "pl_PL", punctuation=True)
    assert requests[-1][0][-4:] == ["-a", "90", "--stdin", "--punct"]
    reader.say("Regular sentence?", "pl_PL", extra_pitch=20)
    assert requests[-1][0][-5:] == ["-p", "93", "-a", "90", "--stdin"]


def test_reader_controls_restore_system_value():
    reader = MenuSpeech(enabled=True, volume=65)
    reader.command = "/usr/bin/espeak"
    config = {"screen-reader-volume": 90, "port-sort": "name"}
    saved = []
    keys, labels = [], []

    def add(key, label, description):
        keys.append(key)
        labels.append(label)

    region = SimpleNamespace(list=labels, add_option=add, selected_option=lambda: "screen-reader-volume",
                             list_selected=lambda: keys.index("screen-reader-volume"))
    gui = SimpleNamespace(menu_speech=reader, get_config=lambda: config,
                          save_config=lambda values: saved.append(dict(values)))
    scene = SimpleNamespace(gui=gui, tags={"option_list": region})
    add_reader_options(scene, str)
    assert labels[region.list_selected()] == "Speech volume. 90%"
    assert change_reader_option(scene, SimpleNamespace(was_pressed=lambda key: key == "RIGHT"), "en", str)
    assert saved[-1] == {"screen-reader-volume": 100, "port-sort": "name"}
    config["screen-reader-volume"] = 10
    assert change_reader_option(scene, SimpleNamespace(was_pressed=lambda key: key == "LEFT"), "en", str)
    assert saved[-1] == {"port-sort": "name"}
    assert labels[region.list_selected()] == "Speech volume. System setting (65%)"


def test_capital_and_delayed_usage_hint(monkeypatch):
    reader = MenuSpeech(enabled=True, capitals=1, hints=True)
    reader.command = "/usr/bin/espeak"
    now = [0.0]
    heard = []
    monkeypatch.setattr("pugwash.speech.monotonic", lambda: now[0])
    monkeypatch.setattr(reader, "say", lambda text, lang, **kw: heard.append(text) if text else None)
    region = SimpleNamespace(visible=True, list=[[" A "]], list_selected=lambda: 0,
                             list_selectable=lambda _: True, bar_selected=lambda: 0)
    scene = SimpleNamespace(scene_title="Keyboard", tags={"keyboard": region,
                            "button_bar": SimpleNamespace(bar=["_A", "Select"])})
    reader.update(scene, {}, "en", str)
    assert heard == ["Keyboard. Capital a"]
    now[0] = 0.7
    reader.update(scene, {}, "en", str)
    reader.update(scene, {}, "en", str)
    assert heard == ["Keyboard. Capital a", "Button A, Select"]


def test_speech_follows_selection_without_counting_headers(monkeypatch):
    reader = MenuSpeech()
    reader.command = "/usr/bin/espeak"
    utterances = []
    monkeypatch.setattr(reader, "say", lambda text, lang, **kw: utterances.append((text, lang)) if text else None)
    region = SimpleNamespace(visible=True, list=["Games", "All Ports", "Ready to Run"])
    region.selected = 1
    region.list_selected = lambda: region.selected
    region.list_selectable = lambda index: index > 0
    preview = SimpleNamespace(visible=True, list=["Preview"])
    preview.list_selected = lambda: 0
    preview.list_selectable = lambda index: True
    scene = SimpleNamespace(scene_title="Main Menu", preview_lists=[preview],
                            tags={"preview": preview, "option_list": region})
    config = {"screen-reader": True, "screen-reader-position": True}

    reader.update(scene, config, "pl_PL", str)
    reader.update(scene, config, "pl_PL", str)
    region.selected = 2
    reader.update(scene, config, "pl_PL", str)
    reader.update(scene, {"screen-reader": False}, "pl_PL", str)

    assert utterances == [
        ("Main Menu. All Ports. 1 of 2", "pl_PL"),
        ("Ready to Run. 2 of 2", "pl_PL"),
    ]


def test_speech_reads_dialog_text_and_choices(mem_dialog, monkeypatch):
    reader = MenuSpeech()
    reader.command = "/usr/bin/espeak"
    heard = []
    monkeypatch.setattr(reader, "say", lambda text, lang, **kw: heard.append(text) if text else None)
    buttons = SimpleNamespace(bar=["_A", "Install", "_B", "Cancel"])
    scene = SimpleNamespace(scene_title="Confirm", tags={"message_text": mem_dialog, "button_bar": buttons})

    reader.update(scene, {"screen-reader": True}, "en_US", str)
    reader.update(scene, {"screen-reader": True}, "en_US", str)

    assert heard == ["Confirm. Install this port?. Install. Cancel"]


@pytest.fixture
def mem_dialog():
    return SimpleNamespace(text="Install this port?")


def test_speech_announces_disclaimer_actions_after_countdown(monkeypatch):
    reader = MenuSpeech(enabled=True)
    reader.command = "/usr/bin/espeak"
    heard = []
    monkeypatch.setattr(reader, "say", lambda text, lang, **kw: heard.append(text) if text else None)
    timers = SimpleNamespace(since=lambda key: 0)
    scene = SimpleNamespace(scene_title="Disclaimer", disclaimer_wait=15,
                            gui=SimpleNamespace(timers=timers),
                            tags={"disclaimer_text": SimpleNamespace(text="Terms of use")})

    reader.update(scene, {}, "en_US", str)
    timers.since = lambda key: 15000
    reader.update(scene, {}, "en_US", str)
    reader.update(scene, {}, "en_US", str)

    assert heard == ["Disclaimer. Terms of use", "Accept. Quit"]


@pytest.mark.sdl
def test_portmaster_gui_speaks_current_scene(gui, hm, monkeypatch):
    from pugwash.scenes import MainMenuScene

    monkeypatch.setattr(gui, "hm", hm)
    monkeypatch.setattr(gui, "headless", False)
    monkeypatch.setattr(gui.menu_speech, "command", "/usr/bin/espeak")
    heard = []
    monkeypatch.setattr(gui.menu_speech, "say", lambda text, lang, **kw: heard.append(text) if text else None)
    hm.cfg_data["screen-reader"] = True
    hm.cfg_data["screen-reader-position"] = True
    scene = MainMenuScene(gui)
    gui.push_scene("speech-test", scene)
    try:
        gui.do_update()
        region = scene.tags["option_list"]
        region.list_select(region.list_selected() + 1)
        gui.do_update()
        assert heard[0].startswith("Main Menu. ")
        assert heard[0].endswith("1 of 6")
        assert heard[1] == "All Ports. 2 of 6"
    finally:
        gui.pop_scene()
