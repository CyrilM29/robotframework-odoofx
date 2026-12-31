"""Keyword that reads the old and new values a message of the chatter tracks, over RPC.

Where Odoo keeps them changed with Odoo 20 (measured on the labs, 2026-12-28):

- up to Odoo 19, one ``mail.tracking.value`` per field, typed, for administrators only;
- from Odoo 20, no such model any more: a message of the type ``tracking`` whose body ends with one block
  ``old → <b>new</b> <i>(label)</i>`` per field, between line breaks (``mail.mail_tracking_template``), written
  in the language of whoever made the change, ``None`` for an empty value.

The field is therefore found back by its label on Odoo 20, in the languages of
the database, and anything that does not name exactly one field fails.
"""

from html.parser import HTMLParser
from typing import Optional

from robot.api.deco import keyword

from .rpc import OdooRpcError, compact

TRACKING_MODEL = "mail.tracking.value"
TRACKING_TYPE = "tracking"
ARROW = "→"
WRITTEN_EMPTY = "None"
VOID_ELEMENTS = frozenset({"br", "hr", "img", "input", "wbr"})
# The column of mail.tracking.value that holds a value, by type of field: the name of a value (a selection, a
# relation) is kept as a text.
COLUMN_OF_TYPE = {"boolean": "integer", "date": "datetime", "datetime": "datetime", "float": "float",
                  "integer": "integer", "monetary": "float", "text": "text"}
TEXT_COLUMN = "char"


class _TopElements(HTMLParser):
    """The top elements of a body, each with its direct content: ``[tag, [(child tag or "", text), ...]]``."""

    def __init__(self, body: str) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list = []
        self._depth = 0
        self.feed(body)
        self.close()

    def handle_starttag(self, tag, attrs):
        if self._depth == 0:
            self.elements.append([tag, []])
        elif self._depth == 1:
            self.elements[-1][1].append([tag, ""])
        self._depth += tag not in VOID_ELEMENTS

    def handle_endtag(self, tag):
        if tag not in VOID_ELEMENTS:
            self._depth = max(0, self._depth - 1)

    def handle_data(self, data):
        if self._depth == 0:
            return
        children = self.elements[-1][1]
        if self._depth == 1 and (not children or children[-1][0]):
            children.append(["", ""])
        children[-1][1] += data


def _value_of_line(line: list) -> Optional[tuple]:
    parts = [(tag, text.strip()) for tag, text in line if tag or text.strip()]
    if parts and parts[0][0] == "em":  # the company of a field that has one value per company
        parts = parts[1:]
    if [tag for tag, _text in parts] != ["", "b", "i"]:
        return None
    old, new, label = (text for _tag, text in parts)
    if not old.endswith(ARROW) or label[:1] != "(" or label[-1:] != ")":
        return None
    return label[1:-1], old[:-1].strip(), new


def values_written_in(body: str) -> list:
    """``(label, old, new)`` for each field the body of an Odoo 20 message tracks, in the order shown.

    Empty unless the body ends with the block Odoo writes, every line of it understood."""
    elements = _TopElements(body or "").elements
    if not elements or elements[-1][0] != "div":
        return []
    lines: list = [[]]
    for tag, text in elements[-1][1]:
        if tag == "br":
            lines.append([])
        else:
            lines[-1].append((tag, text))
    values = [_value_of_line(line) for line in lines]
    return [] if None in values else values


def _names_labelled(label: str, definitions: dict) -> tuple:
    names = [name for name, definition in sorted(definitions.items()) if definition.get("string") == label]
    # Odoo also tracks fields its models do not declare as tracked (date_finished of mrp.production on Odoo 20).
    return tuple([name for name in names if definitions[name].get("tracking")] or names)


def fields_named(labels: list, definitions_by_language: list) -> Optional[list]:
    """The technical names of the fields ``labels`` name, the tracked ones first, ``None`` unless there is only one
    reading.

    A message is written in one language: a language counts when it names every label."""
    readings = set()
    for definitions in definitions_by_language:
        named = tuple(_names_labelled(label, definitions) for label in labels)
        if all(named):
            readings.add(named)
    if len(readings) != 1:
        return None
    reading = readings.pop()
    return [names[0] for names in reading] if all(len(names) == 1 for names in reading) else None


def stored_value(row: dict, side: str, kind: str):
    """The ``side`` (``old`` or ``new``) of a ``mail.tracking.value`` as a read of a field of the type ``kind`` gives
    it, an empty one ``False``."""
    column = COLUMN_OF_TYPE.get(kind, TEXT_COLUMN)
    if kind == "monetary" and f"{side}_value_monetary" in row:
        column = "monetary"
    value = row.get(f"{side}_value_{column}")
    if kind == "boolean":
        return bool(value)
    if column in ("integer", "float", "monetary"):
        return value
    return (value[:10] if kind == "date" else value) if value else False


class OdooTrackedValueKeywords:
    """The tracked values of a message for `OdooFxLibrary`, mixed into it."""

    @keyword("Get Odoo Tracked Values")
    def get_odoo_tracked_values(self, message_id: int) -> list:
        """Return the changes of fields the message ``message_id`` (a ``mail.message``) tracks, as the server holds them.

        One dictionary per field, in the order the chatter shows them:
        ``field`` (its technical name), ``type`` (its Odoo type), ``old`` and
        ``new``. An empty value is ``False``, as a record read gives it; a
        choice or a relation is the name Odoo kept, not its code or its id. A
        message that tracks nothing (a note, a creation) gives an empty list.

        Up to Odoo 19 the values are typed and only an administrator may read
        them. Odoo 20 keeps a text only, written in the language of whoever
        made the change: a number, a date, a yes or no come as that text
        (``1 250,00``), an empty value and the word ``None`` read alike, and
        the field is found by its label in the languages of the database. The
        keyword fails, naming the message, when Odoo 20 tracked a change in
        another form (the groups of a user) or when a label does not name
        exactly one field.

        Example:
        | ${messages}=    `Search Read Odoo Records`    mail.message    ${{[["model", "=", "res.partner"], ["res_id", "=", $contact_id]]}}
        | ...    fields=${{["id"]}}    limit=1    order=id desc
        | ${values}=    `Get Odoo Tracked Values`    ${messages}[0][id]
        | Should Be Equal    ${values}[0][field]    phone
        | Should Be Equal    ${values}[0][new]    +33 1 99 00 00 01
        """
        channel = self._require_channel()
        found = channel.search_read("mail.message", [["id", "=", message_id]],
                                    ["message_type", "model", "body"], session=False)
        if not found:
            raise OdooRpcError(f"No message {message_id}, or this user may not read it")
        kinds = channel.fields_get("mail.message", ["selection"], session=False)["message_type"]["selection"]
        if TRACKING_TYPE not in {code for code, _label in kinds}:
            return self._values_of_the_tracking_model(message_id)
        return self._values_of_the_body(found[0]) if found[0]["message_type"] == TRACKING_TYPE else []

    def _values_of_the_tracking_model(self, message_id: int) -> list:
        channel = self._require_channel()
        columns = channel.fields_get(TRACKING_MODEL, ["type"], session=False)
        link = "field_id" if "field_id" in columns else "field"
        wanted = [name for name in columns
                  if name in (link, "field_info") or name.startswith(("old_value_", "new_value_"))]
        # No order: the one of the model is the one the chatter shows, and it differs from one series to the next.
        rows = channel.search_read(TRACKING_MODEL, [["mail_message_id", "=", message_id]], wanted, session=False)
        ids = sorted({row[link][0] for row in rows if row[link]})
        fields = {row["id"]: row for row in channel.search_read(
            "ir.model.fields", [["id", "in", ids]], ["name", "ttype"], session=False)} if ids else {}
        values = []
        for row in rows:
            # field_info: a property, or a field the database no longer has.
            info, field = row.get("field_info") or {}, fields.get(row[link][0]) if row[link] else None
            name, kind = info.get("name") or (field or {}).get("name"), info.get("type") or (field or {}).get("ttype")
            if not name or not kind:
                raise OdooRpcError(f"Message {message_id} tracks a field the database does not name "
                                   f"({TRACKING_MODEL} {row['id']})")
            values.append({"field": name, "type": kind,
                           "old": stored_value(row, "old", kind), "new": stored_value(row, "new", kind)})
        return values

    def _values_of_the_body(self, message: dict) -> list:
        written = values_written_in(message["body"])
        if not written:
            raise OdooRpcError(f"Message {message['id']} of {message['model']} tracks a change in a form this keyword "
                               f"does not read: {compact(message['body'])}")
        channel = self._require_channel()
        languages = channel.search_read("res.lang", [["active", "=", True]], ["code"], session=False)
        definitions = [channel.fields_get(message["model"], ["string", "type", "tracking"],
                                          context={"lang": language["code"]}, session=False) for language in languages]
        labels = [label for label, _old, _new in written]
        names = fields_named(labels, definitions)
        if names is None:
            raise OdooRpcError(f"Message {message['id']} tracks {labels}, which do not name exactly one field of "
                               f"{message['model']} each, in the languages {[row['code'] for row in languages]}")
        return [{"field": name, "type": definitions[0][name]["type"],
                 "old": False if old == WRITTEN_EMPTY else old, "new": False if new == WRITTEN_EMPTY else new}
                for name, (_label, old, new) in zip(names, written)]
