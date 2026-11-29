"""Texts written by the integration, in the languages of the i18n folder.

Home Assistant translates entity names and setup screens itself (translations
folder). These files cover status texts, notifications and the dashboard.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
import json
from pathlib import Path

TEXTS_DIR = Path(__file__).parents[1] / "i18n"
FALLBACK = "en"


def languages() -> list[str]:
    return sorted(path.stem for path in TEXTS_DIR.glob("*.json"))


def resolve(language: str) -> str:
    """The closest language there are texts for: es-419 uses es, else English."""
    known = {code.lower(): code for code in languages()}
    wanted = language.lower()
    return known.get(wanted) or known.get(wanted.split("-")[0]) or FALLBACK


def _read(language: str) -> dict:
    return json.loads((TEXTS_DIR / f"{language}.json").read_text(encoding="utf-8"))


class Texts:
    def __init__(self, data: dict, fallback: dict | None = None) -> None:
        self._data = data
        self._fallback = fallback or data

    def _find(self, key: str):
        group, _, name = key.rpartition(".")
        for source in (self._data, self._fallback):
            table = source.get(group, {}) if group else source
            if name in table:
                return table[name]
        raise KeyError(key)

    def __call__(self, key: str, /, **values: object) -> str:
        return self._find(key).format(**values)

    def number(self, value: float) -> str:
        return f"{value:g}".replace(".", self._find("format.decimal"))

    def date(self, day: date) -> str:
        return self(
            "format.date",
            weekday=self._find("format.weekdays")[day.weekday()],
            day=day.day,
            month=self._find("format.months")[day.month - 1],
        )

    def join(self, parts) -> str:
        """Sentences one after another, leaving out empty ones."""
        return self._find("format.join").join(part for part in parts if part)


@lru_cache
def load(language: str = FALLBACK) -> Texts:
    """Reads files: call it in an executor when inside Home Assistant."""
    english = _read(FALLBACK)
    code = resolve(language)
    return Texts(english if code == FALLBACK else _read(code), english)
