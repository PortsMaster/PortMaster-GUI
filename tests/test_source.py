# SPDX-License-Identifier: MIT

import json

import pytest

import harbourmaster
from harbourmaster import source as hm_source
from harbourmaster.util import net as hm_net

REAL_FETCH_JSON = hm_net.fetch_json


@pytest.fixture
def pm_source(hm, ports_json_data, monkeypatch):
    """The default PortMaster source, updated from tests/data/ports.json."""
    fetched = []

    def fake_fetch_json(url):
        fetched.append(url)
        return json.loads(json.dumps(ports_json_data))

    monkeypatch.setattr(hm_net, "fetch_json", fake_fetch_json)

    source = hm.sources['pm']
    source.update()
    source.fetched = fetched
    return source


def test_default_sources(hm):
    assert sorted(hm.sources) == ['pm', 'pmmv']
    assert all(isinstance(source, hm_source.PortMasterV3) for source in hm.sources.values())
    assert hm.sources['pm'].name == "PortMaster"


def test_update_loads_ports(pm_source, ports_json_data):
    assert pm_source.fetched == [pm_source._config['url']]
    assert sorted(pm_source.ports) == sorted(ports_json_data['ports'])
    ## Runtimes are keyed by runtime_name, so each arch build adds the same name again.
    assert sorted(pm_source.utils) == [
        'ags_3.6.squashfs', 'ags_3.6.squashfs', 'dotnet-8.0.12.squashfs', 'gameinfo.zip', 'gmtoolkit.squashfs']

    info = pm_source.port_info("100LilJumps.zip")
    assert info['attr']['title'] == "100 Lil Jumps"
    assert pm_source.port_info("missing.zip") == {}

    expected = ports_json_data['ports']['100liljumps.zip']['source']
    assert pm_source.port_download_size("100liljumps.zip", check_runtime=False) == expected['size']
    assert pm_source.port_download_url("100liljumps.zip") == expected['url']


def test_update_registers_runtimes_per_arch(pm_source, hm):
    ags = hm.runtimes_info['ags_3.6.squashfs']

    assert ags['name'] == "Adventure Game Studio 3.6"
    assert sorted(ags['remote']) == ['aarch64', 'x86_64']


def test_update_saves_and_reloads(pm_source, make_hm, ports_json_data):
    ## A second HarbourMaster on the same dirs loads the cached source without fetching.
    hm2 = make_hm()
    assert sorted(hm2.sources['pm'].ports) == sorted(ports_json_data['ports'])


def test_runtime_size_added_to_download_size(pm_source, hm, ports_json_data):
    port = ports_json_data['ports']['sprout.zip']
    size = pm_source.port_download_size("sprout.zip", check_runtime=False)

    assert size == port['source']['size']
    assert pm_source.port_download_size("sprout.zip") > size


def test_download_unknown_port(pm_source, callback):
    assert pm_source.download("missing.zip") is None
    assert len(callback.message_boxes) == 1


def test_update_failure_keeps_going(hm, monkeypatch):
    monkeypatch.setattr(hm_net, "fetch_json", lambda url: None)

    source = hm.sources['pm']
    source.update()

    assert source.ports == []


def test_update_again_fetches_again(pm_source, ports_json_data):
    ## "Update ports" after the startup update emptied the list until a restart. It
    ## fetches again: a release may have been made since PortMaster started.
    ports_json_data['ports']['sprout.zip']['attr']['title'] = "Sprout, the new release"
    pm_source.update()

    assert pm_source.fetched == [pm_source._config['url']] * 2
    assert sorted(pm_source.ports) == sorted(ports_json_data['ports'])
    assert pm_source.port_info("sprout.zip")['attr']['title'] == "Sprout, the new release"


def test_failed_update_keeps_the_cached_ports(pm_source, make_hm, ports_json_data, monkeypatch):
    ## Due an update, but the network isn't really there: the cache is still shown.
    config = json.loads(pm_source._file_name.read_text())
    config['last_checked'] = "2020-01-01T00:00:00"
    pm_source._file_name.write_text(json.dumps(config))

    def timeout(*args, **kwargs):
        raise hm_net.requests.exceptions.ReadTimeout("read timed out")

    monkeypatch.setattr(hm_net, "fetch_json", REAL_FETCH_JSON)
    monkeypatch.setattr(hm_net.requests, "get", timeout)
    source = make_hm(offline=False, **{'no-check': False}).sources['pm']

    assert sorted(source.ports) == sorted(ports_json_data['ports'])
    assert source.port_download_url("sprout.zip") == ports_json_data['ports']['sprout.zip']['source']['url']


class FakeResponse:
    status_code = 200

    def json(self):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")


@pytest.mark.parametrize("error", [
    hm_net.requests.exceptions.ReadTimeout("read timed out"),
    hm_net.requests.exceptions.SSLError("certificate is not yet valid"),
    hm_net.requests.exceptions.ConnectionError("no route to host"),
    ])
def test_fetch_network_errors_are_none(monkeypatch, error):
    def get(*args, **kwargs):
        raise error

    monkeypatch.setattr(hm_net.requests, "get", get)
    assert hm_net.fetch_json("https://example.com/ports.json") is None


def test_fetch_json_bad_json_is_none(monkeypatch):
    monkeypatch.setattr(hm_net.requests, "get", lambda *args, **kwargs: FakeResponse())
    assert hm_net.fetch_json("https://example.com/ports.json") is None


def test_raw_download_md5_unavailable(tmp_path, callback, monkeypatch):
    ## Used to crash with NameError on the undefined `r` while reporting this.
    monkeypatch.setattr(hm_net, "fetch_text", lambda url: None)

    result = hm_source.raw_download(tmp_path, "https://example.com/port.zip.md5", callback=callback)

    assert result is None
    assert callback.message_boxes == ["Unable to download verification file."]


################################################################################
## raw_download: "?md5=<hex>" on the url is the md5 the download must have.
ZIP_DATA = b"PK\x05\x06" + b"\x00" * 18


class FakeDownload:
    status_code = 200
    headers = {}

    def __init__(self, data):
        self.data = data

    def iter_content(self, chunk_size=1, decode_unicode=False):
        yield self.data


@pytest.fixture
def served(monkeypatch):
    """The urls downloaded and md5 files fetched; every download is ZIP_DATA, every md5 file `served.md5_file`."""
    import hashlib
    served = type("Served", (), {})()
    served.got = []
    served.fetched = []
    served.md5 = hashlib.md5(ZIP_DATA).hexdigest()
    served.md5_file = served.md5 + "  port.zip\n"

    def get(url, **kwargs):
        served.got.append(url)
        return FakeDownload(ZIP_DATA)

    def fetch_text(url):
        served.fetched.append(url)
        return served.md5_file

    monkeypatch.setattr(hm_net.requests, "get", get)
    monkeypatch.setattr(hm_net, "fetch_text", fetch_text)
    return served


def test_raw_download_md5_query(tmp_path, callback, served):
    url = f"https://example.com/files/port.zip?md5={served.md5}"
    result = hm_source.raw_download(tmp_path, url, callback=callback)

    assert result['zip_file'] == tmp_path / "port.zip" and result['zip_file'].read_bytes() == ZIP_DATA
    assert result['status']['md5'] == served.md5 and result['status']['url'] == url
    ## The md5 isn't sent to the server.
    assert served.got == ["https://example.com/files/port.zip"]
    assert "Passed file validation." in callback.messages


@pytest.mark.parametrize("query, sent", [
    ("token=abc&md5={md5}", "?token=abc"),
    ("md5={md5}&token=abc&x=", "?token=abc&x="),
    ("MD5={MD5}", ""),
    ])
def test_raw_download_md5_query_keeps_the_rest(tmp_path, callback, served, query, sent):
    url = "https://example.com/port.zip?" + query.format(md5=served.md5, MD5=served.md5.upper())
    assert hm_source.raw_download(tmp_path, url, callback=callback) is not None
    assert served.got == ["https://example.com/port.zip" + sent]


def test_raw_download_md5_query_wrong(tmp_path, callback, served):
    result = hm_source.raw_download(tmp_path, f"https://example.com/port.zip?md5={'0' * 32}", callback=callback)

    assert result is None
    assert callback.message_boxes == ["Download validation failed."]
    assert not (tmp_path / "port.zip").exists()


@pytest.mark.parametrize("md5", ["", "abc", "z" * 32, "0" * 31, "0" * 33, "0" * 32 + "%00"])
def test_raw_download_md5_query_not_an_md5(tmp_path, callback, served, md5):
    result = hm_source.raw_download(tmp_path, f"https://example.com/port.zip?md5={md5}", callback=callback)

    assert result is None and served.got == []
    assert callback.message_boxes == ["Unable to download file, its md5 is not valid."]


def test_raw_download_md5_file(tmp_path, callback, served):
    ## The .md5 file form: as before, and an upper case md5sum is fine too.
    served.md5_file = served.md5.upper() + "\tport.zip\n"
    result = hm_source.raw_download(tmp_path, "https://example.com/port.zip.md5", callback=callback)

    assert result is not None and result['name'] == "port.zip"
    assert served.fetched == ["https://example.com/port.zip.md5"] and served.got == ["https://example.com/port.zip"]


def test_raw_download_md5_file_and_query(tmp_path, callback, served):
    ## The md5 is in the link, so the .md5 file isn't fetched: the zip is downloaded and checked.
    ## (DeviceHub sends these: older PortMasters fetch the .md5 file, then the zip, from the same link.)
    url = f"https://example.com/port.zip.md5?md5={served.md5}"
    result = hm_source.raw_download(tmp_path, url, callback=callback)
    assert result is not None and result['name'] == "port.zip"
    assert served.fetched == [] and served.got == ["https://example.com/port.zip"]


def test_raw_download_md5_file_and_wrong_query(tmp_path, callback, served):
    ## The link's md5 is what the download is checked against.
    result = hm_source.raw_download(tmp_path, f"https://example.com/port.zip.md5?md5={'0' * 32}", callback=callback)

    assert result is None and served.fetched == []
    assert callback.message_boxes == ["Download validation failed."]
    assert not (tmp_path / "port.zip").exists()


def test_raw_download_no_md5(tmp_path, callback, served):
    assert hm_source.raw_download(tmp_path, "https://example.com/port.zip?x=1", callback=callback) is not None
    assert served.got == ["https://example.com/port.zip?x=1"]
    assert "Unable to validate download." in callback.messages


@pytest.mark.parametrize("url", ["https://example.com", "https://example.com/", "https://example.com/?md5=" + "0" * 32])
def test_raw_download_no_file_name(tmp_path, callback, served, url):
    assert hm_source.raw_download(tmp_path, url, callback=callback) is None
    assert callback.message_boxes == ["Unable to download non zip files."] and served.got == []


def test_install_md5_query(hm, callback, served, monkeypatch):
    ## harbourmaster install <url>?md5=...: the CLI and the GUI both end up here.
    monkeypatch.setitem(hm.config, 'offline', False)
    monkeypatch.setattr(hm, "callback", callback)
    installed = []
    monkeypatch.setattr(hm, "_install_portmaster", lambda zip_file, do_delete=False: installed.append(zip_file.name) or 0)

    assert hm.install_port(f"https://example.com/PortMaster.zip?md5={served.md5}") == 0
    assert installed == ["PortMaster.zip"] and served.got == ["https://example.com/PortMaster.zip"]

    assert hm.install_port(f"https://example.com/PortMaster.zip?md5={'0' * 32}") == 255
    assert len(installed) == 1


################################################################################
## Old source files are upgraded to PortMasterV3 when loaded.
LEGACY_SOURCES = {
    "020_portmaster.source.json": ("pm", "PortMaster",
        "https://github.com/PortsMaster/PortMaster-New/releases/latest/download/ports.json"),
    "021_portmaster.multiverse.source.json": ("pmmv", "PortMaster Multiverse",
        "https://github.com/PortsMaster-MV/PortMaster-MV-New/releases/latest/download/ports.json"),
    }


@pytest.mark.parametrize("api", ["PortMasterV1", "PortMasterV2"])
def test_legacy_sources_upgrade_to_v3(make_hm, hm_dirs, api):
    cfg_dir = make_hm().cfg_dir

    for file_name, (prefix, name, _) in LEGACY_SOURCES.items():
        (cfg_dir / file_name).write_text(json.dumps({
            "prefix": prefix, "api": api, "name": name, "url": "https://example.com/old",
            "last_checked": None, "version": 1, "data": {}}))

    hm = make_hm()

    for file_name, (prefix, name, url) in LEGACY_SOURCES.items():
        assert isinstance(hm.sources[prefix], hm_source.PortMasterV3)
        assert hm.sources[prefix]._config['url'] == url


def test_unknown_source_api_is_skipped(make_hm):
    cfg_dir = make_hm().cfg_dir
    (cfg_dir / "030_custom.source.json").write_text(json.dumps({
        "prefix": "custom", "api": "SomethingElse", "name": "Custom", "url": "https://example.com",
        "last_checked": None, "version": 1, "data": {}}))

    hm = make_hm()

    assert "custom" not in hm.sources
    assert sorted(hm.sources) == ['pm', 'pmmv']


################################################################################
## A ports.json from any source: entries it can't use are skipped, not fatal.
def update_with(hm, monkeypatch, data):
    monkeypatch.setattr(hm_net, "fetch_json", lambda url: json.loads(json.dumps(data)))
    source = hm.sources['pm']
    source.update()
    return source


@pytest.mark.parametrize('source_block', [None, "x", [], {}, {'md5': "abc", 'size': 1}])
def test_port_without_a_download_is_skipped(hm, monkeypatch, ports_json_data, source_block):
    if source_block is None:
        del ports_json_data['ports']['sprout.zip']['source']
    else:
        ports_json_data['ports']['sprout.zip']['source'] = source_block

    source = update_with(hm, monkeypatch, ports_json_data)

    assert 'sprout.zip' not in source.ports
    assert sorted(source.ports) == sorted(set(ports_json_data['ports']) - {'sprout.zip'})


def test_port_with_bad_source_values(hm, monkeypatch, ports_json_data):
    ports_json_data['ports']['sprout.zip']['source'].update(size="big", md5=None, date_added=None)
    source = update_with(hm, monkeypatch, ports_json_data)

    assert source.port_download_size('sprout.zip', check_runtime=False) == 0
    hm.list_ports_new(sort_by='recently_added')


@pytest.mark.parametrize('entry', ["/etc/hostname", 1, None, ["x"]])
def test_port_entry_that_isnt_an_object(hm, monkeypatch, ports_json_data, entry):
    ## A string isn't read as a port.json path either.
    ports_json_data['ports']['sprout.zip'] = entry
    source = update_with(hm, monkeypatch, ports_json_data)

    assert 'sprout.zip' not in source.ports
    assert len(source.ports) == len(ports_json_data['ports']) - 1


def test_port_with_no_name_uses_its_key(hm, monkeypatch, ports_json_data):
    ports_json_data['ports']['sprout.zip']['name'] = 5
    source = update_with(hm, monkeypatch, ports_json_data)

    assert source.port_info('sprout.zip')['name'] == 'sprout.zip'
    hm.list_ports_new()


@pytest.mark.parametrize('key', ["ports", "utils"])
@pytest.mark.parametrize('value', [None, [], "x"])
def test_ports_json_with_bad_sections(hm, monkeypatch, ports_json_data, key, value, log_errors):
    ports_json_data[key] = value
    update_with(hm, monkeypatch, ports_json_data)

    assert any("Bad ports.json" in message for message in log_errors)


@pytest.mark.parametrize('data', [None, [], "x", 1])
def test_ports_json_that_isnt_an_object(hm, monkeypatch, data):
    source = update_with(hm, monkeypatch, {'x': data} if data is None else data)
    assert source.ports == []


def test_util_names_are_file_names(hm, monkeypatch, ports_json_data):
    ## Runtimes are saved in the libs folder under these names.
    good = next(iter(ports_json_data['utils'].values()))
    ports_json_data['utils']['../../escape.squashfs'] = dict(good)
    ports_json_data['utils']['named.squashfs'] = dict(good, runtime_name="../escape.squashfs", runtime_arch="aarch64")
    ports_json_data['utils']['no-url.squashfs'] = {'name': "x", 'md5': "y"}
    ports_json_data['utils']['sized.squashfs'] = dict(good, size="big", md5=7)

    source = update_with(hm, monkeypatch, ports_json_data)

    assert not any('escape' in runtime for runtime in hm.runtimes_info)
    assert 'no-url.squashfs' not in source.utils
    assert source.port_download_size('sized.squashfs') == 0


################################################################################
## ports.json only downloaded when it changed (ETag / Last-Modified)
class ConditionalResponse:
    def __init__(self, status_code, data=None, headers=None):
        self.status_code = status_code
        self._data = data
        self.headers = headers or {}
        if isinstance(data, bytes):
            self.content = data
        elif isinstance(data, Exception):
            self.content = b'not json'
        else:
            self.content = json.dumps(data).encode()

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        if isinstance(self._data, bytes):
            return json.loads(self._data.decode())
        return self._data


def fake_get(monkeypatch, *responses):
    sent = []

    def get(url, headers=None, timeout=None):
        sent.append(dict(headers or {}))
        return responses[len(sent) - 1]

    monkeypatch.setattr(hm_net.requests, "get", get)
    return sent


def test_fetch_json_if_changed(monkeypatch):
    from conftest import REAL_FETCH_JSON_IF_CHANGED as fetch

    sent = fake_get(monkeypatch,
        ConditionalResponse(200, {"ports": {}}, {"ETag": '"abc"', "Last-Modified": "Sun, 13 Dec 2026 21:41:12 GMT"}),
        ConditionalResponse(304),
        ConditionalResponse(200, {"ports": {"new.zip": {}}}),
        ConditionalResponse(304),
        ConditionalResponse(500),
        ConditionalResponse(200, ValueError("not json")))

    validators = {"etag": '"abc"', "last_modified": "Sun, 13 Dec 2026 21:41:12 GMT"}
    assert fetch("u") == ({"ports": {}}, validators)
    assert sent[0] == {}

    ## Asked with them: the server says it's the same file.
    assert fetch("u", validators) == (hm_net.NOT_MODIFIED, validators)
    assert sent[1] == {"If-None-Match": '"abc"', "If-Modified-Since": "Sun, 13 Dec 2026 21:41:12 GMT"}

    ## A new file, from a server that sends none: nothing to keep.
    assert fetch("u", validators) == ({"ports": {"new.zip": {}}}, {})

    ## A 304 that wasn't asked for, an error, bad json: failures.
    assert fetch("u", {}) == (None, {})
    assert fetch("u") == (None, {})
    assert fetch("u") == (None, {})


def test_fetch_json_if_changed_network_error(monkeypatch):
    from conftest import REAL_FETCH_JSON_IF_CHANGED as fetch

    def timeout(*args, **kwargs):
        raise hm_net.requests.exceptions.ReadTimeout("read timed out")

    monkeypatch.setattr(hm_net.requests, "get", timeout)
    assert fetch("u", {"etag": '"abc"'}) == (None, {})


@pytest.fixture
def conditional_source(hm, ports_json_data, monkeypatch):
    """The PortMaster source with a fake server that answers 304 to the ETag it gave."""
    calls = []

    def fetch(url, validators=None, gzipped=False):
        calls.append(validators)
        if validators and validators.get('etag') == '"v1"':
            return hm_net.NOT_MODIFIED, validators
        return json.loads(json.dumps(ports_json_data)), {"etag": '"v1"'}

    monkeypatch.setattr(hm_net, "fetch_json_if_changed", fetch)
    source = hm.sources['pm']
    source.calls = calls
    return source


def test_unchanged_ports_json_is_not_downloaded(conditional_source, ports_json_data):
    source = conditional_source
    source.update()
    assert source.calls == [None]
    assert json.loads(source._file_name.read_text())['validators'] == {"etag": '"v1"', "url": source._config['url']}

    ## Next time the ETag goes back, and a 304 keeps the cached ports.
    images_updated = []
    source._update_images = lambda: images_updated.append(True)
    source._config['last_checked'] = "2020-01-01T00:00:00"
    source.update()
    assert source.calls == [None, {"etag": '"v1"'}]
    assert sorted(source.ports) == sorted(ports_json_data['ports'])
    assert source.port_info("sprout.zip")['attr']['title'] == "-SPROUT-"
    ## The images are still brought up to date, and the check is recorded.
    assert images_updated == [True]
    assert source._config['last_checked'] != "2020-01-01T00:00:00"


def test_no_validators_without_a_usable_cache(conditional_source):
    source = conditional_source
    source.update()

    ## An older cache format: a full download.
    source._config['version'] = source.VERSION - 1
    source.update()
    ## No cached ports: a full download.
    source._config['data']['ports'] = []
    source.update()
    assert source.calls == [None, None, None]


def test_fetch_json_if_changed_gzipped(monkeypatch):
    import gzip
    from conftest import REAL_FETCH_JSON_IF_CHANGED as fetch
    body = gzip.compress(json.dumps({"ports": {}}).encode())
    monkeypatch.setattr(hm_net.requests, "get", lambda url, headers=None, timeout=None: ConditionalResponse(200, body))
    assert fetch("https://x/ports.json.gz", gzipped=True)[0] == {"ports": {}}

    ## Decompressed on the way already (Content-Encoding: gzip).
    plain = json.dumps({"ports": {}}).encode()
    monkeypatch.setattr(hm_net.requests, "get", lambda url, headers=None, timeout=None: ConditionalResponse(200, plain))
    assert fetch("https://x/ports.json.gz", gzipped=True)[0] == {"ports": {}}

    ## Broken.
    monkeypatch.setattr(hm_net.requests, "get", lambda url, headers=None, timeout=None: ConditionalResponse(200, body[:20]))
    assert fetch("https://x/ports.json.gz", gzipped=True)[0] is None


@pytest.fixture
def gz_source(hm, ports_json_data, monkeypatch):
    """The PortMaster source with a fake server that has ports.json and, when gz_works, ports.json.gz."""
    calls = []
    state = {"gz_works": True}
    data = dict(ports_json_data, features=["ports.json.gz", 7])

    def fetch(url, validators=None, gzipped=False):
        calls.append((url.rsplit("/", 1)[1], gzipped, validators))
        if url.endswith(".gz") and not state["gz_works"]:
            return None, {}
        tag = '"gz"' if url.endswith(".gz") else '"plain"'
        if validators and validators.get('etag') == tag:
            return hm_net.NOT_MODIFIED, validators
        return json.loads(json.dumps(data)), {"etag": tag}

    monkeypatch.setattr(hm_net, "fetch_json_if_changed", fetch)
    source = hm.sources['pm']
    source._config['url'] = "https://example.com/ports.json"
    source.calls = calls
    source.state = state
    return source


def test_features_gz(gz_source):
    source = gz_source
    ## No features known yet: the plain file, which says there's a .gz.
    source.update()
    assert source.calls == [("ports.json", False, None)]
    assert source._config['features'] == ["ports.json.gz"]

    ## Then the .gz, with no validators (they were the plain file's).
    source.update()
    assert source.calls[1] == ("ports.json.gz", True, None)
    assert source._config['validators'] == {"etag": '"gz"', "url": "https://example.com/ports.json.gz"}

    ## Unchanged: a 304 for the .gz.
    source.update()
    assert source.calls[2] == ("ports.json.gz", True, {"etag": '"gz"'})
    assert len(source.calls) == 3

    ## The .gz fails: the plain file.
    source.state["gz_works"] = False
    source.update()
    assert source.calls[3:] == [("ports.json.gz", True, {"etag": '"gz"'}), ("ports.json", False, None)]
    assert sorted(source.ports)


def test_features_gz_only_for_ports_json(gz_source):
    source = gz_source
    source._config['url'] = "https://example.com/other.json"
    source.update()
    source.update()
    assert [call[0] for call in source.calls] == ["other.json", "other.json"]


################################################################################
## Forced data refreshes (secret options > Debugging)
def test_force_some_data_refresh(conditional_source, hm):
    source = conditional_source
    source.update()
    source._images_json_file.write_text(json.dumps({
        "images.zip": {"md5": "z"},
        "images.000.zip": {"md5": "a", "images": []},
        "images.001.zip": {"md5": "b", "images": []},
        "images.002.zip": {"md5": "c", "images": []}}))
    hm.cfg_data.update({'last-info-check': "x", 'update_checked': "x", 'info-validators': {"porters.json": {"etag": "e"}}})

    hm.force_data_refresh(False)

    images = json.loads(source._images_json_file.read_text())
    assert [images[f"images.00{i}.zip"]['md5'] for i in range(3)] == [None, None, "c"]
    config = json.loads(source._file_name.read_text())
    assert config['last_checked'] is None
    assert 'validators' not in config
    assert config['version'] == source.VERSION
    ## Checked again, but with the info files' ETags.
    saved = json.loads(hm.cfg_file.read_text())
    assert 'last-info-check' not in saved and 'update_checked' not in saved
    assert saved['info-validators'] == {"porters.json": {"etag": "e"}}


def test_force_all_data_refresh(conditional_source, hm, make_hm):
    source = conditional_source
    source.update()
    hm.cfg_data.update({'last-info-check': "x", 'info-validators': {"porters.json": {"etag": "e"}}})
    (hm.cfg_dir / "themes.json").write_text("{}")

    hm.force_data_refresh(True)

    config = json.loads(source._file_name.read_text())
    assert config['version'] == 0
    assert config['last_checked'] is None
    assert 'info-validators' not in json.loads(hm.cfg_file.read_text())
    assert not (hm.cfg_dir / "themes.json").exists()

    ## The next start: an out-of-date cache, so images.zip is fetched whole too.
    assert make_hm().sources['pm']._images_md5 is None


## The cache file: the ports are kept out of the source file, which a check that finds ports.json unchanged rewrites
@pytest.fixture
def no_info_fetch(monkeypatch):
    """An online HarbourMaster's PortMaster-Info check, answered with empty files."""
    from harbourmaster import hm_info
    monkeypatch.setattr(hm_info, "fetch_data_if_changed", lambda url, validators=None: (b'{}', {}))


def test_ports_are_in_the_cache_file(conditional_source, make_hm, ports_json_data):
    source = conditional_source
    source.update()

    config = json.loads(source._file_name.read_text())
    cache = json.loads(source._cache_file.read_text())
    assert source._cache_file.name == "020_portmaster.cache.json"
    assert config['version'] == source.VERSION == 3
    assert config['data'] == {}
    assert sorted(cache['ports']) == sorted(ports_json_data['ports'])

    ## The next start reads them from there.
    hm = make_hm()
    assert sorted(hm.sources['pm'].ports) == sorted(ports_json_data['ports'])
    assert hm.sources['pm'].port_info("sprout.zip")['attr']['title'] == "-SPROUT-"


def test_unchanged_ports_json_does_not_write_the_cache(conditional_source):
    source = conditional_source
    source.update()

    written = []
    real_write = source._write_json
    source._write_json = lambda file_name, data, indent: (written.append(file_name.name), real_write(file_name, data, indent))
    source._update_images = lambda: None
    source.update()

    assert written == ["020_portmaster.source.json"]


def test_old_source_file_moves_to_the_cache_without_a_download(conditional_source, make_hm, ports_json_data, monkeypatch, no_info_fetch):
    source = conditional_source
    source.update()

    ## A version 2 source file, with the ports in it.
    config = json.loads(source._file_name.read_text())
    config['version'] = 2
    config['data'] = json.loads(source._cache_file.read_text())
    source._file_name.write_text(json.dumps(config))
    source._cache_file.unlink()

    fetched = []
    monkeypatch.setattr(hm_net, "fetch_json_if_changed", lambda url, *args, **kwargs: (fetched.append(url), (None, {}))[1])
    hm = make_hm(**{'offline': False, 'no-check': False})

    assert source._config['url'] not in fetched
    assert sorted(hm.sources['pm'].ports) == sorted(ports_json_data['ports'])
    assert json.loads(source._file_name.read_text())['data'] == {}
    assert json.loads(source._file_name.read_text())['version'] == 3
    assert sorted(json.loads(source._cache_file.read_text())['ports']) == sorted(ports_json_data['ports'])


@pytest.mark.parametrize("cache", [None, "", "not json", "[]"])
def test_missing_cache_is_fetched_again(conditional_source, make_hm, cache, no_info_fetch):
    source = conditional_source
    source.update()

    if cache is None:
        source._cache_file.unlink()
    else:
        source._cache_file.write_text(cache)

    ## Offline: no ports, and it's checked as soon as it can be.
    hm = make_hm()
    assert hm.sources['pm'].ports == []
    assert hm.sources['pm']._config['last_checked'] is None

    ## Online: downloaded whole (no ETag sent, there are no cached ports).
    hm = make_hm(**{'offline': False, 'no-check': False})
    assert source.calls[-1] is None
    assert hm.sources['pm'].ports
