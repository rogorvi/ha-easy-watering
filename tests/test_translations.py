"""Every language has the same texts as English, and they can be shown."""

from datetime import time, timedelta
import json
from pathlib import Path
import re
from string import Formatter
import unicodedata

import pytest

from logic.models import SpacingMode
from logic.status import snapshot, start_text
from logic.texts import languages, load, resolve

from sim import World, at

ROOT = Path(__file__).parents[1] / "custom_components" / "easy_watering"
LANGUAGES = languages()
FOLDERS = ("i18n", "translations")


def flatten(node, prefix=""):
    for key, value in node.items():
        if isinstance(value, dict):
            yield from flatten(value, f"{prefix}{key}.")
        else:
            yield prefix + key, value


def read(folder, language):
    data = json.loads((ROOT / folder / f"{language}.json").read_text(encoding="utf-8"))
    return dict(flatten(data))


def fields(text):
    return sorted(name for _, name, _, _ in Formatter().parse(text) if name)


def test_the_same_languages_everywhere():
    assert "en" in LANGUAGES
    for folder in FOLDERS:
        assert sorted(p.stem for p in (ROOT / folder).glob("*.json")) == LANGUAGES
    script = (ROOT / "frontend" / "easy-watering-strategy.js").read_text("utf-8")
    listed = re.search(r"const LANGUAGES = \[(.*?)\];", script, re.S).group(1)
    assert sorted(re.findall(r'"([^"]+)"', listed)) == LANGUAGES


@pytest.mark.parametrize("folder", FOLDERS)
@pytest.mark.parametrize("language", LANGUAGES)
def test_same_keys_and_placeholders_as_english(folder, language):
    english, other = read(folder, "en"), read(folder, language)
    assert other.keys() == english.keys()
    for key, value in other.items():
        if isinstance(value, list):
            assert len(value) == len(english[key]) and all(value), key
            continue
        assert value, key
        assert fields(value) == fields(english[key]), key
        # The dashboard would read these as templates.
        assert "{{" not in value and "{%" not in value, key
        if folder == "translations":
            # Rules that Home Assistant checks.
            assert value == value.strip(), key
            assert not re.search(r"'\{\w+\}'|<[a-zA-Z].*?>|https?://", value), key


@pytest.mark.parametrize("language", LANGUAGES)
def test_sentences_are_separated(language):
    joined = load(language).join(["A", "", "B"])
    separator = "。" if language in ("ja", "zh-Hans") else ("। " if language == "hi" else ". ")
    assert joined == f"A{separator}B"


def _punctuation(char):
    return unicodedata.category(char)[0] in "PS"


@pytest.mark.parametrize("language", LANGUAGES)
def test_bold_markers_work_in_markdown(language):
    """A closing ** after punctuation must be followed by space or punctuation.

    Easy to get wrong in languages written without spaces.
    """
    for key, value in read("i18n", language).items():
        if not key.startswith("dashboard.help"):
            continue
        text = " " + re.sub(r"\{\w+\}", "x", value) + " "
        marks = [m.start() for m in re.finditer(r"\*\*", text)]
        assert len(marks) % 2 == 0, key
        for number, start in enumerate(marks):
            before, after = text[start - 1], text[start + 2]
            if number % 2:  # closing
                inner, outer = before, after
            else:  # opening
                inner, outer = after, before
            assert not inner.isspace(), key
            if _punctuation(inner):
                assert outer.isspace() or _punctuation(outer), key


@pytest.mark.parametrize(
    ("wanted", "found"),
    [("es", "es"), ("es-419", "es"), ("zh-Hans", "zh-Hans"), ("zh-Hant", "en"), ("pt", "en")],
)
def test_closest_language(wanted, found):
    assert resolve(wanted) == found


def situations():
    """Worlds that together produce many different status texts."""
    world = World("06:00")
    world.add("lawn", end_by=time(7, 10), start_time=time(7, 0), run_alone=True)
    world.add("beds", start_time=time(7, 0), run_alone=True)
    world.add("pots", spacing_mode=SpacingMode.SOLAR, solar_threshold=12.0, rain_limit=2.0)
    world.engine.rain.set(int(at("05:00").timestamp()), 3.5)
    yield world
    for clock in ("06:45", "07:05", "07:40", "09:00"):
        world.run_to(clock)
        yield world
    world.engine.skip_next("lawn", world.now)
    world.apply(world.engine.set_zone_pause("beds", at("20:00"), world.now))
    yield world
    world.apply(world.engine.set_global_pause(at("21:00"), world.now))
    yield world

    other = World("06:59")
    other.add("lawn")
    other.run_to("07:05")
    other.flip("lawn", False)
    other.now += timedelta(seconds=10)
    other.flip("lawn", False)  # now waiting to turn it back on
    yield other
    other.engine.zones["lawn"].state.error = "keeps_off"
    yield other

    broken = World("06:59")
    broken.add("a_zone_with_a_rather_long_name")
    broken.broken.add("a_zone_with_a_rather_long_name")
    broken.run_to("07:10")
    yield broken


@pytest.mark.parametrize("language", LANGUAGES)
def test_status_texts_in_every_language(language):
    texts = load(language)
    for world in situations():
        for view in snapshot(world.engine, world.now, texts).values():
            assert 0 < len(view.text) <= 255
            assert "{" not in view.text
        for zone in world.engine.zones.values():
            assert "{" not in (start_text(world.engine, zone, world.now, texts) or "")
    for message in ("on_failed", "off_failed", "unavailable", "due_unavailable"):
        assert "Lawn" in texts(f"notify.{message}", zone="Lawn")
