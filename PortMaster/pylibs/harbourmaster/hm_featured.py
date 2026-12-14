# SPDX-License-Identifier: MIT

from harbourmaster.i18n import _


def _is_file(path):
    ## A name from a downloaded file can be one the file system refuses (too long, bad bytes).
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


## Ports per Discover shelf.
DISCOVER_SHELF_LENGTH = 20

## A shelf with fewer ports than this (on this device, with the Ready to Run choice) isn't shown.
DISCOVER_SHELF_MIN = 3

## port_trends.json is used while it's at most this old; after that (the job stopped), the built-in shelves.
DISCOVER_MAX_AGE_DAYS = 30

## The Ready to Run choice (Y on the Discover screen): extra port filters for every shelf.
DISCOVER_MODES = {
    'all': [],
    'rtr': ['rtr'],
    'files': ['!rtr'],
    }


def discover_shelf_text(shelf):
    """
    A shelf's name and description in the user's language: PortMaster-Info's shelves are in English, so the ones
    PortMaster knows (by id) are translated here; others are shown as they come.
    """
    known = {
        'trending': (_("Trending"), _("Top trending ports in the last 7 days.")),
        'new':      (_("New & Popular"), _("The most downloaded new ports.")),
        'week':     (_("Popular This Week"), _("The most downloaded ports in the last 7 days.")),
        'month':    (_("Top This Month"), _("The most downloaded ports in the last 30 days.")),
        'rtr':      (_("Top Ready to Run"), _("Popular ports that need no game files.")),
        'all-time': (_("All-Time Top"), _("The most downloaded ports ever.")),
        'added':    (_("Recently Added"), _("The newest ports.")),
        'updated':  (_("Recently Updated"), _("Ports with a new version.")),
        'potm':     (_("Port of the Month"), _("PortMaster's Port of the Month picks, newest first.")),
        'halloween': (_("Halloween"), _("Spooky ports for Halloween.")),
        'christmas': (_("Christmas"), _("Festive ports for the holidays.")),
        }
    genres = {
        'action': _("Action"), 'adventure': _("Adventure"), 'arcade': _("Arcade"), 'casino/card': _("Casino/Card"),
        'fps': _("First Person Shooter"), 'platformer': _("Platformer"), 'puzzle': _("Puzzle"), 'racing': _("Racing"),
        'rhythm': _("Rhythm"), 'rpg': _("Role Playing Game"), 'simulation': _("Simulation"), 'sports': _("Sports"),
        'strategy': _("Strategy"), 'visual novel': _("Visual Novel"),
        }

    shelf_id = shelf['id']
    if shelf_id in known:
        return known[shelf_id]

    if shelf_id.startswith('genre-') and shelf_id[6:] in genres:
        return genres[shelf_id[6:]], _("The most downloaded {genre} ports.").format(genre=genres[shelf_id[6:]])

    return shelf['name'], shelf['description']


class FeaturedMixin:
    """
    HarbourMaster methods: the Discover screen's shelves, from PortMaster-Info's download charts
    (port_trends.json), and Featured Ports made from them for themes without Discover.
    """

    def _featured_screenshot(self, port_names):
        """The first of these ports' screenshots there is, for a list's picture; "" if none."""
        for port_name in port_names:
            images = self.port_images(port_name)
            if isinstance(images, dict) and images.get('screenshot') is not None and _is_file(images['screenshot']):
                return str(images['screenshot'])

        return ""

    def featured_ports(self, pre_load=False):
        """
        Featured Ports, for themes without the Discover screen, made from the same shelves: each as a list (its
        top port's screenshot as its picture), the genres in a Genres menu. [{"name", "description", "image",
        "type": "ports", "ports": {name: port info}} or {..., "type": "category", "children": [...]}].
        (PortMaster-Info's hand-made featured_ports.json is no longer read; older PortMasters still use it.)
        """
        lists, genres = [], []
        for shelf in self.discover_shelves('all'):
            item = {
                'name': shelf['name'],
                'description': shelf['description'],
                'image': self._featured_screenshot(shelf['ports']),
                'type': 'ports',
                'ports': shelf['ports'],
                }
            (genres if shelf['id'].startswith('genre-') else lists).append(item)

        if genres:
            lists.append({
                'name': _("Genres"),
                'description': _("The most downloaded ports in each genre."),
                'image': genres[0]['image'],
                'type': 'category',
                'children': genres,
                })

        return lists

    def _discover_builtin_shelves(self):
        """Shelves for when there's no (fresh) port_trends.json: first run, offline, or the charts job stopped."""
        shelves = [
            {'id': 'added', 'name': "Recently Added", 'description': "", 'field': 'added', 'filters': []},
            {'id': 'all-time', 'name': "All-Time Top", 'description': "", 'field': 'downloads', 'filters': []},
            {'id': 'updated', 'name': "Recently Updated", 'description': "", 'field': 'updated', 'filters': []},
            ]
        for genre in ('action', 'platformer', 'puzzle', 'rpg', 'arcade', 'adventure', 'strategy', 'fps', 'racing',
                      'simulation', 'sports', 'visual novel', 'casino/card', 'rhythm'):
            shelves.append({'id': 'genre-' + genre, 'name': genre, 'description': "", 'field': 'downloads', 'filters': [genre]})

        return shelves

    def _discover_value(self, port_name, port_info, field):
        """What a shelf ranks a port by (bigger first); None leaves the port off the shelf."""
        if field == 'added':
            return port_info.get('source', {}).get('date_added') or None
        if field == 'updated':
            return port_info.get('source', {}).get('date_updated') or None
        if field == 'downloads':
            return self.port_downloads(port_name) or None

        value = self.port_trend(port_name, field, 0)
        return value if value > 0 else None

    def discover_shelves(self, mode='all'):
        """
        The Discover screen: [{"id", "name", "description", "ports": {port name: port info}}], each shelf's ports
        best first, only ports this device can run. mode is a DISCOVER_MODES key: all, ready to run only, or only
        the ones that need game files. Shelves from port_trends.json (PortMaster-Info decides them), or built-in
        ones without it.
        """
        shelves = []
        if self.port_trends_fresh(DISCOVER_MAX_AGE_DAYS):
            shelves = self.port_trends()['shelves']

        if not shelves:
            shelves = self._discover_builtin_shelves()

        extra = DISCOVER_MODES.get(mode, [])
        results = []
        for shelf in shelves:
            if shelf.get('ports') is not None:
                ## Hand-made: its ports in its order, the ones this device can run (and the Ready to Run choice).
                runnable = set(self.list_ports_names_new(shelf['filters'] + extra))
                ports = {}
                for port_name in shelf['ports']:
                    port_info = self.port_info(port_name) if port_name in runnable else None
                    if port_info is not None:
                        ports[port_info['name']] = port_info

                if len(ports) >= DISCOVER_SHELF_MIN:
                    name, description = discover_shelf_text(shelf)
                    results.append({'id': shelf['id'], 'name': name, 'description': description, 'ports': ports})

                continue

            ranked = []
            for port_name in self.list_ports_names_new(shelf['filters'] + extra):
                port_info = self.port_info(port_name)
                if port_info is None:
                    continue

                value = self._discover_value(port_name, port_info, shelf['field'])
                if value is None:
                    continue

                ranked.append((value, port_name, port_info))

            if len(ranked) < DISCOVER_SHELF_MIN:
                continue

            ## Best first; ties by name (the ports come from a set).
            ranked.sort(key=lambda item: item[1])
            ranked.sort(key=lambda item: item[0], reverse=True)
            name, description = discover_shelf_text(shelf)
            results.append({
                'id': shelf['id'],
                'name': name,
                'description': description,
                'ports': {info['name']: info for value, port_name, info in ranked[:DISCOVER_SHELF_LENGTH]},
                })

        return results
