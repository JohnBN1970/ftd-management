import json
import unittest
from unittest.mock import patch, MagicMock
from urllib.parse import urlparse, parse_qs

from pdok_address import search_addresses, AddressSearchUnavailable

class PdokAddressTest(unittest.TestCase):
    @patch("pdok_address.urlopen")
    def test_address_selection_data(self, get):
        response = get.return_value.__enter__.return_value
        response.read.return_value = json.dumps({"response": {"docs": [
            {"type": "adres", "straatnaam": "Voorbeeldstraat", "huis_nlt": "12A-2",
             "postcode": "1234AB", "woonplaatsnaam": "Testplaats",
             "weergavenaam": "Voorbeeldstraat 12A-2, Testplaats"},
            {"type": "woonplaats", "woonplaatsnaam": "Testplaats"},
            {"type": "adres", "straatnaam": "Onvolledig"}
        ]}}).encode()
        self.assertEqual(search_addresses("1234AB 12A")[0], {
            "address": "Voorbeeldstraat 12A-2", "postcode": "1234AB",
            "city": "Testplaats", "country": "Nederland",
            "label": "Voorbeeldstraat 12A-2, Testplaats"})
        url = urlparse(get.call_args.args[0].full_url)
        self.assertEqual(url.hostname, "api.pdok.nl")
        self.assertEqual(parse_qs(url.query)["fq"], ["type:adres"])
        self.assertEqual(get.call_args.kwargs["timeout"], 5)

    @patch("pdok_address.urlopen")
    def test_empty_and_invalid_input(self, get):
        get.return_value.__enter__.return_value.read.return_value = b'{"response":{"docs":[]}}'
        self.assertEqual(search_addresses("1234 AB"), [])
        for invalid in ("", "ab", "a" * 121):
            with self.assertRaises(ValueError):
                search_addresses(invalid)
        self.assertEqual(get.call_count, 1)

    @patch("pdok_address.urlopen", side_effect=TimeoutError)
    def test_timeout(self, get):
        with self.assertRaises(AddressSearchUnavailable):
            search_addresses("Teststraat 1")

    @patch("pdok_address.urlopen")
    def test_invalid_response(self, get):
        get.return_value.__enter__.return_value.read.return_value = b'not json'
        with self.assertRaises(AddressSearchUnavailable):
            search_addresses("Teststraat 1")
