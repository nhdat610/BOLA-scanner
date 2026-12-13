from core.scope import Scope


def test_scope_checks_scheme_host_and_target_port():
    scope = Scope(frozenset({"localhost", "api.example.test"}), "http://localhost:8888/")
    assert scope.contains("http://localhost:8888/a")
    assert not scope.contains("ftp://localhost:8888/a")
    assert not scope.validate_request("http://localhost:8025/a")[0]
    assert scope.validate_request("https://api.example.test/a")[0]
    assert not scope.validate_request("https://api.example.test:9443/a")[0]


def test_explicit_host_port_is_allowed():
    scope = Scope(frozenset({"localhost:8888"}), "http://localhost:8888/")
    assert scope.contains("http://localhost:8888/")


def test_rejects_external_similar_and_non_http_urls():
    scope = Scope(frozenset({"books.toscrape.com"}))
    assert scope.allows("https://books.toscrape.com/catalogue/page-1.html")
    assert not scope.allows("https://example.com/")
    assert not scope.allows("https://books.toscrape.com.example.com/")
    assert not scope.allows("file:///etc/passwd")
    assert not scope.allows("https://user:pass@books.toscrape.com/")


def test_from_config_lowercases_hosts():
    scope = Scope.from_config(
        {"allowed_hosts": [" Example.TEST "], "target_url": "http://example.test/"}
    )
    assert scope.allows("http://example.test/a")
