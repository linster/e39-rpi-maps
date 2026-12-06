"""Addresses: normalizing names (with libpostal's base dictionaries when
available, else a built-in fallback) and parsing what the user (or a contact
card) gives, shared by the map toolkit (which stores normalized names) and
the backend (which looks them up; mapdata.geocode).

Plain Python, no Django.

Normal form: lower case, accents folded, punctuation as spaces, stopwords
dropped, and abbreviations expanded to full canonical forms, so
"St. Laurent Blvd", "Boul. Saint-Laurent" and "saint laurent boulevard"
compare equal:
- street types (Street/St, Avenue/Ave/Av, Boulevard/Blvd/Boul, Chemin/Ch,
  Route/Rte, Crescent/Cres, ...) to their full form;
- directions (North/N/Nord, ...) to north, south, east, west, northeast, ...;
- "St"/"Ste" before a name to saint/sainte; at the end (or before a
  direction), St is street.
"""

import re
import unicodedata

from . import libpostal

# Street types -> canonical full spelling. English and French (Ontario, Quebec).
STREET_TYPES = {}
for canonical, spellings in {
    "street": ("street", "st", "str"),
    "avenue": ("avenue", "ave", "av"),
    "road": ("road", "rd"),
    "drive": ("drive", "dr", "drv"),
    "boulevard": ("boulevard", "blvd", "boul", "bd", "bvd"),
    "crescent": ("crescent", "cres", "cr", "crois", "croissant"),
    "court": ("court", "crt", "ct", "cour"),
    "place": ("place", "pl"),
    "lane": ("lane", "ln"),
    "way": ("way",),
    "terrace": ("terrace", "terr", "tce", "terrasse"),
    "parkway": ("parkway", "pkwy", "pky"),
    "highway": ("highway", "hwy"),
    "circle": ("circle", "cir", "circ"),
    "trail": ("trail", "trl"),
    "private": ("private", "pvt"),
    "square": ("square", "sq"),
    "gate": ("gate", "gt"),
    "line": ("line",),
    "concession": ("concession", "conc"),
    "sideroad": ("sideroad", "sdrd", "side road"),
    "grove": ("grove", "grv"),
    "heights": ("heights", "hts"),
    "point": ("point", "pt"),
    "rue": ("rue",),
    "chemin": ("chemin", "ch"),
    "route": ("route", "rte"),
    "montee": ("montee", "mtee"),
    "rang": ("rang", "rg"),
    "promenade": ("promenade", "prom"),
    "allee": ("allee", "all"),
    "impasse": ("impasse", "imp"),
    "carre": ("carre", "car"),
    "cote": ("cote",),
    "ruelle": ("ruelle",),
    "autoroute": ("autoroute", "aut"),
    "sentier": ("sentier",),
    "loop": ("loop",),
    "mews": ("mews",),
    "close": ("close",),
    "cove": ("cove", "cv"),
    "ridge": ("ridge", "rdg"),
    "park": ("park", "pk"),
    "crossing": ("crossing", "xing"),
    "bypass": ("bypass", "byp"),
    "freeway": ("freeway", "fwy"),
    "expressway": ("expressway", "expy"),
    "turnpike": ("turnpike", "tpke"),
}.items():
    for s in spellings:
        STREET_TYPES[s] = canonical

STREET_TYPE_CANONICAL = frozenset(STREET_TYPES.values())

DIRECTIONS = {
    "north": "north", "n": "north", "nord": "north",
    "south": "south", "s": "south", "sud": "south",
    "east": "east", "e": "east", "est": "east",
    "west": "west", "w": "west", "ouest": "west", "o": "west",
    "northeast": "northeast", "ne": "northeast", "nordest": "northeast",
    "northwest": "northwest", "nw": "northwest", "nordouest": "northwest", "no": "northwest",
    "southeast": "southeast", "se": "southeast", "sudest": "southeast",
    "southwest": "southwest", "sw": "southwest", "sudouest": "southwest", "so": "southwest",
}

DIRECTION_CANONICAL = frozenset(DIRECTIONS.values())

# Words that say nothing about which street ("de la", "of").
STOP_WORDS = frozenset({"de", "du", "des", "la", "le", "les", "l", "d", "of", "the"})

# Canadian provinces/territories and US states -> canonical 2-letter code.
REGION_MAP = {}
for code, names in {
    # Canada
    "ab": ("ab", "alta", "alberta"),
    "bc": ("bc", "british columbia", "colombie britannique"),
    "mb": ("mb", "man", "manitoba"),
    "nb": ("nb", "new brunswick", "nouveau brunswick"),
    "nl": ("nl", "nf", "nfld", "newfoundland", "newfoundland and labrador", "terre neuve et labrador"),
    "ns": ("ns", "nova scotia", "nouvelle ecosse"),
    "nt": ("nt", "nwt", "northwest territories", "territoires du nord ouest"),
    "nu": ("nu", "nunavut"),
    "on": ("on", "ont", "ontario"),
    "pe": ("pe", "pei", "prince edward island", "ile du prince edouard"),
    "qc": ("qc", "que", "pq", "quebec"),
    "sk": ("sk", "sask", "saskatchewan"),
    "yt": ("yt", "yk", "yukon"),
    # US states
    "al": ("al", "alabama"),
    "ak": ("ak", "alaska"),
    "az": ("az", "arizona"),
    "ar": ("ar", "arkansas"),
    "ca": ("california", "calif"),   # "ca" alone is ambiguous with Canada; handled in COUNTRY_MAP
    "co": ("co", "colorado"),
    "ct": ("ct", "connecticut"),
    "de": ("de", "delaware"),
    "dc": ("dc", "district of columbia"),
    "fl": ("fl", "florida"),
    "ga": ("ga", "georgia"),
    "hi": ("hi", "hawaii"),
    "id": ("id", "idaho"),
    "il": ("il", "illinois"),
    "in": ("in", "indiana"),
    "ia": ("ia", "iowa"),
    "ks": ("ks", "kansas"),
    "ky": ("ky", "kentucky"),
    "la": ("la", "louisiana"),
    "me": ("me", "maine"),
    "md": ("md", "maryland"),
    "ma": ("ma", "massachusetts"),
    "mi": ("mi", "michigan"),
    "mn": ("mn", "minnesota"),
    "ms": ("ms", "mississippi"),
    "mo": ("mo", "missouri"),
    "mt": ("mt", "montana"),
    "ne": ("ne", "nebraska"),
    "nv": ("nv", "nevada"),
    "nh": ("nh", "new hampshire"),
    "nj": ("nj", "new jersey"),
    "nm": ("nm", "new mexico"),
    "ny": ("ny", "new york"),
    "nc": ("nc", "north carolina"),
    "nd": ("nd", "north dakota"),
    "oh": ("oh", "ohio"),
    "ok": ("ok", "oklahoma"),
    "or": ("or", "oregon"),
    "pa": ("pa", "pennsylvania"),
    "ri": ("ri", "rhode island"),
    "sc": ("sc", "south carolina"),
    "sd": ("sd", "south dakota"),
    "tn": ("tn", "tennessee"),
    "tx": ("tx", "texas"),
    "ut": ("ut", "utah"),
    "vt": ("vt", "vermont"),
    "va": ("va", "virginia"),
    "wa": ("wa", "washington"),
    "wv": ("wv", "west virginia"),
    "wi": ("wi", "wisconsin"),
    "wy": ("wy", "wyoming"),
}.items():
    for n in names:
        REGION_MAP[n] = code

COUNTRY_MAP = {}
for code, names in {
    "ca": ("canada", "can", "ca"),
    "us": ("usa", "us", "united states", "united states of america", "etats unis", "u s a", "u s"),
    "gb": ("uk", "united kingdom", "great britain", "england", "scotland", "wales"),
    "fr": ("france",),
    "de": ("germany", "deutschland", "allemagne"),
}.items():
    for n in names:
        COUNTRY_MAP[n] = code

REGIONS = frozenset(REGION_MAP) | frozenset(COUNTRY_MAP)

CA_POSTCODE = re.compile(r"\b([abceghj-nprstvxy]\d[abceghj-nprstv-z])\s?(\d[abceghj-nprstv-z]\d)?\b", re.I)
US_ZIP = re.compile(r"\b(\d{5})(?:-\d{4})?\b")
HOUSE_NUMBER = re.compile(r"^(\d+)\s*([a-z]|1/2|½)?$", re.I)
# Secondary unit designators (apt, suite, unit, #302, etc.) stripped from street lines.
UNIT_PREFIX = re.compile(
    r"^(?:apt\.?|apartment|app\.?|appartement|suite|ste\.?|unit|unite|unité|bureau|room|rm\.?|floor|fl\.?|lot|no\.?|#)\s*[a-z0-9-]+$",
    re.I,
)
UNIT_INLINE_TRAILING = re.compile(
    r"(?:,|\s)+(?:apt\.?|apartment|app\.?|appartement|suite|ste\.?|unit|unite|unité|bureau|room|rm\.?|floor|fl\.?|#)\s*[a-z0-9-]+\s*$",
    re.I,
)
UNIT_INLINE_LEADING = re.compile(
    r"^(?:apt\.?|apartment|app\.?|appartement|suite|ste\.?|unit|unite|unité|bureau|room|rm\.?|#)\s*[a-z0-9-]+[\s,]+",
    re.I,
)

# Expansions that libpostal produces for ambiguous abbreviations (e.g. "dr" ->
# "doctor", "pl" -> "plain") which are rarely intended in street names.
_NON_STREET_EXPANSIONS = frozenset({"doctor", "docteur", "plain", "delaware", "louisiana", "mont"})
_SHORT_ABBREVS = frozenset({"st", "ste", "ave", "av", "rd", "dr", "blvd", "boul", "pl", "ln", "ct", "crt",
                            "cres", "ch", "rte", "n", "s", "e", "w", "o", "ne", "nw", "se", "sw"})


def fold(text):
    """Lower case, accents removed, anything but letters and digits as one space."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("'", " ").replace("’", " ")
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text).split())


def normalize_region(text):
    """Province or state name/abbreviation -> canonical 2-letter code, or None."""
    key = fold(text)
    if not key:
        return None
    if key == "ca":
        return None   # ambiguous with Canada unless explicitly in region context
    return REGION_MAP.get(key)


def normalize_country(text):
    """Country name/code -> canonical 2-letter ISO code, or None."""
    return COUNTRY_MAP.get(fold(text))


def _strip_stopwords(text):
    words = fold(text).split()
    if len(words) <= 1:
        return " ".join(words)
    kept = [w for w in words if w not in STOP_WORDS]
    return " ".join(kept or words)


def _fallback_street_tokens(name):
    """Built-in street normalization when libpostal isn't configured."""
    words = fold(name).split()
    out = []
    for i, w in enumerate(words):
        if w in ("st", "ste") and i + 1 < len(words) and words[i + 1] not in STREET_TYPES and \
                words[i + 1] not in DIRECTIONS:
            out.append("saint" if w == "st" else "sainte")
        elif w in STREET_TYPES:
            out.append(STREET_TYPES[w])
        elif w in DIRECTIONS and (i > 0 or len(words) > 1):
            out.append(DIRECTIONS[w])
        elif w in STOP_WORDS and len(words) > 1:
            continue
        else:
            out.append(w)
    return out


def _canonical_rank(expansion, orig_words):
    """Lower is better when picking one canonical form from libpostal's
    expansions for storing in map_street.norm."""
    tokens = expansion.split()
    orig_set = set(orig_words)
    penalty = 0
    for t in tokens:
        if t in _NON_STREET_EXPANSIONS and t not in orig_set:
            penalty += 50
        if t in _SHORT_ABBREVS and t not in STREET_TYPE_CANONICAL:
            penalty += 8
    # Disambiguate "st" at the end (or before a direction) -> "street", vs before a name -> "saint".
    for i, w in enumerate(orig_words):
        if w == "st":
            is_saint_pos = (i + 1 < len(orig_words)
                            and orig_words[i + 1] not in STREET_TYPES
                            and orig_words[i + 1] not in DIRECTIONS)
            if is_saint_pos and "street" in tokens and "street" not in orig_set:
                penalty += 20
            elif not is_saint_pos and "saint" in tokens and "saint" not in orig_set:
                penalty += 20
    # Prefer ordinal form ("1st", "5th") over bare digit ("1", "5") when both appear.
    if any(re.fullmatch(r"\d+(?:st|nd|rd|th)", t) for t in tokens):
        penalty -= 2
    # Slightly prefer canonical English/French full words over unexpanded tokens.
    return (penalty, -sum(len(t) for t in tokens), expansion)


def _clean_libpostal_expansions(name):
    """Folded, stopword-stripped, deduplicated libpostal expansions of a street."""
    # Drop stopwords before libpostal so French "de la" isn't expanded to
    # "delaware louisiana" by the English dictionary.
    cleaned = _strip_stopwords(name)
    if not cleaned:
        return []
    raw = libpostal.expand(cleaned, components=libpostal.ADDRESS_STREET)
    seen = set()
    out = []
    for item in raw:
        folded = _strip_stopwords(item)
        if not folded:
            continue
        # Unify French directional words ("nord" -> "north", etc.) so bilingual
        # queries match regardless of language.
        toks = folded.split()
        if len(toks) > 1:
            toks = [DIRECTIONS.get(t, t) for t in toks]
            folded = " ".join(toks)
        if folded not in seen:
            seen.add(folded)
            out.append(folded)
    return out


def street_expansions(name):
    """All normalized candidate spellings of a street name (canonical first).
    Uses libpostal when configured, else the built-in normalizer."""
    if not name or not name.strip():
        return []
    if libpostal.available():
        expansions = _clean_libpostal_expansions(name)
        if expansions:
            orig_words = _strip_stopwords(name).split()
            expansions.sort(key=lambda e: _canonical_rank(e, orig_words))
            # Filter out obvious non-street noise if clean candidates exist.
            orig_set = set(orig_words)
            clean = [e for e in expansions
                     if not any(t in _NON_STREET_EXPANSIONS and t not in orig_set for t in e.split())]
            return clean or expansions
    tokens = _fallback_street_tokens(name)
    return [" ".join(tokens)] if tokens else []


def street_tokens(name):
    """The canonical normal form of a street name, as a list of tokens."""
    exps = street_expansions(name)
    return exps[0].split() if exps else []


def normalize_street(name):
    """The canonical normal form of a street name, as a single string."""
    exps = street_expansions(name)
    return exps[0] if exps else ""


def core_tokens(tokens):
    """The tokens that name the street, without its type and direction
    (the parts a user may leave out or get wrong)."""
    core = [t for t in tokens if t not in STREET_TYPE_CANONICAL and t not in DIRECTION_CANONICAL]
    return core or list(tokens)


def street_search_terms(name):
    """Distinct token lists to look up in map_street_fts for a street query
    (canonical core tokens first, plus libpostal root tokens when they add a
    different spelling such as '5th' for 'Fifth')."""
    terms = []
    seen = set()

    def add(toks):
        t = tuple(toks)
        if t and t not in seen:
            seen.add(t)
            terms.append(list(t))

    for exp in street_expansions(name):
        add(core_tokens(exp.split()))

    if libpostal.available():
        cleaned = _strip_stopwords(name)
        if cleaned:
            for r in libpostal.expand(cleaned, components=libpostal.ADDRESS_STREET, root=True):
                toks = core_tokens(_strip_stopwords(r).split())
                if toks and not any(t in _NON_STREET_EXPANSIONS for t in toks):
                    add(toks)
    return terms


# Official prefixes of municipality names ("Township of Rideau Lakes").
PLACE_PREFIXES = re.compile(
    r"^(?:(?:the\s+)?(?:city|town|township|village|municipality|corporation of the \w+|united townships|"
    r"united counties)\s+of|ville|municipalite|canton|cantons unis|paroisse|village|cite)\s+(?:de\s+|d\s+|du\s+|des\s+)?",
    re.I)


def clean_place(name):
    """A locality's name for showing, without official prefixes:
    "Township of Rideau Lakes" -> "Rideau Lakes", "Ville de Gatineau" ->
    "Gatineau"."""
    name = (name or "").strip()
    folded = fold(name)
    m = PLACE_PREFIXES.match(folded)
    if not m or m.end() >= len(folded):
        return name
    # Drop as many words of the original as the prefix had.
    return " ".join(re.split(r"[\s']+", name)[len(folded[:m.end()].split()):]) or name


def normalize_place(name):
    """A locality's normal form ("Saint-Jérôme" -> "saint jerome",
    "Village of Merrickville-Wolford" -> "merrickville wolford")."""
    cleaned = clean_place(name)
    if not cleaned:
        return ""
    words = fold(cleaned).split()
    return " ".join("saint" if w == "st" else "sainte" if w == "ste" else w for w in words)


def normalize_postcode(code):
    """Canadian postal codes as "K1P1J1" (or the area, "K1P"), US ZIP codes
    as 5 digits, else the folded text without spaces; None if empty."""
    text = (code or "").strip().upper().replace(" ", "").replace("-", "")
    if not text:
        return None
    m = re.fullmatch(r"([A-Z]\d[A-Z])(\d[A-Z]\d)?", text)
    if m:
        return m.group(0)
    m = re.fullmatch(r"(\d{5})(\d{4})?", text)
    if m:
        return m.group(1)
    return text


def house_number_key(number):
    """(leading integer, normal text) of a house number: "12A" -> (12, "12A");
    None if it doesn't start with digits, or with more than 9 (not a house
    number: OSM has phone numbers and IDs in addr:housenumber)."""
    text = (number or "").strip().upper().replace(" ", "")
    m = re.match(r"(\d{1,9})(?!\d)", text)
    return (int(m.group(1)), text) if m else None


def split_street_number(line):
    """Extract (number, street) from a street line such as "110 Laurier Ave W",
    "Apt 4B, 110 Laurier Ave W", "110 Laurier Ave W Suite 200", or
    "Bank St 123". Returns (None, cleaned_street) if no house number is found."""
    text = (line or "").strip()
    if not text:
        return None, ""
    text = UNIT_INLINE_LEADING.sub("", text).strip()
    text = UNIT_INLINE_TRAILING.sub("", text).strip()
    # Leading house number: "123 Bank St", "12A Elm Cres", "12 1/2 Main St".
    # Don't swallow a space-separated directional ("1500 N Dinosaur Trail",
    # "100 E 42nd St") into the house number.
    m = re.match(r"^\s*(\d+(?:[a-z](?=\s|,)|\s*(?:1/2|½))?)[\s,]+(.+)$", text, re.I)
    if m:
        return m.group(1).replace(" ", ""), m.group(2).strip()
    # Trailing house number (European / reversed): "Bank St 123"
    m = re.match(r"^(.+?)\s+(\d+[a-z]?)$", text, re.I)
    if m:
        words = fold(m.group(1)).split()
        if words and words[-1] in STREET_TYPES:
            return m.group(2), m.group(1).strip()
    return None, text


def parse(query):
    """Free text ("123 Bank St, Ottawa, ON K1P 1J1, Canada") -> dict with
    street, number, locality, region, country, postcode (missing ones absent).
    Commas and newlines separate parts; without them, a known locality isn't
    guessed here (mapdata.geocode splits trailing known places against the map)."""
    text = (query or "").strip()
    if not text:
        return {}
    # Treat newlines as comma separators (common in vCard / calendar locations).
    text = re.sub(r"[\r\n]+", ", ", text)
    result = {}

    m = CA_POSTCODE.search(text)
    if m and (m.group(2) or re.fullmatch(r"\s*[a-z]\d[a-z]\s*", text, re.I)):
        result["postcode"] = normalize_postcode(m.group(0))
        text = (text[:m.start()] + text[m.end():]).strip()
    else:
        m = US_ZIP.search(text)
        if m and m.start() > 0 and not re.match(r"^\s*\d+\s*$", text[:m.start()]):
            result["postcode"] = m.group(1)
            text = (text[:m.start()] + text[m.end():]).strip()

    raw_parts = [p.strip() for p in text.split(",") if p.strip()]
    # "123, rue Principale": the number alone before the first comma.
    if len(raw_parts) > 1 and HOUSE_NUMBER.match(raw_parts[0]):
        raw_parts = [f"{raw_parts[0]} {raw_parts[1]}"] + raw_parts[2:]

    # Drop standalone unit segments ("Suite 200", "Apt 4B", "#3").
    parts = [p for p in raw_parts if not UNIT_PREFIX.match(p)]

    # Leading venue name before a numbered street line ("War Museum, 1 Vimy Pl, Ottawa").
    if len(parts) >= 2:
        n0, _ = split_street_number(parts[0])
        n1, _ = split_street_number(parts[1])
        if n0 is None and n1 is not None:
            parts = parts[1:]

    # Separate trailing country and province/state parts, while preserving
    # "Québec" in the locality position (parts[1] when longer than 3 chars).
    kept = []
    for i, p in enumerate(parts):
        fp = fold(p)
        if not fp:
            continue
        if i > 0 and fp in COUNTRY_MAP:
            result.setdefault("country", COUNTRY_MAP[fp])
            continue
        if i > 0 and fp in REGION_MAP:
            # "100 Grande Allée, Québec" or "123 Main St, New York, NY": a
            # homonymous city in position 1 stays a locality, not a region.
            is_homonymous_city = (
                i == 1 and len(fp) > 3 and (
                    fp == "quebec"
                    or any(fold(later) in REGION_MAP for later in parts[i + 1:])
                )
            )
            if not is_homonymous_city:
                result.setdefault("region", REGION_MAP[fp])
                continue
        if i == 0 and len(parts) == 1 and fp in COUNTRY_MAP:
            result.setdefault("country", COUNTRY_MAP[fp])
            continue
        kept.append(p)

    if not kept:
        return result

    number, street = split_street_number(kept[0])
    if number:
        result["number"] = number
    if street:
        result["street"] = street

    for p in kept[1:]:
        words = fold(p).split()
        # Peel trailing country and region tokens off "Ottawa ON" or "Edmonton AB Canada".
        while len(words) > 1 and words[-1] in COUNTRY_MAP:
            result.setdefault("country", COUNTRY_MAP[words.pop()])
        if len(words) > 2 and " ".join(words[-2:]) in REGION_MAP:
            result.setdefault("region", REGION_MAP[" ".join(words[-2:])])
            words = words[:-2]
        elif len(words) > 1 and words[-1] in REGION_MAP:
            result.setdefault("region", REGION_MAP[words.pop()])
        elif len(words) > 1 and words[-1] == "ca":
            result.setdefault("region", "ca")
            words.pop()
        if words:
            loc = normalize_place(" ".join(words))
            if loc:
                result["locality"] = loc
                break
    return result
