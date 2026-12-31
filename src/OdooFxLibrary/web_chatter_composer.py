"""Keywords for the composer of a form's chatter in its note mode: open it, read it, close it, writing nothing.

The composer is opened by the Log note button of the chatter, a toggle on Odoo 16 and Odoo 19 (a second click
closes it), and its note mode is proven before anything is typed: the button active and no recipient line of the
message mode, which notifies the followers. `Post Odoo Web Chatter Note` opens it the same way.
"""

from robot.api.deco import keyword

from . import web_chatter_dom as wd
from .rpc import OdooRpcError


class OdooWebChatterComposerKeywords:
    """The note composer of a chatter in the web channel of `OdooFxLibrary`, mixed into it."""

    def _note_button(self, family: wd.ChatterFamily, gesture: str) -> str:
        button = f"css={family.root} {family.log_note_button}"
        if self._browser("Get Element Count", button) != 1:
            raise OdooRpcError(f"{gesture} refused: the chatter shows no single Log note button")
        return button

    def _note_button_active(self, family: wd.ChatterFamily, button: str) -> bool:
        return family.active_class in (self._optional_attribute(button, "class") or "").split()

    def _composer_field(self, family: wd.ChatterFamily) -> str:
        return f"css={family.root} {family.composer} {family.composer_input}"

    def _open_note_composer(self, family: wd.ChatterFamily, gesture: str) -> str:
        """Open the composer in its note mode, proven before any typing, and return its text field."""
        button = self._note_button(family, gesture)
        if not self._note_button_active(family, button):
            self._browser("Click", button)
        field = self._composer_field(family)
        self._browser("Wait For Elements State", field, "visible")
        if (not self._note_button_active(family, button)
                or self._browser("Get Element Count", f"{family.root} {family.message_mode}")):
            raise OdooRpcError(f"{gesture} refused before any typing: the composer is not in its note mode")
        return field

    def _composer_shown(self, family: wd.ChatterFamily) -> bool:
        field = self._composer_field(family)
        return bool(self._browser("Get Element Count", f"{field} >> visible=true"))

    @keyword("Open Odoo Web Chatter Note Composer")
    def open_odoo_web_chatter_note_composer(self) -> dict:
        """Open the composer of the chatter in its note mode, and say whether its send button is enabled.

        Writes nothing: the note is written by `Post Odoo Web Chatter Note`,
        the composer closed by `Close Odoo Web Chatter Note Composer`. The
        Log note button is clicked only when not active (a second click
        would close the composer), and the note mode is proven: the button
        active and no recipient line of the message mode. Returns
        ``send_enabled``: ``False`` while the composer is empty, as Odoo
        draws it. Refused on a new record, a form not saved and with a
        dialog open, as `Post Odoo Web Chatter Note` is.

        Example:
        | ${composer}=    `Open Odoo Web Chatter Note Composer`
        | Should Not Be True    ${composer}[send_enabled]
        | `Close Odoo Web Chatter Note Composer`
        """
        gesture = "Open Odoo Web Chatter Note Composer"
        family, _, _ = self._chatter(gesture)
        self._refuse_unsaved(gesture)
        self._open_note_composer(family, gesture)
        send = f"css={family.root} {family.composer} {family.composer_send}"
        if self._browser("Get Element Count", send) != 1:
            raise OdooRpcError(f"{gesture}: the composer shows no single send button")
        return {"send_enabled": self._optional_attribute(send, "disabled") is None}

    @keyword("Close Odoo Web Chatter Note Composer")
    def close_odoo_web_chatter_note_composer(self) -> None:
        """Close the note composer of the chatter by its Log note button, without posting; waits until it is gone.

        Writes nothing: a text typed and not posted is not sent. Refused when
        the composer is not open in its note mode (in the message mode, the
        button would switch it to the note mode instead of closing it).

        Example:
        | `Open Odoo Web Chatter Note Composer`
        | `Close Odoo Web Chatter Note Composer`
        | ${open}=    `Odoo Web Chatter Composer Is Open`
        | Should Not Be True    ${open}
        """
        gesture = "Close Odoo Web Chatter Note Composer"
        family, _, _ = self._chatter(gesture)
        button = self._note_button(family, gesture)
        if not self._composer_shown(family) or not self._note_button_active(family, button):
            raise OdooRpcError(f"{gesture} refused: the composer is not open in its note mode")
        if self._browser("Get Element Count", f"{family.root} {family.message_mode}"):
            raise OdooRpcError(f"{gesture} refused: the composer is in its message mode")
        self._browser("Click", button)
        self._browser("Wait For Elements State", self._composer_field(family), "hidden")

    @keyword("Odoo Web Chatter Composer Is Open")
    def odoo_web_chatter_composer_is_open(self) -> bool:
        """Whether the chatter of the form shows its composer open (in either mode), without a gesture.

        Example:
        | `Open Odoo Web Chatter Note Composer`
        | ${open}=    `Odoo Web Chatter Composer Is Open`
        | Should Be True    ${open}
        | `Close Odoo Web Chatter Note Composer`
        """
        family, _, _ = self._chatter("Odoo Web Chatter Composer Is Open")
        return self._composer_shown(family)
