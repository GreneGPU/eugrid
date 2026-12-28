class GridError(Exception):
    """An error with a stable code and a message the API caller can act on."""

    status = 500
    code = "internal"


class UnknownArea(GridError):
    status, code = 404, "unknown_area"

    def __init__(self, text):
        super().__init__(f"Unknown area '{text[:40]}'. See /v1/areas for valid codes.")


class BadRequest(GridError):
    status, code = 422, "bad_request"


class NoSource(GridError):
    """No configured source covers this dataset and area."""

    status, code = 404, "no_source"


class UpstreamError(GridError):
    status, code = 502, "upstream_error"


class UpstreamAuth(UpstreamError):
    status, code = 401, "upstream_auth"


class UpstreamBusy(UpstreamError):
    status, code = 503, "upstream_rate_limited"

    def __init__(self, msg, retry_after=60):
        super().__init__(msg)
        self.retry_after = retry_after
