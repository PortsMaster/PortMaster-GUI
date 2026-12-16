# SPDX-License-Identifier: MIT
#
# HarbourMaster.load_info(): the PortMaster-Info files (porters.json, port stats and trends), fetched from
# raw.githubusercontent.com with each file's ETag; and ports_info (bundled in ports_info_data.py).

import io
import json
import zipfile

import pytest

from harbourmaster import hm_info, ports_info_data
from harbourmaster.util import NOT_MODIFIED
from harbourmaster.util import calculate_git_blob_sha_data, calculate_git_blob_sha_file


class FakeInfoRepo:
    """PortMaster-Info as raw.githubusercontent.com serves it: an ETag per file, and a 304 when it's sent back."""
    def __init__(self, monkeypatch):
        self.files = {}
        self.fetched = []
        self.sent = {}
        self.corrupt = set()
        self.down = False

        monkeypatch.setattr(hm_info, "fetch_data_if_changed", self.fetch)

    def add(self, path, data):
        if isinstance(data, str):
            data = data.encode()

        self.files[path] = data

    @staticmethod
    def etag(data):
        return '"' + calculate_git_blob_sha_data(data) + '"'

    def fetch(self, url, validators=None):
        path = url.split("/PortMaster-Info/main/", 1)[1]
        self.fetched.append(path)
        self.sent[path] = validators

        data = self.files.get(path)
        if self.down or data is None:
            return None, {}

        if validators and validators.get('etag') == self.etag(data):
            return NOT_MODIFIED, validators

        if path in self.corrupt:
            data = b"{broken"

        return data, {"etag": self.etag(data)}


@pytest.fixture
def info_repo(monkeypatch):
    return FakeInfoRepo(monkeypatch)


@pytest.fixture
def info_hm(make_hm):
    """An offline HarbourMaster, switched online for load_info() calls."""
    hm = make_hm()
    hm.config['offline'] = False
    hm.config['no-check'] = False
    hm.cfg_data.pop('last-info-check', None)
    return hm


def zip_bytes(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as zf:
        for name, data in files.items():
            zf.writestr(name, data)

    return buffer.getvalue()


################################################################################
## The local files
def test_base_files_are_created(hm):
    cfg_dir = hm.cfg_dir

    ## Bundled now.
    assert not (cfg_dir / "ports_info.json").exists()
    assert json.loads((cfg_dir / "porters.json").read_text()) == {}
    assert json.loads((cfg_dir / "port_stats.json").read_text()) == {"ports": {}, "total_downloads": 0}
    assert json.loads((cfg_dir / "port_trends.json").read_text()) == {}
    ## The hand-made featured lists aren't used any more.
    assert not (cfg_dir / "featured_ports.json").exists()
    assert not (cfg_dir / "featured_images.zip").exists()
    assert not (cfg_dir / "featured_ports").exists()


def test_existing_files_are_kept(hm):
    (hm.cfg_dir / "porters.json").write_text('{"klops": {}}')
    hm.load_info()

    assert json.loads((hm.cfg_dir / "porters.json").read_text()) == {"klops": {}}


def test_old_config_keys_are_dropped(hm):
    hm.cfg_data.update({"featured_ports_checked": 1, "porters_checked": 2, "ports_info_checked": 3, "keep": 4})
    hm.load_info()

    assert hm.cfg_data["keep"] == 4
    for key in ("featured_ports_checked", "porters_checked", "ports_info_checked"):
        assert key not in hm.cfg_data


def set_ports_info(monkeypatch, hm, data):
    monkeypatch.setattr(ports_info_data, "PORTS_INFO", data)
    hm._PORTS_INFO = None


def test_bundled_ports_info(hm):
    hm._PORTS_INFO = None
    info = hm.ports_info()

    assert len(info["items"]) > 500 and len(info["ports"]) > 250
    ## Nothing in it is dropped by the cleaning.
    assert info == hm_info.clean_ports_info(ports_info_data.PORTS_INFO)


@pytest.mark.parametrize("contents", ["", "{]", "null"])
def test_bad_porters_falls_back_to_empty(hm, contents):
    (hm.cfg_dir / "porters.json").write_text(contents)
    hm._PORTERS = None

    assert hm.porters() == {}
    assert hm.porters_list() == []


def test_porters_list(hm):
    (hm.cfg_dir / "porters.json").write_text('{"klops": {}, "Cebion": {}}')
    hm._PORTERS = None

    assert hm.porters_list() == ["klops", "Cebion"]


@pytest.mark.parametrize("contents, expected", [
    ('{"ports": {"sprout.zip": 12}}', 12),
    ('{"ports": {}}', 0),
    ('{"total_downloads": 5}', 0),
    ('[1, 2]', 0),
    ('garbage', 0),
    (None, 0),
    ])
def test_port_downloads(hm, contents, expected):
    stats = hm.cfg_dir / "port_stats.json"
    if contents is None:
        stats.unlink()
    else:
        stats.write_text(contents)

    hm._PORTS_DOWNLOAD = None
    assert hm.port_downloads("sprout.zip") == expected
    assert hm.port_downloads("other.zip") == 0


################################################################################
## Fetching
def test_offline_does_not_fetch(hm, info_repo):
    hm.load_info()
    assert info_repo.fetched == []


def test_fetch_new_files(info_hm, info_repo):
    info_repo.add("porters.json", '{"klops": {}}')
    info_repo.add("port_stats.json", '{"ports": {"a.zip": 3}, "total_downloads": 3}')
    info_repo.add("ports_info.json", '{"items": {}}')
    info_hm.load_info()

    cfg_dir = info_hm.cfg_dir
    assert json.loads((cfg_dir / "porters.json").read_text()) == {"klops": {}}
    assert json.loads((cfg_dir / "port_stats.json").read_text())["ports"] == {"a.zip": 3}
    ## Only the files PortMaster uses: ports_info.json is bundled.
    assert sorted(info_repo.fetched) == ["port_stats.json", "port_trends.json", "porters.json"]
    assert not (cfg_dir / "ports_info.json").exists()
    assert not list(cfg_dir.glob("*.tmp"))
    assert info_hm.cfg_data['last-info-check']
    assert info_hm.cfg_data['info-validators']["porters.json"] == {"etag": info_repo.etag(b'{"klops": {}}')}


def test_unchanged_files_get_a_304(info_hm, info_repo):
    info_repo.add("porters.json", '{"klops": {}}')
    info_hm.load_info()

    info_hm.cfg_data['last-info-check'] = "2020-01-01T00:00:00"
    (info_hm.cfg_dir / "porters.json").write_text('{"local": {}}')
    info_hm.load_info()

    ## The ETag went back, and the 304 kept the file.
    assert info_repo.sent["porters.json"] == {"etag": info_repo.etag(b'{"klops": {}}')}
    assert json.loads((info_hm.cfg_dir / "porters.json").read_text()) == {"local": {}}


def test_no_etag_without_the_file(info_hm, info_repo):
    info_repo.add("porters.json", '{"klops": {}}')
    info_hm.load_info()

    ## Deleted: fetched again, whole.
    (info_hm.cfg_dir / "porters.json").unlink()
    info_hm.cfg_data['last-info-check'] = "2020-01-01T00:00:00"
    info_hm.load_info()

    assert info_repo.sent["porters.json"] is None
    assert json.loads((info_hm.cfg_dir / "porters.json").read_text()) == {"klops": {}}


def test_checked_recently_does_not_fetch(info_hm, info_repo):
    import datetime
    info_hm.cfg_data['last-info-check'] = datetime.datetime.now().isoformat()
    info_hm.load_info()

    assert info_repo.fetched == []


def test_checked_long_ago_fetches(info_hm, info_repo):
    info_hm.cfg_data['last-info-check'] = "2020-01-01T00:00:00"
    info_hm.load_info()

    assert len(info_repo.fetched) == 3


def test_checked_every_6_hours(info_hm, info_repo):
    import datetime
    info_hm.cfg_data['last-info-check'] = (datetime.datetime.now() - datetime.timedelta(hours=5)).isoformat()
    info_hm.load_info()
    assert info_repo.fetched == []

    info_hm.cfg_data['last-info-check'] = (datetime.datetime.now() - datetime.timedelta(hours=7)).isoformat()
    info_hm.load_info()
    assert len(info_repo.fetched) == 3


def test_nothing_fetched_goes_offline(info_hm, info_repo):
    ## No network: the port sources don't try either.
    info_repo.down = True
    info_hm.load_info()

    assert info_hm.config['offline'] is True
    assert 'last-info-check' not in info_hm.cfg_data


def test_one_missing_file_is_not_offline(info_hm, info_repo):
    ## The API's rate limit used to put PortMaster offline; a file that fails now only keeps its old copy.
    info_repo.add("porters.json", '{"klops": {}}')
    info_hm.load_info()

    assert info_hm.config['offline'] is False
    assert info_hm.cfg_data['last-info-check']
    assert json.loads((info_hm.cfg_dir / "porters.json").read_text()) == {"klops": {}}
    assert json.loads((info_hm.cfg_dir / "port_stats.json").read_text()) == {"ports": {}, "total_downloads": 0}


def test_bad_download_keeps_the_old_file(info_hm, info_repo):
    info_repo.add("porters.json", '{"new": {}}')
    info_repo.corrupt.add("porters.json")
    info_hm.load_info()

    assert json.loads((info_hm.cfg_dir / "porters.json").read_text()) == {}
    ## No ETag kept for it: fetched whole next time.
    assert "porters.json" not in info_hm.cfg_data['info-validators']


def test_bad_saved_validators(info_hm, info_repo):
    info_repo.add("porters.json", '{"klops": {}}')
    info_hm.cfg_data['info-validators'] = ["junk"]
    info_hm.load_info()

    assert json.loads((info_hm.cfg_dir / "porters.json").read_text()) == {"klops": {}}


################################################################################
## Featured ports: made from the download charts, the old files aren't fetched and go (ports_info.json too)
def test_old_featured_files_are_removed(hm):
    (hm.cfg_dir / "featured_ports.json").write_text("[]")
    (hm.cfg_dir / "featured_images.zip").write_bytes(b"zip")
    (hm.cfg_dir / "featured_ports").mkdir(exist_ok=True)
    (hm.cfg_dir / "featured_ports" / "banner.jpg").write_bytes(b"jpg")
    (hm.cfg_dir / "ports_info.json").write_text("{}")
    hm.load_info()

    for name in ("featured_ports.json", "featured_images.zip", "featured_ports", "ports_info.json"):
        assert not (hm.cfg_dir / name).exists(), name


def test_featured_files_are_not_fetched(info_hm, info_repo):
    info_repo.add("port_trends.json", b'{"version": 1}')
    info_repo.add("featured_ports.json", b"[]")
    info_repo.add("featured_images.zip", zip_bytes({"images/one.png": b"png1"}))
    info_repo.add("images/two.png", b"png2")
    info_hm.load_info()

    assert (info_hm.cfg_dir / "port_trends.json").read_bytes() == b'{"version": 1}'
    assert not any("featured" in path or "images/" in path for path in info_repo.fetched)
    assert not (info_hm.cfg_dir / "featured_ports").exists()


################################################################################
## runtimes.json
def test_runtimes_file_is_loaded(make_hm, hm_dirs):
    hm = make_hm()
    hm.runtimes_file.write_text(json.dumps({"mono.squashfs": {"name": "Mono", "status": "Unknown", "remote": {}}}))

    hm.load_info()
    assert hm.runtimes_info["mono.squashfs"]["name"] == "Mono"


def test_bad_runtimes_file(make_hm):
    hm = make_hm()
    hm.runtimes_file.write_text("garbage")

    hm.load_info()
    assert hm.runtimes_info == {}


def test_git_blob_sha():
    ## The same as `git hash-object`.
    assert calculate_git_blob_sha_data(b"") == "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    assert calculate_git_blob_sha_data(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_git_blob_sha_file(tmp_path):
    path = tmp_path / "x"
    path.write_bytes(b"hello\n")
    assert calculate_git_blob_sha_file(path) == "ce013625030ba8dba906f756967f9e9ca394464a"
    assert calculate_git_blob_sha_file(tmp_path / "missing") is None


def test_ports_info_with_bad_values_is_cleaned(hm, monkeypatch):
    ## A bad copy of ports_info.json stopped PortMaster starting (it was downloaded then).
    set_ports_info(monkeypatch, hm, {
        "items": {"Good.sh": "good.zip", "Shared.sh": ["a.zip", 1, "b.zip"], "Bad.sh": 5, "Nameless.sh": "\u202e", "Empty.sh": []},
        "md5": {"abc": "Good.sh", "def": 1},
        "ports": {
            "good.zip": {"name": "good.zip", "items": ["Good.sh", "good/"], "file": "good/port.json"},
            "noname.zip": {"name": 1, "items": ["N.sh"], "file": "n/port.json"},
            "outside.zip": {"name": "outside.zip", "items": ["O.sh"], "file": "../outside/port.json"},
            "notjson.zip": {"name": "notjson.zip", "items": ["J.sh"], "file": "j/script.sh"},
            "unsafe.zip": {"name": "unsafe.zip", "items": ["../../home"], "file": "u/port.json"},
            "noitems.zip": {"name": "noitems.zip", "file": "x/port.json"},
            "list.zip": ["x"],
            },
        "portsmd_fix": {"cebion": ["Cebion"], "x": 1},
        })

    info = hm.ports_info()

    assert info["items"] == {"Good.sh": "good.zip", "Shared.sh": ["a.zip", "b.zip"]}
    assert info["md5"] == {"abc": "Good.sh"}
    assert sorted(info["ports"]) == ["good.zip", "noname.zip"]
    assert info["ports"]["noname.zip"]["name"] == "noname.zip"
    assert info["portsmd_fix"] == {"cebion": ["Cebion"]}


@pytest.mark.parametrize("contents", [[], "x", None, {"items": [], "ports": 1}])
def test_ports_info_wrong_shape(hm, monkeypatch, contents):
    set_ports_info(monkeypatch, hm, contents)

    assert hm.ports_info() == {"items": {}, "md5": {}, "ports": {}, "portsmd_fix": {}}
    hm.load_ports()


@pytest.mark.parametrize("count, expected", [(5, 5), ("5", 0), (None, 0), (True, 0), ([1], 0)])
def test_port_downloads_must_be_numbers(hm, count, expected):
    ## They are sorted by, with each other.
    (hm.cfg_dir / "port_stats.json").write_text(json.dumps({"ports": {"game.zip": count}}))
    hm._PORTS_DOWNLOAD = None

    assert hm.port_downloads("game.zip") == expected


def test_port_stats_wrong_shape(hm):
    (hm.cfg_dir / "port_stats.json").write_text('{"ports": ["game.zip"]}')
    hm._PORTS_DOWNLOAD = None

    assert hm.port_downloads("game.zip") == 0
