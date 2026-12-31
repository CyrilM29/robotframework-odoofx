"""An HTTP session on the JSON-2 API of the proven target, for the HTTP keywords of `OdooFxLibrary`.

The API key travels as a ``Bearer`` Authorization and the database as a header of its own: written by
hand, a key given without a Robot ``Secret`` lands in the log. The session is proven by a read of the
user the key belongs to, before it gets its name.
"""

from typing import Optional, Union

import requests
from robot.api import logger
from robot.api.deco import keyword
from robot.api.types import Secret

from .http_requests import revealed
from .rpc import JSON2_FIRST_SERIES, OdooRpcError, TIMEOUT, compact, json2_error_text, json2_headers

USER_CONTEXT_ROUTE = "/json/2/res.users/context_get"


class OdooHttpJson2SessionKeywords:
    """`Create Odoo Json2 Http Session` of `OdooFxLibrary`, mixed into it."""

    def _json2_key(self, api_key: Union[Secret, str, None]) -> str:
        if api_key is None:
            key = getattr(self._require_channel(), "api_key", "")
            if not key:
                raise OdooRpcError(
                    "The connection holds a password, no API key (channel xmlrpc): pass api_key, or connect "
                    "with channel=json2 and an API key")
            return key
        key = str(revealed(api_key))
        if not key:
            raise OdooRpcError("Empty API key: leave api_key out to take the key of the JSON-2 connection")
        return key

    @staticmethod
    def _json2_user(session: requests.Session, database: str) -> int:
        refused = f"Odoo refused the API key on database {database}"
        try:
            reply = session.post(f"{session.url}{USER_CONTEXT_ROUTE}", json={}, timeout=TIMEOUT,
                                 allow_redirects=False)
        except requests.RequestException as exc:
            raise OdooRpcError(f"The JSON-2 API of {session.url} is unreachable: {compact(exc)}") from None
        if reply.status_code != 200:
            raise OdooRpcError(f"{refused}: HTTP {reply.status_code}, {json2_error_text(reply)}")
        try:
            uid = reply.json().get("uid")
        except (ValueError, AttributeError):
            uid = None
        if not uid:
            raise OdooRpcError(f"{refused}: the answer names no user")
        return uid

    @keyword("Create Odoo Json2 Http Session")
    def create_odoo_json2_http_session(self, alias: str, api_key: Optional[Union[Secret, str]] = None) -> dict:
        """Open an HTTP session on the JSON-2 API of the proven target, name it ``alias``, and prove it.

        For a test that judges the JSON-2 API itself (its statuses, headers
        and bodies) with the ``... On Session`` keywords; to read or write
        records, `Search Read Odoo Records` and its siblings are simpler. The
        target is the one `Connect To Odoo` proved: its URL and database.
        Without ``api_key`` the session carries the key of that connection;
        give one (a Robot ``Secret``) to act as another user, or when the
        connection holds a password. The key and the database leave in the
        headers of every request, the key is masked in the log, no request is
        sent twice, and the write lock of `Connect To Odoo` holds here too.

        The session is proven by a read of the user the key belongs to: a
        refused key fails with the status and the error Odoo names, never with
        the key, and leaves no session. Odoo 18 and earlier have no JSON-2
        API: the keyword says so before any request. Returns the session's
        alias, URL, database, series and uid.

        Example on Odoo 19:
        | ${session}=    `Create Odoo Json2 Http Session`    odoo-json2    api_key=${API_KEY}
        | ${answer}=    `POST On Session`    odoo-json2    /json/2/res.partner/search_count    json=${{{"domain": []}}}
        | ${expected}=    `Count Odoo Records`    res.partner
        | Should Be Equal As Integers    ${answer.json()}    ${expected}

        Example on Odoo 16, where the JSON-2 API does not exist:
        | Run Keyword And Expect Error    GLOB:*Odoo 16 has no JSON-2 API*
        | ...    `Create Odoo Json2 Http Session`    odoo-json2
        """
        info = self._require_channel_info()
        series, database = info["series"], info["database"]
        if series < JSON2_FIRST_SERIES:
            raise OdooRpcError(f"Odoo {series} has no JSON-2 API (/json/2 is served from Odoo {JSON2_FIRST_SERIES} "
                               "on): Create Odoo Http Session opens a web session there")
        key = self._json2_key(api_key)
        headers = json2_headers(database, key)
        session = self._build_http_session(info["url"], headers=headers, verify=True, max_retries=0)
        session.odoofx_secrets.update((key, headers["Authorization"]))
        try:
            uid = self._json2_user(session, database)
        except Exception:
            session.close()
            raise
        self._http_sessions().register(session, alias=alias)
        logger.info(f"JSON-2 session {alias}: uid {uid} on {info['url']} database {database}, series {series}")
        return {"alias": alias, "url": info["url"], "database": database, "series": series, "uid": uid}
