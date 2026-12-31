"""Keywords that open a record in the web client by its id (a quotation a suite created over RPC...).

The address is the one of the web client shown, never chosen by version: an ``/odoo/...`` path (Odoo 17 and
later) opens ``/odoo/<model>/<id>``, a ``/web#...`` fragment (Odoo 16) opens ``/web#id=<id>&model=<model>``
with the form view. The record is first found through the web session, so that a missing or unreadable record
is refused before the page changes; once shown, the form must carry that model and that id. The page left may
show no view at all (Discuss, the first page of Odoo 19 after the login): its view is read only when it has one.

`Open Odoo Web Record Link` follows the same address the way a pasted link does, with none of those refusals, and
says what Odoo shows (plans ``specs/societe_web_caracterisation_odoo16.md`` and ``_odoo19.md``).
"""

import re
from urllib.parse import urlencode, urlsplit

from robot.api.deco import keyword

from . import web_client as wc
from .rpc import OdooRpcError
from .web_companies import company_ids

_MODEL = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")
# A link opened in a fresh page ends in a record, in a view, or in the message box of a refusal (a dialog without a
# form, over a page that shows no view).
_LINK_SHOWN = (f"() => !!document.querySelector({wc.DIALOG_MESSAGE!r}) || (!!document.querySelector("
               f"{wc.CLIENT_READY!r}) && !!document.querySelector('.o_action_manager > *'))")


def record_address(current_url: str, model: str, record_id: int) -> str:
    """The address of the form of record ``record_id`` of ``model``, in the scheme of ``current_url``."""
    if not _MODEL.match(model or ""):
        raise OdooRpcError(f"Not a model name: {model!r} (a technical name such as sale.order)")
    if isinstance(record_id, bool) or not str(record_id).isdigit() or int(record_id) < 1:
        raise OdooRpcError(f"Not a record id: {record_id!r} (a positive integer)")
    location = wc.parse_web_location(current_url)
    parts = urlsplit(current_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if location["scheme"] == "path":
        segment = model if "." in model else f"{wc.MODEL_WITHOUT_DOT}{model}"
        return f"{origin}/odoo/{segment}/{int(record_id)}"
    return f"{origin}/web#" + urlencode({"id": int(record_id), "model": model, "view_type": "form"})


def record_link(current_url: str, model: str, record_id: int, companies=None) -> str:
    """The address of the form of a record as a user pastes it, naming ``companies`` when asked.

    Only the ``/web#`` address of Odoo 16 carries the companies (``cids``, the first one current); the ``/odoo/``
    path of Odoo 19 never does, so naming some there is refused rather than silently dropped."""
    address = record_address(current_url, model, record_id)
    if companies is None or companies == []:
        return address
    ids = company_ids(companies if isinstance(companies, (list, tuple)) else [companies])
    if wc.parse_web_location(current_url)["scheme"] == "path":
        raise OdooRpcError("This web client never carries the companies in an address (only the cids cookie does): "
                           "leave companies out, or set the cookie before opening the link")
    return f"{address}&" + urlencode({"cids": ",".join(str(cid) for cid in ids)})


class OdooWebRecordKeywords:
    """Records opened by id in the web channel of `OdooFxLibrary`, mixed into it."""

    @keyword("Open Odoo Web Record By Id")
    def open_odoo_web_record_by_id(self, model: str, record_id: int) -> int:
        """Open the form of the record ``record_id`` of ``model`` in the web client and return its id.

        The record is found through the web session first, an archived one
        included (Odoo shows it with its ribbon): a record that does not
        exist, or that the user cannot read, is refused before the page
        changes, and so is leaving a form with unsaved changes (Odoo would
        save them). The address follows the one the web client shows
        (``/odoo/<model>/<id>`` from Odoo 17, ``/web#id=...&model=...`` on
        Odoo 16). Waits for the form view, then checks that it shows that
        model and that id. A record already shown in its form is left as it
        is. A record hidden by the companies the screen allows is refused
        too, naming its company: Odoo 16 would answer an access error, Odoo
        19 would add its company to the screen in silence. The refusals of a
        record that exists but is unreadable and of an unsaved form are held
        by unit tests, not played live.

        Example:
        | ${opened}=    `Open Odoo Web Record By Id`    sale.order    ${quotation_id}
        | Should Be Equal As Integers    ${opened}    ${quotation_id}
        | `Select Odoo Web Form Tab`    order_lines
        | Run Keyword And Expect Error    GLOB:*it belongs to company*call Set Odoo Web Companies first*
        | ...    `Open Odoo Web Record By Id`    res.partner    ${other_company_contact_id}
        """
        if not self._count_once_shown(wc.CLIENT_READY):
            raise OdooRpcError("The web client is not shown: log in first (Log In To Odoo Web Client)")
        current = self._browser("Get Url")
        address = record_address(current, model, record_id)
        record_id = int(record_id)
        if self._browser("Get Element Count", wc.ACTION):
            view = self.get_odoo_web_view()
            if view["view_type"] == "form" and view["model"] == model and view["record_id"] == record_id:
                return record_id
        # An archived record opens too, as the web client opens it by its address.
        if not self._call_web_session(model, "search_count", [[["id", "=", record_id]]],
                                      {"context": {"active_test": False}}):
            raise OdooRpcError(f"No record {record_id} of {model} the user can read: nothing opened")
        # Odoo 16 would answer an access error, Odoo 19 would add the record's company to the screen in silence.
        hidden = self._record_out_of_screen_companies(model, record_id)
        if hidden:
            raise OdooRpcError(f"Record {record_id} of {model} is not shown under the companies of the screen: "
                               f"{hidden}; call Set Odoo Web Companies first. Nothing opened")
        self._refuse_leaving_unsaved_form("Open Odoo Web Record By Id")
        self._mark_current_view()
        self._browser("Go To", address)
        self._wait_for_new_view()
        self._web_filled = set()
        shown = self.get_odoo_web_view()
        if (shown["view_type"], shown["model"], shown["record_id"]) != ("form", model, record_id):
            raise OdooRpcError(f"Odoo shows a {shown['view_type']} view of {shown['model']} "
                               f"(record {shown['record_id']}) instead of the form of {model} {record_id}")
        return record_id

    @keyword("Open Odoo Web Record Link")
    def open_odoo_web_record_link(self, model: str, record_id: int, companies=None) -> dict:
        """Open the link of the record ``record_id`` of ``model`` as a user pastes it into a new page, and say what
        Odoo shows: ``shown`` is ``form``, ``message_box`` (Odoo refused, a dialog without a form over a page with no
        view) or ``other`` (a view that is not the record's form), with the ``address`` the client ends on and the
        ``view`` (``None`` unless a view is shown).

        The page is loaded whole (a blank page first, so that an address
        change alone is not taken for a load), and none of the refusals of
        `Open Odoo Web Record By Id` applies: no read of the record before,
        no refusal for a company the screen does not show. That is the
        point: Odoo 16 answers such a link with its access error box, Odoo 19
        opens the form and adds the record's company to the ``cids`` cookie.
        Nothing is written, nothing is failed on what Odoo shows. Refused
        before the page changes: no web client shown, an unsaved form (the
        load would lose it), a wrong model or id. ``companies`` (Odoo 16
        only, the first one current) puts them in the address as the client
        does; Odoo 19 never carries them in an address and refuses it.
        `Odoo Web Message Box Is Shown` and `Close Odoo Web Message Box`
        take it from there. A record that does not exist shows neither a form
        nor a box, only a notification: the keyword then fails after 10
        seconds with the wait of the page, not with a message of Odoo.

        Example on Odoo 16, where the link of a company the screen does not show is refused:
        | ${opened}=    `Open Odoo Web Record Link`    stock.picking    ${transfer_id}
        | Should Be Equal    ${opened}[shown]    form
        | ${opened}=    `Open Odoo Web Record Link`    stock.picking    ${other_company_transfer_id}
        | Should Be Equal    ${opened}[shown]    message_box
        | Should Be Equal    ${opened}[view]    ${NONE}
        | ${opened}=    `Open Odoo Web Record Link`    stock.picking    ${other_company_transfer_id}
        | ...    companies=${{[2]}}
        | Should Be Equal    ${opened}[shown]    form
        | Should Contain    ${opened}[address]    cids=2

        Example on Odoo 19, where a company the account has opens whatever the screen shows:
        | ${opened}=    `Open Odoo Web Record Link`    account.move    ${other_company_move_id}
        | Should Be Equal    ${opened}[shown]    form
        | Should Be Equal As Integers    ${opened}[view][record_id]    ${other_company_move_id}
        | Run Keyword And Expect Error    GLOB:*never carries the companies*
        | ...    `Open Odoo Web Record Link`    account.move    ${other_company_move_id}    companies=${{[2]}}
        """
        gesture = "Open Odoo Web Record Link"
        if not self._count_once_shown(wc.CLIENT_READY):
            raise OdooRpcError("The web client is not shown: log in first (Log In To Odoo Web Client)")
        address = record_link(self._browser("Get Url"), model, record_id, companies)
        self._refuse_leaving_unsaved_form(gesture)
        self._browser("Go To", "about:blank")
        self._browser("Go To", address)
        self._browser("Wait For Function", _LINK_SHOWN)
        self._web_filled = set()
        self._forget_dialog()
        view = None
        if self._browser("Get Element Count", wc.DIALOG_MESSAGE):
            shown = "message_box"
        elif self._browser("Get Element Count", wc.ACTION):
            self._wait_for_new_view()
            view = self.get_odoo_web_view()
            shown = "form" if view["view_type"] == "form" else "other"
        else:
            shown = "other"
        return {"shown": shown, "address": self._browser("Get Url"), "view": view}
