import httpx
import pytest

from lifeos.connectors.google.auth import GoogleError
from lifeos.connectors.google.client import GoogleCalendarClient


def _client(answers, waits):
    calls = []

    def handler(request):
        calls.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = GoogleCalendarClient(lambda: "T", httpx.MockTransport(handler), sleep=waits.append)
    return client, calls


def test_read_retries_dropped_connection_and_gateway_errors():
    waits = []
    ok = httpx.Response(200, json={"items": [{"id": "a"}]})
    reset = httpx.ReadError("[Errno 104] Connection reset by peer")
    client, calls = _client([reset, httpx.Response(503, json={}), ok], waits)
    assert client.calendars() == [{"id": "a"}]
    assert len(calls) == 3
    assert waits == [2.0, 5.0]


def test_read_gives_up_after_last_attempt():
    waits = []
    reset = httpx.ReadError("[Errno 104] Connection reset by peer")
    client, calls = _client([reset, reset, reset], waits)
    with pytest.raises(GoogleError, match="cannot reach Google Calendar"):
        client.calendars()
    assert len(calls) == 3


def test_write_is_not_retried():
    waits = []
    reset = httpx.ReadError("[Errno 104] Connection reset by peer")
    client, calls = _client([reset], waits)
    with pytest.raises(GoogleError):
        client.insert_event("cal", {"summary": "x"})
    assert len(calls) == 1
    assert waits == []
