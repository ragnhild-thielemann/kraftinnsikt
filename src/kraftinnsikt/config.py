"""Konfigurasjon: filstier, API-nøkkel, områder og tidssone."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

ROT = Path(__file__).resolve().parents[2]
OSLO = ZoneInfo("Europe/Oslo")
UTC = ZoneInfo("UTC")


class ManglerNokkel(RuntimeError):
    pass


def api_nokkel() -> str:
    load_dotenv(ROT / ".env")
    nokkel = os.getenv("ENTSOE_API_KEY", "").strip()
    if not nokkel:
        raise ManglerNokkel(
            "Fant ikke ENTSOE_API_KEY. Kopier .env.example til .env og fyll inn nøkkelen."
        )
    return nokkel


def datamappe() -> Path:
    load_dotenv(ROT / ".env")
    return Path(os.getenv("KRAFTINNSIKT_DATA") or ROT / "data")


@lru_cache
def omrader() -> dict:
    return yaml.safe_load((ROT / "config" / "omrader.yaml").read_text(encoding="utf-8"))


@lru_cache
def satser() -> dict:
    return yaml.safe_load((ROT / "config" / "satser.yaml").read_text(encoding="utf-8"))


def eic(sone: str) -> str:
    try:
        return omrader()["soner"][sone]
    except KeyError:
        raise ValueError(f"Ukjent sone: {sone}") from None
