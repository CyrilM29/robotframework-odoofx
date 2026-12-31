"""RPC channels to an Odoo server: XML-RPC (14 to 18) and JSON-2 (19 and later).

Both channels expose the same three read operations, so a keyword never
depends on the wire protocol. Secrets stay private to the channel objects and
never appear in an error message or a ``repr``.
"""

from __future__ import annotations

import re
import xmlrpc.client
from collections.abc import Mapping
from datetime import timezone
from email.utils import parsedate_to_datetime
from itertools import dropwhile
from typing import Any, Optional

import requests

TIMEOUT = 30
# To reach the server, then to await its answer: a long action is work in progress, and Odoo stops a request itself
# after 120 s (limit_time_real, by default).
ANSWER_TIMEOUT = (TIMEOUT, 130)
ERROR_LIMIT = 300
JSON2_FIRST_SERIES = 19
GATEWAY_ERRORS = (502, 503, 504)
NONE_RESULT = "cannot marshal None"
CHANNELS = ("auto", "xmlrpc", "json2")
# Read methods of a recordset, not of the model: over XML-RPC Odoo takes their ids first, an empty list for none.
RECORDSET_READS = frozenset({"has_access", "web_read"})


class OdooRpcError(RuntimeError):
    """A failure talking to Odoo, worded on one short line.

    ``unknown_outcome`` is true when the request may have reached the server
    without an answer (timeout, dropped connection, gateway error): a write
    that fails this way is reconciled by reading, never sent again."""

    def __init__(self, message: str, unknown_outcome: bool = False):
        super().__init__(message)
        self.unknown_outcome = unknown_outcome


def compact(text: object, limit: int = ERROR_LIMIT) -> str:
    """A server message on one line, cut to ``limit`` characters.

    Of a Python traceback only the exception that ended it is kept, with every line of its message: Odoo says in the
    first one what it refuses, and may add a note after it."""
    before, traceback, said = str(text).rpartition("Traceback (most recent call last):")
    lines = [line for line in said.splitlines() if line.strip()]
    if traceback:
        lines = list(dropwhile(lambda line: line[0].isspace(), lines)) or lines[-1:]
    message = " ".join(line.strip() for line in lines)
    return message if len(message) <= limit else message[:limit] + "..."


def series_of(server_version: str) -> int:
    """Major series of a ``server_version`` (``16.0-20250909`` gives 16, ``saas~17.2`` gives 17)."""
    match = re.search(r"(\d+)\.\d+", str(server_version))
    if match is None:
        raise OdooRpcError(f"Unrecognised Odoo server version: {server_version!r}")
    return int(match.group(1))


def detect_version(url: str) -> str:
    """The ``server_version`` of the server at ``url``, without authentication.

    ``/web/version`` exists from Odoo 19 and avoids the deprecated XML-RPC
    endpoints; ``common.version`` answers on every earlier version."""
    try:
        reply = requests.get(f"{url}/web/version", timeout=TIMEOUT)
        if reply.status_code == 200:
            return str(reply.json()["version"])
    except (requests.RequestException, ValueError, KeyError):
        pass
    try:
        return str(xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common").version()["server_version"])
    except (OSError, xmlrpc.client.Error, KeyError) as exc:
        raise OdooRpcError(f"Cannot read the Odoo version at {url}: {compact(exc)}") from None


def choose_channel(requested: str, series: int) -> str:
    if requested not in CHANNELS:
        raise OdooRpcError(f"Unknown channel {requested!r}, expected one of {CHANNELS}")
    if requested == "auto":
        return "json2" if series >= JSON2_FIRST_SERIES else "xmlrpc"
    return requested


def plain(value: Any) -> Any:
    """``value`` with plain dicts and lists only.

    Robot Framework hands a ``DotDict`` to a keyword that received a
    ``Create Dictionary``: a dict subclass the XML-RPC marshaller refuses."""
    if isinstance(value, Mapping):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


#: Odoo's XML-RPC fault codes that stand for an exception family: the fault string
#: is then the bare message, without the exception's name. Any other exception comes
#: with its traceback, whose last line names it.
_FAULT_FAMILIES = {
    2: "odoo.exceptions.UserError",
    3: "odoo.exceptions.AccessDenied",
    4: "odoo.exceptions.AccessError",
}


def _fault_text(fault: xmlrpc.client.Fault) -> str:
    """The fault as one line that names the Odoo exception (its family for a coded fault).

    JSON-2 names the exact class (``ValidationError`` for a validation); XML-RPC only
    gives the family of a coded fault (``UserError`` for both)."""
    text = compact(fault.faultString)
    family = _FAULT_FAMILIES.get(fault.faultCode)
    return f"{family}: {text}" if family and family not in text else text


def server_time(url: str) -> str:
    """The server's clock as an Odoo datetime string (UTC, one second).

    Read from the HTTP ``Date`` header of the login page: no authentication, and
    the only clock a client can trust to bracket what it created."""
    try:
        reply = requests.get(f"{url}/web/login", timeout=TIMEOUT)
        stamp = parsedate_to_datetime(reply.headers["Date"])
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        raise OdooRpcError(f"Cannot read the server time at {url}: {compact(exc)}") from None
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _send_once(base):
    """A transport that never replays a request.

    The standard transport silently sends a request again, once, when the
    connection drops before the answer: harmless for a read, but a write could
    then run twice (a duplicated ``create``)."""

    class SendOnce(base):
        def request(self, host, handler, request_body, verbose=False):
            return self.single_request(host, handler, request_body, verbose)

    return SendOnce()


def _write_proxy(url: str) -> xmlrpc.client.ServerProxy:
    base = xmlrpc.client.SafeTransport if url.startswith("https") else xmlrpc.client.Transport
    return xmlrpc.client.ServerProxy(url, transport=_send_once(base), allow_none=True)


def json2_headers(database: str, api_key: str) -> dict:
    """The headers of a JSON-2 request. A key no header can carry is refused here, unnamed: requests would quote it
    in clear in its own error."""
    if not api_key.isascii() or not api_key.isprintable() or " " in api_key:
        raise OdooRpcError("The API key holds a space, a line break or a character outside ASCII, which no Odoo key "
                           "does: a key read from a file keeps the line break that ends it")
    headers = {"Authorization": f"Bearer {api_key}"}
    if database:
        headers["X-Odoo-Database"] = database
    return headers


def json2_error_text(reply: requests.Response) -> str:
    try:
        body = reply.json()
        message = compact(body.get("message") or reply.reason)
        name = body.get("name")
        return f"{name}: {message}" if name else message
    except (ValueError, AttributeError):
        return compact(reply.reason or reply.text)


class _Channel:
    """What both channels share: the session context sent with every call.

    Odoo applies no preference of the user to an RPC call (no language, every
    company of the user), so a connection carries its own context. A call's
    ``context`` is merged over it, key by key; ``session=False`` leaves it out."""

    session_context: dict

    def _context(self, context: Optional[dict], session: bool = True) -> dict:
        return {**(self.session_context if session else {}), **(plain(context) if context else {})}


class XmlRpcChannel(_Channel):
    """``execute_kw`` over ``/xmlrpc/2``. Deprecated by Odoo 19, removal announced for 22."""

    name = "xmlrpc"

    def __init__(self, url: str, database: str, login: str, password: str):
        self.session_context = {}
        self._database = database
        self._password = password
        try:
            common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common")
            self.uid = common.authenticate(database, login, password, {})
        except (OSError, xmlrpc.client.Error) as exc:
            raise OdooRpcError(f"XML-RPC authentication call failed: {compact(exc)}") from None
        if not self.uid:
            raise OdooRpcError(
                f"Authentication refused for login {login!r} on database {database!r}")
        self._object = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object", allow_none=True)
        self._object_once = _write_proxy(f"{url}/xmlrpc/2/object")

    def __repr__(self) -> str:
        return f"XmlRpcChannel(database={self._database!r}, uid={self.uid})"

    def _call(self, model: str, method: str, args: list, kwargs: dict,
              write: bool = False) -> Any:
        proxy = self._object_once if write else self._object
        try:
            return proxy.execute_kw(
                self._database, self.uid, self._password, model, method,
                plain(args), plain(kwargs))
        except xmlrpc.client.Fault as exc:
            if NONE_RESULT in exc.faultString:
                raise OdooRpcError(
                    f"{model}.{method} ran on the server but its None result cannot be sent "
                    "over XML-RPC (an Odoo limitation): read the record to see the effect",
                    unknown_outcome=True) from None
            raise OdooRpcError(f"{model}.{method} failed: {_fault_text(exc)}") from None
        except TypeError as exc:
            raise OdooRpcError(f"{model}.{method} arguments cannot be encoded: {compact(exc)}") from None
        except (OSError, xmlrpc.client.Error) as exc:
            raise OdooRpcError(f"{model}.{method} unreachable: {compact(exc)}",
                               unknown_outcome=True) from None

    def search_count(self, model: str, domain: list, context: Optional[dict] = None,
                     session: bool = True) -> int:
        return self._call(model, "search_count", [domain], {"context": self._context(context, session)})

    def search_read(self, model: str, domain: list, fields: Optional[list] = None,
                    limit: int = 0, offset: int = 0, order: str = "",
                    context: Optional[dict] = None, session: bool = True) -> list:
        kwargs: dict = {"context": self._context(context, session)}
        if fields:
            kwargs["fields"] = fields
        if limit:
            kwargs["limit"] = limit
        if offset:
            kwargs["offset"] = offset
        if order:
            kwargs["order"] = order
        return self._call(model, "search_read", [domain], kwargs)

    def fields_get(self, model: str, attributes: Optional[list] = None,
                   context: Optional[dict] = None, session: bool = True) -> dict:
        kwargs: dict = {"context": self._context(context, session)}
        if attributes:
            kwargs["attributes"] = attributes
        return self._call(model, "fields_get", [], kwargs)

    def create(self, model: str, values: dict, context: Optional[dict] = None) -> int:
        return self._call(model, "create", [values], {"context": self._context(context)}, write=True)

    def write(self, model: str, ids: list, values: dict, context: Optional[dict] = None) -> bool:
        return self._call(model, "write", [ids, values], {"context": self._context(context)},
                          write=True)

    def unlink(self, model: str, ids: list, context: Optional[dict] = None) -> bool:
        return self._call(model, "unlink", [ids], {"context": self._context(context)}, write=True)

    def call(self, model: str, method: str, ids: list, kwargs: Optional[dict] = None,
             context: Optional[dict] = None) -> Any:
        return self._call(model, method, [ids], {**(kwargs or {}), "context": self._context(context)},
                          write=True)

    def call_model(self, model: str, method: str, kwargs: Optional[dict] = None,
                   context: Optional[dict] = None, write: bool = False) -> Any:
        # No positional argument for a model method: a list of ids would land on its
        # first parameter (name_search received it as its name).
        named = dict(kwargs or {})
        args = [named.pop("ids", [])] if method in RECORDSET_READS else []
        return self._call(model, method, args, {**named, "context": self._context(context)}, write=write)

    def close(self) -> None:
        self._object("close")()
        self._object_once("close")()


class Json2Channel(_Channel):
    """``POST /json/2/<model>/<method>`` with a ``Bearer`` API key (Odoo 19 and later).

    Arguments go by name; the answer is the method's return value, errors are
    HTTP statuses."""

    name = "json2"

    def __init__(self, url: str, database: str, api_key: str):
        self.session_context = {}
        self._url = url
        self._database = database
        self.api_key = api_key
        self._session = requests.Session()
        self._session.headers.update(json2_headers(database, api_key))
        self.uid = self._call("res.users", "context_get", {}).get("uid")

    def __repr__(self) -> str:
        return f"Json2Channel(database={self._database!r}, uid={self.uid})"

    def _call(self, model: str, method: str, payload: dict) -> Any:
        try:
            reply = self._session.post(
                f"{self._url}/json/2/{model}/{method}", json=plain(payload), timeout=ANSWER_TIMEOUT)
        except requests.RequestException as exc:
            raise OdooRpcError(f"{model}.{method} unreachable: {compact(exc)}",
                               unknown_outcome=True) from None
        if reply.status_code != 200:
            raise OdooRpcError(
                f"{model}.{method} answered HTTP {reply.status_code}: {json2_error_text(reply)}",
                unknown_outcome=reply.status_code in GATEWAY_ERRORS)
        return reply.json()

    def search_count(self, model: str, domain: list, context: Optional[dict] = None,
                     session: bool = True) -> int:
        return self._call(model, "search_count",
                          {"domain": domain, "context": self._context(context, session)})

    def search_read(self, model: str, domain: list, fields: Optional[list] = None,
                    limit: int = 0, offset: int = 0, order: str = "",
                    context: Optional[dict] = None, session: bool = True) -> list:
        payload: dict = {"domain": domain, "context": self._context(context, session)}
        if fields:
            payload["fields"] = fields
        if limit:
            payload["limit"] = limit
        if offset:
            payload["offset"] = offset
        if order:
            payload["order"] = order
        return self._call(model, "search_read", payload)

    def fields_get(self, model: str, attributes: Optional[list] = None,
                   context: Optional[dict] = None, session: bool = True) -> dict:
        payload: dict = {"context": self._context(context, session)}
        if attributes:
            payload["attributes"] = attributes
        return self._call(model, "fields_get", payload)

    def create(self, model: str, values: dict, context: Optional[dict] = None) -> int:
        created = self._call(model, "create",
                             {"vals_list": [values], "context": self._context(context)})
        return created[0] if isinstance(created, list) else created

    def write(self, model: str, ids: list, values: dict, context: Optional[dict] = None) -> bool:
        return self._call(model, "write",
                          {"ids": ids, "vals": values, "context": self._context(context)})

    def unlink(self, model: str, ids: list, context: Optional[dict] = None) -> bool:
        return self._call(model, "unlink", {"ids": ids, "context": self._context(context)})

    def call(self, model: str, method: str, ids: list, kwargs: Optional[dict] = None,
             context: Optional[dict] = None) -> Any:
        return self._call(model, method,
                          {**(kwargs or {}), "ids": ids, "context": self._context(context)})

    def call_model(self, model: str, method: str, kwargs: Optional[dict] = None,
                   context: Optional[dict] = None, write: bool = False) -> Any:
        return self._call(model, method, {**(kwargs or {}), "context": self._context(context)})

    def close(self) -> None:
        self._session.close()


def open_channel(url: str, database: str, login: str, secret: str, channel: str):
    """The channel named by ``channel`` (resolved against the server version by the caller)."""
    if channel == "json2":
        return Json2Channel(url, database, secret)
    return XmlRpcChannel(url, database, login, secret)
