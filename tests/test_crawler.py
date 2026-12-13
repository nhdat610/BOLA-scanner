from crawler.crawler import normalize_url


def test_normalize_url_removes_fragment():
    url = "https://books.toscrape.com/catalogue/page-1.html#reviews"
    assert normalize_url(url) == "https://books.toscrape.com/catalogue/page-1.html"


def test_normalize_url_adds_root_path():
    assert normalize_url("https://books.toscrape.com") == "https://books.toscrape.com/"
