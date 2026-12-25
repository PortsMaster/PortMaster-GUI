# SPDX-License-Identifier: MIT

import os
import shutil
import subprocess
import tempfile


def _speech_number(setting, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(os.environ.get(setting, default))))
    except ValueError:
        return default


class MenuSpeech:
    """Speak the rendered focus without changing navigation or running a shell."""

    def __init__(self, *, rate=None, pitch=None, enabled=None, position=None):
        self.command = shutil.which("espeak") or shutil.which("espeak-ng")
        self.process = None
        self.scene = None
        self.focus = None
        self.rate = rate if rate is not None else _speech_number("PM_SPEECH_RATE", 175, 80, 900)
        self.pitch = pitch if pitch is not None else _speech_number("PM_SPEECH_PITCH", 50, 0, 100)
        self.default_enabled = enabled if enabled is not None else os.environ.get("PM_SCREEN_READER") == "1"
        self.default_position = position if position is not None else os.environ.get("PM_SPEECH_POSITION") == "1"

    def enabled(self, config):
        return self.command is not None and config.get("screen-reader", self.default_enabled) is True

    def stop(self):
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=0.03)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def say(self, text, language, *, punctuation=False):
        text = " ".join(text.split())[:16000]
        if not text or self.command is None:
            return

        self.stop()
        voice = language.replace("-", "_").split("_", 1)[0].lower()
        if not voice.isalpha() or not 2 <= len(voice) <= 3:
            voice = "en"
        arguments = [self.command, "-b", "1", "-v", voice, "-s", str(self.rate),
                     "-p", str(self.pitch), "--stdin"]
        if punctuation:
            arguments.append("--punct")
        try:
            with tempfile.TemporaryFile() as stream:
                stream.write(text.encode("utf-8", errors="replace"))
                stream.seek(0)
                self.process = subprocess.Popen(arguments, stdin=stream,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.stop()

    def update(self, scene, config, language, _):
        if self.process is not None and self.process.poll() is not None:
            self.process = None
        if not self.enabled(config):
            self.scene, self.focus = None, None
            return

        new_scene = scene is not self.scene
        self.scene = scene
        parts = [scene.scene_title] if new_scene else []
        punctuation = False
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
                if isinstance(label, list):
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
                    parts.append(label)
                    if (not punctuation and name != "keyboard"
                            and config.get("screen-reader-position", self.default_position) is True):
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

        self.focus = focus
        self.say(". ".join(part for part in parts if part), language, punctuation=punctuation)

    @staticmethod
    def _text(value):
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            return " ".join(item.strip() for item in value if isinstance(item, str) and item.strip())
        return ""
