"""Outbound HTTP that never follows a redirect.

urllib follows a 3xx by default and copies the request's headers to the new address, so an API key,
a bearer token or the phone's Basic login would go to whatever host the redirect names. Every client
that sends a key opens its requests here instead. A redirect comes back as an HTTPError with its
3xx code. Callers that send treat it as an unknown outcome: the first host may have acted already.
"""
from __future__ import annotations

from urllib import request as _request
from urllib.error import HTTPError


class _Stay(_request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None   # urllib then raises HTTPError(code). Nothing goes to newurl


def urlopen(req, timeout):
    return _request.build_opener(_Stay()).open(req, timeout=timeout)


def redirected(exc) -> bool:
    return isinstance(exc, HTTPError) and 300 <= exc.code < 400
