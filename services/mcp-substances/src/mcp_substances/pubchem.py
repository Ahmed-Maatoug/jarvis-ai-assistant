"""What a substance actually is, from PubChem.

Ahmed asked for every substance in the world. There are about 119 million in
PubChem alone, which is hundreds of gigabytes — so they are not bundled, they
are fetched and kept. The coverage is the same; only the disk usage differs.

That choice is a safety one as much as an engineering one. A hardcoded list of
a few hundred substances means every substance outside it gets answered from
the model's memory, and a confidently invented flash point is worse than no
flash point at all. Everything here is cited: it either came from PubChem or it
is reported as unknown.

Answers are cached in SQLite, so the second question about acetone is instant
and works with the network unplugged.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

REST = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"
VIEW = "https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound"
CACHE = Path("data/substances.db")

#: PubChem asks for no more than five requests a second. One lookup is three
#: calls, so a small gap keeps a burst of questions from being throttled.
_MIN_GAP = 0.22
_last_call = 0.0

#: The experimental properties worth carrying around. PubChem returns dozens;
#: these are the ones that decide whether something can be used safely.
WANTED = (
    "Melting Point", "Boiling Point", "Flash Point", "Density",
    "Solubility", "Vapor Pressure", "Autoignition Temperature",
    "Viscosity", "pH", "Odor", "Physical Description", "Color/Form",
    "Decomposition", "Stability/Shelf Life",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS lookups (
    query   TEXT PRIMARY KEY COLLATE NOCASE,
    payload TEXT NOT NULL,
    fetched TEXT NOT NULL
);
"""


class NotFound(LookupError):
    """PubChem has no compound by that name."""


@dataclass(slots=True)
class Substance:
    name: str
    cid: int = 0
    formula: str = ""
    weight: str = ""
    iupac: str = ""
    smiles: str = ""
    synonyms: list[str] = field(default_factory=list)
    properties: dict[str, str] = field(default_factory=dict)
    hazards: list[str] = field(default_factory=list)
    ghs: list[str] = field(default_factory=list)
    signal: str = ""

    @property
    def url(self) -> str:
        return f"https://pubchem.ncbi.nlm.nih.gov/compound/{self.cid}" if self.cid else ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "cid": self.cid, "formula": self.formula,
            "weight": self.weight, "iupac": self.iupac, "smiles": self.smiles,
            "synonyms": self.synonyms, "properties": self.properties,
            "hazards": self.hazards, "ghs": self.ghs, "signal": self.signal,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Substance:
        return cls(**{k: data.get(k, v) for k, v in {
            "name": "", "cid": 0, "formula": "", "weight": "", "iupac": "",
            "smiles": "", "synonyms": [], "properties": {}, "hazards": [],
            "ghs": [], "signal": "",
        }.items()})


def _db() -> sqlite3.Connection:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE)
    conn.executescript(_SCHEMA)
    return conn


def cached(query: str) -> Substance | None:
    with _db() as conn:
        row = conn.execute(
            "SELECT payload FROM lookups WHERE query = ?", (query.strip(),)
        ).fetchone()
    return Substance.from_dict(json.loads(row[0])) if row else None


def remember(query: str, substance: Substance) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO lookups (query, payload, fetched) VALUES (?, ?, ?)",
            (query.strip(), json.dumps(substance.as_dict()),
             time.strftime("%Y-%m-%dT%H:%M:%S")),
        )


def known_count() -> int:
    try:
        with _db() as conn:
            return conn.execute("SELECT COUNT(*) FROM lookups").fetchone()[0]
    except sqlite3.Error:
        return 0


def _get(client: httpx.Client, url: str) -> httpx.Response | None:
    global _last_call
    gap = time.monotonic() - _last_call
    if gap < _MIN_GAP:
        time.sleep(_MIN_GAP - gap)
    _last_call = time.monotonic()
    try:
        response = client.get(url)
    except httpx.RequestError:
        return None
    return response if response.status_code == 200 else None


def _strings(node: Any) -> list[str]:
    """Every display string under a PUG-View node, in order."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "String" and isinstance(value, str):
                found.append(value)
            else:
                found.extend(_strings(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_strings(item))
    return found


def _sections(record: dict, heading: str) -> list[dict]:
    out: list[dict] = []

    def walk(sections: list[dict]) -> None:
        for section in sections:
            if section.get("TOCHeading") == heading:
                out.append(section)
            walk(section.get("Section", []))

    walk(record.get("Record", {}).get("Section", []))
    return out


def lookup(name: str, *, refresh: bool = False) -> Substance:
    """Everything known about one substance.

    Three calls: identity, experimental properties, GHS classification. Any of
    them may come back empty and the rest still stand — a compound with no
    published flash point is normal, and should not fail the lookup.
    """
    query = name.strip()
    if not query:
        raise NotFound("no name given")
    if not refresh and (hit := cached(query)) is not None:
        return hit

    with httpx.Client(timeout=45.0, follow_redirects=True) as client:
        ident = _get(
            client,
            f"{REST}/compound/name/{httpx.URL(query).path}/property/"
            "MolecularFormula,MolecularWeight,IUPACName,SMILES,ConnectivitySMILES/JSON",
        )
        if ident is None:
            raise NotFound(
                f"PubChem has nothing called {query!r}. Check the spelling, or try "
                "a CAS number or a systematic name."
            )
        row = ident.json()["PropertyTable"]["Properties"][0]
        substance = Substance(
            name=query,
            cid=int(row.get("CID", 0)),
            formula=row.get("MolecularFormula", ""),
            weight=str(row.get("MolecularWeight", "")),
            iupac=row.get("IUPACName", ""),
            smiles=row.get("SMILES") or row.get("ConnectivitySMILES", ""),
        )

        if names := _get(client, f"{REST}/compound/cid/{substance.cid}/synonyms/JSON"):
            try:
                all_names = names.json()["InformationList"]["Information"][0]["Synonym"]
                substance.synonyms = all_names[:8]
            except (KeyError, IndexError):
                pass

        if props := _get(
            client, f"{VIEW}/{substance.cid}/JSON?heading=Experimental+Properties"
        ):
            record = props.json()
            for heading in WANTED:
                for section in _sections(record, heading):
                    if values := _strings(section.get("Information", [])):
                        substance.properties[heading] = values[0][:200]
                        break

        if ghs := _get(client, f"{VIEW}/{substance.cid}/JSON?heading=GHS+Classification"):
            blob = json.dumps(ghs.json())
            # H-statements come with their text attached; keep the pairing.
            statements = re.findall(r"(H\d{3}[A-Za-z]*)\s*[:(]?\s*([^\"\\]{0,90})", blob)
            seen: set[str] = set()
            for code, text in statements:
                if code in seen:
                    continue
                seen.add(code)
                substance.hazards.append(f"{code}: {text.strip(' :;-')}"[:110])
            substance.ghs = sorted({
                word for word in re.findall(r"GHS0\d", blob)
            })
            if match := re.search(r"\"(Danger|Warning)\"", blob):
                substance.signal = match.group(1)

    remember(query, substance)
    return substance


def describe(substance: Substance) -> str:
    """A readable summary, honest about what is missing."""
    lines = [f"{substance.name}"]
    if substance.iupac and substance.iupac.lower() != substance.name.lower():
        lines[0] += f"  ({substance.iupac})"
    bits = [b for b in (substance.formula, f"MW {substance.weight}" if substance.weight else "") if b]
    if bits:
        lines.append("  " + "   ".join(bits))
    if substance.smiles:
        lines.append(f"  SMILES {substance.smiles}")

    if substance.properties:
        lines.append("")
        for key, value in substance.properties.items():
            lines.append(f"  {key:<24}{value}")
    else:
        lines.append("\n  No experimental properties published.")

    if substance.signal or substance.hazards:
        lines.append("")
        if substance.signal:
            lines.append(f"  GHS signal word: {substance.signal.upper()}")
        for hazard in substance.hazards[:10]:
            lines.append(f"    {hazard}")
    else:
        lines.append("\n  No GHS classification published — that is not the same as safe.")

    if substance.url:
        lines.append(f"\n  {substance.url}")
    return "\n".join(lines)
