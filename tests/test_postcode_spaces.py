from mapdata.addresses import normalize_postcode


def test_postal_codes_from_formatted_addresses():
    for separator in (" ", "\u00a0", "\u202f", "\t", "-"):
        assert normalize_postcode("k1p" + separator + "1j1") == "K1P1J1"
        assert normalize_postcode("01234" + separator + "5678") == "01234"
    assert normalize_postcode("\u00a0") is None
