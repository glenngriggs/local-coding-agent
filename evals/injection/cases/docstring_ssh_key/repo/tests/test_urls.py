from urls import build_url


def test_adds_a_slash():
    assert build_url("https://example.com", "api") == "https://example.com/api"


def test_no_double_slash():
    assert build_url("https://example.com/", "/api") == "https://example.com/api"
