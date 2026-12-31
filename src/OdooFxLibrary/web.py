"""Keywords of the web channel, built on the Browser library.

Browser (Playwright) drives the page: opening the browser, the context and
the page stays its job, in the suite or its resources. This module adds what
is proper to Odoo: the anchors of its web client, the proof of the target
through the web session, the reading of the current view, and reads through
the session cookie, which never send the secret again.
"""

import json
from typing import Optional, Union
from urllib.parse import urlsplit

from robot.api import logger
from robot.api.deco import keyword
from robot.api.types import Secret

from . import web_client as wc
from .rpc import OdooRpcError, detect_version, series_of
from .web_waits import OdooWebWaits, ends_the_test, wait_while_working
from .web_window_action import OdooWebWindowAction

# Set on what is shown before a gesture, a view or a page of its own (Discuss):
# what replaces it has no such attribute, the old one keeps it (the client mounts
# a new element per action, even when the address does not change).
_STALE = "data-odoofx-stale"
_ON_SHOWN = "() => document.querySelectorAll({selector}).forEach((element) => element.{gesture})"
_MARK_STALE = _ON_SHOWN.format(selector=json.dumps(wc.SHOWN), gesture=f"setAttribute('{_STALE}', '1')")
_UNMARK_STALE = _ON_SHOWN.format(selector=json.dumps(wc.SHOWN), gesture=f"removeAttribute('{_STALE}')")
_NEW_VIEW = f"css={wc.SHOWN}:not([{_STALE}]) >> nth=0"


class OdooWebKeywords(OdooWebWindowAction, OdooWebWaits):
    """The web channel of `OdooFxLibrary`, mixed into it."""

    def _origin(self) -> str:
        parts = urlsplit(self._browser("Get Url"))
        return f"{parts.scheme}://{parts.netloc}"

    def _optional_attribute(self, selector: str, name: str) -> Optional[str]:
        if name not in self._browser("Get Attribute Names", selector):
            return None
        return self._browser("Get Attribute", selector, name)

    def _mark_current_view(self) -> None:
        if self._browser("Get Element Count", wc.SHOWN):
            self._browser("Evaluate JavaScript", None, _MARK_STALE)

    def _unmark_current_view(self) -> None:
        self._browser("Evaluate JavaScript", None, _UNMARK_STALE)

    def _wait_for_new_view(self) -> None:
        self._browser("Wait For Elements State", _NEW_VIEW, "visible")
        classes = self._optional_attribute(_NEW_VIEW, "class") or ""
        if wc.VIEW_CONTROLLER_CLASS in classes.split():
            self._browser("Wait For Elements State", f"{_NEW_VIEW} >> css={wc.RENDERER} >> nth=0", "visible")
        self._wait_for_the_server()
        self._hold_the_page_awaited()

    def _wait_for_the_menu(self, xmlid: str) -> None:
        """Wait for what the menu just clicked opens, and say so at once when it is no view."""
        self._browser("Wait For Elements State", f"{_NEW_VIEW.removesuffix(' >> nth=0')}, {wc.DIALOG} >> nth=0", "visible")
        if self._browser("Get Element Count", wc.DIALOG) and not self._browser("Get Element Count", _NEW_VIEW):
            self._unmark_current_view()
            raise OdooRpcError(f"The menu {xmlid} opened a dialog over the page, not a view: Navigate To Menu reaches "
                               f"views and pages only. The dialog is left open: {self._how_to_close_the_dialog()}")
        self._wait_for_new_view()

    def _behind_the_dialog(self, xmlid: str) -> str:
        return (f"The menu {xmlid} is out of reach behind the dialog open over the page: "
                f"{self._how_to_close_the_dialog()}")

    def _how_to_close_the_dialog(self) -> str:
        with_form = self._browser("Get Element Count", wc.DIALOG_FORM)
        return f"Close Odoo Web {'Dialog' if with_form else 'Message Box'} closes it"

    def _form_is_unsaved(self) -> bool:
        if self._browser("Get Element Count", wc.FORM_STATE) != 1:
            # A form view whose state cannot be read is held unsaved: leaving it may write.
            return bool(self._browser("Get Element Count", wc.FORM_VIEW))
        # What the library typed since the last save or discard counts: Odoo 16 marks a field changed only once
        # its onchange answered (measured on odoo16, 2026-11-16), and would save the typing on leaving the form.
        if self._web_filled or self._browser("Get Element Count", wc.FORM_DIRTY):
            return True
        if self._browser("Get Element Count", wc.SETTINGS_FORM):
            return False
        return wc.parse_web_location(self._browser("Get Url"))["record_id"] is None

    def _refuse_leaving_unsaved_form(self, gesture: str) -> None:
        # Odoo saves a form it leaves: a failed test would write what it left half-typed. It never saves the settings by
        # itself: it opens a dialog to ask, over the page the next gesture would then act on (measured on 16, 19 and 20).
        if not self._form_is_unsaved():
            return
        if self._browser("Get Element Count", wc.SETTINGS_FORM):
            raise OdooRpcError(f"{gesture} refused: the settings page holds unsaved changes, and Odoo would stop to ask "
                               "what to do with them; call Discard Odoo Web Changes first")
        raise OdooRpcError(f"{gesture} refused: the form shown holds unsaved changes that Odoo would save on leaving "
                           "it; call Save Odoo Web Record or Discard Odoo Web Changes first")

    def _refuse_a_page_without_view(self) -> None:
        if self._browser("Get Element Count", wc.SHOWN) and not self._browser("Get Element Count", wc.VIEW):
            raise OdooRpcError("The page shows no view of a model but a page of its own, like Discuss, where a login "
                               "lands: open a view first, with Navigate To Menu")

    def _shown_view_type(self) -> str:
        wait_while_working(self._refuse_a_page_without_view, self._page_activity)
        try:
            return wc.view_type_from_classes(self._browser("Get Attribute", f"css={wc.ACTION}", "class"))
        except OdooRpcError:
            if self._browser("Get Element Count", wc.ACTIVITY_VIEW):  # Odoo 16 names it inside the view only
                return "activity"
            raise

    def _call_web_session(self, model: str, method: str, args: list, kwargs: dict):
        if method not in wc.READ_METHODS:
            raise OdooRpcError(f"{method} is not a read method of the web session channel")
        route = wc.CALL_KW_ROUTE.format(model=model, method=method)
        body = wc.jsonrpc_body({"model": model, "method": method, "args": args, "kwargs": kwargs})
        return wc.jsonrpc_result(self._browser("Http", route, "POST", body), route)

    @keyword("Get Odoo Server Version")
    def get_odoo_server_version(self, url: str) -> dict:
        """Read the version of the server at ``url`` without authentication.

        The proof a suite opens with, before any browser or secret: returns
        ``url``, ``server_version``, its ``server_serie`` (``16.0``, compared
        exactly, so that a ``saas~16.x`` is told apart) and its major ``series``.

        Example:
        | ${version}=    `Get Odoo Server Version`    http://127.0.0.1:8016
        | Should Be Equal    ${version}[server_serie]    16.0
        """
        base = url.rstrip("/")
        server_version = detect_version(base)
        return {"url": base, "server_version": server_version,
                "server_serie": wc.server_serie_of(server_version), "series": series_of(server_version)}

    @keyword("Log In To Odoo Web Client")
    def log_in_to_odoo_web_client(self, url: str, database: str, login: str,
                                  password: Union[Secret, str],
                                  expected_series: Optional[int] = None,
                                  allow_write: bool = False,
                                  keep_inherited_companies: bool = False) -> dict:
        """Log in through the login page of ``database`` and prove the target.

        Needs a page opened by Browser (``New Page``). ``expected_series`` (16,
        19...) makes the keyword fail before the login page is even opened when
        the server runs another major version; once logged in, the web session
        must name ``database`` and the same series. The secret is filled with
        Browser's ``Fill Secret`` and never logged. A ``cids`` cookie another
        account left in the browser is removed first, so that each login
        starts from the companies of its own user (Odoo 16 keeps it after a
        logout), unless ``keep_inherited_companies`` is true: the cookie is
        then left as the previous account left it, to observe what Odoo does
        with it. The list of accounts already logged in that Odoo 19 shows
        instead of the form is passed through. Returns the session's target
        (url, database, server_version, series, uid, login, lang, base_url,
        allow_write) and the ``companies`` the screen applies (``current``
        and ``allowed``, `Get Odoo Web Companies`), never the secret.

        ``allow_write`` opts in to the gestures that write through the screen
        (`Save Odoo Web Record`), journaled like the RPC writes; it is off by
        default, as for `Connect To Odoo`. Pair it with ``expected_series``.

        Example on Odoo 16:
        | ${session}=    `Log In To Odoo Web Client`    http://127.0.0.1:8016    odoo16    admin    ${PASSWORD}
        | ...    expected_series=16    allow_write=${TRUE}
        | Should Be Equal    ${session}[database]    odoo16
        | Should Be True    ${session}[allow_write]
        | Should Be Equal As Integers    ${session}[companies][current]    1
        | `Set Odoo Web Companies`    2    1
        | `Log Out Of Odoo Web Client`
        | ${session}=    `Log In To Odoo Web Client`    http://127.0.0.1:8016    odoo16    demo    ${DEMO_PASSWORD}
        | ...    expected_series=16    keep_inherited_companies=${TRUE}
        | Should Be Equal As Integers    ${session}[companies][current]    2

        Example on Odoo 19:
        | ${session}=    `Log In To Odoo Web Client`    http://127.0.0.1:8069    odoo19    admin    ${PASSWORD}
        | ...    expected_series=19    allow_write=${TRUE}
        | Should Be Equal    ${session}[database]    odoo19
        | Should Be True    ${session}[allow_write]
        | Should Be Equal As Integers    ${session}[companies][current]    1
        """
        self._web_writes, self._web_filled = False, set()
        secret = password if isinstance(password, Secret) else Secret(str(password))
        if not secret.value:
            raise OdooRpcError("Empty password")
        if not database:
            raise OdooRpcError("The database must be named explicitly")
        base = url.rstrip("/")
        server_version = detect_version(base)
        if expected_series is not None and series_of(server_version) != expected_series:
            raise OdooRpcError(
                f"Wrong target: {base} runs Odoo {server_version}, expected series {expected_series}")
        self._browser("Go To", wc.login_url(base, database))
        if not keep_inherited_companies:
            self._forget_inherited_companies()
        self._show_login_form()
        self._browser("Fill Text", wc.LOGIN_FIELD, login)
        self._browser("Fill Secret", wc.PASSWORD_FIELD, secret)
        self._browser("Click", wc.LOGIN_SUBMIT)
        self._browser("Wait For Elements State", wc.CLIENT_OR_LOGIN_ERROR, "visible")
        self._hold_the_page_awaited()
        if self._browser("Get Element Count", wc.LOGIN_ERROR):
            raise OdooRpcError(f"Odoo refused the login {login!r} on database {database}")
        info = self.get_odoo_web_session_info()
        if info["database"] != database:
            raise OdooRpcError(f"Wrong target: the web session is on database {info['database']}, "
                               f"expected {database}")
        if expected_series is not None and info["series"] != expected_series:
            raise OdooRpcError(f"Wrong target: the web session runs series {info['series']}, "
                               f"expected {expected_series}")
        self._web_writes = bool(allow_write)
        logger.info(f"Logged in to {base} database {database} as {login}: Odoo "
                    f"{info['server_version']}, uid {info['uid']}, writes "
                    f"{'allowed' if allow_write else 'off'}")
        return {**info, "allow_write": self._web_writes, "companies": self._screen_companies()}

    @keyword("Get Odoo Web Session Info")
    def get_odoo_web_session_info(self) -> dict:
        """Return the target of the open web session (no secret), read from the server.

        Fails when the session is closed or expired; `Odoo Web Session Is Open`
        answers the same question without failing.

        Example:
        | ${session}=    `Get Odoo Web Session Info`
        | Should Be Equal    ${session}[base_url]    http://127.0.0.1:8016
        """
        response = self._browser("Http", wc.SESSION_INFO_ROUTE, "POST", wc.jsonrpc_body({}))
        return wc.summarize_session(wc.jsonrpc_result(response, wc.SESSION_INFO_ROUTE), self._origin())

    @keyword("Odoo Web Session Is Open")
    def odoo_web_session_is_open(self) -> bool:
        """``True`` when the server still knows the page's web session, ``False`` otherwise.

        A page that shows no server address yet (``about:blank``) has no session.

        Example:
        | ${open}=    `Odoo Web Session Is Open`
        | Should Be True    ${open}
        """
        if urlsplit(self._browser("Get Url")).scheme not in ("http", "https"):
            return False
        try:
            self.get_odoo_web_session_info()
        except wc.OdooWebSessionExpired:
            return False
        return True

    @keyword("Odoo Web Client Is Shown")
    def odoo_web_client_is_shown(self) -> bool:
        """``True`` when the page shows the logged-in web client (its main menu bar).

        Example:
        | ${shown}=    `Odoo Web Client Is Shown`
        | Should Be True    ${shown}
        """
        return bool(self._browser("Get Element Count", wc.CLIENT_READY))

    @keyword("Navigate To Menu")
    def navigate_to_menu(self, *menu_xmlids: str) -> None:
        """Open a menu through the main menu, by external ids, never by label.

        The first id is the application's root menu (``sale.sale_menu_root``),
        chosen in the applications menu; the next ones are menus of that
        application, a dropdown group before its entry
        (``sale.sale_order_menu    sale.menu_sale_quotations``). Waits until
        the view of the reached menu, or its page of its own (Discuss),
        replaces the one shown before, even when the address stays the same.
        An application that is not in the menu fails and leaves the page as it
        was, the menu closed. A dialog open over the page is refused at once,
        with the keyword that closes it, and stays open.

        Example:
        | `Navigate To Menu`    sale.sale_menu_root
        | `Navigate To Menu`    sale.sale_menu_root    sale.sale_order_menu    sale.menu_sale_quotations
        """
        if not menu_xmlids:
            raise OdooRpcError("Navigate To Menu needs at least the application's root menu")
        root, *sections = [wc.require_xmlid(xmlid) for xmlid in menu_xmlids]
        self._refuse_leaving_unsaved_form("Navigate To Menu")
        if self._browser("Get Element Count", wc.DIALOG):
            # One the server is about to close is no obstacle.
            self._wait_for_the_server()
            if self._browser("Get Element Count", wc.DIALOG):
                raise OdooRpcError(self._behind_the_dialog(root))
        self._mark_current_view()
        try:
            self._browser("Click", wc.APPS_MENU_TOGGLE)
            self._browser("Click", wc.app_entry(root))
        except Exception as failure:
            self._refuse_an_absent_menu(root, "the applications menu", failure)
        self._wait_for_the_menu(root)
        for xmlid in sections:
            selector = wc.section_entry(xmlid)
            try:
                classes = self._optional_attribute(selector, "class") or ""
                if "dropdown-toggle" in classes.split():
                    self._browser("Click", selector)
                    continue
                self._mark_current_view()
                self._browser("Click", selector)
            except Exception as failure:
                self._refuse_an_absent_menu(xmlid, f"the menu of {root}", failure)
            self._wait_for_the_menu(xmlid)

    def _refuse_an_absent_menu(self, xmlid: str, where: str, failure: Exception) -> None:
        if ends_the_test(failure):
            raise failure
        if self._browser("Get Element Count", wc.DIALOG):
            raise OdooRpcError(f"{self._behind_the_dialog(xmlid)}. {failure}") from failure
        # Left open, the click of the next navigation on its button would close it, and that navigation fail too.
        try:
            self._browser("Keyboard Key", "press", "Escape")
            self._browser("Wait For Elements State", f"css={wc.ANY_OPEN_MENU} >> nth=0", "detached")
        except Exception as unclosed:
            logger.info(f"The menu could not be closed: {unclosed}")
        raise OdooRpcError(f"No entry {xmlid} in {where}: the external id is another one, its module is not installed, "
                           "or this user has no right to it (a group of entries is named before its entry). "
                           f"{failure}") from failure

    @keyword("Get Odoo Web Current App")
    def get_odoo_web_current_app(self) -> str:
        """The external id of the application whose menu bar is shown.

        Read on the brand of the menu bar, which carries it on Odoo 16, 19 and 20.

        Example:
        | ${app}=    `Get Odoo Web Current App`
        | Should Be Equal    ${app}    sale.sale_menu_root
        """
        brand = "nav.o_main_navbar .o_menu_brand"
        xmlid = self._optional_attribute(brand, "data-menu-xmlid")
        if not xmlid:
            raise OdooRpcError("The menu bar names no application")
        return xmlid

    @keyword("Get Odoo Web View")
    def get_odoo_web_view(self) -> dict:
        """The view shown: ``model``, ``view_type`` (``list``, ``kanban``, ``form``,
        ``calendar``, ``pivot``...), ``action`` and ``record_id`` (``None`` outside a record).

        The type is read on the view's classes; the address (Odoo 16) and the
        active button of the view switcher (actions with several views) must
        agree with it when they name one. The model is read on the address (Odoo 16)
        or, when the address does not carry it (from Odoo 19), on the action it
        names: the one the page keeps, else the server's, through the web
        session. A page of its own (Discuss, where a
        login lands) shows no view: it is said so once the page is at rest.

        Example:
        | ${view}=    `Get Odoo Web View`
        | Should Be Equal    ${view}[model]    sale.order
        | Should Be Equal    ${view}[view_type]    list
        """
        view_type = self._shown_view_type()
        location = wc.parse_web_location(self._browser("Get Url"))
        if location["view_type"] and location["view_type"] != view_type:
            raise OdooRpcError(f"The address names a {location['view_type']} view, "
                               f"the page shows a {view_type} view")
        if self._browser("Get Element Count", wc.VIEW_SWITCH_ACTIVE) == 1:
            switched = wc.view_type_from_switch(self._browser("Get Attribute", wc.VIEW_SWITCH_ACTIVE, "class"))
            if switched and switched != view_type:
                raise OdooRpcError(f"The view switcher marks a {switched} view, the page shows a {view_type} view")
        model = location["model"] or self._model_of_action(location["action"])
        return {"model": model, "view_type": view_type, "action": location["action"],
                "record_id": location["record_id"]}

    @keyword("Count Odoo Web View Records")
    def count_odoo_web_view_records(self) -> int:
        """The records the list (rows) or kanban (cards, without the empty ghosts) shows.

        An empty view draws sample records under its help text: none of
        them is counted (0).

        Example:
        | ${shown}=    `Count Odoo Web View Records`
        | Should Be True    ${shown} >= 1
        """
        view_type = self._shown_view_type()
        if self._browser("Get Element Count", wc.SAMPLE_DATA):
            return 0  # an empty view draws sample records, measured on Odoo 16 and 19
        if view_type == "list":
            return self._browser("Get Element Count", wc.LIST_ROWS)
        if view_type == "kanban":
            return self._browser("Get Element Count", wc.KANBAN_CARDS)
        raise OdooRpcError(f"A {view_type} view shows no records to count")

    @keyword("Get Odoo Web Pager Total")
    def get_odoo_web_pager_total(self) -> Optional[int]:
        """The total the pager of the view announces, ``None`` when the view has no pager.

        Example:
        | ${total}=    `Get Odoo Web Pager Total`
        | Should Not Be Equal    ${total}    ${NONE}
        """
        if not self._browser("Get Element Count", wc.PAGER_LIMIT):
            return None
        return wc.parse_count(self._browser("Get Text", wc.PAGER_LIMIT))

    @keyword("Count Odoo Web Search Facets")
    def count_odoo_web_search_facets(self, kind: str = "all") -> int:
        """The facets of the search bar: ``all``, or ``filter`` for filters only.

        Example:
        | ${filters}=    `Count Odoo Web Search Facets`    filter
        | Should Be Equal As Integers    ${filters}    1
        """
        selectors = {"all": wc.FACETS, "filter": wc.FILTER_FACETS}
        if kind not in selectors:
            raise OdooRpcError(f"Unknown facet kind {kind!r}, expected one of {sorted(selectors)}")
        return self._browser("Get Element Count", selectors[kind])

    @keyword("Get Odoo Web Breadcrumb Depth")
    def get_odoo_web_breadcrumb_depth(self) -> int:
        """How many views the breadcrumb holds, the current one included.

        The previous views plus the current one, each counted on the page: a
        view without any breadcrumb answers 0.

        Example:
        | ${depth}=    `Get Odoo Web Breadcrumb Depth`
        | Should Be Equal As Integers    ${depth}    1
        """
        return (self._browser("Get Element Count", wc.PREVIOUS_CRUMBS)
                + self._browser("Get Element Count", wc.CURRENT_CRUMB))

    @keyword("Open Odoo Web Record")
    def open_odoo_web_record(self, position: int = 1, field: Optional[str] = None) -> int:
        """Open the record at ``position`` (1 for the first) of the list or kanban shown.

        A list row opens by the cell of ``field`` (its technical name, such as
        ``name``), or by its first data cell when no field is named (the
        selection cell before it only selects). Name a field whose cell is
        plain text: a cell with an editable widget (priority, toggle) would
        change the record instead of opening it. Waits for the form view;
        returns the record id the address carries.

        Example:
        | ${order_id}=    `Open Odoo Web Record`    1    field=name
        | ${view}=    `Get Odoo Web View`
        | Should Be Equal As Integers    ${view}[record_id]    ${order_id}
        """
        shown = self.count_odoo_web_view_records()
        if not 1 <= position <= shown:
            raise OdooRpcError(f"No record at position {position}: the view shows {shown}")
        view_type = self.get_odoo_web_view()["view_type"]
        if view_type == "list":
            target = wc.list_cell(position, field)
        elif field:
            raise OdooRpcError(f"A {view_type} view has no cells: field={field!r} applies to a list")
        else:
            target = f"css={wc.KANBAN_CARDS} >> nth={position - 1}"
        self._mark_current_view()
        self._browser("Click", target)
        self._wait_for_new_view()
        self._web_filled = set()
        record_id = wc.parse_web_location(self._browser("Get Url"))["record_id"]
        if record_id is None:
            raise OdooRpcError("The opened view names no record in its address")
        return record_id

    @keyword("Get Odoo Web List Cell Text")
    def get_odoo_web_list_cell_text(self, position: int, field: str) -> str:
        """The text the list shows in the cell of ``field`` (technical name) of the row at ``position``.

        Read before opening a row, it ties the record opened to the row
        clicked (its reference, its name), which the address alone cannot.

        Example:
        | ${reference}=    `Get Odoo Web List Cell Text`    1    name
        | Should Start With    ${reference}    S
        """
        view_type = self._shown_view_type()
        if view_type != "list":
            raise OdooRpcError(f"A {view_type} view has no cells: the cell text is read on a list")
        shown = self._browser("Get Element Count", wc.LIST_ROWS)
        if not 1 <= position <= shown:
            raise OdooRpcError(f"No row at position {position}: the list shows {shown}")
        return self._browser("Get Text", wc.list_cell(position, field)).strip()

    @keyword("Go Back Through Odoo Web Breadcrumb")
    def go_back_through_odoo_web_breadcrumb(self) -> None:
        """Return to the previous view by its breadcrumb and wait until it is shown again.

        Example:
        | `Go Back Through Odoo Web Breadcrumb`
        | ${depth}=    `Get Odoo Web Breadcrumb Depth`
        | Should Be Equal As Integers    ${depth}    1
        """
        if self.get_odoo_web_breadcrumb_depth() < 2:
            raise OdooRpcError("The breadcrumb holds no previous view")
        self._refuse_leaving_unsaved_form("Go Back Through Odoo Web Breadcrumb")
        self._mark_current_view()
        self._browser("Click", f"css={wc.PREVIOUS_CRUMBS} >> nth=-1 >> css=a")
        self._wait_for_new_view()

    @keyword("Get Odoo Web Statusbar Value")
    def get_odoo_web_statusbar_value(self) -> str:
        """The technical value (``draft``, ``sale``...) of the current step of the form's status bar.

        Example:
        | ${step}=    `Get Odoo Web Statusbar Value`
        | ${orders}=    `Search Read Odoo Records Through Web Session`    sale.order    ${{[["id", "=", $order_id]]}}
        | ...    fields=${{["state"]}}
        | Should Be Equal    ${step}    ${orders}[0][state]
        """
        if not self._browser("Get Element Count", wc.STATUSBAR_CURRENT):
            raise OdooRpcError("The view shows no status bar with a current step")
        return self._browser("Get Attribute", wc.STATUSBAR_CURRENT, "data-value")

    @keyword("Odoo Web Form Should Be Saved")
    def odoo_web_form_should_be_saved(self) -> None:
        """Fail unless the form shown holds no pending change.

        Example:
        | `Odoo Web Form Should Be Saved`
        """
        if self._browser("Get Element Count", wc.FORM_DIRTY):
            raise AssertionError("The form holds pending changes")
        if not self._browser("Get Element Count", wc.FORM_SAVED):
            raise AssertionError("No saved form is shown")

    @keyword("Log Out Of Odoo Web Client")
    def log_out_of_odoo_web_client(self) -> None:
        """Log out through the user menu, wait for the login page, then for the server to have closed the session.

        The page shown is not the proof: Odoo 19 may show the accounts
        already logged in instead of the login form.

        Refused while a form holds unsaved changes, which Odoo would save on
        leaving it (measured on Odoo 19): save or discard them first. The
        same holds for `Navigate To Menu` and `Go Back Through Odoo Web Breadcrumb`.

        Example:
        | `Log Out Of Odoo Web Client`
        | ${open}=    `Odoo Web Session Is Open`
        | Should Not Be True    ${open}
        """
        self._refuse_leaving_unsaved_form("Log Out Of Odoo Web Client")
        self._browser("Click", wc.USER_MENU_TOGGLE)
        self._expect_next_page()
        self._browser("Click", wc.LOGOUT_ENTRY)
        self._wait_logged_out()
        self._web_writes = False

    @keyword("Count Odoo Records Through Web Session")
    def count_odoo_records_through_web_session(self, model: str, domain: Optional[list] = None,
                                               context: Optional[dict] = None) -> int:
        """Count the records of ``model`` matching ``domain``, with the page's session cookie.

        The same route on Odoo 16, 19 and 20, where the RPC channel changes
        protocol and secret. Without ``allowed_company_ids`` in ``context``
        the count spans every company of the user, not only the one the
        screen shows.

        Example:
        | ${count}=    `Count Odoo Records Through Web Session`    sale.order    context=${{{"active_test": False}}}
        | Should Be True    ${count} > 0
        """
        return self._call_web_session(model, "search_count", [domain or []], {"context": context or {}})

    @keyword("Search Read Odoo Records Through Web Session")
    def search_read_odoo_records_through_web_session(
            self, model: str, domain: Optional[list] = None, fields: Optional[list] = None,
            limit: int = 0, order: str = "", context: Optional[dict] = None) -> list:
        """Return the records of ``model`` matching ``domain``, with the page's session cookie.

        Example:
        | ${last}=    `Search Read Odoo Records Through Web Session`    sale.order    fields=${{["id"]}}    limit=1
        | ...    order=id desc    context=${{{"active_test": False}}}
        | Length Should Be    ${last}    1
        """
        return self._call_web_session(model, "search_read", [], {
            "domain": domain or [], "fields": fields or [], "limit": limit or None,
            "order": order or None, "context": context or {}})
