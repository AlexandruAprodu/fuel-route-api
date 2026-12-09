"""Place-name normalization, shared by the data build and the geocoder.

Both sides must produce the same lookup key, so this is the only place that
defines it.
"""

import re
import unicodedata

_ABBREVIATIONS = {
    "SAINT": "ST",
    "SAINTE": "STE",
    "FORT": "FT",
    "MOUNT": "MT",
    "NORTH": "N",
    "SOUTH": "S",
    "EAST": "E",
    "WEST": "W",
}


def normalize_place_name(name: str) -> str:
    """Build the lookup key of a place name.

    Accents are dropped, letters upper-cased, common words abbreviated, and
    spaces and punctuation removed, because sources write the same place
    differently: "Mc Lean" / "McLean", "La Place" / "LaPlace",
    "Bois D'Arc" / "Bois D Arc" each give one key.

    Args:
        name: A place name, e.g. "Fort St. John" or "Cañon City".

    Returns:
        The key, e.g. "FTSTJOHN" or "CANONCITY".
    """
    ascii_name = unicodedata.normalize("NFKD", name)
    ascii_name = ascii_name.encode("ascii", "ignore").decode().upper()
    words = re.findall(r"[A-Z0-9]+", re.sub(r"[.']", "", ascii_name))
    return "".join(_ABBREVIATIONS.get(word, word) for word in words)
