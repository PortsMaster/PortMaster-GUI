# SPDX-License-Identifier: MIT

from harbourmaster.i18n import _
from loguru import logger
from .util import json_safe_load


def _is_file(path):
    ## A name from a downloaded file can be one the file system refuses (too long, bad bytes).
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


def _featured_text(value):
    return value if isinstance(value, str) else ""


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
    HarbourMaster methods: Featured ports lists.
    """

    def _featured_screenshot(self, port_names):
        """The first of these ports' screenshots there is, for a list's picture; "" if none."""
        for port_name in port_names:
            images = self.port_images(port_name)
            if isinstance(images, dict) and images.get('screenshot') is not None and _is_file(images['screenshot']):
                return str(images['screenshot'])

        return ""

    def featured_from_charts(self):
        """
        Featured Ports made from the download charts (port_trends.json's shelves), for themes without the
        Discover screen: the charts as lists, the genres in a Genres menu, each showing its top port's
        screenshot. [] without (fresh) charts.
        """
        lists, genres = [], []
        for shelf in self.discover_shelves('all', builtin=False):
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

    def featured_ports(self, pre_load=False):
        ## The download charts when there are any; PortMaster-Info's hand-made lists otherwise
        ## (first start, offline), which is all older PortMasters show.
        charts = self.featured_from_charts()
        if charts:
            return charts

        featured_ports_file = self.cfg_dir / "featured_ports.json"
        featured_ports_dir = self.cfg_dir / "featured_ports/"

        if not featured_ports_dir.is_dir():
            featured_ports_dir.mkdir(0o755)

        if not featured_ports_file.is_file():
            return []

        with featured_ports_file.open('r') as fh:
            featured_ports = json_safe_load(fh)

        if not isinstance(featured_ports, list):
            return []

        return self._process_featured_ports_items(featured_ports, featured_ports_dir, pre_load)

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

    def discover_shelves(self, mode='all', builtin=True):
        """
        The Discover screen: [{"id", "name", "description", "ports": {port name: port info}}], each shelf's ports
        best first, only ports this device can run. mode is a DISCOVER_MODES key: all, ready to run only, or only
        the ones that need game files. Shelves from port_trends.json (PortMaster-Info decides them), or built-in
        ones without it (unless builtin is False: then none).
        """
        shelves = []
        if self.port_trends_fresh(DISCOVER_MAX_AGE_DAYS):
            shelves = self.port_trends()['shelves']

        if not shelves:
            if not builtin:
                return []

            shelves = self._discover_builtin_shelves()

        extra = DISCOVER_MODES.get(mode, [])
        results = []
        for shelf in shelves:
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

    def _process_featured_ports_items(self, items, featured_ports_dir, pre_load, path_prefix=""):
        results = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue

            if not isinstance(item.get('name', None), str) or item['name'] == "":
                if pre_load:
                    logger.error(f"Bad featured_ports{path_prefix}[{idx}]: Missing name")
                continue

            item_type = item.get('type', 'ports')  # Default to 'ports' for backward compatibility

            # Handle nested categories
            if item_type == 'category':
                children = item.get('children', [])
                if not isinstance(children, list):
                    if pre_load:
                        logger.error(f"Bad featured_ports{path_prefix}[{idx}]: category children must be a list")
                    continue

                processed_item = {
                    'name': item['name'],
                    'description': _featured_text(item.get('description')),
                    'image': self._process_featured_ports_image(item.get('image'), featured_ports_dir),
                    'type': 'category',
                    'children': self._process_featured_ports_items(children, featured_ports_dir, pre_load, f"{path_prefix}[{idx}].children")
                    }

                # Only include categories that have children
                if len(processed_item['children']) > 0:
                    results.append(processed_item)

            else:  # item_type == 'ports' or backward compatibility
                # Is this an older deprecated featured ports list?
                deprecated_list = item.get('deprecated', False)
                if deprecated_list:
                    continue

                # Handle port lists (backward compatible with old format)
                ports_list = item.get('ports', None)
                if ports_list is None:
                    if pre_load:
                        logger.error(f"Bad featured_ports{path_prefix}[{idx}]: Missing ports info")
                    continue

                if not isinstance(ports_list, list):
                    if pre_load:
                        logger.error(f"Bad featured_ports{path_prefix}[{idx}]: bad ports item")
                    continue

                port_list_ports = {}
                for idx2, port_name in enumerate(ports_list):
                    if not isinstance(port_name, str):
                        if pre_load:
                            logger.error(f"Bad featured_ports{path_prefix}[{idx}]['ports'][{idx2}]: not a port name")
                        continue

                    port_info = self.port_info(port_name)
                    if port_info is None:
                        if pre_load:
                            logger.error(f"Bad featured_ports{path_prefix}[{idx}]['ports'][{idx2}]: unknown port {port_name}")
                        continue

                    # Only show ports in here that are possible to install.
                    if not self.match_requirements(port_info):
                        continue

                    port_list_ports[port_info['name']] = port_info

                if len(port_list_ports) == 0:
                    # Don't show empty featured ports.
                    continue

                processed_item = {
                    'name': item['name'],
                    'description': _featured_text(item.get('description')),
                    'image': self._process_featured_ports_image(item.get('image'), featured_ports_dir),
                    'type': 'ports',
                    'ports': port_list_ports,
                }

                results.append(processed_item)

        return results

    def _process_featured_ports_image(self, image_name, featured_ports_dir):
        if isinstance(image_name, str) and image_name != "":
            # image_url = self.PORT_INFO_URL + image_name
            image_file = featured_ports_dir / image_name.rsplit('/', 1)[-1]

            if not _is_file(image_file):
                ## We no longer download here, it is now done in load_info.
                # download_info = download(image_file, image_url, callback=self.callback, no_check=True)
                # if download_info is None:
                return ""

            return str(image_file)
        return ""
