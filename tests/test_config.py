import json

import pytest

from core.config import load_config, validate_config

BASE = {"target_url": "http://localhost", "allowed_hosts": ["localhost"]}


def test_load_and_fill_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"target_url": "http://localhost:8888", "allowed_hosts": ["localhost"]})
    )
    config = load_config(path)
    assert config["execution"]["max_requests"] == 100
    assert config["crawl"]["exclude_patterns"]
    assert config["auth"] == {}


def test_validation_does_not_modify_input():
    data = dict(BASE)
    validate_config(data)
    assert data == BASE


def test_reject_unknown_top_level_key():
    with pytest.raises(ValueError, match="Unknown configuration"):
        validate_config({**BASE, "typo": True})


def test_reject_unknown_section_key():
    with pytest.raises(ValueError, match="Unknown crawl keys"):
        validate_config({**BASE, "crawl": {"max_page": 3}})


def test_reject_wrong_type_and_negative_limit():
    with pytest.raises(ValueError, match="Invalid type"):
        validate_config({**BASE, "crawl": {"max_pages": True}})
    with pytest.raises(ValueError, match="limit"):
        validate_config({**BASE, "execution": {"max_requests": -1}})
    with pytest.raises(ValueError, match="limit"):
        validate_config({**BASE, "crawl": {"max_pages": 0}})


def test_reject_invalid_analysis_thresholds():
    with pytest.raises(ValueError, match="thresholds"):
        validate_config(
            {**BASE, "analysis": {"same_data_threshold": 0.4, "partial_data_threshold": 0.5}}
        )


def test_reject_url_and_file_together():
    with pytest.raises(ValueError, match="either"):
        validate_config({**BASE, "openapi": {"url": "http://localhost/o.json", "file": "o.json"}})
