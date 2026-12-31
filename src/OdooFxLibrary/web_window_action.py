"""The window action the page shows: its model, its views, its search view.

The address of Odoo 17 and later names an action, not its model. The web client keeps the action it shows in the
page, for its own refresh (``current_action`` of the session storage, measured on Odoo 16, 19 and 20): it is read
there first, once the address is seen to name that very action. The server is asked next, which an ordinary user of
Odoo 20 may not do, and which knows nothing of an application opened by a server action (the CRM of Odoo 19).
"""

from typing import Any, Optional

from . import web_client as wc
from .rpc import OdooRpcError

KEPT_ACTION = ("() => { try { const kept = JSON.parse(sessionStorage.getItem('current_action')); "
               "return ({ id: kept.id, type: kept.type, path: kept.path, xml_id: kept.xml_id, "
               "res_model: kept.res_model, views: kept.views, search_view_id: kept.search_view_id }); } "
               "catch (error) { return {}; } }")


def action_lookup(action: str) -> tuple:
    """Where to search the action an address names: ``(model, domain)``.

    A bare id is the ``action=`` of an Odoo 16 fragment; an ``/odoo/`` path
    segment is the action's ``path`` (which starts with a letter), ``action-<id>``
    or ``action-<xmlid>``, for which ``ir.model.data`` answers with the action's
    id, to read on ``ir.actions.act_window`` next."""
    if str(action).isdigit():
        return "ir.actions.act_window", [["id", "=", int(action)]]
    if action.startswith("action-"):
        reference = action[len("action-"):]
        if reference.isdigit():
            return "ir.actions.act_window", [["id", "=", int(reference)]]
        module, _, name = wc.require_xmlid(reference).partition(".")
        return "ir.model.data", [["module", "=", module], ["name", "=", name]]
    return "ir.actions.act_window", [["path", "=", action]]


def names_kept_action(action: str, kept: Any) -> bool:
    """Whether the address segment ``action`` names the window action the client ``kept``."""
    if not isinstance(kept, dict) or kept.get("type") != "ir.actions.act_window":
        return False
    reference = str(action).removeprefix("action-")
    names = {str(kept.get("id") or ""), kept.get("xml_id")}
    return reference in names or (reference == action and action == kept.get("path"))


class OdooWebWindowAction:
    """The window action of the view shown, mixed into the web channel of `OdooFxLibrary`."""

    def _model_of_action(self, action: Optional[str]) -> str:
        return self._read_window_action(action, ["res_model"])["res_model"]

    def _read_window_action(self, action: Optional[str], fields: list) -> dict:
        """The ``fields`` of the window action the address names."""
        if not action:
            raise OdooRpcError("The address names no action")
        kept = self._browser("Evaluate JavaScript", None, KEPT_ACTION)
        if names_kept_action(action, kept) and all(kept.get(field) is not None for field in fields):
            return {field: kept[field] for field in fields}
        model, domain = action_lookup(action)
        if model == "ir.model.data":
            found = self._call_web_session(model, "search_read", [], {
                "domain": domain, "fields": ["res_id"], "limit": 1})
            domain = [["id", "=", found[0]["res_id"] if found else 0]]
        found = self._call_web_session("ir.actions.act_window", "search_read", [], {
            "domain": domain, "fields": fields, "limit": 1})
        if not found:
            raise OdooRpcError(f"No window action matches the address segment {action!r}")
        return found[0]
