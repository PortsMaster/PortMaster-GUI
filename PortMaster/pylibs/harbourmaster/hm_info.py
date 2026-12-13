# SPDX-License-Identifier: MIT

import datetime
import shutil
import zipfile
from harbourmaster.i18n import _
from loguru import logger
from .info import is_safe_port_item
from .util import calculate_git_blob_sha_data, calculate_git_blob_sha_file, datetime_compare, download, fetch_data, fetch_text, json_safe_load, json_safe_loads, name_cleaner


def _is_port_name(name):
    ## Ports are looked up by their cleaned name, so there has to be one.
    return isinstance(name, str) and name_cleaner(name).strip('.') != ""


def _str_or_strs(value, is_valid=lambda item: isinstance(item, str)):
    ## "x" or ["x", "y"], as get_dict_list() reads them; None when there's nothing usable.
    if isinstance(value, str):
        return value if is_valid(value) else None

    if isinstance(value, list):
        value = [item for item in value if is_valid(item)]
        if len(value) > 0:
            return value

    return None


def clean_ports_info(data):
    """
    ports_info.json as load_ports() reads it. It is downloaded and cached, so a bad copy
    (or a bad release of it) loses the entries it can't use instead of stopping PortMaster.
    """
    result = {"items": {}, "md5": {}, "ports": {}, "portsmd_fix": {}}
    if not isinstance(data, dict):
        return result

    ## items: {"Script.sh": "port.zip" or ["port.zip", ...]}
    if isinstance(data.get("items"), dict):
        for name, value in data["items"].items():
            value = _str_or_strs(value, _is_port_name)
            if value is not None:
                result["items"][name] = value

    if isinstance(data.get("portsmd_fix"), dict):
        for name, value in data["portsmd_fix"].items():
            value = _str_or_strs(value)
            if value is not None:
                result["portsmd_fix"][name] = value

    if isinstance(data.get("md5"), dict):
        result["md5"] = {
            md5: name
            for md5, name in data["md5"].items()
            if isinstance(name, str)}

    if isinstance(data.get("ports"), dict):
        for name, port in data["ports"].items():
            ## A port.json is written to "file", and uninstalling deletes the "items".
            if (not isinstance(port, dict) or
                    not isinstance(port.get("items"), list) or
                    not all(is_safe_port_item(item) for item in port["items"]) or
                    not is_safe_port_item(port.get("file")) or
                    not port["file"].endswith("port.json")):
                logger.warning(f"ports_info.json: skipping bad port {name!r}")
                continue

            port = dict(port)
            for port_name in (port.get("name"), name):
                if _is_port_name(port_name):
                    port["name"] = port_name
                    break

            else:
                logger.warning(f"ports_info.json: skipping port with no name {name!r}")
                continue

            result["ports"][name] = port

    return result


## The numbers port_trends.json gives each port (see PortMaster-Info's tools/port_trends.py).
PORT_TREND_FIELDS = ('d7', 'd30', 'total', 'trend', 'new')


def clean_port_trends(data):
    """
    port_trends.json from PortMaster-Info: {"as_of": date or None, "ports": {port: {field: number}}, "shelves": [...]}.
    Missing, old or broken, it's empty, and everything using it falls back to what it did before.
    """
    result = {"as_of": None, "ports": {}, "shelves": []}
    if not isinstance(data, dict):
        return result

    ## The Discover screen's shelves: {"id", "name", "description", "field", "filters"}.
    if isinstance(data.get("shelves"), list):
        for shelf in data["shelves"]:
            if not isinstance(shelf, dict):
                continue

            name, field, filters = shelf.get("name"), shelf.get("field"), shelf.get("filters", [])
            if not isinstance(name, str) or name.strip() == "" or field not in PORT_TREND_FIELDS:
                continue

            if not isinstance(filters, list) or not all(isinstance(value, str) and value for value in filters):
                continue

            shelf_id = shelf.get("id")
            description = shelf.get("description")
            result["shelves"].append({
                "id": shelf_id if isinstance(shelf_id, str) else name,
                "name": name,
                "description": description if isinstance(description, str) else "",
                "field": field,
                "filters": list(filters),
                })

    try:
        result["as_of"] = datetime.date.fromisoformat(data.get("as_of"))
    except (TypeError, ValueError):
        pass

    if isinstance(data.get("ports"), dict):
        for name, entry in data["ports"].items():
            if not _is_port_name(name) or not isinstance(entry, dict):
                continue

            fields = {
                field: entry[field]
                for field in PORT_TREND_FIELDS
                if isinstance(entry.get(field), (int, float)) and not isinstance(entry[field], bool)
                    and entry[field] == entry[field]}  ## not NaN

            if fields:
                result["ports"][name_cleaner(name)] = fields

    return result


class InfoMixin:
    """
    HarbourMaster methods: Port info files from PortMaster-Info: ports_info.json, porters.json, stats, featured ports data.
    """

    def ports_info(self):
        if self._PORTS_INFO is None:
            with open(self.cfg_dir / "ports_info.json", 'r') as fh:
                self._PORTS_INFO = clean_ports_info(json_safe_load(fh))

        return self._PORTS_INFO

    def port_downloads(self, port_name):
        if self._PORTS_DOWNLOAD is None:
            port_stats_data = {"ports": {}}

            port_stats = self.cfg_dir / "port_stats.json"
            if port_stats.is_file():
                with port_stats.open('r') as fh:
                    port_stats_data = json_safe_load(fh)

            if isinstance(port_stats_data, dict) and isinstance(port_stats_data.get("ports"), dict):
                self._PORTS_DOWNLOAD = port_stats_data["ports"]
            else:
                self._PORTS_DOWNLOAD = {}

        downloads = self._PORTS_DOWNLOAD.get(port_name, 0)
        ## Sorted by, so it has to be a number.
        if isinstance(downloads, bool) or not isinstance(downloads, int):
            return 0

        return downloads

    def port_trends(self):
        """port_trends.json, cleaned: see clean_port_trends()."""
        if self._PORTS_TRENDS is None:
            data = None
            trends_file = self.cfg_dir / "port_trends.json"
            if trends_file.is_file():
                with trends_file.open('r') as fh:
                    data = json_safe_load(fh)

            self._PORTS_TRENDS = clean_port_trends(data)

        return self._PORTS_TRENDS

    def port_trends_fresh(self, max_age_days):
        """True if port_trends.json is there and its figures are at most max_age_days old."""
        as_of = self.port_trends()["as_of"]
        if as_of is None:
            return False

        return (datetime.date.today() - as_of).days <= max_age_days

    def port_trend(self, port_name, field, default=0):
        """One of a port's port_trends.json numbers (PORT_TREND_FIELDS)."""
        return self.port_trends()["ports"].get(name_cleaner(port_name), {}).get(field, default)

    def porters(self):
        if self._PORTERS is None:
            with open(self.cfg_dir / "porters.json", 'r') as fh:
                self._PORTERS = json_safe_load(fh)

            if self._PORTERS is None:
               self._PORTERS = {}

        return self._PORTERS

    def load_info_fetch_remote(self, local_file, remote_url, remote_size, sha_source):
        """
        This function is used to fetch a remote file during load_info.
        """

        # Over 1mb we will use a progress bar.
        if remote_size > (1024 * 1024):
            temp_file = download(
                self.temp_dir / local_file.name,
                remote_url,
                callback=self.callback,
                no_check=True)

            if not temp_file:
                # Something fucked up. :|
                return False

            sha_local = calculate_git_blob_sha_file(temp_file)
            if sha_local != sha_source:
                self.callback.message(_("Download validation failed."))
                logger.error(f"File validation failed {sha_local} vs {sha_source}")
                ## Keep the old file: this went on to copy the deleted download over it.
                temp_file.unlink()
                return False

            if temp_file != local_file:
                shutil.copy2(temp_file, local_file)
                if temp_file.is_file():
                    temp_file.unlink()
            return True

        else:
            file_data = fetch_data(remote_url)

            if file_data is None:
                # Who knows...
                self.callback.message(_("Unable to download file."))
                return False

            sha_local = calculate_git_blob_sha_data(file_data)
            if sha_local != sha_source:
                self.callback.message(_("Download validation failed."))
                logger.error(f"File validation failed {sha_local} vs {sha_source}")
                return False

            with local_file.open("wb") as fh:
                fh.write(file_data)

            return True

    def load_info(self, force_load=False):
        self.callback.message("- {}".format(_("Loading Info.")))
        self.runtimes_info = None

        if self.runtimes_file.is_file():
            ## TODO: double check this shit and redo it.

            with open(self.runtimes_file, 'r') as fh:
                self.runtimes_info = json_safe_load(fh)

            ## A cut-off or corrupt runtimes.json crashed every start.
            if isinstance(self.runtimes_info, dict):
                self.list_runtimes()

        if not isinstance(self.runtimes_info, dict):
            self.runtimes_info = {}

        # These are the base files, and empty versions that are safe.
        base_check_files = [
            (
                "ports_info.json",
                '{"items": {}, "md5": {}, "ports": {}, "portsmd_fix": {}}',
                _("Fetching latest ports info data.")),
            (
                "porters.json",
                '{}',
                _("Fetching latest porters info.")),
            (
                "port_stats.json",
                '{"ports": {}, "total_downloads": 0}',
                _("Fetching latest port stats.")),
            (
                "port_trends.json",
                '{}',
                _("Fetching latest port trends.")),
            (
                "featured_ports.json",
                '[]',
                _("Fetching latest featured ports.")),
            (
                "featured_images.zip",
                None, # Doesn't matter if it doesn't exist.
                _("Fetching latest featured port images zip."))
            ]

        # Create empty files for fallback.
        for file_name, base_data, info_message in base_check_files:
            if base_data is None:
                continue

            local_file = self.cfg_dir / file_name
            if local_file.is_file():
                continue

            with open(local_file, 'w') as fh:
                fh.write(base_data)

        # And this for good luck.
        featured_ports_dir  = self.cfg_dir / "featured_ports/"
        if not featured_ports_dir.is_dir():
            featured_ports_dir.mkdir(0o755, exist_ok=True, parents=True)

        # Delete some old config keys.
        if "featured_ports_checked" in self.cfg_data:
            del self.cfg_data["featured_ports_checked"]

        if "porters_checked" in self.cfg_data:
            del self.cfg_data["porters_checked"]

        if "ports_info_checked" in self.cfg_data:
            del self.cfg_data["ports_info_checked"]

        # In offline mode, we're done!
        if self.config['offline'] or self.config['no-check']:
            return

        # Check if we are due to fetch new data.
        TIME_SINCE_CHECK = self.INFO_CHECK_INTERVAL

        if self.cfg_data.get('last-info-check', None) is not None:
            TIME_SINCE_CHECK = datetime_compare(self.cfg_data['last-info-check'])

        # Too soon?
        if TIME_SINCE_CHECK < self.INFO_CHECK_INTERVAL:
            # Too soon.
            return

        # Fetch the github api tree data for the PortMaster-Info repo.
        port_info_json_raw = fetch_text(self.PORT_INFO_JSON)
        if port_info_json_raw is None:
            # Things are broken, probably muOS, put it in offline mode.
            self.config['offline'] = True
            return

        port_info_json = json_safe_loads(port_info_json_raw)
        if port_info_json is None or not isinstance(port_info_json, dict) or 'tree' not in port_info_json:
            logger.error(f"Unable to fetch a sensible version of {self.PORT_INFO_JSON}, aborting: {port_info_json_raw}")
            return

        # Build up the database of the files.
        port_info_info = {}
        for item in port_info_json['tree']:
            if item['type'] != 'blob':
                continue

            if item['path'].startswith('.'):
                continue

            file_name = item['path']

            # Fix featured ports images local path.
            if file_name.startswith('images/'):
                file_name = 'featured_ports/' + file_name.split('/', 1)[-1]

            port_info_info[file_name] = {
                'sha':  item['sha'],
                'size': item['size'],
                'url':  self.PORT_INFO_URL + item['path'],
                'updated': False,
                }

        # Check the base files.
        for file_name, base_data, info_message in base_check_files:
            if file_name not in port_info_info:
                continue

            local_file = self.cfg_dir / file_name

            local_sha = calculate_git_blob_sha_file(local_file)
            logger.debug(f"{file_name}: {local_sha} vs {port_info_info[file_name]['sha']}")
            if local_sha == port_info_info[file_name]['sha']:
                continue

            self.callback.message("  - {}".format(info_message))

            local_file.parent.mkdir(0o755, exist_ok=True, parents=True)

            port_info_info[file_name]['updated'] = self.load_info_fetch_remote(
                local_file,
                port_info_info[file_name]['url'],
                port_info_info[file_name]['size'],
                port_info_info[file_name]['sha'])

        featured_ports_images = {}

        # Extract the featured_images.zip
        if port_info_info.get("featured_images.zip", {}).get("updated", False):
            # Updated featured_images.zip :)
            with zipfile.ZipFile(self.cfg_dir / "featured_images.zip", 'r') as zf:
                logger.info("Extracting featured_images.zip")

                for file_info in zf.infolist():
                    if file_info.filename.endswith('/'):
                        continue

                    # We only want images.
                    if not file_info.filename.endswith(('.png', '.jpg')):
                        continue

                    logger.info(f"- {file_info.filename}")

                    # Force it to only keep the file name, because I don't trust you (or me) to not fuck it up.
                    local_file = featured_ports_dir / file_info.filename.rsplit('/', 1)[-1]
                    featured_ports_images[local_file.name] = True

                    with local_file.open('wb') as fh:
                        fh.write(zf.read(file_info.filename))

        # Hopefully catch any images that weren't in the featured_images.zip
        for file_name in port_info_info:
            if not file_name.startswith('featured_ports/'):
                continue

            if not file_name.endswith(('.png', '.jpg')):
                continue

            local_file = self.cfg_dir / file_name

            # Skip ones that were just extracted in the zip file.
            if featured_ports_images.get(local_file.name):
                continue

            local_sha = calculate_git_blob_sha_file(local_file)
            logger.debug(f"{file_name}: {local_sha} vs {port_info_info[file_name]['sha']}")
            if local_sha == port_info_info[file_name]['sha']:
                continue

            self.callback.message("  - {}".format(_("Fetching featured port image {file_name}").format(file_name=local_file.name)))

            port_info_info[file_name]['updated'] = self.load_info_fetch_remote(
                local_file,
                port_info_info[file_name]['url'],
                port_info_info[file_name]['size'],
                port_info_info[file_name]['sha'])

        # Check the featured_ports.json
        # if port_info_info.get("featured_ports.json", {}).get("updated", False):
        #     self.featured_ports()

        self.cfg_data['last-info-check'] = datetime.datetime.now().isoformat()

        return

    def porters_list(self):
        return list(self.porters().keys())
