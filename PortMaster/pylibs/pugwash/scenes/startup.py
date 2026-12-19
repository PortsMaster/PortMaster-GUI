# SPDX-License-Identifier: MIT
#
# First screens: TempMenuScene, the disclaimer and startup warnings.

import harbourmaster
from harbourmaster.i18n import _
from .base import BaseScene
from .main_menu import MainMenuScene


## How well PortMaster works on each firmware, by device_info()'s name (CFW_NAME, lower case; its
## first word, so "arkos wummle" is ArkOS). Anything not listed is unknown.
FULL_SUPPORT = {'rocknix', 'muos', 'knulli', 'amberelec', 'darkos', 'archr'}
PARTIAL_SUPPORT = {
    'arkos': "ArkOS",
    'darkosre': "dArkOSRE",
    'jelos': "JELOS",
    'retrodeck': "RetroDECK",
    'spruce': "spruce",
    'unofficialos': "UnofficialOS",
    }

## Warnings shown once ever; the others come back every few days (get_next_warning_time).
ONCE_WARNINGS = {'partial'}


def support_level(cfw_name):
    """'full', 'partial' or 'unknown' for device_info()'s name."""
    words = str(cfw_name or "").casefold().split()
    first = words[0] if words else ""

    if first in FULL_SUPPORT:
        return 'full'

    if first in PARTIAL_SUPPORT:
        return 'partial'

    return 'unknown'


def get_startup_warnings(device_info, check_firmware=True):
    """
    Check for unsupported configurations that should warn the user.

    Returns a list of (keyword, reason, suggestion) tuples describing each problem: 'partial'
    or 'unknown' for the firmware (not checked with check_firmware=False, a development
    checkout), 'lowram' on any firmware.
    """
    warnings = []

    firmware_suggestion = _('For the best experience, use a firmware with full PortMaster support for your device.')

    if check_firmware:
        cfw_name = device_info.get('name', '')
        level = support_level(cfw_name)

        if level == 'partial':
            name = PARTIAL_SUPPORT[str(cfw_name).casefold().split()[0]]
            warnings.append(('partial', _('{firmware} has partial PortMaster support.').format(firmware=name),
                             firmware_suggestion))

        elif level == 'unknown':
            warnings.append(('unknown', _('Your OS is not supported by PortMaster.'), firmware_suggestion))

    # Low RAM check
    if device_info.get('ram', 1024) < 1024:
        warnings.append(('lowram', _('Your device has less than 1GB of RAM.'), None))

    return warnings


def due_warnings(warnings, cfg_data, today=None):
    """
    The warnings to show now: one shown once ('partial') until it has been, the others when
    their next time (cfg_data['warning_time']) has come.
    """
    import datetime

    if today is None:
        today = datetime.date.today().isoformat()

    seen_once = cfg_data.get('warnings_seen', [])
    time_due = cfg_data.get('warning_time', '') < today

    return [
        warning for warning in warnings
        if (warning[0] not in seen_once if warning[0] in ONCE_WARNINGS else time_due)
        ]


def warnings_seen(cfg_data, warnings):
    """Remember that these warnings were shown: the once-only ones never again, the rest in a few days."""
    seen_once = list(cfg_data.get('warnings_seen', []))
    for keyword, reason, suggestion in warnings:
        if keyword in ONCE_WARNINGS and keyword not in seen_once:
            seen_once.append(keyword)

    cfg_data['warnings_seen'] = seen_once

    if any(keyword not in ONCE_WARNINGS for keyword, reason, suggestion in warnings):
        cfg_data['warning_time'] = get_next_warning_time()


def get_next_warning_time():
    """
    Returns an ISO date string for when to show the warning again.
    """
    import random
    import datetime

    next_warning = datetime.datetime.now() + datetime.timedelta(days=random.choice([5, 7, 11, 13]))
    return next_warning.date().isoformat()


class TempMenuScene(BaseScene):
    def __init__(self, gui):
        super().__init__(gui)
        self.scene_title = _("Main Menu")

        self.load_regions("main_menu", ['option_list'])
        self.set_buttons({})

    def do_update(self, events):
        import datetime

        self.scene_deactivate()
        self.gui.updated = True

        cfg_data = self.gui.get_config()

        if not cfg_data.get('disclaimer', False):
            self.gui.scenes = [
                ('root', [DisclaimerScene(self.gui)]),
                ]

        else:
            warnings = due_warnings(
                get_startup_warnings(harbourmaster.device_info(), check_firmware=not harbourmaster.HM_TESTING),
                cfg_data, datetime.date.today().isoformat())

            if warnings:
                self.gui.scenes = [
                    ('root', [StartupWarningScene(self.gui, warnings)]),
                    ]
            else:
                self.gui.scenes = [
                    ('root', [MainMenuScene(self.gui)]),
                    ]

        return True


class DisclaimerScene(BaseScene):

    def __init__(self, gui):
        super().__init__(gui)
        self.scene_title = _("Disclaimer")

        ## Wait x seconds.
        self.disclaimer_wait = 15

        self.load_regions("disclaimer", ['disclaimer_text'])

        self.tags['disclaimer_text'].text = (
            "Disclaimer\n"
            "\n"
            "PortMaster does not endorse or support any form of piracy. All ready-to-run ports included in our software are provided with full respect to the wishes and licenses of the respective copyright holders. We take intellectual property rights very seriously and ensure that our offerings comply with all relevant legal requirements and permissions.\n"
            "\n"
            "It is important to note that game files for ports that are not ready-to-run must be obtained legally. Users are required to purchase or otherwise acquire these games through legitimate means to include support for them in PortMaster. By using our software, you agree to abide by these terms and respect the rights of content creators and developers."
            )

        self.last_elapsed = None

    def do_draw(self):
        elapsed = self.gui.timers.since('disclaimer_wait') // 1000

        elapsed = min(elapsed, self.disclaimer_wait)

        if elapsed != self.last_elapsed:
            if elapsed < self.disclaimer_wait:
                self.tags['button_bar'].bar = [_('Wait {seconds} seconds').format(seconds=self.disclaimer_wait - elapsed)]
            else:
                self.set_buttons({'A': _('Accept'), 'B': _('Quit')})

            self.last_elapsed = elapsed

        super().do_draw()

    def do_update(self, events):
        super().do_update(events)

        elapsed = self.gui.timers.since('disclaimer_wait') // 1000

        elapsed = min(elapsed, self.disclaimer_wait)

        if elapsed == self.disclaimer_wait:
            if events.was_pressed('A'):
                cfg_data = self.gui.get_config()
                cfg_data['disclaimer'] = True
                self.gui.save_config(cfg_data)

                self.scene_deactivate()
                self.gui.updated = True

                warnings = get_startup_warnings(harbourmaster.device_info(), check_firmware=not harbourmaster.HM_TESTING)
                if warnings:
                    self.gui.scenes = [
                        ('root', [StartupWarningScene(self.gui, warnings)]),
                        ]
                else:
                    self.gui.scenes = [
                        ('root', [MainMenuScene(self.gui)]),
                        ]

                return True

            if events.was_pressed('B'):
                self.button_back()
                if self.gui.message_box(
                        _("Are you sure you want to exit PortMaster?"),
                        want_cancel=True):

                    self.gui.do_cancel()
                    return True


class StartupWarningScene(BaseScene):

    def __init__(self, gui, warnings):
        super().__init__(gui)
        self.scene_title = _("Warning")

        ## Wait x seconds.
        self.warning_wait = 10

        self.load_regions("disclaimer", ['disclaimer_text'])
        self.warnings = warnings

        # Build message from warnings: each reason, then suggestions, then common footer
        parts = []
        suggestions = []
        for keyword, reason, suggestion in warnings:
            parts.append(reason)
            if suggestion is not None and suggestion not in suggestions:
                suggestions.append(suggestion)

        ## Partial support alone: some ports. Unsupported or low RAM: many.
        if all(keyword == 'partial' for keyword, reason, suggestion in warnings):
            parts.append(_('Some ports may not work.'))
        else:
            parts.append(_('Many ports will not work.'))

        if suggestions:
            parts.append('')
            parts.extend(suggestions)

        self.tags['disclaimer_text'].text = '\n'.join(parts)
        self.tags['disclaimer_text'].fontsize = int(self.tags['disclaimer_text'].fontsize * 1.5)

        self.last_elapsed = None

    def do_draw(self):
        elapsed = self.gui.timers.since('warning_wait') // 1000

        elapsed = min(elapsed, self.warning_wait)

        if elapsed != self.last_elapsed:
            if elapsed < self.warning_wait:
                self.tags['button_bar'].bar = [_('Wait {seconds} seconds').format(seconds=self.warning_wait - elapsed)]
            else:
                self.set_buttons({'A': _('I Understand'), 'B': _('Quit')})

            self.last_elapsed = elapsed

        super().do_draw()

    def do_update(self, events):
        super().do_update(events)

        elapsed = self.gui.timers.since('warning_wait') // 1000

        elapsed = min(elapsed, self.warning_wait)

        if elapsed == self.warning_wait:
            if events.was_pressed('A'):
                cfg_data = self.gui.get_config()
                warnings_seen(cfg_data, self.warnings)
                self.gui.save_config(cfg_data)

                self.scene_deactivate()
                self.gui.updated = True
                self.gui.scenes = [
                    ('root', [MainMenuScene(self.gui)]),
                    ]

                return True

            if events.was_pressed('B'):
                self.button_back()
                if self.gui.message_box(
                        _("Are you sure you want to exit PortMaster?"),
                        want_cancel=True):

                    self.gui.do_cancel()
                    return True
