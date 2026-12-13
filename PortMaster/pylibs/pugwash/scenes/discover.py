# SPDX-License-Identifier: MIT
#
# Discover: ports to try, as shelves (Trending, New & Popular, Top This Month, one per genre ...) from
# PortMaster-Info's download charts (port_trends.json). The selected port fills the top of the screen;
# UP/DOWN moves between shelves, LEFT/RIGHT along one, Y between all ports / Ready to Run / needs
# game files. Themes without a "discover" section keep the Featured Ports screens instead.

from harbourmaster.i18n import _
from .base import BaseScene
from .port_info import PortInfoScene


def discover_mode_names():
    return {
        'all':   _("All Ports"),
        'rtr':   _("Ready to Run"),
        'files': _("Files Required"),
        }


class DiscoverScene(BaseScene):
    MODES = ('all', 'rtr', 'files')

    ## Screenshots loaded ahead either side of the selection, and on the shelves next to it.
    PRELOAD = 4

    def __init__(self, gui):
        super().__init__(gui)
        self.scene_title = _("Discover")

        self.load_regions("discover", ['shelf_list'])
        self.shelf_list = self.tags['shelf_list']
        ## Optional: the next shelf's tiles under this one, to show there's more below. It takes no input.
        self.next_list = self.tags.get('next_shelf_list')
        ## Optional: All Ports / Ready to Run / Files Required as a row of tiles, the one in use selected (Y).
        ## It takes no input either.
        self.mode_list = self.tags.get('mode_list')
        self.preview_lists = [region for region in (self.next_list, self.mode_list) if region is not None]

        self.mode = 'all'
        if self.gui.hm is not None and self.gui.hm.cfg_data.get('discover_mode') in self.MODES:
            self.mode = self.gui.hm.cfg_data['discover_mode']

        self.shelves = []
        self.shelf_index = 0
        ## Where each shelf was left, by its id, so going back to it lands on the same port.
        self.positions = {}
        self.port_list = []
        self.all_ports = {}
        self.last_port = -1

        self.load_shelves()

    ## The data.
    def load_shelves(self):
        shelf_id = self.shelves[self.shelf_index]['id'] if self.shelves else None

        self.shelves = self.gui.hm.discover_shelves(self.mode) if self.gui.hm is not None else []

        ## Stay on the same shelf when the mode changes, if it's still there.
        self.shelf_index = 0
        for index, shelf in enumerate(self.shelves):
            if shelf['id'] == shelf_id:
                self.shelf_index = index
                break

        modes = discover_mode_names()
        self.gui.set_data('discover.mode', modes[self.mode])
        if self.mode_list is not None:
            self.mode_list.list = [modes[mode] for mode in self.MODES]
            self.mode_list.selected = self.MODES.index(self.mode)
            self.mode_list.grid_start_row = 0

        self.set_buttons({'A': _('Details'), 'B': _('Back'), 'Y': _('Filter')})
        self.show_shelf()

    def next_mode(self):
        return self.MODES[(self.MODES.index(self.mode) + 1) % len(self.MODES)]

    def port_image(self, ports, index):
        if index < 0 or index >= len(ports):
            return None

        return str(self.gui.get_port_image(ports[index]))

    def show_shelf(self):
        if len(self.shelves) == 0:
            self.port_list = []
            self.all_ports = {}
            self.shelf_list.list = [_("NO PORTS")]
            self.shelf_list.list_image = None
            self.shelf_list.selected = 0
            if self.next_list is not None:
                self.next_list.list = []

            self.gui.set_data('discover.shelf', _("Nothing to show"))
            self.gui.set_data('discover.shelf_description', _("Download ports first."))
            self.gui.set_data('discover.next_shelf', "")
            self.gui.set_data('discover.position', "")
            self.gui.set_data('discover.downloads', "")
            self.gui.set_data('discover.rtr', "")
            self.gui.set_data('discover.files', "")
            self.gui.set_port_info(None, {})
            self.last_port = -1
            return

        shelf = self.shelves[self.shelf_index]
        self.all_ports = shelf['ports']
        self.port_list = list(shelf['ports'])

        ports = self.port_list
        self.shelf_list.list = [self.all_ports[name]['attr']['title'] for name in ports]
        self.shelf_list.list_image = lambda index: self.port_image(ports, index)
        self.shelf_list.grid_start_row = 0
        self.shelf_list.selected = min(self.positions.get(shelf['id'], 0), len(ports) - 1)

        self.gui.set_data('discover.shelf', shelf['name'])
        self.gui.set_data('discover.shelf_description', shelf['description'])

        next_shelf = self.shelves[self.shelf_index + 1] if self.shelf_index + 1 < len(self.shelves) else None
        self.gui.set_data('discover.next_shelf', next_shelf['name'] if next_shelf else "")
        if self.next_list is not None:
            next_ports = list(next_shelf['ports']) if next_shelf else []
            self.next_list.list = [next_shelf['ports'][name]['attr']['title'] for name in next_ports]
            self.next_list.list_image = lambda index: self.port_image(next_ports, index)
            self.next_list.grid_start_row = 0
            self.next_list.selected = 0

        ## The first screenshots of the shelves either side, so moving there shows them straight away.
        for other in (self.shelf_index - 1, self.shelf_index + 1):
            if 0 <= other < len(self.shelves):
                for name in list(self.shelves[other]['ports'])[:self.PRELOAD]:
                    self.gui.images.load(str(self.gui.get_port_image(name)))

        self.last_port = -1
        self.show_port()

    def show_port(self):
        if len(self.port_list) == 0:
            return

        self.last_port = self.shelf_list.selected
        self.positions[self.shelves[self.shelf_index]['id']] = self.last_port

        port_name = self.port_list[self.last_port]
        port_info = self.all_ports[port_name]
        self.gui.set_port_info(port_name, port_info)

        self.gui.set_data('discover.position', f"{self.last_port + 1} / {len(self.port_list)}")
        ## One of the two is "Y": a theme shows a Ready to Run or a Files Required badge.
        rtr = bool(port_info.get('attr', {}).get('rtr', False))
        self.gui.set_data('discover.rtr', "Y" if rtr else "")
        self.gui.set_data('discover.files', "" if rtr else "Y")

        downloads = self.gui.hm.port_trend(port_name, 'd7') if self.gui.hm is not None else 0
        self.gui.set_data(
            'discover.downloads',
            _("{downloads} downloads this week").format(downloads=f"{downloads:,}") if downloads else "")

        ## The hero shows the port's full screenshot: the neighbours' get decoding before they're needed.
        for offset in range(1, self.PRELOAD + 1):
            for index in (self.last_port + offset, self.last_port - offset):
                if 0 <= index < len(self.port_list):
                    self.gui.images.load(self.port_image(self.port_list, index))

    ## For PortInfoScene: its previous / next port buttons move along the shelf.
    def select_next_port(self):
        if len(self.port_list) == 0:
            return None

        self.shelf_list.selected = (self.shelf_list.selected + 1) % len(self.port_list)
        self.show_port()
        return self.port_list[self.last_port]

    def select_prev_port(self):
        if len(self.port_list) == 0:
            return None

        self.shelf_list.selected = (self.shelf_list.selected - 1) % len(self.port_list)
        self.show_port()
        return self.port_list[self.last_port]

    ## Input.
    def move_shelf(self, step):
        target = self.shelf_index + step
        if target < 0 or target >= len(self.shelves):
            return False

        self.shelf_index = target
        self.show_shelf()
        self.gui.sounds.play(self.shelf_list.click_sound, volume=self.shelf_list.click_sound_volume)
        return True

    def do_update(self, events):
        for region in self.regions:
            ## The next shelf's tiles and the mode row only show things: they take no input.
            if region not in self.preview_lists:
                region.update()

        if len(self.port_list) > 0 and self.last_port != self.shelf_list.selected:
            self.show_port()

        if any(events.was_pressed(button) for button in ('UP', 'L_UP', 'R_UP')):
            self.move_shelf(-1)
            return True

        if any(events.was_pressed(button) for button in ('DOWN', 'L_DOWN', 'R_DOWN')):
            self.move_shelf(1)
            return True

        if events.was_pressed('Y'):
            self.button_activate()
            self.mode = self.next_mode()
            if self.gui.hm is not None:
                self.gui.hm.cfg_data['discover_mode'] = self.mode
            self.load_shelves()
            return True

        if events.was_pressed('A') and len(self.port_list) > 0:
            self.button_activate()
            self.gui.push_scene('port_info', PortInfoScene(self.gui, self.port_list[self.last_port], 'install', self))
            return True

        if events.was_pressed('B'):
            self.button_back()
            self.gui.pop_scene()
            return True

        return False
