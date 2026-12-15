import re
from pathlib import Path

from errors import ERROR_CODES, ERROR_REGISTRY, structured_job_error

CLIENT_REGISTRY = (
    Path(__file__).resolve().parents[2] / "client" / "src" / "lib" / "errorCodes.ts"
)

ENTRY = re.compile(
    r'^\s*([A-Z0-9_]+):\s*\{\s*status:\s*(null|\d+),\s*source:\s*"(server|client)"\s*\},?\s*$',
    re.MULTILINE,
)

CLIENT_ONLY = {"NETWORK_ERROR", "NETWORK_OFFLINE", "TIMEOUT", "INVALID_RESPONSE"}


def _parse_client_registry() -> dict[str, dict[str, object]]:
    text = CLIENT_REGISTRY.read_text()
    parsed: dict[str, dict[str, object]] = {}
    for match in ENTRY.finditer(text):
        status = None if match.group(2) == "null" else int(match.group(2))
        parsed[match.group(1)] = {"status": status, "source": match.group(3)}
    return parsed


def test_client_error_codes_match_backend_registry():
    client_registry = _parse_client_registry()
    assert client_registry == ERROR_REGISTRY
    server_codes = {code for code, entry in client_registry.items() if entry["source"] == "server"}
    assert server_codes == set(ERROR_CODES)


def test_client_only_codes_are_never_server_codes():
    for code in CLIENT_ONLY:
        assert ERROR_REGISTRY[code]["source"] == "client"
    for code, entry in ERROR_REGISTRY.items():
        if code not in CLIENT_ONLY:
            assert entry["source"] == "server"


def test_job_timeout_and_generic_failure_codes():
    from errors import job_failure_fields

    timeout = job_failure_fields(TimeoutError("worker"))
    assert timeout["code"] == "JOB_TIMEOUT"
    assert timeout["message"] == "The job timed out."
    assert "worker" not in timeout["message"]

    failed = job_failure_fields(RuntimeError("boom"))
    assert failed["code"] == "JOB_FAILED"
    assert failed["message"] == "The job failed unexpectedly."
    assert "boom" not in failed["message"]
    assert '"code":"JOB_TIMEOUT"' in structured_job_error(TimeoutError("worker"))
    assert '"code":"JOB_FAILED"' in structured_job_error(RuntimeError("boom"))
