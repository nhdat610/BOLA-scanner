from collector.openapi_parser import parse_openapi_document, parse_openapi_text


def test_parse_openapi_document():
    document = {
        "openapi": "3.0.0",
        "info": {"title": "Book API", "version": "1.0"},
        "paths": {
            "/books/{book_id}": {
                "get": {
                    "operationId": "getBook",
                    "parameters": [
                        {
                            "name": "book_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer"},
                        }
                    ],
                    "responses": {"200": {}, "404": {}},
                }
            }
        },
    }

    result = parse_openapi_document(document)

    assert result["version"] == "3.0.0"
    assert result["title"] == "Book API"
    assert len(result["endpoints"]) == 1

    endpoint = result["endpoints"][0]

    assert endpoint["method"] == "GET"
    assert endpoint["path"] == "/books/{book_id}"
    assert endpoint["operation_id"] == "getBook"


def test_parse_openapi_text():
    content = """
openapi: 3.0.0
info:
  title: Test API
paths:
  /users:
    get:
      responses:
        '200':
          description: Success
"""

    result = parse_openapi_text(content)

    assert result["title"] == "Test API"
    assert len(result["endpoints"]) == 1


def test_reject_invalid_openapi_document():
    document = {"info": {"title": "Invalid API"}, "paths": {}}

    try:
        parse_openapi_document(document)
        assert False, "Expected ValueError"

    except ValueError:
        assert True


def test_parse_json_request_body():
    document = {
        "openapi": "3.0.0",
        "info": {"title": "Book API"},
        "paths": {
            "/books": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"name": {"type": "string"}},
                                }
                            }
                        }
                    },
                    "responses": {"201": {}},
                }
            }
        },
    }

    result = parse_openapi_document(document)

    endpoint = result["endpoints"][0]

    assert endpoint["method"] == "POST"
    assert endpoint["request_body"]["type"] == "object"


def test_resolve_internal_parameter_reference():
    document = {
        "openapi": "3.0.0",
        "info": {"title": "Reference API"},
        "components": {
            "parameters": {
                "ObjectId": {
                    "name": "object_id",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                }
            }
        },
        "paths": {
            "/objects/{object_id}": {
                "parameters": [{"$ref": "#/components/parameters/ObjectId"}],
                "get": {"responses": {"200": {}}},
            }
        },
    }
    endpoint = parse_openapi_document(document)["endpoints"][0]
    assert endpoint["parameters"][0]["name"] == "object_id"
    assert endpoint["parameters"][0]["in"] == "path"


def test_openapi_server_prefix_is_matched_to_captured_request():
    from collector.openapi_parser import enrich_records_with_openapi

    records = [
        {"method": "GET", "url": "https://api.example.test/v1/items/AB12CD", "query_params": []}
    ]
    specification = {
        "endpoints": [
            {
                "method": "GET",
                "path": "/items/{ref}",
                "server_base_paths": ["/v1"],
                "parameters": [{"name": "ref", "in": "path"}],
                "request_body": None,
            }
        ]
    }
    enrich_records_with_openapi(records, specification)
    assert records[0]["openapi_path"] == "/items/{ref}"
    assert records[0]["openapi_server_base_path"] == "/v1"


def test_swagger2_base_path_is_matched_to_captured_request():
    from collector.openapi_parser import enrich_records_with_openapi

    specification = parse_openapi_document(
        {
            "swagger": "2.0",
            "host": "api.example.test",
            "basePath": "/api",
            "paths": {"/users/{id}": {"get": {"parameters": [{"name": "id", "in": "path"}]}}},
        }
    )
    assert specification["endpoints"][0]["server_base_paths"] == ["/api"]
    records = [{"url": "https://api.example.test/api/users/7", "method": "GET"}]
    enrich_records_with_openapi(records, specification)
    assert records[0]["openapi_path"] == "/users/{id}"
    assert records[0]["openapi_server_base_path"] == "/api"
