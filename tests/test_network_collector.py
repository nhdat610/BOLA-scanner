from crawler.network_collector import NetworkCollector
from core.scope import Scope


class FakeRequest:
    method = "get"
    resource_type = "fetch"
    post_data = None

    def __init__(self, url, headers):
        self.url = url
        self.headers = headers


def make_collector():
    scope = Scope(frozenset({"localhost", "api.example.test"}), "http://localhost:8888/")
    return NetworkCollector(scope, max_response_body=1000, quiet_ms=10, quiet_timeout_ms=100)


def test_authorization_is_captured_only_for_the_target_origin():
    collector = make_collector()
    collector._on_request(
        FakeRequest("http://localhost:8025/api", {"authorization": "Bearer other"}), ""
    )
    collector._on_request(
        FakeRequest("http://localhost:8888/api", {"authorization": "Bearer ok"}), ""
    )
    assert collector.authorization_by_host == {"localhost": "Bearer ok"}


def test_records_are_in_scope_only_and_redacted():
    collector = make_collector()
    collector._on_request(FakeRequest("https://elsewhere.test/a", {}), "")
    collector._on_request(
        FakeRequest("http://localhost:8888/a?token=abc", {"authorization": "Bearer ok"}),
        "http://localhost:8888/?session=1",
    )
    assert len(collector.records) == 1
    record = collector.records[0]
    assert record["request_headers"]["authorization"] == "[REDACTED]"
    assert "abc" not in record["url"] and "session=1" not in record["source_page"]
