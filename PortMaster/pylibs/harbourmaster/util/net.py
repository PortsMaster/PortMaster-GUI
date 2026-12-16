# SPDX-License-Identifier: MIT
#
# Network helpers: fetching and downloading.

import gzip
import hashlib
import json
import sys
import zlib
from harbourmaster.i18n import _
import requests
from loguru import logger
from ..console import cprint
from .callback import CancelEvent
from .text import nice_size


def fetch(url):
    try:
        r = requests.get(url, timeout=20)
        if r.status_code != 200:
            logger.error(f"Failed to download {url!r}: {r.status_code}")
            return None

    except requests.RequestException as err:
        ## Timeouts too: a slow first-boot network used to crash HarbourMaster's startup.
        logger.error(f"Failed to download {url!r}: {err}")
        return None

    return r


def fetch_data(url):
    r = fetch(url)
    if r is None:
        return None

    return r.content


def fetch_json(url):
    r = fetch(url)
    if r is None:
        return None

    try:
        return r.json()

    except ValueError as err:
        ## A captive portal's login page, or a cut-off download.
        logger.error(f"Bad json from {url!r}: {err}")
        return None


## fetch_json_if_changed's answer when the server says the file hasn't changed.
NOT_MODIFIED = object()


def fetch_data_if_changed(url, validators=None):
    """
    url's contents, unless the server says it hasn't changed since an earlier fetch: validators are what that fetch
    returned ({"etag", "last_modified"}), sent as If-None-Match / If-Modified-Since. GitHub's release downloads and
    raw.githubusercontent.com answer 304 then, so an unchanged file costs a small request instead of the whole file.

    Returns (data, validators): data is the bytes, NOT_MODIFIED, or None on failure; validators are the ones to
    keep for next time ({} when the server sent none: then every fetch is a full one).
    """
    headers = {}
    if isinstance(validators, dict):
        if isinstance(validators.get('etag'), str) and validators['etag']:
            headers['If-None-Match'] = validators['etag']
        if isinstance(validators.get('last_modified'), str) and validators['last_modified']:
            headers['If-Modified-Since'] = validators['last_modified']

    try:
        r = requests.get(url, headers=headers, timeout=20)

    except requests.RequestException as err:
        logger.error(f"Failed to download {url!r}: {err}")
        return None, {}

    if r.status_code == 304 and headers:
        return NOT_MODIFIED, validators

    if r.status_code != 200:
        logger.error(f"Failed to download {url!r}: {r.status_code}")
        return None, {}

    new_validators = {}
    if r.headers.get('ETag'):
        new_validators['etag'] = r.headers['ETag']
    if r.headers.get('Last-Modified'):
        new_validators['last_modified'] = r.headers['Last-Modified']

    return r.content, new_validators


def fetch_json_if_changed(url, validators=None, gzipped=False):
    """
    fetch_data_if_changed() for a json file: (json, NOT_MODIFIED or None, validators).

    gzipped: the file is gzip compressed (ports.json.gz). A server that decompressed it already (Content-Encoding)
    is fine too.
    """
    data, validators = fetch_data_if_changed(url, validators)
    if data is None or data is NOT_MODIFIED:
        return data, validators

    try:
        if gzipped and data[:2] == b'\x1f\x8b':
            data = gzip.decompress(data)
        data = json.loads(data.decode('utf-8'))

    except (ValueError, OSError, EOFError, zlib.error) as err:
        logger.error(f"Bad json from {url!r}: {err}")
        return None, {}

    return data, validators


def fetch_text(url):
    r = fetch(url)
    if r is None:
        return None

    # fixes a weird bug
    r.encoding = 'utf-8'

    return r.text


def download(file_name, file_url, md5_source=None, md5_result=None, callback=None, no_check=False):
    """
    Download a file from file_url into file_name, checks the md5sum of the file against md5_source if given.

    returns file_name if successful, otherwise None.
    """
    if md5_result is None:
        md5_result = [None]

    try:
        r = requests.get(file_url, stream=True, timeout=(30, 10))

        if r.status_code != 200:
            if callback is not None:
                callback.message_box(_("Unable to download file. [{status_code}]").format(status_code=r.status_code))

            logger.error(f"Unable to download file: {file_url!r} [{r.status_code}]")
            return None

        total_length = r.headers.get('content-length')
        if total_length is None:
            total_length = None
            total_length_mb = "???? MB"
        else:
            total_length = int(total_length)
            total_length_mb = nice_size(total_length)

        md5 = hashlib.md5()

        if callback is not None:
            callback.message(_("Downloading {file_url} - ({total_length_mb})").format(file_url=file_url, total_length_mb=total_length_mb))
        else:
            cprint(f"Downloading <b>{file_url!r}</b> - <b>{total_length_mb}</b>")

        length = 0
        with file_name.open('wb') as fh:
            for data in r.iter_content(chunk_size=104096, decode_unicode=False):
                md5.update(data)
                fh.write(data)
                length += len(data)

                if callback is not None:
                    callback.progress(_("Downloading file."), length, total_length, 'data')
                else:
                    if total_length is None:
                        sys.stdout.write(f"\r[{'?' * 40}] - {nice_size(length)} / {total_length_mb} ")
                    else:
                        amount = int(length / total_length * 40)
                        sys.stdout.write(f"\r[{'|' * amount}{' ' * (40 - amount)}] - {nice_size(length)} / {total_length_mb} ")

                    sys.stdout.flush()

            if callback is None:
                cprint("\n")

            if callback is not None:
                callback.progress(_("Downloading file."), length, total_length, 'data')

    except CancelEvent as err:
        if file_name.is_file():
            file_name.unlink()

        logger.error(f"Requests error: {err}")

        raise

    except requests.RequestException as err:
        if file_name.is_file():
            file_name.unlink()

        logger.error(f"Requests error: {err}")

        if callback is not None:
            callback.message_box(_("Download failed: {err}").format(err=str(err)))

        return None

    md5_file = md5.hexdigest()
    if not no_check:
        if md5_source is not None:
            if md5_file != md5_source:
                file_name.unlink()
                logger.error(f"File doesn't match the md5 file: {md5_file} != {md5_source}")

                if callback is not None:
                    callback.message_box(_("Download validation failed."))

                return None

            else:
                if callback is not None:
                    callback.message(_("Passed file validation."))
                else:
                    cprint(f"<b,g,>Passed md5 check.</b,g,>")
        else:
            if callback is not None:
                callback.message(_("Unable to validate download."))

            logger.warning(f"No md5 to check against: {md5_file}")

    if callback is not None:
        callback.progress(None, None, None)

    md5_result[0] = md5_file

    return file_name
