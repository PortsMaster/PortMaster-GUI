# SPDX-License-Identifier: MIT
#
# pugwash.update.portmaster_check_update(): PortMaster's self-update check, and
# config files broken by a power off while saving.

import datetime
import json

import pytest

import harbourmaster
from harbourmaster import util

from conftest import RecordingCallback


@pytest.fixture
def update(pugwash, monkeypatch, tmp_path):
    import pugwash.update as update

    tools = tmp_path / "updtools"
    (tools / "PortMaster" / "config").mkdir(parents=True)
    monkeypatch.setattr(harbourmaster, "HM_TOOLS_DIR", tools)
    monkeypatch.setattr(update, "PORTMASTER_VERSION", "2026.06.23-1000")
    monkeypatch.setattr(update, "PORTMASTER_RELEASE_CHANNEL", "stable")
    monkeypatch.setattr(update, "PORTMASTER_MIN_VERSION", "2024.01.01-0000")
    monkeypatch.setattr(update, "HarbourMaster", lambda *args, **kwargs: "hm")
    update.cfg_file = tools / "PortMaster" / "config" / "config.json"
    update.tools = tools
    return update


class FakePM:
    def __init__(self, release_info, answer=True):
        self.release_info = release_info
        self.answer = answer
        self.hm = None
        self.boxes = []
        self.installs = []
        self.fetched = []

    def run_task(self, func, *args, **kwargs):
        from harbourmaster.util import net
        if func is net.fetch_json_if_changed:
            self.fetched.append(args[0])
            self.sent = args[1]
            if isinstance(self.release_info, BaseException):
                raise self.release_info

            ## The server's ETag is the release's version.
            etag = json.dumps(self.release_info, sort_keys=True)
            if isinstance(self.sent, dict) and self.sent.get('etag') == etag:
                return net.NOT_MODIFIED, self.sent

            return self.release_info, ({'etag': etag} if self.release_info is not None else {})

        return func(*args, **kwargs)

    def apply_button_mapping(self):
        pass

    def message_box(self, text, want_cancel=False):
        self.boxes.append(text)
        return self.answer

    def do_install(self, name, url, allow_cancel=True, md5_source=None):
        self.installs.append((name, url, md5_source))


def release(version, channel="stable"):
    return {channel: {"version": version, "url": f"https://example.com/{version}/PortMaster.zip", "md5": "abc"}}


def write_config(update, data):
    update.cfg_file.write_text(json.dumps(data) if not isinstance(data, str) else data)


def config(update):
    return json.loads(update.cfg_file.read_text())


def check(update, pm, **config_values):
    cfg = {'no-check': False, 'offline': False, **config_values}
    return update.portmaster_check_update(pm, cfg, None), cfg


def test_newer_version_installs(update):
    pm = FakePM(release("2026.10.18-0059"))

    result, cfg = check(update, pm)

    assert result is True
    assert "new version of PortMaster (2026.10.18-0059)" in pm.boxes[0]
    assert pm.installs == [("PortMaster", "https://example.com/2026.10.18-0059/PortMaster.zip", "abc")]
    assert (update.tools / "PortMaster" / ".pugwash-reboot").is_file()
    assert config(update)['update_checked']
    ## Asked under no-check, so the HarbourMaster made for it doesn't update sources.
    assert cfg['no-check'] is True


def test_newer_version_declined(update):
    pm = FakePM(release("2026.10.18-0059"), answer=False)

    result, cfg = check(update, pm)

    assert result is False
    assert pm.installs == []
    assert pm.hm is None
    assert cfg['no-check'] is False


def test_same_version_does_nothing(update):
    pm = FakePM(release("2026.06.23-1000"))

    assert check(update, pm)[0] is False
    assert pm.boxes == []


def test_checked_recently_doesnt_fetch(update):
    write_config(update, {"update_checked": datetime.datetime.now().isoformat()})
    pm = FakePM(release("2099.01.01-0000"))

    assert check(update, pm)[0] is False
    assert pm.fetched == []


def test_checked_long_ago_fetches(update):
    write_config(update, {"update_checked": "2020-01-01T00:00:00"})
    pm = FakePM(release("2026.06.23-1000"))

    check(update, pm)
    assert len(pm.fetched) == 1


def test_fetch_error(update):
    pm = FakePM(OSError("no network"))
    assert check(update, pm)[0] is None


def test_nothing_fetched(update):
    assert check(update, FakePM(None))[0] is False
    ## Tried again next time.
    assert not update.cfg_file.exists()


def test_channel_missing_from_version_json(update):
    pm = FakePM(release("2099.01.01-0000", channel="beta"))
    assert check(update, pm)[0] is False
    assert pm.boxes == []


def test_wont_go_below_the_minimum_version(update):
    write_config(update, {"release_channel": "stable", "change_channel": True})
    pm = FakePM(release("2020.01.01-0000"))

    assert check(update, pm)[0] is False
    assert pm.boxes == []


def test_switching_channel_downgrades(update):
    write_config(update, {"release_channel": "stable", "change_channel": True})
    pm = FakePM(release("2026.01.01-0000"))

    class Hm:
        cfg_data = {'change_channel': True}
        saved = False

        def save_config(self):
            self.saved = True

    update.HarbourMaster = lambda *args, **kwargs: Hm()

    assert check(update, pm)[0] is True
    assert "Do you want to downgrade?" in pm.boxes[0]
    assert pm.hm.cfg_data['change_channel'] is False and pm.hm.saved


def test_older_version_without_a_channel_switch(update):
    pm = FakePM(release("2026.01.01-0000"))
    assert check(update, pm)[0] is False
    assert pm.boxes == []


def test_konami_reinstall(update):
    write_config(update, {"konami": True})
    pm = FakePM(release("2026.06.23-1000"))

    assert check(update, pm)[0] is True
    assert "reinstall PortMaster" in pm.boxes[0]


def test_unknown_channel_is_reset(update):
    from pugwash import PORTMASTER_RELEASE_VALUES
    write_config(update, {"release_channel": "nightly"})
    pm = FakePM(release("2026.06.23-1000", channel=PORTMASTER_RELEASE_VALUES[-1]))

    check(update, pm)
    assert config(update)['release_channel'] == PORTMASTER_RELEASE_VALUES[-1]


@pytest.mark.parametrize("contents", ["", "{", "\x00\x00\x00", "[1]", "\xff\xfe"])
def test_broken_config_json(update, contents):
    update.cfg_file.write_bytes(contents.encode('latin-1'))
    pm = FakePM(release("2026.10.18-0059"))

    assert check(update, pm)[0] is True


@pytest.mark.parametrize("info", [
    {"stable": {}},
    {"stable": "2099"},
    {"stable": {"version": "2099.01.01-0000"}},
    ["stable"],
    ])
def test_bad_version_json(update, info):
    ## A broken version.json on the server must not stop PortMaster from starting.
    pm = FakePM(info)
    assert check(update, pm)[0] is False
    assert pm.installs == []


################################################################################
## HarbourMaster's own config files
@pytest.mark.parametrize("contents", [b"", b"{", b"\x00" * 64, b"[]", b"\xff\xfe\xfa"])
def test_broken_config_json_starts_afresh(make_hm, hm_dirs, contents, callback):
    cfg_file = hm_dirs['tools_dir'] / "PortMaster" / "config" / "config.json"
    make_hm()
    cfg_file.write_bytes(contents)

    hm = make_hm()

    assert hm.cfg_data['theme'] == "default_theme"
    assert json.loads(cfg_file.read_text())['first-run'] is False


@pytest.mark.parametrize("contents, expected", [
    (None, {}),
    (b"", {}),
    (b"{", {}),
    (b"[1, 2]", {}),
    (b"\xff\xfe", {}),
    (b'{"a": 1}', {"a": 1}),
    ])
def test_json_load_dict(tmp_path, contents, expected):
    path = tmp_path / "x.json"
    if contents is not None:
        path.write_bytes(contents)

    assert util.json_load_dict(path) == expected
    assert util.json_load_dict(path, {"d": 1}) == (expected or {"d": 1})


def test_json_load_dict_default_is_copied(tmp_path):
    default = {"a": 1}
    result = util.json_load_dict(tmp_path / "missing.json", default)
    result["a"] = 2

    assert default == {"a": 1}


@pytest.mark.sdl
def test_gui_get_config_broken(gui, monkeypatch, tmp_path):
    tools = tmp_path / "guitools"
    (tools / "PortMaster" / "config").mkdir(parents=True)
    (tools / "PortMaster" / "config" / "config.json").write_text("{")
    monkeypatch.setattr(harbourmaster, "HM_TOOLS_DIR", tools)
    monkeypatch.setattr(gui, "hm", None)

    assert gui.get_config() == {}


def test_broken_themes_json(pugwash, hm):
    ## A themes.json missing keys took the theme list down with a KeyError.
    from types import SimpleNamespace
    from pugwash.theme import ThemeDownloader

    (hm.cfg_dir / "themes.json").write_text('{"name": "partial"}')
    downloader = ThemeDownloader(SimpleNamespace(hm=hm), None)

    assert downloader._config['prefix'] == "theme"
    assert downloader._config['name'] == "partial"


@pytest.mark.parametrize("contents", ["", "{", "[]"])
def test_unreadable_themes_json(pugwash, hm, contents):
    from types import SimpleNamespace
    from pugwash.theme import ThemeDownloader

    (hm.cfg_dir / "themes.json").write_text(contents)
    downloader = ThemeDownloader(SimpleNamespace(hm=hm), None)

    assert downloader._config['name'] == "PortMaster Themes"


def test_unchanged_version_json_uses_the_kept_copy(update):
    pm = FakePM(release("2026.10.18-0059"), answer=False)
    check(update, pm)
    kept = config(update)['update_cache']
    assert kept['data'] == release("2026.10.18-0059")

    ## An hour later: the ETag goes back, and the 304 still finds the new version.
    data = config(update)
    data['update_checked'] = "2020-01-01T00:00:00"
    write_config(update, data)
    pm2 = FakePM(release("2026.10.18-0059"), answer=False)
    check(update, pm2)

    assert pm2.sent == kept['validators']
    assert "new version of PortMaster (2026.10.18-0059)" in pm2.boxes[0]


@pytest.mark.parametrize("kept", [None, "x", {"validators": {"etag": "x"}}, {"validators": {"etag": "x"}, "data": 1}])
def test_bad_kept_copy_sends_no_etag(update, kept):
    write_config(update, {"update_cache": kept} if kept is not None else {})
    pm = FakePM(release("2026.06.23-1000"))
    check(update, pm)

    assert pm.sent is None


################################################################################
## The theme list: themes.json from the release download with its ETag, not the GitHub API
@pytest.fixture
def theme_server(monkeypatch):
    from harbourmaster.util import net
    themes = {"version": 1, "themes": {
        "hiviz": {"name": "Hi Viz", "creator": "kloptops", "image": None, "file": "hiviz.theme.zip", "md5": "abc"},
        "default_theme": {"name": "Default", "creator": "x", "image": None, "file": "default.theme.zip", "md5": "d"},
        }}
    server = {"themes": themes, "fetched": [], "sent": []}

    def fetch(url, validators=None):
        server["fetched"].append(url)
        server["sent"].append(validators)
        if validators and validators.get('etag') == '"v1"':
            return net.NOT_MODIFIED, validators
        return json.loads(json.dumps(server["themes"])), {"etag": '"v1"'}

    monkeypatch.setattr(net, "fetch_json_if_changed", fetch)
    ## No images.zip.md5: the images are skipped.
    monkeypatch.setattr(net, "fetch_text", lambda url: server["fetched"].append(url))
    return server


def make_downloader(hm):
    from types import SimpleNamespace
    from pugwash.theme import ThemeDownloader

    engine = SimpleNamespace(get_theme_dir=lambda name: hm.cfg_dir / "themes" / name)
    hm.config['offline'] = False
    hm.config['no-check'] = False
    return ThemeDownloader(SimpleNamespace(hm=hm), engine)


def test_theme_list_without_the_api(pugwash, hm, theme_server):
    downloader = make_downloader(hm)

    assert not any("api.github.com" in url for url in theme_server["fetched"])
    assert theme_server["fetched"][0] == "https://github.com/PortsMaster/PortMaster-Themes/releases/latest/download/themes.json"
    themes = downloader.get_theme_list()
    assert list(themes) == ["hiviz"]
    assert themes["hiviz"]["url"] == "https://github.com/PortsMaster/PortMaster-Themes/releases/latest/download/hiviz.theme.zip"
    assert themes["hiviz"]["md5"] == "abc"

    saved = json.loads((hm.cfg_dir / "themes.json").read_text())
    assert saved['validators'] == {"etag": '"v1"'}
    ## Left for older PortMasters.
    assert saved['url'] == "https://api.github.com/repos/PortsMaster/PortMaster-Themes/releases/latest"


def test_unchanged_theme_list(pugwash, hm, theme_server):
    make_downloader(hm)

    saved = json.loads((hm.cfg_dir / "themes.json").read_text())
    saved['last_checked'] = "2020-01-01T00:00:00"
    (hm.cfg_dir / "themes.json").write_text(json.dumps(saved))

    downloader = make_downloader(hm)
    assert theme_server["sent"][-1] == {"etag": '"v1"'}
    assert list(downloader.get_theme_list()) == ["hiviz"]


@pytest.mark.parametrize("bad", [None, [], {"themes": []}])
def test_bad_theme_list_keeps_the_old_one(pugwash, hm, theme_server, bad):
    make_downloader(hm)

    saved = json.loads((hm.cfg_dir / "themes.json").read_text())
    saved['last_checked'] = "2020-01-01T00:00:00"
    saved.pop('validators')
    (hm.cfg_dir / "themes.json").write_text(json.dumps(saved))

    theme_server["themes"] = bad
    downloader = make_downloader(hm)
    assert list(downloader.get_theme_list()) == ["hiviz"]
