"""Rålager: hvert API-svar lagres uendret, med metadata, men uten API-nøkkel."""

from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

HEMMELIGE = {"securitytoken", "api_key", "token"}


@dataclass(frozen=True)
class Henting:
    fetch_id: str
    kilde: str
    datasett: str
    url: str
    parametere: str
    hentet_utc: str
    http_status: int
    sha256: str
    filsti: str


def _nokkel(kilde: str, url: str, parametere: dict) -> tuple[str, str]:
    rene = {k: str(v) for k, v in sorted(parametere.items()) if k.lower() not in HEMMELIGE}
    tekst = json.dumps(rene, ensure_ascii=False)
    return hashlib.sha256(f"{kilde}|{url}|{tekst}".encode()).hexdigest()[:20], tekst


class Raalager:
    def __init__(self, mappe: Path):
        self.mappe = Path(mappe) / "raw"

    def finn(self, kilde: str, datasett: str, url: str, parametere: dict):
        """Nyeste lagrede svar på samme spørring, eller None."""
        nokkel, _ = _nokkel(kilde, url, parametere)
        treff = sorted((self.mappe / kilde / datasett).glob(f"{nokkel}_*.json"))
        if not treff:
            return None
        henting = Henting(**json.loads(treff[-1].read_text(encoding="utf-8")))
        return henting, self.les(henting)

    def les(self, henting: Henting) -> bytes:
        innhold = gzip.decompress((self.mappe / henting.filsti).read_bytes())
        if hashlib.sha256(innhold).hexdigest() != henting.sha256:
            raise ValueError(f"Sjekksum stemmer ikke for {henting.filsti}")
        return innhold

    def lagre(self, kilde, datasett, url, parametere, innhold: bytes, http_status=200) -> Henting:
        nokkel, tekst = _nokkel(kilde, url, parametere)
        naa = datetime.now(timezone.utc)
        fetch_id = f"{nokkel}_{naa:%Y%m%dT%H%M%S%f}"
        mappe = self.mappe / kilde / datasett
        mappe.mkdir(parents=True, exist_ok=True)
        (mappe / f"{fetch_id}.gz").write_bytes(gzip.compress(innhold, mtime=0))
        henting = Henting(
            fetch_id, kilde, datasett, url, tekst, naa.isoformat(), http_status,
            hashlib.sha256(innhold).hexdigest(), f"{kilde}/{datasett}/{fetch_id}.gz",
        )
        (mappe / f"{fetch_id}.json").write_text(
            json.dumps(asdict(henting), ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return henting
