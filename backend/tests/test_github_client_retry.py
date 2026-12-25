import httpx
import pytest

from lifeos.connectors.github.client import GitHubClient


def _client(answers, waits):
    calls = []

    def handler(request):
        calls.append(request)
        return answers.pop(0)

    return GitHubClient("T", httpx.MockTransport(handler), sleep=waits.append), calls


def test_read_retries_transient_gateway_errors():
    waits = []
    ok = httpx.Response(200, json={"data": {"viewer": {"login": "x"}}})
    client, calls = _client([httpx.Response(504), httpx.Response(502), ok], waits)
    assert client.graphql("query { viewer { login } }", {}) == {"viewer": {"login": "x"}}
    assert len(calls) == 3
    assert len(waits) == 2


def test_read_gives_up_after_last_attempt():
    waits = []
    client, calls = _client([httpx.Response(504)] * 3, waits)
    with pytest.raises(httpx.HTTPStatusError):
        client.graphql("query { viewer { login } }", {})
    assert len(calls) == 3


def test_mutation_is_not_retried():
    waits = []
    client, calls = _client([httpx.Response(504)], waits)
    with pytest.raises(httpx.HTTPStatusError):
        client.graphql("mutation { x }", {})
    assert len(calls) == 1
    assert waits == []


def _raising(errors, ok, waits):
    calls = []

    def handler(request):
        calls.append(request)
        if errors:
            raise errors.pop(0)
        return ok

    return GitHubClient("T", httpx.MockTransport(handler), sleep=waits.append), calls


def test_read_retries_dropped_connection():
    waits = []
    ok = httpx.Response(200, json={"data": {"viewer": {"login": "x"}}})
    errors = [
        httpx.RemoteProtocolError("Server disconnected without sending a response."),
        httpx.ConnectError("connection reset"),
    ]
    client, calls = _raising(errors, ok, waits)
    assert client.graphql("query { viewer { login } }", {}) == {"viewer": {"login": "x"}}
    assert len(calls) == 3
    assert len(waits) == 2


def test_mutation_is_not_retried_on_dropped_connection():
    waits = []
    ok = httpx.Response(200, json={"data": {}})
    errors = [httpx.RemoteProtocolError("Server disconnected without sending a response.")]
    client, calls = _raising(errors, ok, waits)
    with pytest.raises(httpx.RemoteProtocolError):
        client.graphql("mutation { x }", {})
    assert len(calls) == 1
    assert waits == []


PROJECT_NODE = {
    "id": "P1",
    "title": "Board",
    "url": "https://example.invalid/p/1",
    "readme": "",
    "shortDescription": "",
    "fields": {"nodes": []},
}


def test_project_lookup_is_asked_again_after_an_empty_answer():
    waits = []
    empty_user = httpx.Response(200, json={"data": {"user": {"projectV2": None}}})
    no_org = httpx.Response(
        200, json={"data": {"organization": None}, "errors": [{"message": "no org"}]}
    )
    ok = httpx.Response(200, json={"data": {"user": {"projectV2": PROJECT_NODE}}})
    client, calls = _client([empty_user, no_org, ok], waits)
    project = client.project("someone", 1)
    assert project.title == "Board"
    assert len(calls) == 3
    assert waits == [2.0]


def test_project_not_found_names_what_github_said():
    from lifeos.connectors.github.client import GitHubError

    waits = []

    def failing():
        return httpx.Response(
            200, json={"data": None, "errors": [{"message": "Something went wrong"}]}
        )

    client, calls = _client([failing() for _ in range(4)], waits)
    with pytest.raises(GitHubError) as info:
        client.project("someone", 1)
    assert "not found" in str(info.value)
    assert "user: Something went wrong" in str(info.value)
    assert len(calls) == 4
