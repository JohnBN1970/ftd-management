"""Read-only Dutch address search through the official PDOK location server."""
import json
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
MAX_RESPONSE = 128 * 1024
FIELDS = "type,straatnaam,huis_nlt,huisnummer,huisletter,huisnummertoevoeging,postcode,woonplaatsnaam,weergavenaam"

class AddressSearchUnavailable(Exception):
    pass

def search_addresses(query):
    if not isinstance(query, str):
        raise ValueError("Invalid address query")
    query = " ".join(query.split())
    if not 3 <= len(query) <= 120 or len(query.split()) > 20:
        raise ValueError("Invalid address query")
    # Quote Solr metacharacters; the caller controls neither the host nor the filter.
    special = set('+-!(){}[]^"~*?:\\/|&')
    query = "".join("\\" + ch if ch in special else ch for ch in query)
    url = URL + "?" + urlencode({"q": query, "fq": "type:adres", "rows": 8, "fl": FIELDS})
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "FTD-Management/1.0"})
    try:
        with urlopen(request, timeout=5) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError("PDOK response too large")
        docs = json.loads(raw)["response"]["docs"]
        if not isinstance(docs, list):
            raise ValueError("Invalid PDOK response")
    except (OSError, URLError, ValueError, KeyError, TypeError) as exc:
        raise AddressSearchUnavailable() from exc
    results = []
    for doc in docs[:8]:
        if not isinstance(doc, dict) or doc.get("type") != "adres":
            continue
        def string(key):
            value = doc.get(key)
            return str(value).strip() if type(value) in (str, int) else ""
        street = string("straatnaam")
        number = string("huis_nlt")
        if not number:
            number = string("huisnummer") + string("huisletter")
            addition = string("huisnummertoevoeging")
            if addition:
                number += "-" + addition
        postcode = string("postcode")
        city = string("woonplaatsnaam")
        if not all((street, number, postcode, city)):
            continue
        address = street + " " + number
        label = string("weergavenaam") or address + ", " + postcode + " " + city
        if any(len(value) > 500 for value in (address, postcode, city, label)):
            continue
        results.append({"address": address, "postcode": postcode, "city": city,
                        "country": "Nederland", "label": label})
    return results
