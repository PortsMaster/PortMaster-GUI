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


## The built-in shelves' genres (when there are no charts), with PortMaster-Info's default names and descriptions.
DISCOVER_GENRES = {
    'action': ("Action", "The most downloaded action games in the last 30 days."),
    'platformer': ("Platformers", "The most downloaded platformers in the last 30 days."),
    'arcade': ("Arcade", "The most downloaded arcade games in the last 30 days."),
    'adventure': ("Adventure", "The most downloaded adventures in the last 30 days."),
    'puzzle': ("Puzzle", "The most downloaded puzzle games in the last 30 days."),
    'rpg': ("RPGs", "The most downloaded RPGs in the last 30 days."),
    'strategy': ("Strategy", "The most downloaded strategy games in the last 30 days."),
    'fps': ("First-Person Shooters", "The most downloaded first-person shooters in the last 30 days."),
    'racing': ("Racing", "The most downloaded racing games in the last 30 days."),
    'simulation': ("Simulation", "The most downloaded simulation games in the last 30 days."),
    'sports': ("Sports", "The most downloaded sports games in the last 30 days."),
    'visual novel': ("Visual Novels", "The most downloaded visual novels in the last 30 days."),
    'casino/card': ("Cards & Casino", "The most downloaded card and casino games in the last 30 days."),
    'rhythm': ("Rhythm", "The most downloaded rhythm games in the last 30 days."),
    }


def _discover_strings():
    """
    Never called: the English text of PortMaster-Info's default shelves (discover/shelves.json and its hand-made
    shelves) and the built-in ones, so tools/i18n.py puts them up for translation. discover_shelf_text translates a
    shelf's text when it's one of these; text edited in PortMaster-Info is shown as it is.
    """
    return (
        _("Trending"), _("Top trending ports in the last 7 days."),
        _("New & Popular"), _("The most downloaded new ports from the last 45 days."),
        _("Top This Month"), _("The most downloaded ports in the last 30 days."),
        _("Top Ready to Run"), _("Popular ports that need no game files."),
        _("All-Time Top"), _("The most downloaded ports ever."),
        _("Recently Added"), _("The newest ports."),
        _("Recently Updated"), _("Ports with a new version."),
        _("Port of the Month"), _("PortMaster's Port of the Month picks, newest first."),
        _("Halloween"), _("Spooky ports for Halloween."),
        _("Christmas"), _("Festive ports for the holidays."),
        _("Action"), _("The most downloaded action games in the last 30 days."),
        _("Platformers"), _("The most downloaded platformers in the last 30 days."),
        _("Arcade"), _("The most downloaded arcade games in the last 30 days."),
        _("Adventure"), _("The most downloaded adventures in the last 30 days."),
        _("Puzzle"), _("The most downloaded puzzle games in the last 30 days."),
        _("RPGs"), _("The most downloaded RPGs in the last 30 days."),
        _("Strategy"), _("The most downloaded strategy games in the last 30 days."),
        _("First-Person Shooters"), _("The most downloaded first-person shooters in the last 30 days."),
        _("Racing"), _("The most downloaded racing games in the last 30 days."),
        _("Simulation"), _("The most downloaded simulation games in the last 30 days."),
        _("Sports"), _("The most downloaded sports games in the last 30 days."),
        _("Visual Novels"), _("The most downloaded visual novels in the last 30 days."),
        _("Cards & Casino"), _("The most downloaded card and casino games in the last 30 days."),
        _("Rhythm"), _("The most downloaded rhythm games in the last 30 days."),
        )


def discover_shelf_text(shelf):
    """A shelf's name and description in the user's language: translated when PortMaster knows the text
    (_discover_strings), as PortMaster-Info has it otherwise."""
    return _(shelf['name']), _(shelf['description'])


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
            {'id': 'added', 'name': "Recently Added", 'description': "The newest ports.", 'field': 'added', 'filters': []},
            {'id': 'all-time', 'name': "All-Time Top", 'description': "The most downloaded ports ever.", 'field': 'downloads', 'filters': []},
            {'id': 'updated', 'name': "Recently Updated", 'description': "Ports with a new version.", 'field': 'updated', 'filters': []},
            ]
        for genre, (name, description) in DISCOVER_GENRES.items():
            shelves.append({'id': 'genre-' + genre, 'name': name, 'description': description, 'field': 'downloads', 'filters': [genre]})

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
