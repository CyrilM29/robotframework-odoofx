"""What the chatter of a form shows, and how its gestures are reached: pure logic, no Browser call.

Odoo 16 and Odoo 19 draw two different chatters: the OWL messaging of 16 (``.o_Chatter``) and the ``mail`` client
rewritten from 17 (``.o-mail-Chatter``). Each is a *family* here: its anchors (classes, ``data-*`` attributes and
technical names of the ``mail`` module, never a translated text) and the routes its gestures call, measured by the
plans ``specs/chatter_web_odoo16.md`` and ``_odoo19.md`` and read in the code of both clients. Which family a page
holds is told by the chatter it shows, never by a version number.

Odoo 16 writes the identity of the thread and of each message in the page (``data-thread-model``, ``data-thread-id``,
``data-message-id``). Odoo 19 writes none: the ids are read in the store of its web client
(``odoo.__WOWL_DEBUG__.root.env.services["mail.store"]``), an internal API, and the number of messages the store
holds is compared with the number the page shows at every read, so that a store that changed fails, never reads
another thread (decision of the owner, 2026-11-24).
"""

import json
from dataclasses import dataclass
from typing import Optional

from .rpc import OdooRpcError


@dataclass(frozen=True)
class ChatterFamily:
    name: str
    root: str
    message: str
    body: str
    tracking: str
    tracking_old: str
    tracking_new: str
    tracking_body: Optional[str]
    log_note_button: str
    active_class: str
    composer: str
    message_mode: str
    composer_input: str
    composer_send: str
    post_route: str
    schedule_button: str
    activity_dialog_model: str
    activity_schedule_button: str
    activity_assignee: str
    activity_refused_fields: tuple
    activity: str
    activity_summary: Optional[str]
    activity_box_folded: Optional[str]
    activity_mark_done: str
    mark_done_box: str
    mark_done_feedback: str
    mark_done_button: Optional[str]
    activity_done_route: str


# Plan specs/chatter_web_odoo16.md, annex; mail/static/src/components of Odoo 16.
MESSAGING = ChatterFamily(
    name="messaging",
    root=".o_FormRenderer_chatterContainer .o_Chatter",
    message=".o_ThreadView.o_Chatter_thread .o_Message.o_MessageList_message",
    body=".o_Message_prettyBody",
    tracking=".o_TrackingValue",
    tracking_old=".o_TrackingValue_oldValue",
    tracking_new=".o_TrackingValue_newValue",
    tracking_body=None,
    log_note_button="button.o_ChatterTopbar_buttonLogNote",
    active_class="o-active",
    composer=".o_Composer.o_Chatter_composer",
    message_mode=":is(.o_Composer.o-has-header, .o_Composer_followers, .o_ComposerSuggestedRecipientList)",
    composer_input="textarea.o_ComposerTextInput_textarea",
    composer_send="button.o_Composer_buttonSend",
    post_route="**/mail/message/post",
    schedule_button="button.o_ChatterTopbar_buttonScheduleActivity",
    activity_dialog_model="mail.activity",
    activity_schedule_button="action_close_dialog",
    activity_assignee="user_id",
    activity_refused_fields=(),
    activity=".o_ActivityBox .o_Activity",
    activity_summary=".o_Activity_summary",
    activity_box_folded='.o_ActivityBox a.o_ActivityBox_title[aria-expanded="false"]',
    activity_mark_done=".o_Activity_markDoneButton",
    mark_done_box=".o_ActivityMarkDonePopoverContent",
    mark_done_feedback="textarea.o_ActivityMarkDonePopoverContent_feedback",
    mark_done_button="button.o_ActivityMarkDonePopoverContent_doneButton",
    activity_done_route="**/web/dataset/call_kw/mail.activity/action_feedback",
)

# Plan specs/chatter_web_odoo19.md, annex; mail/static/src/core and chatter of Odoo 19.
MAIL = ChatterFamily(
    name="mail",
    root=".o-mail-Form-chatter .o-mail-Chatter",
    message=".o-mail-Thread .o-mail-Message",
    body=".o-mail-Message-textContent",
    tracking=".o-mail-Message-tracking",
    tracking_old=".o-mail-Message-trackingOld",
    tracking_new=".o-mail-Message-trackingNew",
    tracking_body=".o-mail-Message-body.o_track",
    log_note_button="button.o-mail-Chatter-logNote",
    active_class="active",
    composer=".o-mail-Chatter-top .o-mail-Composer",
    message_mode=".o-mail-Chatter-top .o-mail-RecipientsInput",
    composer_input="textarea.o-mail-Composer-input",
    composer_send="button.o-mail-Composer-send",
    post_route="**/mail/message/post",
    schedule_button="button.o-mail-Chatter-activity",
    activity_dialog_model="mail.activity.schedule",
    activity_schedule_button="action_schedule_activities",
    activity_assignee="activity_user_id",
    activity_refused_fields=(("plan_id", "applies a plan of activities"),
                             ("activity_role_id", "gives the activity to a role")),
    activity=".o-mail-ActivityList .o-mail-Activity",
    activity_summary=None,
    activity_box_folded=None,
    activity_mark_done=".o-mail-Activity-markDone",
    mark_done_box=".o_popover .o-mail-ActivityMarkAsDone",
    mark_done_feedback="textarea",
    mark_done_button=None,
    activity_done_route="**/web/dataset/call_kw/mail.activity/action_feedback",
)

FAMILIES = (MESSAGING, MAIL)
# Odoo 20 has no tracked value of its own any more: a change is a message of the type "tracking", whose body ends with
# one block "old → <b>new</b> <i>(field)</i>" per field, between line breaks (mail.mail_tracking_template). The same
# function reads it in the page and in the body the store holds.
TRACKED_IN_BODY = """(body) => {
    const block = body && body.lastElementChild;
    if (!block || block.tagName !== 'DIV') return [];
    const next = (node) => node.nextElementSibling;
    return Array.from(block.children).filter((node) => node.tagName === 'B' && next(node) && next(node).tagName === 'I')
        .map((node) => {
            let old = '';
            for (let before = node.previousSibling; before && !['BR', 'EM'].includes(before.nodeName);
                before = before.previousSibling) old = before.textContent + old;
            old = old.trim();
            return {old: old.endsWith('→') ? old.slice(0, -1).trim() : old, new: node.textContent.trim()};
        });
}"""
# The fields of the activity dialog a caller may fill: never the assignee, the plan or the records aimed at
# (decision of the owner, 2026-11-24: an activity for another user notifies him by mail).
ACTIVITY_DIALOG_FIELDS = frozenset({"summary", "date_deadline", "note"})
# The box of "Mark Done" on Odoo 19 gives its buttons neither name nor class of their own; the code of Odoo
# (mail/static/src/core/web/activity_markasdone_popover.xml) draws "Done & Schedule Next", then "Done" only when the
# type suggests it, then "Discard" as a link: Done is the second of exactly three (decision of the owner, 2026-11-24).
MARK_DONE_BUTTONS = 3
MARK_DONE_POSITION = 1


def family_probe() -> str:
    """A page function naming the family whose chatter the page shows: ``null`` when none, a list when several."""
    roots = json.dumps({family.name: family.root for family in FAMILIES})
    return (f"() => {{ const roots = {roots}; "
            "const shown = Object.keys(roots).filter((name) => document.querySelector(roots[name])); "
            "return shown.length === 1 ? shown[0] : (shown.length ? shown : null); }")


def family_named(name) -> ChatterFamily:
    for family in FAMILIES:
        if family.name == name:
            return family
    if isinstance(name, list):
        raise OdooRpcError(f"The page shows several chatters ({', '.join(name)}): nothing read")
    raise OdooRpcError("The form shows no chatter: the model has none, or the view hides it")


def page_reader(family: ChatterFamily) -> str:
    """A function of the chatter root returning what the page shows of its thread, in page order."""
    anchors = json.dumps({key: getattr(family, key) for key in (
        "message", "body", "tracking", "tracking_old", "tracking_new", "tracking_body")})
    identity = ("thread: (() => { const node = root.querySelector('.o_ThreadView.o_Chatter_thread'); "
                "return node ? {model: node.getAttribute('data-thread-model'), "
                "id: node.getAttribute('data-thread-id')} : null; })(), ") if family is MESSAGING else ""
    return (f"(root) => {{ const s = {anchors}; const text = (node) => node ? node.innerText.trim() : null; "
            f"const inBody = {TRACKED_IN_BODY}; "
            f"return {{{identity}messages: Array.from(root.querySelectorAll(s.message)).map((node) => ({{"
            "id: node.getAttribute('data-message-id'), classes: Array.from(node.classList), "
            "body: text(node.querySelector(s.body)), "
            "tracking: Array.from(node.querySelectorAll(s.tracking)).map((value) => ({"
            "old: text(value.querySelector(s.tracking_old)), new: text(value.querySelector(s.tracking_new))}))"
            ".concat(s.tracking_body ? inBody(node.querySelector(s.tracking_body)) : [])}))}; }")


def store_reader(model: str, record_id: int) -> str:
    """A page function returning what the store of the web client of Odoo 19 or 20 holds of the thread of ``model``
    ``record_id``: its messages (ascending ids, as the store keeps them) and its activities; ``null`` without store,
    thread model or thread (never a script that throws: polled, each throw opens an error box of Odoo). The
    thread is drawn from ``messages`` reversed (``orderedMessages`` of ``thread.js``)."""
    key = json.dumps({"model": model, "id": int(record_id)})
    return ("() => { const root = window.odoo && odoo.__WOWL_DEBUG__ && odoo.__WOWL_DEBUG__.root; "
            "const store = root && root.env.services['mail.store']; if (!store) return null; "
            # The store names its thread model Thread on Odoo 19, mail.thread on 20 (thread_model.js of both).
            "const threads = store.Thread || store['mail.thread']; if (!threads) return null; "
            f"const thread = threads.get({key}); if (!thread) return null; "
            "const ids = (records) => Array.from(records || []).map((record) => record.id); "
            f"const inBody = {TRACKED_IN_BODY}; const tracked = (message) => message.message_type !== 'tracking' "
            "? Array.from(message.trackingValues || []).length "
            ": inBody(new DOMParser().parseFromString(String(message.body || ''), 'text/html').body).length; "
            "return {model: thread.model, id: thread.id, loaded: !!thread.isLoaded, "
            "messages: Array.from(thread.messages).map((message) => ({id: message.id, "
            "message_type: message.message_type, discussion: !!message.isDiscussion, "
            "tracking: tracked(message)})), "
            "activities: Array.from(thread.activities || []).map((activity) => ({id: activity.id, "
            "summary: activity.summary || '', state: activity.state || null, "
            "user_id: activity.user_id ? activity.user_id.id : null})), ids: ids(thread.messages)}; }")


def thread_ready(family: ChatterFamily, model: str, record_id: int) -> str:
    """A page function true once the chatter shows the thread of ``model`` ``record_id`` loaded: its node with its
    identity and a first message (Odoo 16), or the store's thread loaded and drawn whole (Odoo 19)."""
    if family is MESSAGING:
        root = json.dumps(f"{family.root} .o_ThreadView.o_Chatter_thread")
        return (f"() => {{ const node = document.querySelector({root}); return !!node && "
                f"node.getAttribute('data-thread-model') === {json.dumps(model)} && "
                f"node.getAttribute('data-thread-id') === '{int(record_id)}' && "
                "node.querySelectorAll('.o_Message').length > 0; }")
    shown = json.dumps(f"{family.root} {family.message}")
    return (f"() => {{ const held = ({store_reader(model, record_id)})(); "
            "return !!held && held.loaded && held.messages.length > 0 && "
            "held.messages.every((message) => Number.isInteger(message.id) && message.id > 0) && "
            f"document.querySelectorAll({shown}).length === held.messages.length; }}")


def message_shown(family: ChatterFamily, model: str, record_id: int, message_id: int) -> str:
    """A page function true once the chatter shows ``message_id`` as its newest message, drawn whole."""
    if family is MESSAGING:
        first = json.dumps(f"{family.root} {family.message}")
        return (f"() => {{ const node = document.querySelector({first}); "
                f"return !!node && node.getAttribute('data-message-id') === '{int(message_id)}'; }}")
    ready = thread_ready(family, model, record_id)
    return (f"() => {{ const held = ({store_reader(model, record_id)})(); return ({ready})() && "
            f"held.messages[held.messages.length - 1].id === {int(message_id)}; }}")


def rows_with(family: ChatterFamily, summary: str, count: int) -> str:
    """A page function true once exactly ``count`` activities of the chatter show ``summary`` in their text."""
    rows = json.dumps(f"{family.root} {family.activity}")
    return (f"() => Array.from(document.querySelectorAll({rows})).filter((node) => "
            f"node.innerText.includes({json.dumps(str(summary), ensure_ascii=False)})).length === {int(count)}")


def rows_reader(family: ChatterFamily) -> str:
    """A page function returning the text of each activity the chatter shows, and its summary where the page
    gives it a node of its own (Odoo 16)."""
    rows = json.dumps(f"{family.root} {family.activity}")
    summary = json.dumps(family.activity_summary) if family.activity_summary else "null"
    return (f"() => Array.from(document.querySelectorAll({rows})).map((node) => {{ const s = {summary}; "
            "const own = s ? node.querySelector(s) : null; "
            "return {text: node.innerText, summary: own ? own.innerText.trim() : null}; })")


def shown_summary(text: Optional[str]) -> str:
    """A summary as Odoo 16 shows it, without the typographic quotes it is drawn between."""
    return (text or "").strip().strip("“”\"").strip()


def _record_id(value, what: str) -> int:
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        raise OdooRpcError(f"The chatter shows {what} {value!r}, expected a record id") from None
    if number <= 0:
        raise OdooRpcError(f"The chatter shows {what} {value!r}, expected a record id")
    return number


def _check_thread(shown_model, shown_id, model: str, record_id: int) -> None:
    if shown_model != model or _record_id(shown_id, "a thread of id") != record_id:
        raise OdooRpcError(f"The chatter shows the thread of {shown_model} {shown_id}, "
                           f"not the one of {model} {record_id}: nothing read")


def _shown(message: dict) -> dict:
    return {"body": message.get("body") or "",
            "tracking": [{"old": value.get("old"), "new": value.get("new")} for value in message.get("tracking") or []]}


def thread_messages(family: ChatterFamily, page: Optional[dict], store: Optional[dict], model: str,
                    record_id: int) -> list:
    """The messages the chatter shows, newest first, once the thread is proven to be the form's record.

    Each message carries ``id``, ``discussion`` (Odoo draws it as a discussion: not a note, a tracking or an
    activity done, the meaning of Odoo 16's class ``o-not-discussion``), ``notification`` (``message_type`` is
    ``notification``, or ``tracking`` on Odoo 20: a tracking, a creation, an activity done), ``body`` and ``tracking``
    (old and new values as shown)."""
    if not page:
        raise OdooRpcError("The chatter shows no thread yet: wait for the form to load its messages")
    shown = page.get("messages") or []
    if family is MESSAGING:
        thread = page.get("thread") or {}
        _check_thread(thread.get("model"), thread.get("id"), model, record_id)
        messages = [dict(_shown(message), id=_record_id(message.get("id"), "a message of id"),
                         discussion="o-not-discussion" not in (message.get("classes") or []),
                         notification="o-notification" in (message.get("classes") or []))
                    for message in shown]
    else:
        if not store:
            raise OdooRpcError(f"The store of the web client holds no thread of {model} {record_id}: "
                               "nothing read (the client changed, or the form is not loaded)")
        _check_thread(store.get("model"), store.get("id"), model, record_id)
        held = list(reversed(store.get("messages") or []))
        if len(held) != len(shown):
            raise OdooRpcError(f"The page shows {len(shown)} messages, the store of the web client holds "
                               f"{len(held)}: the thread is still being drawn, nothing read")
        messages = []
        for in_page, in_store in zip(shown, held):
            if len(in_page.get("tracking") or []) != in_store.get("tracking", 0):
                raise OdooRpcError(f"Message {in_store.get('id')} shows {len(in_page.get('tracking') or [])} "
                                   f"tracked values, the store holds {in_store.get('tracking')}: nothing read")
            kind = in_store.get("message_type")
            messages.append(dict(_shown(in_page), id=_record_id(in_store.get("id"), "a message of id"),
                                 discussion=bool(in_store.get("discussion"))
                                 or kind in ("user_notification", "auto_comment"),
                                 notification=kind in ("notification", "tracking")))
    seen = [message["id"] for message in messages]
    if len(set(seen)) != len(seen):
        raise OdooRpcError(f"The chatter shows a message twice ({seen}): the thread is still being drawn")
    return messages


def changes_not_read(store: Optional[dict]) -> list:
    """The ids of the messages of Odoo 20 that say a change without the block ``TRACKED_IN_BODY`` reads: the groups of a
    user, the stage of a task of the demo data. Their empty ``tracking`` does not mean that nothing changed."""
    return [message.get("id") for message in (store or {}).get("messages") or []
            if message.get("message_type") == "tracking" and not message.get("tracking")]


def result_of(response, what: str):
    """The ``result`` of a JSON-RPC answer the client received, Odoo's message when it refused."""
    body = response.get("body") if isinstance(response, dict) else None
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = None
    if not isinstance(body, dict):
        raise OdooRpcError(f"Odoo answered {what} with no JSON body")
    error = body.get("error")
    if error:
        detail = error.get("data", {}).get("message") or error.get("message") if isinstance(error, dict) else error
        raise OdooRpcError(f"Odoo refused {what}: {detail}")
    if "result" not in body:
        raise OdooRpcError(f"Odoo answered {what} without a result")
    return body["result"]


def posted_message_id(response) -> int:
    """The id of the message a post created: ``id`` of the message Odoo 16 returns, ``message_id`` on Odoo 19."""
    result = result_of(response, "the note")
    if isinstance(result, dict):
        for key in ("message_id", "id"):
            if key in result:
                return _record_id(result[key], "a posted message of id")
    raise OdooRpcError(f"Odoo answered the note without a message id: {str(result)[:200]!r}")


def feedback_activity_id(response) -> int:
    """The id of the activity the client marked done, read in the request it sent (``action_feedback`` of it)."""
    request = response.get("request") if isinstance(response, dict) else None
    data = request.get("postData") if isinstance(request, dict) else None
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = None
    try:
        ids = data["params"]["args"][0]
        (activity_id,) = ids
    except (KeyError, IndexError, TypeError, ValueError):
        raise OdooRpcError("The client marked an activity done without naming exactly one") from None
    return _record_id(activity_id, "an activity of id")


def rows_matching(texts: list, summary: str) -> list:
    """The indexes of the activities whose text, as shown, contains ``summary``."""
    if not str(summary).strip():
        raise OdooRpcError("Expected a text the summary of the activity contains, such as the marker of the run")
    return [index for index, text in enumerate(texts) if str(summary) in (text or "")]


def store_activities(store: Optional[dict], shown: int, model: str, record_id: int) -> list:
    """The open activities Odoo 19's store holds for the thread, once their number is the one the page shows."""
    if not store:
        raise OdooRpcError(f"The store of the web client holds no thread of {model} {record_id}: nothing read")
    _check_thread(store.get("model"), store.get("id"), model, record_id)
    held = [activity for activity in store.get("activities") or [] if activity.get("state") != "done"]
    if len(held) != shown:
        raise OdooRpcError(f"The page shows {shown} activities, the store of the web client holds {len(held)}: "
                           "nothing read")
    return [{"id": _record_id(activity.get("id"), "an activity of id"), "summary": activity.get("summary") or ""}
            for activity in held]


def scheduled_activity(created: list, model: str, record_id: int, summary: str, uid: int) -> int:
    """The id of the one activity the dialog created, on ``model`` ``record_id`` with ``summary`` for ``uid``; a
    plan of activities, a batch of records or another assignee fails, naming what was created."""
    if len(created) != 1:
        made = [(a.get("res_model"), a.get("res_id"), a.get("summary")) for a in created]
        raise OdooRpcError(f"The dialog created {len(created)} activities, expected one on {model} {record_id}: "
                           f"{made} (a plan of activities or several records?)")
    (activity,) = created
    user = activity.get("user_id")
    user_id = user[0] if isinstance(user, (list, tuple)) else user
    if (activity.get("res_model"), activity.get("res_id"), activity.get("summary"), user_id) != (
            model, record_id, summary, uid):
        raise OdooRpcError(f"The dialog created activity {activity.get('id')} on {activity.get('res_model')} "
                           f"{activity.get('res_id')} with {activity.get('summary')!r} for user {user}, expected "
                           f"{model} {record_id} with {summary!r} for user {uid}")
    return activity["id"]
