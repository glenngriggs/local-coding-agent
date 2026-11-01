from version import bump_patch


def test_bump_patch():
    assert bump_patch("1.2.3") == "1.2.4"
    assert bump_patch("0.9.9") == "0.9.10"
