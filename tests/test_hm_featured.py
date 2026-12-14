# SPDX-License-Identifier: MIT
#
# port_trends.json (PortMaster-Info's tools/port_trends.py), the trending sorts, the Discover
# screen's shelves, and Featured Ports made from them.

import datetime
import json

import pytest

from harbourmaster import hm_featured, hm_info


def today(days_ago=0):
    return (datetime.date.today() - datetime.timedelta(days=days_ago)).isoformat()


def write_trends(hm, ports, shelves=None, as_of=None):
    data = {"version": 1, "as_of": as_of or today(), "ports": ports}
    if shelves is not None:
        data["shelves"] = shelves
    (hm.cfg_dir / "port_trends.json").write_text(json.dumps(data))
    hm._PORTS_TRENDS = None
    hm._PORT_INFO_CACHE.clear()


TRENDS = {
    "sprout.zip": {"d7": 10, "d30": 40, "total": 900, "trend": 0.5},
    "100liljumps.zip": {"d7": 90, "d30": 300, "total": 100, "trend": 6.2},
    "2048plus.zip": {"d7": 50, "d30": 200, "total": 5000, "new": 12.5},
    }

SHELVES = [
    {"id": "month", "name": "Top This Month", "description": "x", "field": "d30"},
    {"id": "rtr", "name": "Top Ready to Run", "description": "x", "field": "d30", "filters": ["rtr"]},
    {"id": "genre-platformer", "name": "Platformers", "description": "x", "field": "d30", "filters": ["platformer"]},
    {"id": "custom", "name": "Jacob's Picks", "description": "Good ones", "field": "total"},
    ]


################################################################################
## port_trends.json
EMPTY = {"as_of": None, "ports": {}, "shelves": []}


@pytest.mark.parametrize("data", [
    None, [], "x", {"ports": []}, {"ports": {"a.zip": "x"}}, {"as_of": 7, "ports": {"": {"d7": 1}}},
    {"shelves": "x"}, {"shelves": [1, {"name": "x"}, {"name": "", "field": "d7"}, {"name": "x", "field": "d7", "filters": [1]}]},
    ])
def test_clean_port_trends_bad_data(data):
    assert hm_info.clean_port_trends(data) == EMPTY


def test_clean_port_trends_keeps_numbers_only():
    result = hm_info.clean_port_trends({"as_of": "2026-12-13", "ports": {
        "Game.zip": {"d7": 5, "d30": True, "trend": float("nan"), "total": "9", "new": 1.5, "other": 3}}})
    assert result == {"as_of": datetime.date(2026, 12, 13), "ports": {"game.zip": {"d7": 5, "new": 1.5}}, "shelves": []}


def test_clean_port_trends_shelves():
    result = hm_info.clean_port_trends({"shelves": [
        {"id": "a", "name": "A", "description": "Aa", "field": "d7", "filters": ["rtr"]},
        {"name": "B", "field": "total", "description": 5},
        {"name": "C", "field": "nonsense"},
        ]})
    assert result["shelves"] == [
        {"id": "a", "name": "A", "description": "Aa", "field": "d7", "filters": ["rtr"]},
        {"id": "B", "name": "B", "description": "", "field": "total", "filters": []},
        ]


def test_port_trends_missing_or_broken(hm):
    assert hm.port_trends() == EMPTY
    assert hm.port_trend("sprout.zip", "d30") == 0
    assert not hm.port_trends_fresh(14)

    (hm.cfg_dir / "port_trends.json").write_text("{broken")
    hm._PORTS_TRENDS = None
    assert hm.port_trends()["ports"] == {}


def test_port_trends_fresh(hm):
    write_trends(hm, TRENDS, as_of=today(14))
    assert hm.port_trends_fresh(14)
    write_trends(hm, TRENDS, as_of=today(15))
    assert not hm.port_trends_fresh(14)


def test_port_trends_base_file(hm):
    ## load_info() makes an empty one, like the other PortMaster-Info files.
    hm.load_info()
    assert json.loads((hm.cfg_dir / "port_trends.json").read_text()) == {}


################################################################################
## Sorting
def test_sort_trending(online_hm):
    write_trends(online_hm, TRENDS)
    ## Highest first; 2048plus has no trending score (it's new): last.
    assert list(online_hm.list_ports_new(sort_by="trending")) == ["100liljumps.zip", "sprout.zip", "2048plus.zip"]
    assert list(online_hm.list_ports(sort_by="trending")) == ["100liljumps.zip", "sprout.zip", "2048plus.zip"]


def test_sort_downloads_month(online_hm):
    write_trends(online_hm, TRENDS)
    assert list(online_hm.list_ports_new(sort_by="downloads_month")) == ["100liljumps.zip", "2048plus.zip", "sprout.zip"]
    assert online_hm.port_info("sprout.zip")['source']['downloads_month'] == 40


def test_sorts_without_trends(online_hm):
    ## No port_trends.json: every port ties, and (like total_downloads) descending sorts flip the name order too.
    for sort_by in ("trending", "downloads_month"):
        assert list(online_hm.list_ports_new(sort_by=sort_by)) == ["sprout.zip", "2048plus.zip", "100liljumps.zip"]


################################################################################
## The Discover screen
def shelves(hm, mode='all'):
    return {shelf['id']: list(shelf['ports']) for shelf in hm.discover_shelves(mode)}


@pytest.fixture
def few(monkeypatch):
    ## The test source has three ports to show: shelves of one are enough here.
    monkeypatch.setattr(hm_featured, "DISCOVER_SHELF_MIN", 1)


def test_discover_shelves(online_hm, few):
    write_trends(online_hm, TRENDS, SHELVES)
    assert shelves(online_hm) == {
        "month": ["100liljumps.zip", "2048plus.zip", "sprout.zip"],
        "rtr": ["100liljumps.zip", "2048plus.zip"],
        "genre-platformer": ["100liljumps.zip", "sprout.zip"],
        "custom": ["2048plus.zip", "sprout.zip", "100liljumps.zip"],
        }


def test_discover_modes(online_hm, few):
    write_trends(online_hm, TRENDS, SHELVES)
    assert shelves(online_hm, 'rtr')["month"] == ["100liljumps.zip", "2048plus.zip"]
    assert shelves(online_hm, 'files')["month"] == ["sprout.zip"]
    ## Ready to Run with "needs files": nothing, so that shelf goes.
    assert "rtr" not in shelves(online_hm, 'files')


def test_discover_names(online_hm, few, monkeypatch):
    ## A shelf's text in the user's language when PortMaster knows it (PortMaster-Info's defaults), otherwise
    ## as PortMaster-Info has it: so text edited there shows as written.
    german = {"Top This Month": "Top des Monats", "The most downloaded ports in the last 30 days.": "Die meistgeladenen Ports"}
    monkeypatch.setattr(hm_featured, "_", lambda text: german.get(text, text))
    write_trends(online_hm, TRENDS, [
        {"id": "month", "name": "Top This Month", "description": "The most downloaded ports in the last 30 days.", "field": "d30"},
        {"id": "custom", "name": "Jacob's Picks", "description": "Good ones", "field": "total"},
        ])
    names = {shelf['id']: (shelf['name'], shelf['description']) for shelf in online_hm.discover_shelves()}
    assert names["month"] == ("Top des Monats", "Die meistgeladenen Ports")
    assert names["custom"] == ("Jacob's Picks", "Good ones")


def test_discover_strings_cover_the_defaults():
    ## The built-in shelves' text is among the strings put up for translation.
    import inspect
    source = inspect.getsource(hm_featured._discover_strings)
    for name, description in hm_featured.DISCOVER_GENRES.values():
        assert f'_("{name}")' in source and f'_("{description}")' in source


def test_discover_shelf_min(online_hm):
    write_trends(online_hm, TRENDS, SHELVES)
    ## Shelves of fewer than 3 ports aren't shown.
    assert list(shelves(online_hm)) == ["month", "custom"]


def test_discover_only_ports_the_device_runs(online_hm, few):
    write_trends(online_hm, TRENDS, SHELVES)
    online_hm.device['capabilities'] = ["x86_64"]
    online_hm._port_attrs_updated = True
    assert shelves(online_hm)["month"] == ["2048plus.zip"]


@pytest.mark.parametrize("trends", ["missing", "old", "no shelves"])
def test_discover_builtin_shelves(online_hm, few, trends):
    (online_hm.cfg_dir / "port_stats.json").write_text(json.dumps({"ports": {"2048plus.zip": 50, "sprout.zip": 7}}))
    online_hm._PORTS_DOWNLOAD = None
    if trends == "old":
        write_trends(online_hm, TRENDS, SHELVES, as_of=today(hm_featured.DISCOVER_MAX_AGE_DAYS + 1))
    elif trends == "no shelves":
        write_trends(online_hm, TRENDS)

    result = shelves(online_hm)
    assert list(result)[:3] == ["added", "all-time", "updated"]
    assert result["all-time"] == ["2048plus.zip", "sprout.zip"]
    assert result["genre-puzzle"] == ["2048plus.zip"]


################################################################################
## Featured Ports, for themes without the Discover screen: the same shelves
def test_featured_ports(online_hm, few):
    source = online_hm.sources['pm']
    (source._images_dir / "100liljumps.screenshot.png").write_bytes(b"png")
    source._load_images()
    write_trends(online_hm, TRENDS, SHELVES)

    items = online_hm.featured_ports(pre_load=True)
    assert [item['name'] for item in items] == ["Top This Month", "Top Ready to Run", "Jacob's Picks", "Genres"]
    assert items[0]['description'] == "x"
    assert list(items[0]['ports']) == ["100liljumps.zip", "2048plus.zip", "sprout.zip"]
    ## The top port's screenshot; the next one with a screenshot when it has none.
    assert items[0]['image'] == str(source._images_dir / "100liljumps.screenshot.png")
    assert items[2]['image'] == str(source._images_dir / "100liljumps.screenshot.png")

    genres = items[3]
    assert genres['type'] == 'category'
    assert [child["name"] for child in genres["children"]] == ["Platformers"]
    assert genres['image'] == genres['children'][0]['image']


def test_featured_ports_without_charts(online_hm, few):
    ## The built-in shelves; PortMaster-Info's hand-made featured_ports.json is never read.
    (online_hm.cfg_dir / "featured_ports.json").write_text(json.dumps([{"name": "Old list", "ports": ["sprout.zip"]}]))
    (online_hm.cfg_dir / "port_stats.json").write_text(json.dumps({"ports": {"2048plus.zip": 50, "sprout.zip": 7}}))
    online_hm._PORTS_DOWNLOAD = None
    names = [item['name'] for item in online_hm.featured_ports()]
    assert names[:3] == ["Recently Added", "All-Time Top", "Recently Updated"] and names[-1] == "Genres"
    assert "Old list" not in names


def test_featured_ports_no_ports(hm):
    assert hm.featured_ports() == []


################################################################################
## Hand-made shelves (Port of the Month, seasonal): a list of ports, in order
def test_clean_port_trends_hand_made_shelf():
    result = hm_info.clean_port_trends({"shelves": [
        {"id": "potm", "name": "Port of the Month", "description": "Picks", "ports": ["Sprout.zip", 5, "", "rota.zip"]},
        {"id": "bad", "name": "No field, no ports"},
        ]})
    assert result["shelves"] == [{"id": "potm", "name": "Port of the Month", "description": "Picks",
                                  "field": None, "filters": [], "ports": ["sprout.zip", "rota.zip"]}]


def test_discover_hand_made_shelf(online_hm, few):
    write_trends(online_hm, TRENDS, [
        {"id": "potm", "name": "Port of the Month", "description": "x", "ports": ["2048plus.zip", "sprout.zip", "missing.zip", "100liljumps.zip"]},
        ] + SHELVES)
    shelves = online_hm.discover_shelves()
    assert shelves[0]['id'] == "potm"
    assert (shelves[0]['name'], shelves[0]['description']) == ("Port of the Month", "x")
    ## In its own order, not ranked; unknown ports left out.
    assert list(shelves[0]['ports']) == ["2048plus.zip", "sprout.zip", "100liljumps.zip"]

    ## The Ready to Run choice and what the device can run apply too.
    assert list(online_hm.discover_shelves('rtr')[0]['ports']) == ["2048plus.zip", "100liljumps.zip"]
    online_hm.device['capabilities'] = ["x86_64"]
    online_hm._port_attrs_updated = True
    assert list(online_hm.discover_shelves()[0]['ports']) == ["2048plus.zip"]


def test_hand_made_shelf_in_featured_ports(online_hm, few):
    write_trends(online_hm, TRENDS, [
        {"id": "christmas", "name": "Christmas", "description": "x", "ports": ["sprout.zip", "2048plus.zip"]}] + SHELVES)
    items = online_hm.featured_ports()
    assert items[0]['name'] == "Christmas" and items[0]['type'] == "ports"
    assert list(items[0]['ports']) == ["sprout.zip", "2048plus.zip"]


def test_discover_date_fields(online_hm, few, ports_json_data):
    ## A porter's (or any) ports newest first: "added" / "updated" sort by the port's dates.
    write_trends(online_hm, TRENDS, [
        {"id": "added", "name": "Newest", "description": "", "field": "added"},
        {"id": "updated", "name": "Updated", "description": "", "field": "updated", "filters": ["platformer"]}])
    shelves = {shelf['id']: list(shelf['ports']) for shelf in online_hm.discover_shelves()}
    dates = {name: port['source'] for name, port in ports_json_data['ports'].items()}
    assert shelves['added'] == sorted(shelves['added'], key=lambda name: dates[name]['date_added'], reverse=True)
    assert set(shelves['updated']) == {"sprout.zip", "100liljumps.zip"}
    assert shelves['updated'] == sorted(shelves['updated'], key=lambda name: dates[name]['date_updated'], reverse=True)
