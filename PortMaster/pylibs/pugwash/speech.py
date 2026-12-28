# SPDX-License-Identifier: MIT

import os
import shutil
import subprocess
import tempfile
from time import monotonic


PUNCTUATION = (None, r"@#%&*/\_+=<>",
               "@#%&*/\\_+=<>!?.,:;()[]{}\"'-$^~`|…–—‘’“”", "")


def _speech_number(setting, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(os.environ.get(setting, default))))
    except ValueError:
        return default


class MenuSpeech:
    """Speak the rendered focus without changing navigation or running a shell."""

    def __init__(self, *, rate=None, pitch=None, enabled=None, position=None, volume=100,
                 punctuation=0, capitals=0, hints=False):
        self.command = shutil.which("espeak") or shutil.which("espeak-ng")
        self.process = None
        self.scene = None
        self.focus = None
        self.defaults = {
            "screen-reader": enabled if enabled is not None else os.environ.get("PM_SCREEN_READER") == "1",
            "screen-reader-position": position if position is not None else os.environ.get("PM_SPEECH_POSITION") == "1",
            "screen-reader-rate": rate if rate is not None else _speech_number("PM_SPEECH_RATE", 175, 80, 900),
            "screen-reader-pitch": pitch if pitch is not None else _speech_number("PM_SPEECH_PITCH", 50, 0, 100),
            "screen-reader-volume": volume,
            "screen-reader-punctuation": punctuation,
            "screen-reader-capitals": capitals,
            "screen-reader-hints": hints,
        }
        self.config = {}
        self.hint_due = None

    def preference(self, config, key):
        default = self.defaults[key]
        value = config.get(key)
        if type(value) is not type(default):
            return default
        limits = {"screen-reader-rate": (80, 900), "screen-reader-pitch": (0, 100),
                  "screen-reader-volume": (10, 150), "screen-reader-punctuation": (0, 3),
                  "screen-reader-capitals": (0, 2)}
        if key in limits and not limits[key][0] <= value <= limits[key][1]:
            return default
        return value

    def enabled(self, config):
        return self.command is not None and self.preference(config, "screen-reader")

    def stop(self):
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=0.03)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def say(self, text, language, *, punctuation=False, extra_pitch=0):
        text = " ".join(text.split())[:16000]
        if not text or self.command is None:
            return

        self.stop()
        voice = language.replace("-", "_").split("_", 1)[0].lower()
        if not voice.isalpha() or not 2 <= len(voice) <= 3:
            voice = "en"
        rate = self.preference(self.config, "screen-reader-rate")
        pitch = min(100, self.preference(self.config, "screen-reader-pitch") + extra_pitch)
        volume = self.preference(self.config, "screen-reader-volume")
        punct = "" if punctuation else PUNCTUATION[self.preference(self.config, "screen-reader-punctuation")]
        arguments = [self.command, "-b", "1", "-v", voice, "-s", str(rate),
                     "-p", str(pitch), "-a", str(volume), "--stdin"]
        if punct is not None:
            arguments.append("--punct=" + punct if punct else "--punct")
        try:
            with tempfile.TemporaryFile() as stream:
                stream.write(text.encode("utf-8", errors="replace"))
                stream.seek(0)
                self.process = subprocess.Popen(arguments, stdin=stream,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.stop()

    def update(self, scene, config, language, _):
        self.config = config
        if self.process is not None and self.process.poll() is not None:
            self.process = None
        if not self.enabled(config):
            self.scene, self.focus = None, None
            self.hint_due = None
            return

        new_scene = scene is not self.scene
        self.scene = scene
        parts = [scene.scene_title] if new_scene else []
        punctuation = False
        extra_pitch = 0
        disclaimer = scene.tags.get("disclaimer_text")
        message = scene.tags.get("message_text") or disclaimer

        if message is not None and message.text:
            content = self._text(message.text[-1] if isinstance(message.text, list) else message.text)
            bar = scene.tags.get("button_bar")
            if disclaimer is not None:
                # The buttons are enabled by the timer even before the next redraw.
                ready = scene.gui.timers.since("disclaimer_wait") >= scene.disclaimer_wait * 1000
                actions = (_("Accept"), _("Quit")) if ready else ()
            else:
                actions = tuple(self._text(action) for action in bar.bar
                                if isinstance(action, str) and not action.startswith("_")) if bar and bar.bar else ()
            focus = (content, actions)
            if new_scene or self.focus is None or content != self.focus[0]:
                parts.append(content)
            if new_scene or focus != self.focus:
                parts.extend(actions)
        else:
            focus = None
            for name, region in scene.tags.items():
                if region in getattr(scene, "preview_lists", ()) or not region.visible or not region.list:
                    continue
                index = region.list_selected()
                if not 0 <= index < len(region.list) or not region.list_selectable(index):
                    continue
                label = region.list[index]
                keyboard = isinstance(label, list)
                if keyboard:
                    column = region.bar_selected()
                    if not 0 <= column < len(label):
                        continue
                    label = self._text(label[column])
                    label = {
                        "[_____]": _("Space"),
                        "<<": _("Delete"),
                        "UPPER": _("Upper Case"),
                        "LOWER": _("Lower Case"),
                    }.get(label, label)
                    punctuation = len(label) == 1 and not label.isalnum()
                else:
                    label = self._text(label)
                if not label:
                    continue
                focus = (name, index, label)
                if new_scene or focus != self.focus:
                    if keyboard and len(label) == 1 and label.isupper():
                        capitals = self.preference(config, "screen-reader-capitals")
                        if capitals == 1:
                            label = _("Capital {letter}").format(letter=label.lower())
                        elif capitals == 2:
                            label = label.lower()
                            extra_pitch = 20
                    parts.append(label)
                    if not keyboard and self.preference(config, "screen-reader-position"):
                        selectable = [i for i in range(len(region.list)) if region.list_selectable(i)]
                        parts.append(_("{position} of {total}").format(
                            position=selectable.index(index) + 1, total=len(selectable)))
                break
            if focus is None:
                details = getattr(scene, "speech_details", None)
                if details is not None:
                    focus = tuple(self._text(value) for value in details())
                    if new_scene or focus != self.focus:
                        parts.extend(focus)

        if new_scene or focus != self.focus:
            self.hint_due = monotonic() + 0.6 if focus is not None and message is None else None
        self.focus = focus
        self.say(". ".join(part for part in parts if part), language, punctuation=punctuation, extra_pitch=extra_pitch)
        if (self.hint_due is not None and self.process is None and monotonic() >= self.hint_due
                and self.preference(config, "screen-reader-hints")):
            self.hint_due = None
            bar = scene.tags.get("button_bar")
            if bar and bar.bar:
                keys = []
                for part in bar.bar:
                    if isinstance(part, str) and part.startswith("_"):
                        keys.append(part[1:])
                    elif keys and isinstance(part, str):
                        self.say(_("Button {button}, {action}").format(button=keys[0], action=part), language)
                        break

    @staticmethod
    def _text(value):
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            return " ".join(item.strip() for item in value if isinstance(item, str) and item.strip())
        return ""


def reader_choices(_):
    toggles = {False: _("Disabled"), True: _("Enabled")}
    return {
        "screen-reader": (_("Screen reader"), toggles),
        "screen-reader-rate": (_("Speech rate"), {n: _("{rate} words per minute").format(rate=n)
                                                 for n in (80, *range(100, 451, 25), *range(500, 901, 50))}),
        "screen-reader-pitch": (_("Speech pitch"), {n: f"{n}%" for n in range(0, 101, 10)}),
        "screen-reader-volume": (_("Speech volume"), {n: f"{n}%" for n in range(10, 151, 10)}),
        "screen-reader-punctuation": (_("Punctuation"), {0: _("None"), 1: _("Some"), 2: _("Most"), 3: _("All")}),
        "screen-reader-capitals": (_("Capital letters"), {0: _("None"), 1: _("Say capital"), 2: _("Raise pitch")}),
        "screen-reader-position": (_("List position"), toggles),
        "screen-reader-hints": (_("Usage hints"), toggles),
    }


def reader_label(reader, config, key, label, values, _):
    value = reader.preference(config, key)
    text = values.get(value, f"{value}%" if key != "screen-reader-rate"
                      else _("{rate} words per minute").format(rate=value))
    if key not in config or value != config[key] or type(value) is not type(config[key]):
        text = _("System setting ({value})").format(value=text)
    return f"{label}. {text}"


def add_reader_options(scene, _):
    reader = scene.gui.menu_speech
    if reader.command is None:
        return
    config = scene.gui.get_config()
    region = scene.tags["option_list"]
    for key, (label, values) in reader_choices(_).items():
        region.add_option(key, reader_label(reader, config, key, label, values, _),
                          description=_("Change the value or choose the system setting."))


def change_reader_option(scene, events, language, _):
    region = scene.tags["option_list"]
    key = region.selected_option()
    if not isinstance(key, str) or not key.startswith("screen-reader"):
        return False
    step = -1 if events.was_pressed("LEFT") else 1 if events.was_pressed("RIGHT") or events.was_pressed("A") else 0
    if not step:
        return False
    label, values = reader_choices(_)[key]
    config = scene.gui.get_config()
    reader = scene.gui.menu_speech
    before = reader.enabled(config)
    choices = (None, *values)
    value = config.get(key) if type(config.get(key)) is type(reader.defaults[key]) else None
    selected = choices.index(value) if value in choices else 0
    value = choices[(selected + step) % len(choices)]
    if value is None:
        config.pop(key, None)
    else:
        config[key] = value
    scene.gui.save_config(config)
    text = reader_label(reader, config, key, label, values, _)
    region.list[region.list_selected()] = text
    scene.gui.updated = True
    if before and not reader.enabled(config):
        reader.config = config
        reader.say(text, language)
    return True
