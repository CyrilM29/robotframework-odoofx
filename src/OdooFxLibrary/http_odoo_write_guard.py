"""Which HTTP requests write on Odoo, and whether one may be sent: the pure logic of the HTTP write guard.

Decision of the owner of 2026-11-07 (ODOOFX-225): an HTTP request that writes on Odoo through its RPC
routes passes the lock of the RPC channel (``allow_write`` of the proven connection), the write journal,
and is sent once. The call is read from the route and the body, never from the HTTP verb: Odoo runs a
call of ``/web/dataset/call_kw`` whatever the verb, GET, OPTIONS and HEAD included, ignores the model
and method of its path for those of its body, and runs an XML-RPC call by OPTIONS (measured on Odoo 16,
19 and 20). The routes are recognized on any host, so that another origin of the same server is no way
round the proven target. A method outside the list of reads counts as a write (refused by default); a
call of ``call_button``, ``resequence`` or a website form is always a write; the database service and
the database manager (``/web/database/...``) send their reads only, never anything else. What is judged is
what leaves: the address requests sends (its host in ``read_url_origin``, its path in ``paths_read_in``), and
``data`` when ``json`` is given too. A
first segment in front of an Odoo route is dropped: the website of Odoo serves these routes behind the code
of a language (``/fr/web/dataset/call_kw``). The database a call names (in an XML-RPC or ``/jsonrpc`` body,
or the ``X-Odoo-Database`` header of JSON-2) must be the proven one; the database of a web session is not
read. Every other request (a login, a page, a report, a third-party API) is no Odoo call for the guard and
keeps the behaviour of RequestsLibrary.
"""

import json
import posixpath
import re
import xmlrpc.client
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import parse_qsl, unquote, urlsplit

import requests

from .rpc import GATEWAY_ERRORS

READ_METHODS = frozenset({
    "search_count", "search", "search_read", "read", "name_search", "name_get", "fields_get", "default_get",
    "check_access_rights", "has_access", "read_group", "formatted_read_group", "web_search_read", "web_read",
    "web_read_group", "get_views",
})
DB_READ_METHODS = frozenset({"list"})
COMMON_READ_METHODS = frozenset({"version", "about", "login", "authenticate"})
ALWAYS_WRITES = frozenset({"call_button", "resequence", "website_form"})
DATABASE_MANAGER_READS = ("manager", "selector", "list")
#: A text body is read as a form only when nothing in it says otherwise: a name taken from JSON or multipart text
#: could be a value.
URLENCODED_FORM = re.compile(r"[^\s\"{}<>]+")
UNKNOWN = "?"
#: The routes of the web client that call a method. ``call_kw`` and, measured on Odoo 19 and 20, ``call_button`` accept any
#: path after them (the web client writes the model and the method there, Odoo reads those of the body); ``call`` answers
#: on Odoo 16 only.
DATASET_ROUTE = re.compile(r"/web/dataset/(?:(call_kw|call_button)(?:/.*)?|(call|resequence))\Z", re.DOTALL)
#: The website of Odoo also serves its routes behind the code of a language it publishes (measured on Odoo 16, 19 and 20:
#: ``/fr/web/dataset/call_kw`` runs the call). That code is a free text of the language, so one first segment, whatever
#: it says, is dropped in front of a route the guard knows, and only there.
WEBSITE_PREFIX = re.compile(r"\A/[^/]+(?=/(?:web/dataset|web/database|website/form|json/2|jsonrpc|xmlrpc)(?:/|\Z))")


@dataclass(frozen=True)
class OdooRpcCall:
    """An Odoo call a request carries: its route, service, model, method, the database its body names,
    the ids it targets and the names of the fields it writes (never their values)."""

    route: str
    service: str
    model: str
    method: str
    database: str = ""
    ids: tuple = ()
    fields: tuple = ()

    @property
    def name(self) -> str:
        return f"{self.model}.{self.method}"


def url_as_sent(url: str) -> str:
    """``url`` as requests sends it: ``http://a\\@b/`` reaches ``a``, where ``urlsplit`` alone reads ``b``."""
    prepared = requests.models.PreparedRequest()
    try:
        prepared.prepare_url(str(url), None)
    except requests.RequestException:
        return str(url)
    return prepared.url


def read_url_origin(url: str) -> tuple:
    """The scheme, host and port requests reaches for ``url``, lower case and the default port made explicit."""
    parts = urlsplit(url_as_sent(url))
    return parts.scheme.lower(), (parts.hostname or "").lower(), parts.port or {"http": 80, "https": 443}.get(
        parts.scheme.lower())


def shown_origin(url: str) -> str:
    scheme, host, port = read_url_origin(url)
    return f"{scheme}://{host}:{port}"


def _json_of(json_body: Any, data: Any) -> dict:
    """The JSON object of the body that leaves: requests sends ``data`` and drops ``json`` when both are given."""
    if not data:
        return json_body if isinstance(json_body, dict) else {}
    if isinstance(data, (str, bytes)):
        try:
            parsed = json.loads(data)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _params_of(message: dict) -> dict:
    """The ``params`` of a JSON-RPC message as Odoo reads them, by ``dict()``, which takes a list of pairs too."""
    try:
        return dict(message.get("params") or {})
    except (TypeError, ValueError):
        return {}


def _text(value: Any) -> str:
    return value if isinstance(value, str) and value else UNKNOWN


def _ids_of(args: Any) -> tuple:
    first = args[0] if isinstance(args, (list, tuple)) and args else None
    if isinstance(first, int) and not isinstance(first, bool):
        return (first,)
    if isinstance(first, (list, tuple)) and all(isinstance(i, int) and not isinstance(i, bool) for i in first):
        return tuple(first)
    return ()


def _fields_of(args: Any, kwargs: Any = None) -> tuple:
    candidates = list(args) if isinstance(args, (list, tuple)) else []
    if isinstance(kwargs, dict):
        candidates += [kwargs.get(name) for name in ("vals", "values", "vals_list")]
    for candidate in candidates:
        records = [record for record in (candidate if isinstance(candidate, list) else [candidate])
                   if isinstance(record, dict)]
        if any(records):
            return tuple(sorted({str(name) for record in records for name in record}))
    return ()


def _form_fields(*bodies: Any) -> tuple:
    """The names of the fields of a form (its address, ``data`` and ``files``), without the token Odoo takes out of it."""
    names = set()
    for body in bodies:
        if isinstance(body, (str, bytes)):
            text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
            try:
                body = parse_qsl(text if URLENCODED_FORM.fullmatch(text) else "", True, True)
            except ValueError:
                continue
        if isinstance(body, (dict, list, tuple)):
            names.update(str(field[0] if isinstance(field, (list, tuple)) and field else field) for field in body)
    return tuple(sorted(names - {"csrf_token"}))


def _object_call(route: str, model: Any, method: Any, database: Any, args: Any, kwargs: Any) -> OdooRpcCall:
    return OdooRpcCall(route, "object", _text(model), _text(method), database if isinstance(database, str) else "",
                       _ids_of(args), _fields_of(args, kwargs))


def _execute_call(route: str, service: Any, method: Any, args: Any) -> OdooRpcCall:
    if service == "object":
        if method not in ("execute_kw", "execute") or not isinstance(args, (list, tuple)) or len(args) < 5:
            return OdooRpcCall(route, "object", UNKNOWN, _text(method))
        if method == "execute":  # the arguments of the method follow its name one by one, in no list of their own
            return _object_call(route, args[3], args[4], args[0], args[5:], None)
        return _object_call(route, args[3], args[4], args[0], args[5] if len(args) > 5 else (),
                            args[6] if len(args) > 6 else None)
    return OdooRpcCall(route, service if service in ("db", "common") else UNKNOWN, service or UNKNOWN, _text(method))


def paths_read_in(url: str) -> list:
    """The paths a server may read in ``url``, percent-encoding decoded once, repeated slashes collapsed, no final slash.

    First the path requests sends, as Odoo reads it (``/web/dataset/call_kw/%2e%2e`` leaves as ``call_kw/..`` and is
    served); then the same with ``.`` and ``..`` resolved, as a proxy may."""
    path = re.sub(r"/{2,}", "/", unquote(urlsplit(url_as_sent(url)).path) or "/")
    return list(dict.fromkeys(read.rstrip("/") or "/" for read in (path, posixpath.normpath(path))))


def _is_foreign_json_rpc(json_body: Any, data: Any) -> bool:
    """True for a body the ``/jsonrpc`` of Odoo cannot run and another API can: none, a batch, no service named."""
    body = data or json_body
    if data:
        try:
            body = json.loads(data)
        except (TypeError, ValueError):
            return False
    return not isinstance(body, dict) or "service" not in _params_of(body)


def read_odoo_rpc_call(url: str, json_body: Any = None, data: Any = None,
                       database_header: str = "", files: Any = None) -> Optional[OdooRpcCall]:
    """The Odoo call a request to ``url`` with this body carries, or None when the route is no Odoo call.

    ``database_header`` is the ``X-Odoo-Database`` header the request sends, the database of a JSON-2 call; ``files``
    the parts of a multipart form, whose names are fields of a website form. A write in one reading of the path is a
    write."""
    asked = urlsplit(url_as_sent(url)).query
    calls = [call for call in (_call_at(path, json_body, data, database_header, files, asked)
                               for path in paths_read_in(url)) if call]
    return next((call for call in calls if not is_odoo_read_call(call)), calls[0] if calls else None)


def _call_at(asked: str, json_body: Any, data: Any, database_header: str, files: Any,
             query: str) -> Optional[OdooRpcCall]:
    path = WEBSITE_PREFIX.sub("", asked)
    if path == "/jsonrpc" != asked and _is_foreign_json_rpc(json_body, data):
        return None
    dataset = DATASET_ROUTE.match(path)
    if dataset:
        params = _params_of(_json_of(json_body, data))
        route = dataset[1] or dataset[2]
        if route == "resequence":
            return OdooRpcCall(route, "object", _text(params.get("model")), "resequence",
                               ids=_ids_of([params.get("ids")]), fields=(params.get("field") or "sequence",))
        return _object_call(route, params.get("model"), params.get("method"), "", params.get("args"),
                            params.get("kwargs"))
    if path.startswith("/json/2/"):
        model, _, method = path[len("/json/2/"):].rpartition("/")
        body = _json_of(json_body, data)
        return OdooRpcCall("json2", "object", _text(model), _text(method), database_header or "",
                           _ids_of([body.get("ids")]), _fields_of((), body))
    if path.startswith("/website/form/"):
        return OdooRpcCall("website_form", "object", _text(path[len("/website/form/"):]), "create",
                           fields=_form_fields(query, data, files))
    if path.startswith("/web/database/") and path.rsplit("/", 1)[-1] not in DATABASE_MANAGER_READS:
        return OdooRpcCall("database_manager", "db", "db", path.rsplit("/", 1)[-1])
    service = {"/xmlrpc/2/object": "object", "/xmlrpc/object": "object", "/xmlrpc/2/db": "db",
               "/xmlrpc/db": "db", "/xmlrpc/2/common": "common", "/xmlrpc/common": "common"}.get(path)
    if service:
        try:
            args, method = xmlrpc.client.loads(data if isinstance(data, (str, bytes)) else b"")
        except Exception:
            args, method = (), None
        return _execute_call("xmlrpc", service, method, args)
    if path == "/jsonrpc":
        params = _params_of(_json_of(json_body, data))
        return _execute_call("jsonrpc", params.get("service"), params.get("method"), params.get("args"))
    return None


def is_odoo_read_call(call: OdooRpcCall) -> bool:
    """True for a call of the list of reads; False for every other call, an unreadable body included."""
    if call.route in ALWAYS_WRITES:
        return False
    if call.service == "common":
        return call.method in COMMON_READ_METHODS
    if call.service == "db":
        return call.method in DB_READ_METHODS
    return call.service == "object" and call.method in READ_METHODS


def is_never_sent(call: OdooRpcCall) -> bool:
    """True for a call of the database service or the database manager other than ``list``: never sent."""
    return call.service == "db" and not is_odoo_read_call(call)


def refusal_of(call: OdooRpcCall, verb: str, url: str, connection: Optional[dict]) -> Optional[str]:
    """Why the write ``call`` may not be sent by ``verb`` to ``url`` under ``connection``, or None."""
    where = f"HTTP {verb.upper()} {call.route} {call.name}"
    if is_never_sent(call):
        return f"Odoo database service refused: {where} is never sent by the HTTP keywords"
    if verb.lower() == "head":
        return f"A write is never sent by HEAD: {where} would run with no answer to tell its outcome"
    if connection is None:
        return f"Not connected: call Connect To Odoo first, {where} is a write on Odoo"
    if read_url_origin(url) != read_url_origin(connection["url"]):
        return (f"{where} refused: {shown_origin(url)} is not the proven target "
                f"{shown_origin(connection['url'])}")
    if call.database and call.database != connection["database"]:
        return f"{where} refused: database {call.database} is not the proven database {connection['database']}"
    if not connection["allow_write"]:
        return (f"Writes are off: {call.method} on {call.model} refused ({where}), connect with "
                "allow_write=${TRUE}")
    return None


def _created_ids(call: OdooRpcCall, result: Any) -> tuple:
    if call.method != "create" or isinstance(result, bool):
        return ()
    if isinstance(result, int):
        return (result,)
    if isinstance(result, dict) and isinstance(result.get("id"), int):
        return (result["id"],)
    if isinstance(result, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in result):
        return tuple(result)
    return ()


def read_write_outcome(call: OdooRpcCall, status: int, content: bytes) -> tuple:
    """The phase (``done``, ``failed``, ``unknown``), the error and the ids created of a write Odoo answered."""
    if 300 <= status < 400:
        return "failed", f"HTTP {status}: redirected, not followed, the call did not run", ()
    if status in GATEWAY_ERRORS:
        return "unknown", f"HTTP {status}: a gateway answered, the call may have run: reconcile by reading", ()
    if status >= 400:
        name = (_json_of(None, content).get("name") or "") if call.route == "json2" else ""
        return "failed", f"HTTP {status}" + (f" {name}" if name else ""), ()
    if call.route == "xmlrpc":
        try:
            (result,), _ = xmlrpc.client.loads(content)
        except xmlrpc.client.Fault as fault:
            return "failed", f"XML-RPC fault {fault.faultCode}", ()
        except Exception:
            return "unknown", "answer not read: outcome unknown", ()
        return "done", "", _created_ids(call, result)
    try:
        body = json.loads(content)
    except ValueError:
        return "unknown", "answer not read: outcome unknown", ()
    if call.route == "json2":
        return "done", "", _created_ids(call, body)
    if isinstance(body, dict) and body.get("error"):
        error = body["error"]
        name = (error.get("data") or {}).get("name") if isinstance(error, dict) else ""
        return "failed", f"Odoo refused the call: {name or 'error'}", ()
    if isinstance(body, dict) and "result" in body:
        return "done", "", _created_ids(call, body["result"])
    if call.route == "website_form":
        if body is False:
            return "failed", "Odoo refused the form: a constraint of the database", ()
        if isinstance(body, dict) and isinstance(body.get("error_fields"), list):
            return "failed", f"Odoo refused the form: {', '.join(str(name) for name in body['error_fields'])}", ()
        if isinstance(body, dict) and isinstance(body.get("id"), int) and not isinstance(body["id"], bool):
            return "done", "", (body["id"],)
    return "unknown", "answer not read: outcome unknown", ()
