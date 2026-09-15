from ai_laptop_hunter.domain.money import Money, parse_olx_kzt_price


def test_parse_explicit_tenge_price() -> None:
    assert parse_olx_kzt_price("600 000 тг.") == Money(600_000, "KZT")


def test_non_numeric_zero_unknown_or_wrong_currency_price_is_unknown() -> None:
    assert parse_olx_kzt_price("Договорная") is None
    assert parse_olx_kzt_price("0 тг.") is None
    assert parse_olx_kzt_price(None) is None
    assert parse_olx_kzt_price("600 000 USD") is None
    assert parse_olx_kzt_price("600 000 тг. USD") is None
