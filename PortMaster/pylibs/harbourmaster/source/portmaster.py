# SPDX-License-Identifier: MIT
#
# PortMasterV3, the PortMaster sources: ports.json and port images from a GitHub release.

import datetime
import json
import zipfile
from harbourmaster.i18n import _
from loguru import logger
from ..config import HM_MAX_TEMP_SIZE
from ..info import is_safe_file_name, port_info_load, port_info_merge
from ..util import json_safe_load
from ..util import net
from .base import BaseSource


class PortMasterV3(BaseSource):
    """
    The PortMaster sources: a ports.json release asset listing every port and util
    (runtimes, images.zip, images.NNN.zip, gameinfo.zip).

    The source file (020_portmaster.source.json) holds the url, when it was checked and the ETag; the ports are
    cached next to it (020_portmaster.cache.json), written only when a new ports.json is downloaded. So a check that
    finds ports.json unchanged writes a few hundred bytes instead of the whole 4 MB cache.
    """
    ## 3: the ports moved from the source file to the cache file. Older PortMasters see a different version and
    ## download ports.json again, instead of using the source file's empty "data".
    VERSION = 3

    # A safe number, at this point its better to just download the full zip again.
    MAX_IMAGES_XXX_ZIP = 4

    ## Loading and saving
    def __init__(self, hm, file_name, config):
        name = file_name.name
        if name.endswith('.source.json'):
            name = name[:-len('.source.json')]
        self._cache_file = file_name.with_name(name + '.cache.json')
        self._cache_changed = False

        if config.get('version') == self.VERSION:
            cache = None
            if self._cache_file.is_file():
                with self._cache_file.open('r') as fh:
                    cache = json_safe_load(fh)

            if isinstance(cache, dict):
                config['data'] = cache

            else:
                ## Missing or broken: downloaded again.
                logger.warning(f"Missing or bad {self._cache_file.name}, fetching ports.json again")
                config['data'] = {}
                config['last_checked'] = None

        elif config.get('version') == 2 and isinstance(config.get('data'), dict) and config['data'].get('ports'):
            ## From before the cache file: the ports move there, without downloading them again.
            config['version'] = self.VERSION
            self._file_name = file_name
            self._config = config
            self._cache_changed = True
            self.save()

        super().__init__(hm, file_name, config)

    def load(self):
        self._data = self._config.setdefault('data', {}).setdefault('data', {})
        self.ports = self._config.setdefault('data', {}).setdefault('ports', [])
        self.utils = self._config.setdefault('data', {}).setdefault('utils', [])
        self._info = self._config.setdefault('data', {}).setdefault('info', {})
        self._load_images()

    def save(self):
        ## The cache first: the source file's version says to read it.
        if self._cache_changed:
            self._write_json(self._cache_file, self._config.get('data', {}), 4)
            self._cache_changed = False

        config = {key: value for key, value in self._config.items() if key != 'data'}
        ## Older PortMasters need the key.
        config['data'] = {}
        self._write_json(self._file_name, config, 4)

    @staticmethod
    def _write_json(file_name, data, indent):
        temp_file = file_name.with_name(file_name.name + '.tmp')
        with temp_file.open('w') as fh:
            json.dump(data, fh, indent=indent)

        temp_file.replace(file_name)

    def force_refresh(self, full):
        """
        For testing downloads (secret options): the next start fetches this source again.

        full: everything, as on a first start (ports.json and images.zip, nothing sent to say what's cached).
        Otherwise a few changes: ports.json without its ETag, and the first two images.NNN.zip.
        """
        self._config['last_checked'] = None
        self._config.pop('validators', None)

        if full:
            ## An old cache version: downloaded whole, images.zip too (BaseSource).
            self._config['version'] = 0

        elif self._images_json_file.is_file():
            with open(self._images_json_file, 'r') as fh:
                images_data = json_safe_load(fh)

            if isinstance(images_data, dict):
                for name in ('images.000.zip', 'images.001.zip'):
                    if isinstance(images_data.get(name), dict):
                        images_data[name]['md5'] = None

                with open(self._images_json_file, 'w') as fh:
                    json.dump(images_data, fh, indent=4)

        self.save()

    ## Updating from ports.json
    def update(self):
        if self.hm.callback is not None:
            self.hm.callback.message(" - {}".format(_("Updating")))

        ## Always fetched, even if it was at start: a release may have been made since.
        if self.hm.callback is not None:
            self.hm.callback.message("  - {}".format(_("Fetching latest info")))

        ## Only downloaded when it changed: the ETag / Last-Modified of the last download are sent back (when there
        ## are cached ports in the same format to use instead), and the server answers 304 if it's the same file.
        validators = None
        if self._config.get('version') == self.VERSION and self._config.get('data', {}).get('ports'):
            validators = self._config.get('validators')

        ## A ports.json that says ("features") there's a ports.json.gz next to it: that's fetched instead (about a
        ## sixth of the size), and the plain one if it fails.
        url = self._config['url']
        urls = [url]
        features = self._config.get('features')
        if isinstance(features, list) and 'ports.json.gz' in features and url.endswith('/ports.json'):
            urls.insert(0, url + '.gz')

        for fetch_url in urls:
            ## Validators belong to the file they came from (older ones have no url: the plain ports.json).
            sent = None
            if isinstance(validators, dict) and validators.get('url', url) == fetch_url:
                sent = {key: value for key, value in validators.items() if key != 'url'}

            data, new_validators = net.fetch_json_if_changed(fetch_url, sent, gzipped=fetch_url.endswith('.gz'))
            if data is not None:
                break

        validators = dict(new_validators, url=fetch_url) if new_validators else {}
        if data is None:
            ## No network yet, or the download failed: use the cached ports until the next try.
            self.load()
            return

        if data is net.NOT_MODIFIED:
            ## The same ports.json: the cached ports, and the images brought up to date as after a download.
            self.load()
            self._update_images()
            self._load_images()
            self._config['last_checked'] = datetime.datetime.now().isoformat()
            self.save()
            if self.hm.callback is not None:
                self.hm.callback.message("  - {}".format(_("Up to date.")))
            return

        changed = False
        # Scrap the rest
        self._data = {}
        self._info = {}
        self.ports = []
        self.utils = []
        self.images = {}

        ## A ports.json from any source, so nothing in it is trusted to be the right type.
        ports = data.get('ports') if isinstance(data, dict) else None
        utils = data.get('utils') if isinstance(data, dict) else None
        if not isinstance(ports, dict) or not isinstance(utils, dict):
            logger.error(f"Bad ports.json from {self._config['url']}")
            ports = ports if isinstance(ports, dict) else {}
            utils = utils if isinstance(utils, dict) else {}

        ## Load data from the assets.
        for key, asset in ports.items():
            if not isinstance(asset, dict) or not is_safe_file_name(key):
                logger.warning(f"Skipping bad port {key!r} in ports.json")
                continue

            asset = port_info_load(asset, source_name=f"ports.json: {key}")
            if asset is None:
                ## Skip bad items.
                continue

            if 'url' not in asset.get('source', {}):
                logger.warning(f"Skipping port {key!r} in ports.json: no download url")
                continue

            if asset['name'] is None:
                asset['name'] = key

            result = {
                'name': asset['name'],
                'size': asset['source'].get('size', 0),
                'md5': asset['source'].get('md5'),
                'url': asset['source']['url'],
                }

            self.ports.append(self.clean_name(key))
            self._info[self.clean_name(key)] = asset
            self._data[self.clean_name(key)] = result

        for key, asset in utils.items():
            ## Runtimes are saved in the libs folder by these names.
            if (not isinstance(asset, dict) or not is_safe_file_name(key) or
                    not isinstance(asset.get('url'), str) or not isinstance(asset.get('name', ''), str)):
                logger.warning(f"Skipping bad util {key!r} in ports.json")
                continue

            size = asset.get('size', 0)
            md5 = asset.get('md5')
            result = {
                'name': asset.get('name', key),
                'size': size if isinstance(size, int) and not isinstance(size, bool) and size >= 0 else 0,
                'md5': md5 if isinstance(md5, str) else None,
                'url': asset['url'],
                }

            if 'images' in asset:
                result['images'] = asset['images']

            if key.endswith('.squashfs'):
                if 'runtime_name' in asset:
                    if not is_safe_file_name(asset['runtime_name']) or not isinstance(asset.get('runtime_arch'), str):
                        logger.warning(f"Skipping bad runtime {key!r} in ports.json")
                        continue

                    key=asset['runtime_name']
                    arch=asset['runtime_arch']
                    self.hm.runtimes_info.setdefault(key, {}).setdefault('remote', {})[arch] = result.copy()

                else:
                    self.hm.runtimes_info.setdefault(key, {}).setdefault('remote', {})['aarch64'] = result.copy()

                if 'name' in self.hm.runtimes_info[key]['remote']:
                    del self.hm.runtimes_info[key]['remote']['name']
                    del self.hm.runtimes_info[key]['remote']['size']
                    del self.hm.runtimes_info[key]['remote']['md5']
                    del self.hm.runtimes_info[key]['remote']['url']

                self.hm.runtimes_info[key]['name'] = result['name']
                self.hm.runtimes_info[key].setdefault('status', 'Unknown')
                changed = True

            self._data[self.clean_name(key)] = result
            if key.lower() in ('images.zip', 'portmaster.zip'):
                continue

            self.utils.append(self.clean_name(key))

        if changed:
            self.hm.list_runtimes()
            self.hm.save_config()

        self._update_images()

        self._load_images()

        self._config['version'] = self.VERSION

        self._config['data']['ports'] = self.ports
        self._config['data']['utils'] = self.utils
        self._config['data']['data']  = self._data
        self._config['data']['info']  = self._info
        self._cache_changed = True

        self._config['last_checked'] = datetime.datetime.now().isoformat()
        self._config['validators'] = validators
        features = data.get('features') if isinstance(data, dict) else None
        self._config['features'] = [item for item in features if isinstance(item, str)] if isinstance(features, list) else []

        self.save()
        self.hm.callback.message("  - {}".format(_("Done.")))

    ## Port images
    def _load_images(self):
        self.images = {}
        all_ports = set(self.ports)
        seen_ports = set()

        for file_name in self._images_dir.iterdir():
            if file_name.suffix.casefold() not in ('.jpg', '.png'):
                continue

            if file_name.name.count('.') < 2:
                continue

            port_name, image_type, image_suffix = file_name.name.casefold().rsplit('.', 2)
            port_name = self.clean_name(port_name + '.zip')

            if port_name not in all_ports:
                logger.warning(f"Port image {port_name} - {image_type} for unknown port.")
            elif image_type == 'screenshot':
                seen_ports.add(port_name)

            self.images.setdefault(self.clean_name(port_name), {})[image_type] = file_name.name

        for port_name in (all_ports - seen_ports):
            logger.warning(f"Port image {port_name}: missing.")

    def _update_images(self):
        """
        Bring the port images up to date, incrementally if possible.
        """
        self.hm.callback.message("  - {}".format(_("Fetching info")))

        if 'images.zip' not in self._data:
            return

        if 'images.000.zip' in self._data and self._update_images_incremental():
            return

        self._update_images_full()

    def _update_images_incremental(self):
        """
        Update the images from the images.NNN.zip files, only downloading the ones that changed.

        Returns False if that isn't possible, then the full images.zip is used.
        """
        img_id = 0

        images_data = None

        if self._images_json_file.is_file():
            with open(self._images_json_file, 'r') as fh:
                images_data = json_safe_load(fh)

        if images_data is None:
            return False

        if "images.zip" not in images_data:
            # It's an older version without the `images.zip` md5sum recorded.
            return False

        # Find all the current images.
        ## A set: removing each kept image from a list of ~1500 paths took seconds on an H700.
        images_to_delete = {
            file_name
            for file_name in self._images_dir.iterdir()
            if file_name.suffix in ('.png', '.jpg')}

        # See how many images.xxx.zip files need updating.
        images_zip_threshold = 0
        for img_id in range(1000):
            zip_xxx_name = f'images.{img_id:03d}.zip'

            if zip_xxx_name not in self._data:
                break

            images_zip_md5 = self._data[zip_xxx_name]['md5']

            # Has this zip been updated?
            images_local_md5 = images_data.get(zip_xxx_name, {}).get('md5', None)

            if images_local_md5 != images_zip_md5:
                # This was negative for some reason?
                images_zip_threshold += 1

        if images_zip_threshold > self.MAX_IMAGES_XXX_ZIP:
            # Yeah lets just download the big zip again.
            return False

        for img_id in range(1000):
            zip_xxx_name = f'images.{img_id:03d}.zip'

            if zip_xxx_name not in self._data:
                break

            images_zip_url = self._data[zip_xxx_name]['url']
            images_zip_md5 = self._data[zip_xxx_name]['md5']

            # Has this zip been updated?
            images_local_md5 = images_data.get(zip_xxx_name, {}).get('md5', None)
            if images_local_md5 == images_zip_md5:
                # This zip file hasn't been updated, mark all images from this zip as okay.
                for image_name in images_data[zip_xxx_name]['images']:
                    file_name = (self._images_dir / image_name)

                    if file_name in images_to_delete:
                        images_to_delete.remove(file_name)

                continue

            logger.debug(f"images_zip_md5={images_zip_md5} != images_local_md5={images_local_md5}")

            # fetch the new archive
            images_zip = net.download(self.hm.temp_dir / zip_xxx_name, images_zip_url, images_zip_md5, callback=self.hm.callback)
            if images_zip is None:
                # Abort, lets just fallback to tried and true images.zip
                logger.debug(f"Unable to download {images_zip_url}")
                return False

            images_data[zip_xxx_name] = {}
            images_data[zip_xxx_name]['md5'] = images_zip_md5
            images_data[zip_xxx_name]['images'] = []

            # unzip the files, keep only png & jpg files
            with zipfile.ZipFile(images_zip, 'r') as zf:
                for zip_name in zf.namelist():
                    if zip_name.casefold().rsplit('.')[-1] not in ('jpg', 'png'):
                        continue

                    clean_name = self.clean_name(zip_name.rsplit('/', 1)[-1])

                    # Keep track of the files in this zip
                    images_data[zip_xxx_name]['images'].append(clean_name)

                    file_name = self._images_dir / clean_name
                    if file_name not in images_to_delete:
                        logger.debug(f"adding {file_name}")

                    with open(file_name, 'wb') as fh:
                        fh.write(zf.read(zip_name))

                    # Mark the files for keeping.
                    if file_name in images_to_delete:
                        images_to_delete.remove(file_name)

            # delete the sucker.
            images_zip.unlink()

        # delete any images not listed in any zip file.
        for image_to_delete in images_to_delete:
            logger.debug(f"removing {image_to_delete}")
            image_to_delete.unlink()

        # We got here, update the images.zip entry in the images_data
        images_data["images.zip"] = self._data['images.zip']['md5']

        with open(self._images_json_file, 'w') as fh:
            json.dump(images_data, fh, indent=4, sort_keys=True)

        self._images_md5_file.write_text(self._data['images.zip']['md5'])
        self._images_md5 = self._data['images.zip']['md5']

        return True

    def _update_images_full(self):
        """
        Update the images from images.zip, if its md5 changed.
        """
        if 'images.000.zip' in self._data:
            images_data = None

            if self._images_json_file.is_file():
                with open(self._images_json_file, 'r') as fh:
                    images_data = json_safe_load(fh)

            if images_data is None:
                images_data = {}

            # we use the md5 stored in the images.json instead.
            self._images_md5 = images_data.get('images.zip', None)

        images_url_zip = self._data['images.zip']['url']

        if 'md5' in self._data['images.zip']:
            images_md5 = self._data['images.zip']['md5']

        else:
            images_url_md5 = self._data['images.zip.md5']['url']
            images_md5 = net.fetch_text(images_url_md5).strip().split(' ', 1)[0]

        if self._images_md5 is None or images_md5 != self._images_md5:
            logger.debug(f"images_md5={images_md5}, self.images_md5={self._images_md5}")
            images_zip = net.download(self.hm.temp_dir / "images.zip", images_url_zip, images_md5, callback=self.hm.callback)
            if images_zip is None:
                logger.debug(f"Unable to download {images_url_zip}")
                return

            ## A set: removing each kept image from a list of ~1500 paths took seconds on an H700.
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

            if 'images.000.zip' in self._data and 'images' in self._data['images.000.zip']:
                # build up the images.json with the data we have
                images_data = {}

                for img_id in range(1000):
                    zip_xxx_name = f'images.{img_id:03d}.zip'

                    if zip_xxx_name not in self._data:
                        break

                    images_zip_md5 = self._data[zip_xxx_name]['md5']

                    images_data[zip_xxx_name] = {}
                    images_data[zip_xxx_name]['md5'] = images_zip_md5
                    images_data[zip_xxx_name]['images'] = self._data[zip_xxx_name]['images'][:]

                images_data['images.zip'] = images_md5

                with open(self._images_json_file, 'w') as fh:
                    json.dump(images_data, fh, indent=4, sort_keys=True)

            self._images_md5_file.write_text(images_md5)
            self._images_md5 = images_md5

    ## Port lookups
    def download(self, port_name, temp_dir=None, md5_result=None):
        if md5_result is None:
            md5_result = [None]

        if port_name not in self._data:
            logger.error(f"Unable to find port {port_name}")
            self.hm.callback.message_box(_("Unable to find {port_name}.").format(port_name=port_name))
            return None

        if temp_dir is None:
            file_size = self._data[port_name]['size']

            if file_size > HM_MAX_TEMP_SIZE:
                temp_dir = self.hm.ports_dir
            else:
                temp_dir = self.hm.temp_dir

        md5_result[0] = self._data[port_name]['md5']
        zip_file = net.download(temp_dir / port_name, self._data[port_name]['url'], self._data[port_name]['md5'], callback=self.hm.callback)

        if zip_file is None:
            return None

        if port_name in self.utils:
            ## Utils
            return zip_file

        zip_info = port_info_load({})

        zip_info['name'] = port_name
        zip_info['status'] = {
            'source': self._config['name'],
            'md5':    md5_result[0],
            'status': 'downloaded',
            }
        zip_info['zip_file'] = zip_file

        port_info = self.port_info(port_name)
        port_info_merge(zip_info, port_info)

        return zip_info

    def port_info(self, port_name):
        port_name = self.clean_name(port_name)

        if port_name not in getattr(self, '_info', {}):
            return {}

        return self._info[port_name]

    def port_download_size(self, port_name, check_runtime=True):
        port_name = self.clean_name(port_name)

        if port_name not in getattr(self, '_data', {}):
            return 0

        size = self._data[port_name]['size']

        if check_runtime and port_name in getattr(self, '_info', {}):
            port_info = self._info[port_name]

            if len(port_info['attr'].get('runtime', [])) > 0:
                for runtime in port_info['attr']['runtime']:
                    runtime_file = (self.hm.libs_dir / runtime)
                    if not runtime_file.exists():
                        size += self.hm.port_download_size(runtime)

        return size

    def port_download_url(self, port_name):
        port_name = self.clean_name(port_name)

        if port_name not in getattr(self, '_data', {}):
            return None

        return self._data[port_name]['url']
