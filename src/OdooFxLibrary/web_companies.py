"""Keywords for the companies of the web client: read the current and the allowed companies, and change them through
the company switcher of the navbar. Nothing is written in the database: the web client keeps its companies in the
``cids`` cookie (and, on Odoo 16, in the address), and adds ``allowed_company_ids`` to each of its own calls.

Measured by the plans ``specs/societe_web_odoo16.md`` and ``_odoo19.md``. The switcher has the same entries on both
series (``[data-menu="company"][data-company-id]``, a checkbox ``[role="menuitemcheckbox"]`` for an allowed company
(a real ``input`` checkbox on Odoo 20) and a ``.log_into`` button for the current one); a checkbox reloads the page at
once on Odoo 16, while Odoo 19 and 20 hold the selection pending until its confirm button is pressed. Which way is taken follows what the switcher shows.
"""

import json
import re
from typing import Optional

from robot.api import logger
from robot.api.deco import keyword

from . import web_client as wc
from .rpc import OdooRpcError

SYSTRAY = ".o_menu_systray"
# Odoo 20 makes the toggle button itself the .o_switch_company_menu element, where 16 and 19 wrap it.
SWITCHER_TOGGLE = f"{SYSTRAY} :is(.o_switch_company_menu button.dropdown-toggle, button.o_switch_company_menu.dropdown-toggle)"
# Odoo 16 draws the open menu inside the switcher, Odoo 19 in the overlay.
ENTRIES = ':is(.o_switch_company_menu, .o_switch_company_menu_dropdown) [data-menu="company"][data-company-id]'
# The tick of an allowed company: a role on Odoo 16 and 19, a real checkbox on Odoo 20 (checked in its property).
TICK = ':is([role="menuitemcheckbox"], input[type="checkbox"])'
PENDING = ".o_switch_company_menu_buttons"
CONFIRM = f"{PENDING} button.btn-primary"
RESET = f"{PENDING} button.btn-secondary"
SWITCHER_DISABLED = ("the company switcher is disabled: the user has one company, whose own button Odoo 19 shows "
                     "without a menu")
SWITCHER_HIDDEN = ("the company switcher is in the page but hidden: the screen is too narrow for the navbar "
                   "(widen the window, for instance with Browser's Set Viewport Size)")
# Odoo 16 marks the checkbox that reloads at once with its own class.
IMMEDIATE_CHECKBOX = "toggle_company"
# Odoo 19 shows the accounts already logged in instead of the login form; this button shows the form.
ACCOUNT_CHOOSER_FORM = "main button.btn-link.w-100"
_RELOAD_MARK = "() => { window.__odoofx_reload = true; }"
# The action shown again may be a client action (Discuss), not a view: only the action manager's child is awaited.
_RELOADED = ("() => !window.__odoofx_reload && !!document.querySelector('body.o_web_client nav.o_main_navbar') && "
             "!!document.querySelector('.o_action_manager > *')")
_CIDS = "() => { const found = document.cookie.match(/(?:^|; )cids=([^;]*)/); return found ? found[1] : null; }"
_FORGET_CIDS = "() => { document.cookie = 'cids=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'; }"
_MENU_STATE = (f"() => Array.from(document.querySelectorAll({ENTRIES!r})).map((entry) => ({{"
               "id: Number(entry.getAttribute('data-company-id')), "
               "allowed: (() => { const box = entry.querySelector('[role=\"menuitemcheckbox\"], input[type=\"checkbox\"]'); "
               "return !!box && (box.getAttribute('role') === 'menuitemcheckbox' "
               "? box.getAttribute('aria-checked') === 'true' : box.checked); })(), "
               "current: (entry.querySelector('.log_into') || {getAttribute: () => null})"
               ".getAttribute('aria-pressed') === 'true', "
               "immediate: !!entry.querySelector('.toggle_company')}))")


def parse_cids(value: Optional[str]) -> list:
    """The companies of a ``cids`` cookie, the current one first: ``2,1`` (Odoo 16) or ``2-1`` (Odoo 19)."""
    if not value:
        return []
    parts = re.split(r"%2C|,|-", str(value))
    try:
        return [int(part) for part in parts if part != ""]
    except ValueError:
        raise OdooRpcError(f"The cids cookie of the web client holds {value!r}, expected company ids") from None


def company_ids(values) -> list:
    """The companies asked for, as distinct record ids, the current one first."""
    ids = []
    for value in values:
        try:
            number = int(str(value))
        except ValueError:
            raise OdooRpcError(f"Expected the id of a company such as 1, got {value!r}") from None
        if number <= 0:
            raise OdooRpcError(f"Expected the id of a company such as 1, got {value!r}")
        if number in ids:
            raise OdooRpcError(f"Company {number} is named twice")
        ids.append(number)
    if not ids:
        raise OdooRpcError("Name at least one company: the web client always shows one")
    return ids


def company_entry(company_id: int) -> str:
    """The entry of the switcher for ``company_id``."""
    return ENTRIES.replace("[data-company-id]", '[data-company-id="%d"]' % int(company_id))


def ticked_companies(entries: list) -> list:
    """The companies whose box is ticked in the open switcher, applied or still pending."""
    return [entry["id"] for entry in entries if entry.get("allowed")]


def pending_refusal(gesture: str, entries: list) -> str:
    """Why ``gesture`` reads nothing while the open switcher holds ticks not confirmed, and the way out."""
    return (f"{gesture} refused: the company switcher holds a selection not confirmed, companies "
            f"{ticked_companies(entries)} ticked and not applied (reset it with Discard Odoo Web Company Selection, "
            "then choose the companies again)")


def applies_companies(screen: dict, target: list) -> bool:
    """Whether ``screen`` applies exactly ``target``, its first company current; the order of the others, which Odoo
    gives no meaning, is not compared."""
    return screen["current"] == target[0] and set(screen["allowed"]) == set(target)


def record_owner(record: dict) -> str:
    """The companies ``record`` belongs to, in words, with the ids `Set Odoo Web Companies` takes."""
    company, shared = record.get("company_id"), record.get("company_ids")
    if company:
        return f"it belongs to company {company[1]!r} ({company[0]})"
    if shared:
        return f"it belongs to companies {sorted(shared)}"
    return "it names no company of its own (its model has no company, or takes the one of another record)"


def menu_companies(entries: list) -> dict:
    """What the open switcher shows: the companies offered, the allowed ones (their ticked boxes alone) and the
    current one, which must be ticked too; the order of the allowed ones is the switcher's, not the client's."""
    current = [entry["id"] for entry in entries if entry.get("current")]
    if len(current) != 1:
        raise OdooRpcError(f"The company switcher marks {len(current)} current companies, expected one")
    allowed = ticked_companies(entries)
    if current[0] not in allowed:
        raise OdooRpcError(f"The company switcher marks company {current[0]} current but not allowed: nothing read")
    return {"current": current[0], "allowed": allowed, "offered": [entry["id"] for entry in entries]}


class OdooWebCompanyKeywords:
    """The company switcher of the web channel of `OdooFxLibrary`, mixed into it."""

    def _cookie_companies(self) -> list:
        return parse_cids(self._browser("Evaluate JavaScript", None, _CIDS))

    def _forget_inherited_companies(self) -> None:
        # A cids cookie left by another account would decide the companies of the next one (decision of the owner,
        # 2026-11-24): each login starts from the companies of its own user.
        self._browser("Evaluate JavaScript", None, _FORGET_CIDS)

    def _show_login_form(self) -> None:
        """Wait for the login form, through the list of accounts already logged in that Odoo 19 shows instead."""
        either = f"css={wc.LOGIN_FIELD}, {ACCOUNT_CHOOSER_FORM} >> visible=true >> nth=0"
        self._browser("Wait For Elements State", either, "visible")
        if not self._browser("Get Element Count", f"css={wc.LOGIN_FIELD} >> visible=true"):
            self._browser("Click", f"css={ACCOUNT_CHOOSER_FORM}")
            self._browser("Wait For Elements State", wc.LOGIN_FIELD, "visible")

    def _wait_logged_out(self) -> None:
        """Wait for the login page (its form, or the accounts Odoo 19 lists), then for the server to have closed the
        session: the page shown is not the proof. The address comes first: Odoo 20 keeps the web client on screen
        for a moment after the click, and an element of it can match the chooser's button."""
        self._browser("Wait For Function", f"() => location.href.includes({json.dumps(wc.LOGIN_PATH)})")
        either = f"css={wc.LOGIN_FIELD}, {ACCOUNT_CHOOSER_FORM} >> visible=true >> nth=0"
        self._browser("Wait For Elements State", either, "visible")
        if self.odoo_web_session_is_open():
            raise OdooRpcError("Logged out through the user menu, but the server still knows the web session")

    def _record_out_of_screen_companies(self, model: str, record_id: int) -> Optional[str]:
        """Why the record is hidden by the companies the screen allows, ``None`` when it is shown."""
        allowed = self._screen_companies()["allowed"]
        if self._call_web_session(model, "search_count", [[["id", "=", int(record_id)]]],
                                  {"context": {"active_test": False, "allowed_company_ids": allowed}}):
            return None
        # A record of one company names it in company_id, a record several companies share (an account of the chart of
        # accounts from Odoo 18) in company_ids.
        known = self._call_web_session(model, "fields_get", [["company_id", "company_ids"]], {"attributes": ["type"]})
        fields = [name for name in ("company_id", "company_ids") if name in known]
        found = self._call_web_session(model, "search_read", [], {
            "domain": [["id", "=", int(record_id)]], "fields": fields, "context": {"active_test": False}}) if fields else []
        return f"{record_owner(found[0] if found else {})}, and the screen allows companies {allowed}"

    def _screen_companies(self) -> dict:
        """The companies the client applies, read in its cookie; without one, the user's own company alone."""
        ids = self._cookie_companies()
        if ids:
            return {"current": ids[0], "allowed": ids}
        own = self._session_companies()["current"]
        return {"current": own, "allowed": [own]}

    def _session_companies(self) -> dict:
        response = self._browser("Http", wc.SESSION_INFO_ROUTE, "POST", wc.jsonrpc_body({}))
        info = wc.jsonrpc_result(response, wc.SESSION_INFO_ROUTE)
        companies = info.get("user_companies") or {}
        current = companies.get("current_company")
        if isinstance(current, (list, tuple)):
            current = current[0]
        if not current:
            raise OdooRpcError("The web session names no current company")
        return {"current": int(current)}

    def _switcher_presence(self) -> str:
        """``absent`` (a user of one company has none on Odoo 16), ``disabled`` (the button Odoo 19 shows such a user,
        which opens nothing: a click would wait for it to be enabled in vain), ``hidden`` (in the page, but a screen
        too narrow does not show it: Odoo hides it under a width, and a click would wait for it in vain) or
        ``visible``. A disabled switcher is told before a hidden one: reading the one company needs no screen."""
        if not self._browser("Get Element Count", SWITCHER_TOGGLE):
            return "absent"
        if self._browser("Get Element Count", f"{SWITCHER_TOGGLE}:disabled"):
            return "disabled"
        if not self._browser("Get Element Count", f"css={SWITCHER_TOGGLE} >> visible=true"):
            return "hidden"
        return "visible"

    def _open_switcher(self, gesture: str) -> list:
        presence = self._switcher_presence()
        if presence == "absent":
            raise OdooRpcError(f"{gesture}: the navbar shows no company switcher (a user of one company)")
        if presence == "disabled":
            raise OdooRpcError(f"{gesture} refused: {SWITCHER_DISABLED}")
        if presence == "hidden":
            raise OdooRpcError(f"{gesture} refused: {SWITCHER_HIDDEN}")
        if not self._browser("Get Element Count", ENTRIES):
            self._browser("Click", SWITCHER_TOGGLE)
            self._browser("Wait For Elements State", f"css={ENTRIES} >> nth=0", "visible")
        return self._browser("Evaluate JavaScript", None, _MENU_STATE)

    def _close_switcher(self) -> None:
        if self._browser("Get Element Count", ENTRIES):
            self._browser("Click", SWITCHER_TOGGLE)
            self._browser("Wait For Elements State", f"css={ENTRIES} >> nth=0", "detached")

    def _reload_through(self, selector: str) -> None:
        self._browser("Evaluate JavaScript", None, _RELOAD_MARK)
        self._expect_next_page()
        self._browser("Click", selector)
        self._browser("Wait For Function", _RELOADED)
        if self._browser("Get Element Count", wc.ACTION):
            self._wait_for_new_view()
        self._web_filled = set()

    @staticmethod
    def _entry(company_id: int, part: str) -> str:
        return "css=" + company_entry(company_id) + " " + part

    @keyword("Get Odoo Web Companies")
    def get_odoo_web_companies(self) -> dict:
        """The companies the web client applies: ``current`` (where new documents go) and ``allowed`` (whose data
        it shows, the current one first), with ``offered``, the companies of its switcher. Writes nothing.

        Read in the switcher, opened then closed (the allowed companies are
        its ticked boxes, the current one must be among them), and checked
        against the ``cids`` cookie the client keeps, which gives their
        order; without that cookie the switcher alone is read and the log
        says so. Refused while the switcher (Odoo 19 and later) holds a
        selection not yet confirmed, menu open or closed: the message names
        the companies ticked, `Discard Odoo Web Company Selection` resets
        them. A user with one company has no switcher to open (none on Odoo
        16, a disabled button on Odoo 19): his own company is then current
        and alone allowed, and ``offered`` is empty.

        Example:
        | ${screen}=    `Get Odoo Web Companies`
        | Should Be Equal As Integers    ${screen}[current]    1
        | Should Be Equal    ${screen}[allowed]    ${{[1]}}
        | Should Contain    ${screen}[offered]    ${2}
        """
        gesture = "Get Odoo Web Companies"
        presence = self._switcher_presence()
        if presence in ("absent", "disabled"):
            return dict(self._screen_companies(), offered=[])
        if presence == "hidden":
            raise OdooRpcError(f"{gesture} refused: {SWITCHER_HIDDEN}")
        opened = not self._browser("Get Element Count", ENTRIES)
        try:
            entries = self._open_switcher(gesture)
            # The buttons of a pending selection exist only while the switcher is open (measured on Odoo 19).
            if self._browser("Get Element Count", PENDING):
                raise OdooRpcError(pending_refusal(gesture, entries))
            shown = menu_companies(entries)
        finally:
            if opened:
                self._close_switcher()
        cookie = self._cookie_companies()
        if not cookie:
            logger.warn(f"{gesture}: the client holds no cids cookie, the companies are read in the switcher only "
                        "(their order is the switcher's, the current one put first)")
            return dict(shown, allowed=[shown["current"]] + [cid for cid in shown["allowed"]
                                                             if cid != shown["current"]])
        if sorted(cookie) != sorted(shown["allowed"]) or cookie[0] != shown["current"]:
            raise OdooRpcError(f"The switcher shows {shown['allowed']} with {shown['current']} current, the cids "
                               f"cookie {cookie}: nothing read")
        # The cookie gives the client's order, the current company first.
        return dict(shown, allowed=cookie)

    @keyword("Switch To Odoo Web Company")
    def switch_to_odoo_web_company(self, company: int) -> dict:
        """Make ``company`` the current company of the web client by its button in the switcher, and return the
        companies then applied (`Get Odoo Web Companies`).

        As Odoo does: with several companies allowed, it goes first and the
        others stay allowed; with one, it replaces it. The page reloads and
        shows the same action again (its list, when a form was shown).
        Writes nothing. Refused before any click: a company the switcher does
        not offer, the company already current, a form not saved (the reload
        would lose it), a selection pending on Odoo 19.

        Example:
        | ${screen}=    `Switch To Odoo Web Company`    2
        | Should Be Equal    ${screen}[allowed]    ${{[2]}}
        | `Switch To Odoo Web Company`    1
        """
        gesture = "Switch To Odoo Web Company"
        (target,) = company_ids([company])
        self._refuse_leaving_unsaved_form(gesture)
        before = self.get_odoo_web_companies()
        if target not in before["offered"]:
            raise OdooRpcError(f"{gesture} refused: the switcher offers {before['offered']}, not {target}")
        if before["current"] == target:
            raise OdooRpcError(f"{gesture} refused: company {target} is already current")
        self._open_switcher(gesture)
        self._reload_through(self._entry(target, ".log_into"))
        after = self.get_odoo_web_companies()
        if after["current"] != target:
            raise OdooRpcError(f"{gesture}: the client shows company {after['current']} current, not {target}")
        return after

    @keyword("Set Odoo Web Companies")
    def set_odoo_web_companies(self, *companies, confirm: bool = True, keep_open: bool = False) -> dict:
        """Allow exactly ``companies`` in the web client, the first one current, through the switcher; return the
        companies then applied.

        Each company to add or remove is ticked in the switcher (the page
        reloads at each tick on Odoo 16; Odoo 19 holds the ticks and applies
        them by its confirm button, one reload), then the first company is
        made current when it is not. Writes nothing. Companies already
        applied, the first one current, are left as they are: nothing is
        reloaded and the log says so. The order of the others has no meaning
        for Odoo and is not compared. Refused before any change: no company,
        a company named twice or not offered, a form not saved, a selection
        pending.

        With ``confirm=${FALSE}`` (Odoo 19 and later) the ticks are left
        pending, the switcher closed: nothing is applied, and the result
        names the ``pending`` companies beside those still applied; `Discard
        Odoo Web Company Selection` resets them. Refused on Odoo 16, which
        applies each tick at once, and when no box would change (the current
        company alone is never pending). ``keep_open=${TRUE}``, with
        ``confirm=${FALSE}`` only, leaves the switcher open on that pending
        selection, as a user who has not decided yet sees it; the reset
        closes it.

        Example on Odoo 19:
        | ${screen}=    `Set Odoo Web Companies`    1    2
        | Should Be Equal    ${screen}[allowed]    ${{[1, 2]}}
        | `Set Odoo Web Companies`    1
        | ${held}=    `Set Odoo Web Companies`    1    2    confirm=${FALSE}    keep_open=${TRUE}
        | Should Be Equal    ${held}[pending]    ${{[1, 2]}}
        | Run Keyword And Expect Error    GLOB:*holds a selection not confirmed*    `Get Odoo Web Companies`
        | `Discard Odoo Web Company Selection`

        Example on Odoo 16, where each tick applies at once:
        | ${screen}=    `Set Odoo Web Companies`    1    2
        | Should Be Equal    ${screen}[allowed]    ${{[1, 2]}}
        | `Set Odoo Web Companies`    1
        | Run Keyword And Expect Error    GLOB:*applies each tick at once*
        | ...    `Set Odoo Web Companies`    1    2    confirm=${FALSE}
        """
        gesture = "Set Odoo Web Companies"
        target = company_ids(companies)
        if keep_open and confirm:
            raise OdooRpcError(f"{gesture} refused: keep_open needs confirm=False, applying companies reloads the page "
                               "and closes the switcher")
        self._refuse_leaving_unsaved_form(gesture)
        before = self.get_odoo_web_companies()
        if not confirm:
            return self._leave_companies_pending(gesture, before, target, keep_open)
        if applies_companies(before, target):
            logger.info(f"{gesture}: companies {target} are already applied, nothing is changed nor reloaded")
            return before
        missing = [cid for cid in target if cid not in before["offered"]]
        if missing:
            raise OdooRpcError(f"{gesture} refused: the switcher offers {before['offered']}, not {missing}")
        if set(before["allowed"]) != set(target):
            # Add before removing, so that the client never holds no company.
            ticks = [cid for cid in target if cid not in before["allowed"]]
            ticks += [cid for cid in before["allowed"] if cid not in target]
            entries = self._open_switcher(gesture)
            if all(entry.get("immediate") for entry in entries):
                for cid in ticks:
                    self._open_switcher(gesture)
                    self._reload_through(self._entry(cid, TICK))
            else:
                for cid in ticks:
                    self._browser("Click", self._entry(cid, TICK))
                self._browser("Wait For Elements State", f"css={CONFIRM}", "visible")
                self._reload_through(f"css={CONFIRM}")
        if self.get_odoo_web_companies()["current"] != target[0]:
            self._open_switcher(gesture)
            self._reload_through(self._entry(target[0], ".log_into"))
        after = self.get_odoo_web_companies()
        if not applies_companies(after, target):
            raise OdooRpcError(f"{gesture}: the client applies {after['allowed']} with {after['current']} current, "
                               f"not {target}")
        return after

    def _leave_companies_pending(self, gesture: str, before: dict, target: list, keep_open: bool) -> dict:
        missing = [cid for cid in target if cid not in before["offered"]]
        if missing:
            raise OdooRpcError(f"{gesture} refused: the switcher offers {before['offered']}, not {missing}")
        ticks = [cid for cid in target if cid not in before["allowed"]]
        ticks += [cid for cid in before["allowed"] if cid not in target]
        if not ticks:
            raise OdooRpcError(f"{gesture} refused with confirm=False: companies {target} are already the allowed ones, "
                               "no tick can be left pending (the current company alone never is)")
        entries = self._open_switcher(gesture)
        if all(entry.get("immediate") for entry in entries):
            self._close_switcher()
            raise OdooRpcError(f"{gesture} refused with confirm=False: this switcher applies each tick at once "
                               "(Odoo 16), nothing can be left pending")
        for cid in ticks:
            self._browser("Click", self._entry(cid, TICK))
        self._browser("Wait For Elements State", f"css={CONFIRM}", "visible")
        pending = ticked_companies(self._browser("Evaluate JavaScript", None, _MENU_STATE))
        if not keep_open:
            self._close_switcher()
        return {"current": before["current"], "allowed": before["allowed"], "offered": before["offered"],
                "pending": pending}

    @keyword("Discard Odoo Web Company Selection")
    def discard_odoo_web_company_selection(self) -> dict:
        """Reset the selection the company switcher holds pending, by its reset button, and return the companies
        still applied with the ``discarded`` ones, empty when nothing was pending.

        Call it to clean up between two tests, whatever the previous one
        left: with nothing pending (Odoo 16 never holds a selection, a user
        of one company has none to make) it changes nothing and returns the
        same result. Nothing is reloaded nor written. The switcher is
        closed, even when it was left open. Refused when the screen is too
        narrow to show the switcher.

        Example on Odoo 19:
        | ${held}=    `Set Odoo Web Companies`    1    2    confirm=${FALSE}
        | Should Be Equal    ${held}[pending]    ${{[1, 2]}}
        | ${screen}=    `Discard Odoo Web Company Selection`
        | Should Be Equal    ${screen}[discarded]    ${{[1, 2]}}
        | Should Be Equal    ${screen}[allowed]    ${{[1]}}
        | ${screen}=    `Discard Odoo Web Company Selection`
        | Should Be Empty    ${screen}[discarded]

        Example on Odoo 16, where each tick applies at once:
        | ${screen}=    `Discard Odoo Web Company Selection`
        | Should Be Empty    ${screen}[discarded]
        | Should Be Equal    ${screen}[allowed]    ${{[1]}}
        """
        gesture = "Discard Odoo Web Company Selection"
        discarded = []
        if self._switcher_presence() not in ("absent", "disabled"):
            entries = self._open_switcher(gesture)
            if self._browser("Get Element Count", PENDING):
                discarded = ticked_companies(entries)
                self._browser("Click", f"css={RESET}")
                self._browser("Wait For Elements State", f"css={PENDING}", "detached")
            self._close_switcher()
        logger.info(f"{gesture}: companies {discarded} were ticked and not applied, they are reset" if discarded
                    else f"{gesture}: no selection was pending, nothing is changed")
        return dict(self.get_odoo_web_companies(), discarded=discarded)
