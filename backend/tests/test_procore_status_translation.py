import httpx
import pytest

from errors import ExternalServiceError, ProcoreAuthExpired, ProcoreRateLimited
from services.procore_client import raise_for_procore_status


def _response(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    request = httpx.Request("GET", "https://api.procore.com/rest/v1.0/projects")
    return httpx.Response(status, headers=headers or {}, request=request)


def test_procore_401_is_auth_expired():
    with pytest.raises(ProcoreAuthExpired) as caught:
        raise_for_procore_status(_response(401), endpoint="/projects", method="GET")
    assert caught.value.details["upstream_status"] == 401


def test_procore_429_sets_retry_after():
    with pytest.raises(ProcoreRateLimited) as caught:
        raise_for_procore_status(
            _response(429, {"Retry-After": "7"}),
            endpoint="/projects",
            method="GET",
        )
    assert caught.value.headers == {"Retry-After": "7"}
    assert caught.value.details["upstream_status"] == 429


@pytest.mark.parametrize("status", [403, 404, 500])
def test_procore_other_failures_are_external_service_errors(status: int):
    with pytest.raises(ExternalServiceError) as caught:
        raise_for_procore_status(_response(status), endpoint="/projects", method="GET")
    assert caught.value.details["upstream_status"] == status


def test_procore_success_is_not_translated():
    raise_for_procore_status(_response(200), endpoint="/projects", method="GET")
