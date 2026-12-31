"""Keywords for the chatter of a form in the web channel: read its thread and its activities, log an internal note,
schedule an activity for oneself and mark it done. Never a message sent to the followers, never an attachment.

The chatter is reached through the family of the page (`web_chatter_dom`): Odoo 16 and Odoo 19 draw two different
ones, and only what the page shows decides. A gesture that writes needs a web session opened with ``allow_write``
and is journaled like the other screen writes (`Get Odoo Write Journal`), its outcome read in the answer Odoo gave
to the request the click sent.
"""

from typing import Optional

from robot.api import logger
from robot.api.deco import keyword

from . import web_chatter_dom as wd
from . import web_client as wc
from .rpc import OdooRpcError, compact

_ROOTS = ", ".join(family.root for family in wd.FAMILIES)
_CHATTER_WAIT = "10s"


class OdooWebChatterKeywords:
    """The chatter of a form in the web channel of `OdooFxLibrary`, mixed into it."""

    def _chatter(self, gesture: str) -> tuple:
        record_id = self._require_form()
        if record_id is None:
            raise OdooRpcError(f"{gesture} refused: the form shows a new record, whose chatter has no thread yet; "
                               "save it first")
        try:
            self._browser("Wait For Elements State", f"css={_ROOTS} >> nth=0", "attached", _CHATTER_WAIT)
        except Exception:
            raise OdooRpcError(f"{gesture} refused: the form shows no chatter (the model has none, or the view "
                               "hides it)") from None
        family = wd.family_named(self._browser("Evaluate JavaScript", None, wd.family_probe()))
        return family, self.get_odoo_web_view()["model"], record_id

    def _wait_page(self, predicate: str, what: str) -> None:
        try:
            self._browser("Wait For Function", predicate)
        except Exception as exc:
            raise OdooRpcError(f"{what}: {compact(exc)}") from None

    def _thread(self, family: wd.ChatterFamily, model: str, record_id: int, gesture: str) -> list:
        try:
            self._browser("Wait For Function", wd.thread_ready(family, model, record_id))
        except Exception:
            pass  # read anyway: the read names what the page shows instead
        page = self._browser("Evaluate JavaScript", f"css={family.root}", wd.page_reader(family))
        store = None
        if family is wd.MAIL:
            store = self._browser("Evaluate JavaScript", None, wd.store_reader(model, record_id))
        try:
            messages = wd.thread_messages(family, page, store, model, record_id)
        except OdooRpcError as exc:
            raise OdooRpcError(f"{gesture}: {exc}") from None
        unread = wd.changes_not_read(store)
        if unread:
            logger.warn(f"{gesture}: messages {unread} of {model} {record_id} say a change in a form this keyword does "
                        "not read: their tracking is empty, the change is in their body")
        return messages

    def _refuse_unsaved(self, gesture: str) -> None:
        # Odoo saves a form holding changes before a chatter gesture: the test would write what it left typed.
        if self._form_is_unsaved():
            raise OdooRpcError(f"{gesture} refused before any click: the form is not saved, and Odoo would save "
                               "it first; call Save Odoo Web Record or Discard Odoo Web Changes first")
        if self.odoo_web_dialog_is_open():
            raise OdooRpcError(f"{gesture} refused before any click: a dialog is open")

    @keyword("Get Odoo Web Chatter Messages")
    def get_odoo_web_chatter_messages(self) -> list:
        """The messages the chatter of the form shows, newest first, as the page draws them; writes nothing.

        The thread is first proven to be the one of the record shown (its
        model and id). Each message is a dictionary: ``id`` (the
        ``mail.message``), ``discussion`` (Odoo draws it as a discussion,
        not as a note, a tracking or an activity done), ``notification``
        (written by Odoo itself: a creation, a tracked change, an activity
        done), ``body`` (the text shown, translated: read it, never assert a
        label) and ``tracking`` (each tracked value with its ``old`` and
        ``new`` value as shown, the word Odoo shows for an empty one
        included). Odoo 20 writes the tracked values in the body of the
        message: they are read there, in the same form; a change written
        otherwise (the groups of a user) leaves ``tracking`` empty, and a
        warning names its message, whose ``body`` says it. Odoo 16 writes the
        ids in the page; Odoo 19 and 20 do not, and they are read in the
        store of the web client, the numbers of messages and of tracked
        values it holds compared with the numbers shown (any difference
        fails, nothing read). Only the first page of the thread is shown: 30
        messages on Odoo 19 (``FETCH_LIMIT`` of its client).

        Example:
        | ${note}=    `Post Odoo Web Chatter Note`    ${marker} note interne
        | ${shown}=    `Get Odoo Web Chatter Messages`
        | Should Be Equal    ${shown}[0][id]    ${note}
        | Should Contain    ${shown}[0][body]    ${marker} note interne
        | Should Not Be True    ${shown}[0][discussion]
        """
        family, model, record_id = self._chatter("Get Odoo Web Chatter Messages")
        return self._thread(family, model, record_id, "Get Odoo Web Chatter Messages")

    @keyword("Post Odoo Web Chatter Note")
    def post_odoo_web_chatter_note(self, text: str) -> int:
        """Log ``text`` as an internal note in the chatter of the form shown, and return the id of the message.

        The composer is opened in its note mode by the Log note button (a
        toggle: clicked only when not active), and the mode is proven before
        any typing: the button active and no recipient line of the message
        mode; never the message mode, which notifies the followers. Needs a
        web session opened with ``allow_write``; journaled as a ``call`` of
        ``message_post`` on the record: ``done`` once Odoo answered the post
        with its message and the chatter shows it first, ``failed`` with
        Odoo's message, ``unknown`` without an answer. Refused before any
        click: a new record, a form not saved (Odoo would save it first), a
        dialog open, an empty text.

        Example:
        | ${note}=    `Post Odoo Web Chatter Note`    ${marker} note interne
        | ${shown}=    `Get Odoo Web Chatter Messages`
        | Should Be Equal    ${shown}[0][id]    ${note}
        | Run Keyword And Expect Error    GLOB:*refused: the note is empty*
        | ...    `Post Odoo Web Chatter Note`    ${SPACE}
        """
        gesture = "Post Odoo Web Chatter Note"
        family, model, record_id = self._chatter(gesture)
        if not str(text).strip():
            raise OdooRpcError(f"{gesture} refused: the note is empty")
        self._refuse_unsaved(gesture)
        if not self._web_writes:
            raise OdooRpcError(f"Writes are off: {gesture} refused, log in to the web client with allow_write=${{TRUE}}")
        field = self._open_note_composer(family, gesture)
        self._browser("Fill Text", field, str(text))
        send = f"css={family.root} {family.composer} {family.composer_send}"
        self._browser("Wait For Elements State", send, "enabled")
        entry = self._journal_web_write(gesture, "call", "message_post", model, record_id, set())
        try:
            promise = self._browser("Promise To", "Wait For Response", family.post_route)
            self._browser("Click", send)
            response = self._browser("Wait For", promise)
        except Exception as exc:
            self._settle(entry, "unknown", f"{type(exc).__name__}: {compact(exc)}")
            raise
        try:
            message_id = wd.posted_message_id(response)
        except OdooRpcError as exc:
            self._settle(entry, "failed", str(exc))
            raise
        try:
            self._wait_page(wd.message_shown(family, model, record_id, message_id),
                            f"Odoo posted message {message_id}, but the chatter does not show it first")
        except OdooRpcError as exc:
            self._settle(entry, "unknown", str(exc))
            raise
        self._settle(entry, "done")
        return message_id

    @keyword("Open Odoo Web Chatter Activity Dialog")
    def open_odoo_web_chatter_activity_dialog(self) -> dict:
        """Open the dialog that schedules an activity on the record of the form, by the chatter's button.

        Writes nothing: the dialog is filled by `Schedule Odoo Web Chatter
        Activity`, or closed by `Close Odoo Web Dialog`. Its model is the one
        the chatter of the page opens (``mail.activity`` for the chatter of
        Odoo 16, the wizard ``mail.activity.schedule`` for the one of Odoo
        19: known from the family of the chatter, not read in the dialog),
        declared so that `Get Odoo Web Dialog Field Value` reads it; `Fill Odoo Web Dialog Field` fills
        only its ``summary``, ``date_deadline`` and ``note`` (never the
        assignee, the plan or the records aimed at), and `Click Odoo Web
        Dialog Button` refuses it. Returns ``model`` and ``assignee``, the
        user the dialog proposes (as shown). Refused before any click as
        `Post Odoo Web Chatter Note` is.

        Example:
        | ${dialog}=    `Open Odoo Web Chatter Activity Dialog`
        | Should Be Equal    ${dialog}[assignee]    Mitchell Admin
        | `Close Odoo Web Dialog`
        """
        gesture = "Open Odoo Web Chatter Activity Dialog"
        family, model, record_id = self._chatter(gesture)
        self._refuse_unsaved(gesture)
        button = f"css={family.root} {family.schedule_button}"
        if self._browser("Get Element Count", button) != 1:
            raise OdooRpcError(f"{gesture} refused: the chatter shows no single button to schedule an activity")
        self._browser("Click", button)
        self._browser("Wait For Elements State", f"css={wc.DIALOG_FORM}", "visible")
        self._dialog_model, self._dialog_filled = family.activity_dialog_model, set()
        self._chatter_dialog = (family, model, record_id)
        return {"model": family.activity_dialog_model,
                "assignee": self.get_odoo_web_dialog_field_value(family.activity_assignee)}

    def _session_user(self) -> tuple:
        uid = self.get_odoo_web_session_info()["uid"]
        users = self._call_web_session("res.users", "search_read", [], {
            "domain": [["id", "=", uid]], "fields": ["name"]})
        if len(users) != 1:
            raise OdooRpcError(f"The user {uid} of the web session cannot be read")
        return uid, users[0]["name"]

    @keyword("Schedule Odoo Web Chatter Activity")
    def schedule_odoo_web_chatter_activity(self, summary: str, date_deadline: Optional[str] = None) -> dict:
        """Schedule an activity for the user of the web session on the record of the form, through the chatter.

        Opens the dialog when `Open Odoo Web Chatter Activity Dialog` did not,
        enters ``summary`` (it replaces the one Odoo 19 proposes) and, when
        given, ``date_deadline`` (ISO, ``2026-12-01``); the type is the one
        Odoo proposes (To Do on a demo database). The assignee is never
        entered: the dialog must propose the user of the session, or nothing
        is scheduled, since an activity for another user notifies him by
        mail. Needs a web session opened with ``allow_write``; journaled as a
        ``call`` of the dialog's button (``action_close_dialog`` on Odoo 16,
        ``action_schedule_activities`` on Odoo 19), settled as `Click Odoo
        Web Dialog Button` settles it, then the chatter must show one
        activity with ``summary``. A plan of activities (Odoo 19) or a role
        (Odoo 20) shown in the dialog is refused before the click, since
        either gives the activity to others; after it, exactly one
        activity must have been created, on the record, with ``summary``,
        for the user of the session (read through the web session): a plan
        or a batch of records fails there. Returns ``activity_id`` and
        ``summary``.

        Example:
        | ${scheduled}=    `Schedule Odoo Web Chatter Activity`    ${marker} activite    date_deadline=2026-12-01
        | Should Be Equal    ${scheduled}[summary]    ${marker} activite
        """
        gesture = "Schedule Odoo Web Chatter Activity"
        if not str(summary).strip():
            raise OdooRpcError(f"{gesture} refused: the summary is empty")
        if not self._chatter_dialog or not self.odoo_web_dialog_is_open():
            self.open_odoo_web_chatter_activity_dialog()
        family, model, record_id = self._chatter_dialog
        before = self._shown_rows(family, model, record_id)
        if wd.rows_matching([row["text"] for row in before], summary):
            raise OdooRpcError(f"{gesture} refused: the chatter already shows an activity with {summary!r}")
        self.fill_odoo_web_dialog_field("summary", str(summary))
        if date_deadline:
            self.fill_odoo_web_dialog_field("date_deadline", str(date_deadline))
        uid, name = self._session_user()
        shown = self.get_odoo_web_dialog_field_value(family.activity_assignee)
        if (shown or "").strip() != (name or "").strip():
            raise OdooRpcError(f"{gesture} refused before any click: the dialog assigns the activity to "
                               f"{shown!r}, not to the user of the session ({name!r})")
        for field, does in family.activity_refused_fields:
            if self._browser("Get Element Count", wc.dialog_field_widget(field)) == 1 and (
                    self.get_odoo_web_dialog_field_value(field) or "").strip():
                raise OdooRpcError(f"{gesture} refused before any click: the dialog {does}")
        last = self._last_activity_id()
        self._pressing_chatter_dialog = True
        try:
            self.click_odoo_web_dialog_button(family.activity_schedule_button)
        finally:
            self._pressing_chatter_dialog = False
        self._wait_page(wd.rows_with(family, summary, 1),
                        f"Odoo scheduled the activity, but the chatter shows none with {summary!r}")
        created = self._call_web_session("mail.activity", "search_read", [], {
            "domain": [["id", ">", last]], "fields": ["res_model", "res_id", "summary", "user_id"],
            "context": {"active_test": False}})
        return {"activity_id": wd.scheduled_activity(created, model, record_id, str(summary), uid),
                "summary": str(summary)}

    def _last_activity_id(self) -> int:
        """The highest id of ``mail.activity`` the session reads, archived ones included (Odoo 19), 0 when none.

        Odoo applies the limit before it drops the activities whose record is gone: an empty read is widened."""
        for limit in (1, 100, None):
            last = self._call_web_session("mail.activity", "search_read", [], {
                "domain": [], "fields": ["id"], "order": "id desc", "limit": limit,
                "context": {"active_test": False}})
            if last:
                return last[0]["id"]
        return 0

    def _shown_rows(self, family: wd.ChatterFamily, model: str, record_id: int) -> list:
        try:
            # The activities come with the thread: an empty list read before it loaded would pass for none.
            self._browser("Wait For Function", wd.thread_ready(family, model, record_id))
        except Exception as exc:
            raise OdooRpcError(f"The chatter of {model} {record_id} did not finish loading: nothing read "
                               f"({compact(exc)})") from None
        if family.activity_box_folded and self._browser("Get Element Count",
                                                        f"{family.root} {family.activity_box_folded}"):
            # Unfolding the box of activities is a display state of the page, not a write.
            self._browser("Click", f"css={family.root} {family.activity_box_folded}")
            self._browser("Wait For Elements State", f"css={family.root} {family.activity} >> nth=0", "visible")
        return self._browser("Evaluate JavaScript", None, wd.rows_reader(family))

    @keyword("Get Odoo Web Chatter Activities")
    def get_odoo_web_chatter_activities(self) -> list:
        """The open activities the chatter of the form shows, as dictionaries of ``id`` and ``summary``.

        Writes nothing. Odoo 16 gives the page no id of an activity:
        ``id`` is ``None`` there, and ``summary`` is the text shown.
        Odoo 19 gives none either: ``id`` and ``summary`` are read in the
        store of its web client, whose number of open activities must be
        the number the page shows, or nothing is read. An empty list when
        the record has no open activity.

        Example:
        | `Schedule Odoo Web Chatter Activity`    ${marker} activite    date_deadline=2026-12-01
        | ${shown}=    `Get Odoo Web Chatter Activities`
        | Should Be Equal    ${shown}[0][summary]    ${marker} activite
        | `Mark Odoo Web Chatter Activity Done`    ${marker} activite    feedback=${marker} fait
        | ${shown}=    `Get Odoo Web Chatter Activities`
        | Should Be Empty    ${shown}
        """
        family, model, record_id = self._chatter("Get Odoo Web Chatter Activities")
        rows = self._shown_rows(family, model, record_id)
        if family is wd.MESSAGING:
            return [{"id": None, "summary": wd.shown_summary(row["summary"])} for row in rows]
        store = self._browser("Evaluate JavaScript", None, wd.store_reader(model, record_id))
        return wd.store_activities(store, len(rows), model, record_id)

    def _mark_done_button(self, family: wd.ChatterFamily) -> str:
        if family.mark_done_button:
            button = f"{family.mark_done_box} {family.mark_done_button}"
            if self._browser("Get Element Count", button) != 1:
                raise OdooRpcError("The box of Mark Done shows no single Done button: nothing clicked")
            return f"css={button}"
        buttons = f"{family.mark_done_box} button"
        shown = self._browser("Get Element Count", buttons)
        last = (self._optional_attribute(f"css={buttons} >> nth=-1", "class") or "").split() if shown else []
        if shown != wd.MARK_DONE_BUTTONS or "btn-link" not in last:
            raise OdooRpcError(f"The box of Mark Done shows {shown} buttons, the code of Odoo gives three with "
                               "Discard last when the type suggests Done: nothing clicked")
        return f"css={buttons} >> nth={wd.MARK_DONE_POSITION}"

    @keyword("Mark Odoo Web Chatter Activity Done")
    def mark_odoo_web_chatter_activity_done(self, summary: str, feedback: str = "") -> dict:
        """Mark done the activity of the chatter whose text shows ``summary``, with ``feedback`` as its comment.

        Exactly one activity of the chatter must show ``summary`` (use the
        marker of the run), or nothing is clicked. Its Mark Done box is
        opened, ``feedback`` typed, and Done pressed: by its class on Odoo 16;
        on Odoo 19, where it has neither name nor class of its own, at the
        place the code of Odoo gives it, the box showing exactly its three
        buttons. Never Done & Schedule Next. Needs a web session opened with
        ``allow_write``; journaled as a ``call`` of ``action_feedback`` on
        ``mail.activity``, its id read in the request the click sent:
        ``done`` once Odoo answered with the message it posted and the
        chatter no longer shows the activity. Odoo 16 then deletes the
        activity, Odoo 19 archives it. Returns ``activity_id`` and
        ``message_id``.

        Example:
        | ${scheduled}=    `Schedule Odoo Web Chatter Activity`    ${marker} activite    date_deadline=2026-12-01
        | ${done}=    `Mark Odoo Web Chatter Activity Done`    ${marker} activite    feedback=${marker} fait
        | Should Be Equal    ${done}[activity_id]    ${scheduled}[activity_id]
        """
        gesture = "Mark Odoo Web Chatter Activity Done"
        family, model, record_id = self._chatter(gesture)
        self._refuse_unsaved(gesture)
        if not self._web_writes:
            raise OdooRpcError(f"Writes are off: {gesture} refused, log in to the web client with allow_write=${{TRUE}}")
        rows = self._shown_rows(family, model, record_id)
        matches = wd.rows_matching([row["text"] for row in rows], summary)
        if len(matches) != 1:
            raise OdooRpcError(f"{gesture} refused: {len(matches)} activities of the chatter show {summary!r}, "
                               "expected one")
        row = f"css={family.root} {family.activity} >> nth={matches[0]}"
        self._browser("Click", f"{row} >> css={family.activity_mark_done}")
        self._browser("Wait For Elements State", f"css={family.mark_done_box}", "visible")
        if feedback:
            self._browser("Fill Text", f"css={family.mark_done_box} {family.mark_done_feedback}", str(feedback))
        done = self._mark_done_button(family)
        entry = self._journal_web_write(gesture, "call", "action_feedback", "mail.activity", None, set())
        try:
            promise = self._browser("Promise To", "Wait For Response", family.activity_done_route)
            self._browser("Click", done)
            response = self._browser("Wait For", promise)
        except Exception as exc:
            self._settle(entry, "unknown", f"{type(exc).__name__}: {compact(exc)}")
            raise
        try:
            entry["ids"] = [wd.feedback_activity_id(response)]
            message_id = wd.result_of(response, "the activity done")
        except OdooRpcError as exc:
            self._settle(entry, "failed", str(exc))
            raise
        try:
            self._wait_page(wd.rows_with(family, summary, 0),
                            f"Odoo marked activity {entry['ids'][0]} done, but the chatter still shows it")
        except OdooRpcError as exc:
            self._settle(entry, "unknown", str(exc))
            raise
        self._settle(entry, "done")
        return {"activity_id": entry["ids"][0], "message_id": message_id}
