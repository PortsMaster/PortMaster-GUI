
# SPDX-License-Identifier: MIT

import copy
import datetime
import functools
import json
import re
import zipfile

import sdl2
import sdl2.ext

import harbourmaster
import harbourmaster.source
from harbourmaster import i18n
from harbourmaster.i18n import _
from harbourmaster.util import net
from pugwash import sdl

from loguru import logger

from pugwash import PYLIB_PATH



## TODO: make this all a class, and maybe make it less janky, maybe...
def extract_requirements(text, strict=False):
    if strict:
        default = None
    else:
        default = []

    if '[' not in text:
        return text, default

    if text.count('[') > 1 or not text.endswith(']'):
        logger.error(f"Bad requirement {text}")
        return text.split('[')[0] + "_bad", default

    text, requirement = text.split('[', 1)
    requirements = map(str.strip, requirement[:-1].split(','))
    return text, list(requirements)


## What this PortMaster's theme engine understands, as capabilities a theme's keys can name, for
## themes that also run on older PortMasters: "font-scale[font_scale_auto]": "auto" is skipped
## where "auto" would be an error. Only themes see them, not the device's info (ports).
THEME_CAPABILITIES = ('font_scale_auto',)

## The current theme's layout as a capability ("layout_grid"), set by theme_load().
LAYOUT_CAPABILITIES = []


def theme_capabilities():
    return list(harbourmaster.device_info()['capabilities']) + list(THEME_CAPABILITIES) + LAYOUT_CAPABILITIES


def theme_layouts(theme_data):
    """The layouts a theme offers ("#layouts": {"List": {}, "Grid": {}}), in its order."""
    layouts = theme_data.get("#layouts", {})
    if not isinstance(layouts, dict):
        return []
    return [name for name in layouts if isinstance(name, str) and not name.startswith("#")]


def layout_capability(layout_name):
    """The capability a layout gives a theme's keys: "Grid" -> "layout_grid"."""
    return "layout_" + (re.sub(r"[^a-z0-9]+", "_", layout_name.lower()).strip("_") or "x")


def pick_layout(theme_data, layout):
    """layout, if the theme has it; else its "default-layout", else its first; None without layouts."""
    layouts = theme_layouts(theme_data)
    if layout in layouts:
        return layout
    default = theme_data.get("#info", {}).get("default-layout")
    if default in layouts:
        return default
    return layouts[0] if layouts else None


def theme_update(target, source):
    capabilities = theme_capabilities()

    for key, value in source.items():
        key, requirements = extract_requirements(key)
        if requirements is not None:
            if not harbourmaster.match_requirements(capabilities, requirements):
                continue

        if isinstance(value, dict):
            theme_update(target.setdefault(key, {}), value)
        elif isinstance(value, list):
            target[key] = value[:]
        else:
            target[key] = value

    return target


def theme_merge(target, source):
    temp = theme_update({}, target)
    temp = theme_update(temp, source)
    return temp


def theme_check_images(gui, region_data):
    for element_name, element_data in region_data.items():
        for element_key, element_value in element_data.items():
            if not isinstance(element_value, str):
                continue

            if element_key in ("image", "pimage"):
                if "{" in element_value:
                    # Fuck it, you're on your own buddy. :D
                    continue

                res = gui.images.load_data_lazy(element_value, {})
                if res is not None:
                    logger.debug(f"loaded image {element_value}")


def style_names(region_data):
    """The styles a region names ("style": "caption", or a list of them), after its capabilities."""
    names = theme_update({}, {key: value for key, value in region_data.items() if extract_requirements(key)[0] == 'style'}).get('style')
    if isinstance(names, str):
        return [names]
    if isinstance(names, list):
        return [name for name in names if isinstance(name, str)]
    return []


def theme_styled(region_data, styles, seen=()):
    """
    region_data on top of the styles it names: a style from #styles is the base of whatever
    names it (a region, an element, a #base), which can then change any of its keys. A style
    can name styles too.
    """
    if not styles:
        return region_data

    names = style_names(region_data)
    if not names:
        return region_data

    styled = {}
    for name in names:
        if name in seen:
            logger.warning(f"Error: style {name} names itself")
            continue

        if name not in styles:
            logger.warning(f"Error: Unknown style {name}")
            continue

        styled = theme_merge(styled, theme_styled(styles[name], styles, seen + (name, )))

    styled = theme_merge(styled, region_data)
    styled.pop('style', None)
    return styled


def theme_apply(gui, section_data, base_data, elements, styles=None):
    new_data = {}
    capabilities = theme_capabilities()

    def styled(region_data):
        return theme_styled(region_data, styles)

    for region_name, region_data in section_data.items():
        if region_name == "#base":
            base_data = theme_merge(base_data, styled(region_data))
            continue

        elif region_name == "#config":
            new_data[region_name] = theme_merge({}, region_data)
            continue

        elif region_name.startswith("#element:"):
            element_name = region_name.split(':', 1)[1]
            if ':' in element_name:
                element_name, region_name = element_name.split(':', 1)
            else:
                region_name = element_name

            region_name, requirements = extract_requirements(region_name)
            if not harbourmaster.match_requirements(capabilities, requirements):
                continue

            if element_name not in elements:
                logger.warning(f"Error: Unknown element {element_name}")
                continue

            new_data[region_name] = theme_merge(base_data, theme_merge(styled(elements[element_name]), styled(region_data)))
            continue

        region_name, requirements = extract_requirements(region_name, strict=True)
        if requirements is not None:
            if not harbourmaster.match_requirements(capabilities, requirements):
                continue

            new_data[region_name] = theme_merge(new_data.get(region_name, base_data), styled(region_data))

        else:
            new_data[region_name] = theme_merge(base_data, styled(region_data))

    theme_check_images(gui, new_data)

    return new_data


## Fonts with capital letters only, an address in them reads wrong: the list's font instead.
CAPS_ONLY_FONTS = ('AmazDooMLeft.ttf', )

## Keys only a list uses, left out when a list region becomes text.
## (Not border-x: the list's margins keep the theme editor's text inside the list's panel.)
LIST_ONLY_KEYS = ('select', 'alt-fill', 'no-select', 'pointer', 'list', 'line-height', 'autoscroll',
                  'scroll', 'columns', 'grid', 'text-clip', 'tag')


def section_from_themes_list(section, mode):
    """
    A "port_links" (mode 'links') or "theme_server" (mode 'server') section made from a
    theme's "themes_list" section (with its elements applied), for themes made before those
    screens: the theme's own panels and fonts, the QR code where the theme screenshot goes
    and the address where the description goes. None if the section hasn't the list and
    screenshot regions to make it from.
    """
    def tag(name, region):
        return region.get('tag', name)

    list_regions = [(name, region) for name, region in section.items()
                    if isinstance(region, dict) and tag(name, region) == 'themes_list']
    if len(list_regions) == 0:
        return None

    list_name, list_region = list_regions[0]
    list_fonts = {key: value for key, value in list_region.items() if key == 'font' or key.startswith('font[')}

    def address(region, text):
        new = copy.deepcopy(region)
        if new.get('font') in CAPS_ONLY_FONTS:
            new.update(list_fonts)

        new.pop('tag', None)
        new.pop('autoscroll', None)
        new['text'] = text
        return new

    address_text = "{port_links.name}\n{port_links.url}" if mode == 'links' else "{theme_server.url}"

    out = {}
    dropped = set()
    has_qr = False
    for name, region in section.items():
        if not isinstance(region, dict) or name == '#config':
            continue

        text = region.get('text', '')
        text = text if isinstance(text, str) else ''
        image = region.get('image', '')
        image = image if isinstance(image, str) else ''

        if name == list_name:
            if mode == 'links':
                new = copy.deepcopy(region)
                new.pop('tag', None)
                out['links_list'] = new

            else:
                new = {key: value for key, value in region.items() if not key.startswith(LIST_ONLY_KEYS)}
                for key, value in list(new.items()):
                    if key.startswith('font-size') and isinstance(value, (int, float)):
                        new[key] = max(10, round(value * 0.75))

                new.update({"text": "{theme_server.status}", "text-wrap": True})
                out['server_info'] = new

        elif '{theme_info.name}' in text:
            new = copy.deepcopy(region)
            new.pop('tag', None)
            new['text'] = "{port_info.title}" if mode == 'links' else "{scene.title}"
            out['links_title' if mode == 'links' else 'server_title'] = new

        elif '{theme_info.description}' in text and '{theme_info.creator}' not in text:
            out['link_info' if mode == 'links' else 'server_url'] = address(region, address_text)

        elif '{theme_info.' in text:
            dropped.add(name)

        elif '{theme_info.image}' in image:
            new = {key: value for key, value in region.items() if not key.startswith(('image[', 'image-mode', 'tag'))}
            new['image'] = "qr:{port_links.url}" if mode == 'links' else "qr:{theme_server.url}"
            new['image-mode'] = "fit"
            out['link_qr' if mode == 'links' else 'server_qr'] = new
            has_qr = True

        else:
            out[name] = copy.deepcopy(region)

    if not has_qr:
        return None

    ## A description that also had the creator in it (hiviz): the text goes there.
    info_name = 'link_info' if mode == 'links' else 'server_url'
    for name in sorted(dropped):
        if info_name not in out and '{theme_info.description}' in section[name].get('text', ''):
            out[info_name] = address(section[name], address_text)

    ## The panels behind the text left out ("theme_general_info_back").
    for name in dropped:
        out.pop(name + '_back', None)

    return out


def theme_load(gui, theme_file, color_scheme=None, layout=None):
    logger.info(f"Loading theme {theme_file}")

    with open(theme_file, 'r') as fh:
        theme_data = json.load(fh)

    if theme_data is None:
        raise ValueError(f"Unable to load theme {theme_file}")

    ## Its layout (list or grid, say) is a capability its keys can name: "list-columns[layout_grid]".
    layout = pick_layout(theme_data, layout)
    LAYOUT_CAPABILITIES[:] = [layout_capability(layout)] if layout is not None else []

    capabilities = theme_capabilities()

    ## The theme's own translations of its text ({lang: {text: translation}}), if it has any.
    i18n.set_theme_translations(theme_data.get("#translations", {}))

    base_data = {}
    elements = {}
    sections = {}

    all_schemes = [
        scheme_name
        for scheme_name in theme_data.get("#schemes", {})
        if not scheme_name.startswith("#")]

    ## One it doesn't have (renamed in an update, say): its default, then its first.
    if color_scheme not in all_schemes:
        color_scheme = theme_data.get("#info", {}).get("default-scheme", None)

    if color_scheme not in all_schemes:
        color_scheme = None

    if color_scheme is None:
        if len(all_schemes) > 0:
            color_scheme = all_schemes[0]

    if color_scheme is not None:
        if color_scheme not in theme_data.get("#schemes", {}):
            logger.debug(f"- Unable to find {color_scheme} in the theme_data.")
            return None

        else:
            base_scheme = theme_data["#schemes"].get("#base", {})

            for section_name, section_data in theme_data["#schemes"][color_scheme].items():
                if section_name not in ("#base", "#resources", "#pallet", "#styles"):
                    continue

                if section_name == "#styles":
                    ## Changes the styles it names, the theme's others stay.
                    theme_data[section_name] = theme_merge(theme_data.get(section_name, {}), theme_merge(base_scheme.get(section_name, {}), section_data))
                    continue

                theme_data[section_name] = theme_merge(base_scheme.get(section_name, {}), section_data)

    ## vvvvvvvv HARD CODED - DO NOT TOUCH vvvvvvvv
    ## (The same in every theme. Its fonts are the default theme's for each language, as
    ## the warnings are translated: DejaVu Sans has no Chinese, Japanese or Korean.)
    theme_data['disclaimer'] = {
            "background": {
                "font": "DejaVuSans.ttf",
                "font[zh_TW]": "NotoSansTC-Regular.ttf",
                "font[zh_CN]": "NotoSansSC-Regular.ttf",
                "font[zh_HK]": "NotoSansHK-Regular.ttf",
                "font[ko_KR]": "NotoSansKR-Regular.ttf",
                "font[ja_JP]": "NotoSansJP-Regular.ttf",
                "area": [0.0, 0.0, 1.0, 1.0],
                "fill": [ 200, 200, 200, 255 ],
                "border": 8,
                "font-size": 36,
                "font-color": [ 0, 0, 0 ],
            },
            "disclaimer_text": {
                "font": "DejaVuSans.ttf",
                "font[zh_TW]": "NotoSansTC-Regular.ttf",
                "font[zh_CN]": "NotoSansSC-Regular.ttf",
                "font[zh_HK]": "NotoSansHK-Regular.ttf",
                "font[ko_KR]": "NotoSansKR-Regular.ttf",
                "font[ja_JP]": "NotoSansJP-Regular.ttf",
                "area": [0.05, 0.05, 0.95, 0.91],
                "fill": [ 230, 230, 230 ],
                "thickness": 6,
                "text-wrap": True,
                "border": 10,
                "font-scale": "auto*1.25",
                "font-scale[1920x1152]": 3.0,
                "font-scale[1920x1080]": 3.0,
                "font-scale[1280x800]": 2.0,
                "font-scale[1280x720]": 1.9,
                "font-scale[1024x768]": 1.7,
                "font-scale[960x720]": 1.6,
                "font-scale[960x544]": 1.4,
                "font-scale[720x720]": 1.4,
                "font-scale[854x480]": 1.3,
                "font-scale[720x480]": 1.1,
                "font-scale[640x480]": 1.1,
                "font-scale[480x320]": 0.75,
                "font-size": 18,
                "font-color": [ 0, 0, 0 ],
                "align": "topleft",
                "text": "",
                "autoscroll": "slide",
                "scroll-speed": 5,
                "scroll-delay-start": 1000,
                "scroll-delay-end": 1000,
            },
            "button_bar": {
                "font": "DejaVuSans.ttf",
                "font[zh_TW]": "NotoSansTC-Regular.ttf",
                "font[zh_CN]": "NotoSansSC-Regular.ttf",
                "font[zh_HK]": "NotoSansHK-Regular.ttf",
                "font[ko_KR]": "NotoSansKR-Regular.ttf",
                "font[ja_JP]": "NotoSansJP-Regular.ttf",
                "area": [0.0, 0.925, 0.95, 0.99],
                "font-scale": "auto*1.25",
                "font-scale[1920x1152]": 3.0,
                "font-scale[1920x1080]": 3.0,
                "font-scale[1280x800]": 2.0,
                "font-scale[1280x720]": 1.9,
                "font-scale[1024x768]": 1.7,
                "font-scale[960x720]": 1.6,
                "font-scale[960x544]": 1.4,
                "font-scale[720x720]": 1.4,
                "font-scale[854x480]": 1.3,
                "font-scale[720x480]": 1.1,
                "font-scale[640x480]": 1.1,
                "font-scale[480x320]": 0.75,
                "font-size": 16,
                "font-color": [ 0, 0, 0 ],
                "align": "midright",
                "bar": [_("Please wait.")],
            },
        }
    ## ^^^^^^^^ HARD CODED - DO NOT TOUCH ^^^^^^^^


    ## Before any section, wherever it is in the file (a colour scheme's #base is added last).
    ## Named sets of region keys: "style": "caption" in a region starts it from #styles' "caption".
    styles = {}
    for style_name, style_data in theme_data.get("#styles", {}).items():
        style_name, requirements = extract_requirements(style_name)
        if isinstance(style_data, dict) and harbourmaster.match_requirements(capabilities, requirements):
            styles[style_name] = style_data
    base_data = theme_styled(theme_data.get("#base", {}), styles)

    for section_name, section_data in theme_data.items():
        if section_name.startswith('#'):
            if section_name == "#base":
                pass

            elif section_name == "#resources":
                logger.debug("- loading resources:")
                for resource_name, resource_data in section_data.items():
                    resource_set_name = resource_data.get("name", resource_name)

                    if resource_name.lower().rsplit('.', 1)[-1] in ('jpg', 'png', 'svg'):
                        success = gui.images.load_data(resource_name, resource_data) is None and 'FAIL' or 'OKAY'

                        if resource_set_name != resource_name:
                            logger.debug(f"  - loading image {resource_name} as {resource_set_name} - [{success}]")
                        else:
                            logger.debug(f"  - loading image {resource_name} - [{success}]")

                    elif resource_name.lower().rsplit('.', 1)[-1] in ('ogg', 'wav', 'mp3', 'mod'):
                        success = gui.sounds.load(resource_name, resource_set_name) is None and 'FAIL' or 'OKAY'

                        if resource_set_name != resource_name:
                            logger.debug(f"  - loading sound {resource_name} as {resource_set_name} - [{success}]")
                        else:
                            logger.debug(f"  - loading sound {resource_name} - [{success}]")

            elif section_name == "#elements":
                logger.debug("- loading elements:")
                for element_name, element_data in section_data.items():
                    element_name, requirements = extract_requirements(element_name)
                    if not harbourmaster.match_requirements(capabilities, requirements):
                        continue

                    elements[element_name] = element_data

                    last_value = None
                    for element_key, element_value in element_data.items():
                        element_key, requirements = extract_requirements(element_key)
                        if element_key != 'area':
                            continue

                        if not harbourmaster.match_requirements(capabilities, requirements):
                            continue

                        last_value = element_value

                    if last_value is not None:
                        gui.default_rects.make_rect(element_data.get('parent', 'root'), element_name, last_value)

            elif section_name == "#pallet":
                logger.debug("- loading pallet:")
                for pallet_name, pallet_value in section_data.items():
                    gui.pallet[pallet_name] = pallet_value

            elif section_name == "#override":
                logger.debug("- loading override:")
                for override_name, override_value in section_data.items():
                    gui.override[override_name] = override_value

            elif section_name == "#animations":
                logger.debug("- defining animations")
                for animation_name, animation_options in section_data.items():
                    gui.animations.add_animation(animation_name, animation_options)

        else:
            section_name, requirements = extract_requirements(section_name, strict=True)
            if requirements is not None:
                if not harbourmaster.match_requirements(capabilities, requirements):
                    logger.debug(f"Not matched: {section_name} -> {capabilities}, {requirements}")
                    continue

                if section_name not in sections:
                    logger.error(f"{section_name} not yet defined, skipping.")
                    continue

                ## Changes the regions it has, the section keeps the rest ("main_menu[640x480]").
                logger.debug(f"  - loading section {section_name}")
                merged = dict(sections[section_name])
                for region_name, region_data in theme_apply(gui, section_data, {}, elements, styles).items():
                    merged[region_name] = theme_merge(merged.get(region_name, {} if region_name.startswith('#') else base_data), region_data)

                sections[section_name] = merged
            else:
                logger.debug(f"  - loading section {section_name}")
                sections[section_name] = theme_apply(gui, section_data, base_data, elements, styles)

    # if harbourmaster.HM_TESTING:
    #     with open('debug.json', 'w') as fh:
    #         json.dump(sections, fh, indent=4)

    if 'themes_list' not in sections:
        ## Temporary Hack
        sections['themes_list'] = copy.deepcopy(sections['option_menu'])
        sections['themes_list']['themes_list'] = sections['themes_list']['option_list']
        del sections['themes_list']['option_list']

    if 'runtime_list' not in sections:
        ## Temporary Hack
        sections['runtime_list'] = copy.deepcopy(sections['option_menu'])
        sections['runtime_list']['runtime_list'] = sections['runtime_list']['option_list']
        del sections['runtime_list']['option_list']

    if 'featured_ports_list' not in sections:
        ## Temporary Hack
        sections['featured_ports_list'] = copy.deepcopy(sections['option_menu'])

    if 'featured_ports' not in sections:
        ## Temporary Hack
        sections['featured_ports'] = copy.deepcopy(sections['ports_list'])

    ## Themes made before the port links and theme editor screens: made from their themes list.
    ## (Without a screenshot region there, the scenes show their own plain screen.)
    for section_name, mode in (('port_links', 'links'), ('theme_server', 'server')):
        if section_name not in sections and 'themes_list' in sections:
            section = section_from_themes_list(sections['themes_list'], mode)
            if section is not None:
                logger.debug(f"  - {section_name} made from themes_list")
                sections[section_name] = section

    ## A port's instructions, full screen: themes made before it get it from their messages window.
    if 'port_instructions' not in sections and 'message_window' in sections:
        section = section_from_message_window(sections['message_window'])
        if section is not None:
            logger.debug("  - port_instructions made from message_window")
            sections['port_instructions'] = section



    return sections


def section_from_message_window(section):
    """
    The port instructions screen of a theme that has none, from its messages window (every
    theme has one): its message_text, scrolling through the instructions, without the
    progress bar. None if it has no message_text.
    """
    out = {}
    found = False
    dropped = set()
    for name, data in section.items():
        if not isinstance(data, dict):
            out[name] = data
            continue
        tag = data.get('tag', name)
        ## The download's own: its bar, the panel behind it (progress_bar_back), text showing
        ## how far it's got, and whatever sits on those.
        if ('progress' in name or tag == 'progress_bar' or 'system.progress' in json.dumps(data)
                or data.get('parent') in dropped):
            dropped.add(name)
            continue
        data = copy.deepcopy(data)
        if tag == 'message_text':
            for key in [key for key in data if key.split('[')[0] in ('autoscroll', 'text', 'list', 'bar')]:
                del data[key]
            for key in [key for key in data if key.split('[')[0] == 'align']:
                del data[key]
            data.update({'tag': 'port_instructions', 'text': "{port_instructions.text}",
                         'text-wrap': True, 'scrollable': True, 'align': 'topleft'})
            found = True
        out[name] = data
    return out if found else None


class Theme:
    def __init__(self, theme_dir):
        self.theme_dir = theme_dir

        self.theme_file = theme_dir / "theme.json"

        if not self.theme_file.is_file():
            raise ValueError(f"{self.theme_file} not found.")

        ## Cut off (a download, a full SD card) or hand edited: callers skip it.
        with open(self.theme_file, 'r') as fh:
            self.theme_data = harbourmaster.json_safe_load(fh)

        if not isinstance(self.theme_data, dict):
            raise ValueError(f"{self.theme_file} is broken.")

        self.__screenshot = None

    @property
    def name(self):
        return self.theme_data.get("#info", {}).get("name", '')

    @property
    def creator(self):
        return self.theme_data.get("#info", {}).get("creator", '')

    @property
    def description(self):
        return self.theme_data.get("#info", {}).get("description", '')

    @property
    def screenshot(self):
        if self.__screenshot is not None:
            return self.__screenshot

        for screenshot_name in ("screenshot.png", "screenshot.jpg"):
            screenshot_file = self.theme_dir / screenshot_name
            if screenshot_file.is_file():
                self.__screenshot = screenshot_file
                return screenshot_file

        return None

    @property
    def schemes(self):
        return [
            scheme_name
            for scheme_name in self.theme_data.get("#schemes", {})
            if not scheme_name.startswith('#')]


    @property
    def layouts(self):
        return theme_layouts(self.theme_data)

    def gui_init(self, gui, color_scheme=None, layout=None):
        gui.resources.add_path(self.theme_dir)
        return theme_load(gui, self.theme_file, color_scheme, layout)


class ThemeDownloader(harbourmaster.source.BaseSource):
    """
    The list of downloadable themes, from the PortMaster-Themes GitHub release.

    Themes themselves are installed by HarbourMaster.install_port() from their url,
    this only keeps the list (and preview images) up to date in config/themes.json.
    """
    ## Matches the cache version written before this stopped being a GitHubRawReleaseV1.
    VERSION = 4

    RELEASE_URL = "https://github.com/PortsMaster/PortMaster-Themes/releases/latest/download/"

    DEFAULT_DATA = {
        "prefix": "theme",
        "api": "GitHubRawReleaseV1",
        "name": "PortMaster Themes",
        "url": "https://api.github.com/repos/PortsMaster/PortMaster-Themes/releases/latest",
        "last_checked": None,
        "version": 1,
        "data": {}
        }

    def __init__(self, gui, engine):
        self.gui = gui
        self.engine = engine

        config_file = self.gui.hm.cfg_dir / "themes.json"
        ## Broken or missing keys: what's missing comes from the defaults.
        config_data = {**self.DEFAULT_DATA, **harbourmaster.json_load_dict(config_file)}

        self._themes = None

        super().__init__(self.gui.hm, config_file, config_data)

    def load(self):
        self._data = self._config.setdefault('data', {}).setdefault('data', {})
        self._info = self._config.setdefault('data', {}).setdefault('info', {})

    def save(self):
        with self._file_name.open('w') as fh:
            json.dump(self._config, fh, indent=4)

    def update(self):
        self.hm.callback.message(" - {}".format(_("Updating")))

        self._data = {}
        self._info = {}
        self._themes = None

        if self._did_update:
            self.hm.callback.message(" - {}".format(_("Up to date already")))
            return

        self.hm.callback.message("  - {}".format(_("Fetching latest info")))

        ## themes.json from the latest release, with the ETag of the last download (a 304 when it's the same), not
        ## the GitHub API (60 requests an hour per IP address). The theme zips and images are next to it.
        ## config['url'] (the API) is left for older PortMasters.
        validators = self._config.get('validators') if self._config.get('version') == self.VERSION else None
        if not self._config.get('data', {}).get('info'):
            validators = None

        themes_data, validators = net.fetch_json_if_changed(self.RELEASE_URL + 'themes.json', validators)
        if themes_data is None:
            self.load()
            return

        if themes_data is net.NOT_MODIFIED:
            self.load()
            ## Images that failed to download last time.
            if self._images_md5 is None:
                self._update_images()

        else:
            themes = themes_data.get('themes') if isinstance(themes_data, dict) else None
            if not isinstance(themes, dict):
                logger.error(f"Bad themes.json: {themes_data!r:.200}")
                self.load()
                return

            for name in ('themes.json', 'images.zip', 'images.zip.md5'):
                self._data[name] = {'name': name, 'size': 0, 'url': self.RELEASE_URL + name}

            for theme_name, theme_info in themes.items():
                if isinstance(theme_info, dict) and isinstance(theme_info.get('file'), str):
                    file_name = theme_info['file']
                    self._data[self.clean_name(file_name)] = {'name': file_name, 'size': 0, 'url': self.RELEASE_URL + file_name}

            self._info = themes
            self._config.setdefault('data', {})['info'] = self._info
            self._update_images()

        self._config['version'] = self.VERSION
        self._config.setdefault('data', {})['data'] = self._data
        self._config['data']['info'] = self._info
        self._config['last_checked'] = datetime.datetime.now().isoformat()
        self._config['validators'] = validators

        self.save()
        self._did_update = True
        self.hm.callback.message("  - {}".format(_("Done.")))

    def _update_images(self):
        """
        Fetch the theme preview images if they changed.
        """
        self.hm.callback.message("  - {}".format(_("Fetching info")))

        if 'images.zip' not in self._data:
            return

        images_url_md5 = self._data['images.zip.md5']['url']
        images_url_zip = self._data['images.zip']['url']

        images_md5 = net.fetch_text(images_url_md5)
        if images_md5 is None:
            logger.warning(f"Unable to download {images_url_md5}")
            return

        images_md5 = images_md5.strip()
        if self._images_md5 is None or images_md5 != self._images_md5:
            logger.debug(f"images_md5={images_md5}, self.images_md5={self._images_md5}")
            images_zip = net.download(self.hm.temp_dir / "images.zip", images_url_zip, images_md5, callback=self.hm.callback)
            if images_zip is None:
                logger.warning(f"Unable to download {images_url_zip}")
                return

            images_to_delete = {
                file_name
                for file_name in self._images_dir.iterdir()
                if file_name.suffix in ('.png', '.jpg')}

            with zipfile.ZipFile(images_zip, 'r') as zf:
                for zip_name in zf.namelist():
                    if zip_name.casefold().rsplit('.')[-1] not in ('jpg', 'png'):
                        continue

                    file_name = self._images_dir / self.clean_name(zip_name.rsplit('/', 1)[-1])
                    if file_name not in images_to_delete:
                        logger.debug(f"adding {file_name}")

                    with open(file_name, 'wb') as fh:
                        fh.write(zf.read(zip_name))

                    if file_name in images_to_delete:
                        images_to_delete.remove(file_name)

            for image_to_delete in images_to_delete:
                logger.debug(f"removing {image_to_delete}")
                image_to_delete.unlink()

            self._images_md5_file.write_text(images_md5)
            self._images_md5 = images_md5

    def get_theme_list(self):
        if self._themes is not None:
            return self._themes

        themes = {}
        for theme_name, theme_info in self._info.items():
            if theme_name == 'default_theme':
                continue

            new_info = {
                'name': theme_info['name'],
                'creator': theme_info['creator'],
                'description': theme_info.get('description', ''),
                'image': None,
                'theme': None,
                'directory': self.engine.get_theme_dir(theme_name),
                'url': self._data[self.clean_name(theme_info['file'])]['url'],
                'md5': theme_info['md5'],
                'selected': False,
                }

            if theme_info['image'] is not None:
                image_file = self._images_dir / self.clean_name(theme_info['image'])
                if image_file.is_file():
                    new_info['image'] = image_file

            themes[theme_name] = new_info

        self._themes = themes
        return themes


class ThemeEngine:
    def __init__(self, gui, force_theme=None, force_scheme=None, force_layout=None):
        self.gui = gui
        ## Instead of the config's, eg: the theme server's renderers.
        self.force_theme = force_theme
        self.force_scheme = force_scheme
        self.force_layout = force_layout

    def get_pm_config(self):
        cfg_dir = harbourmaster.HM_TOOLS_DIR / "PortMaster"
        cfg_file = cfg_dir / "config" / "config.json"
        cfg_data = {}

        if self.gui.hm is None:
            if cfg_file.is_file():
                cfg_data = harbourmaster.json_load_dict(cfg_file)
        else:
            cfg_data = self.gui.hm.cfg_data

        return cfg_data

    def get_current_theme(self):
        """
        Returns the name of the current theme
        """
        if self.force_theme is not None:
            return self.force_theme

        cfg_data = self.get_pm_config()

        cfg_data.setdefault("theme", "default_theme")
        if not self.get_theme_dir(cfg_data["theme"]).is_dir():
            logger.error(f"Unable to find theme '{cfg_data['theme']}', setting to 'default_theme'")
            cfg_data["theme"] = "default_theme"

        elif not (self.get_theme_dir(cfg_data["theme"]) / "theme.json").is_file():
            logger.error(f"Unable to find theme '{cfg_data['theme']}', setting to 'default_theme'")
            cfg_data["theme"] = "default_theme"

        elif cfg_data["theme"] != "default_theme" and not self._theme_loads(cfg_data["theme"]):
            ## Otherwise PortMaster wouldn't start again until the theme was deleted by hand.
            logger.error(f"Unable to load theme '{cfg_data['theme']}', setting to 'default_theme'")
            cfg_data["theme"] = "default_theme"

        return cfg_data["theme"]

    def _theme_loads(self, theme_name):
        try:
            self.get_theme(theme_name)

        except ValueError:
            return False

        return True

    def get_current_theme_scheme(self):
        """
        Returns the colour scheme of the current theme
        """
        if self.force_scheme is not None:
            return self.force_scheme

        cfg_data = self.get_pm_config()
        return cfg_data.setdefault("theme-scheme", None)

    def get_current_theme_layout(self):
        """The layout chosen in Options (None: the theme's default), or the forced one."""
        if self.force_layout is not None:
            return self.force_layout

        return self.get_pm_config().setdefault("theme-layout", None)

    def get_theme_layouts_list(self, theme_name=None):
        return self.get_theme(theme_name or self.get_current_theme()).layouts

    def get_theme_dir(self, theme_name):
        cfg_dir = harbourmaster.HM_TOOLS_DIR / "PortMaster"

        if theme_name == "default_theme":
            return PYLIB_PATH / theme_name

        else:
            return cfg_dir / "themes" / theme_name

    def get_theme(self, theme_name):
        return Theme(self.get_theme_dir(theme_name))

    def get_theme_info(self, theme_name):
        theme = self.get_theme(theme_name)

        new_info = {
            'name': theme.name,
            'creator': theme.creator,
            'description': theme.description,
            'image': None,
            'theme': theme,
            'directory': self.get_theme_dir(theme_name),
            'url': None,
            'md5': None,
            'selected': (theme.name == self.get_current_theme()),
            'status': "Installed",
            }

        if theme_name == 'default_theme':
            ## Empty md5sum :D
            new_info['md5'] = "d41d8cd98f00b204e9800998ecf8427e"

        elif (new_info['directory'] / 'theme.md5').is_file():
            new_info['md5'] = (new_info['directory'] / 'theme.md5').read_text().strip()

        for image_name in ('screenshot.jpg', 'screenshot.png'):
            if (new_info['directory'] / image_name).is_file():
                new_info['image'] = new_info['directory'] / image_name
                break

        return new_info

    def get_themes_list(self, download_themes=None):
        cfg_dir = harbourmaster.HM_TOOLS_DIR / "PortMaster"

        ## Build up our list of themes.
        themes = {
            "default_theme": self.get_theme_info("default_theme"),
            }

        ## Load local ones
        for theme_file in (cfg_dir / "themes").glob("*/theme.json"):
            theme_name = theme_file.parent.name
            try:
                theme_info = self.get_theme_info(theme_name)

            except ValueError as err:
                logger.error(f"Skipping theme {theme_name}: {err}")
                continue

            themes[theme_name] = theme_info

        if download_themes is not None:
            ## And download ones
            for theme_name, theme_info in download_themes.items():
                if theme_name in themes:
                    old_info = themes[theme_name]

                    old_info['url'] = theme_info['url']

                    if old_info['md5'] != theme_info['md5']:
                        old_info['status'] = "Update Available"

                    if old_info['image'] is None and theme_info['image'] is not None:
                        old_info['image'] = theme_info['image']

                else:
                    themes[theme_name] = theme_info.copy()
                    themes[theme_name]['status'] = "Not Installed"

        # print(themes)
        ## Finally sort the themes by name, but keep the default_theme at the top always.
        new_themes = {}
        for theme_name in sorted(themes, key=lambda theme_name: (
                    theme_name != 'default_theme',
                    themes[theme_name]['name'].lower())):
            new_themes[theme_name] = themes[theme_name]

        return new_themes

    def get_theme_schemes_list(self, theme_name=None):
        if theme_name is None:
            theme_name = self.get_current_theme()

        theme = self.get_theme(theme_name)

        return theme.schemes

    def gui_init(self):
        theme_name = self.get_current_theme()
        scheme = self.get_current_theme_scheme()
        layout = self.get_current_theme_layout()

        try:
            return self.get_theme(theme_name).gui_init(self.gui, scheme, layout)

        except Exception:
            ## A custom theme that doesn't load (eg: no option_menu section) would stop
            ## PortMaster starting every time: use the default theme. Not when one is
            ## forced (the theme editor shows what's wrong with it).
            if self.force_theme is not None or theme_name == "default_theme":
                raise

            logger.exception(f"Unable to load theme {theme_name!r}, using the default theme.")
            self.get_pm_config()["theme"] = "default_theme"
            self.gui.resources.remove_path(self.get_theme_dir(theme_name))
            return self.get_theme("default_theme").gui_init(self.gui, None)
