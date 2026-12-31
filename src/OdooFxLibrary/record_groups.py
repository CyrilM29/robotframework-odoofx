"""Keyword that groups the records of a model by the values of one field, over RPC, in one form on every series.

Odoo changed its own method with the series (measured on the labs, 2026-12-29):

- up to Odoo 18, ``read_group``: the domain of a group holds the domain asked for, the bounds of a period stand
  apart (``__range``) and a period is worth its translated label only;
- from Odoo 19, ``formatted_read_group``: the domain of a group leaves out the domain asked for
  (``__extra_domain``), a period is worth its first instant and its label. Odoo 20 gives ``read_group`` other
  arguments and drops ``lazy``.

A date without the length of its periods was grouped by month without a word up to Odoo 18 and is refused by Odoo 19:
refused here on every series.
"""

from typing import Optional

from robot.api.deco import keyword

from .rpc import OdooRpcError

FORMATTED_GROUPS_FIRST_SERIES = 19
COUNT = "__count"
NO_PERIOD_LENGTH = "Granularity not set"


def missing_period_length(model: str, groupby: str) -> OdooRpcError:
    return OdooRpcError(f"{model}.{groupby} is a date: name the length of its periods, for instance "
                        f"{groupby}:day (hour, day, week, month, quarter or year)")


def group_of(row: dict, groupby: str, domain: list) -> dict:
    """One group of an answer of Odoo, of either method: ``value``, ``label``, ``count`` and ``domain``."""
    value, label = row[groupby], None
    bounds = (row.get("__range") or {}).get(groupby)
    if bounds:
        value, label = bounds["from"], value
    elif isinstance(value, (list, tuple)):
        value, label = value
    own_domain = row["__domain"] if "__domain" in row else [*domain, *row["__extra_domain"]]
    return {"value": value, "label": label, "count": row[COUNT], "domain": own_domain}


class OdooRecordGroupKeywords:
    """Grouping of the records of `OdooFxLibrary`, mixed into it."""

    @keyword("Get Odoo Record Groups")
    def get_odoo_record_groups(self, model: str, groupby: str, domain: Optional[list] = None,
                               descending: bool = False, limit: int = 0,
                               context: Optional[dict] = None) -> list:
        """Group the records of ``model`` matching ``domain`` (all when empty) by the values of one field.

        ``groupby`` is a stored field (``state``, ``partner_id``); a date needs
        the length of its periods: ``date_order:day`` (``hour``, ``week``,
        ``month``, ``quarter``, ``year``). Each group gives:

        - ``value``: a state code, the id of a related record, the first instant
          of a period (UTC, ``2026-12-28 00:00:00``), or ``False`` for the
          records without a value (and for the « no » of a boolean field);
        - ``label``: the name of the related record or of the period, in the
          language of the call (never assert on it), ``None`` for the others;
        - ``count``: the number of its records;
        - ``domain``: what finds those records on its own, the ``domain``
          asked for included, for `Count Odoo Records` or `Search Read Odoo
          Records` under the same context: ``active_test`` and the companies
          are not part of a domain, the bounds of a day are.

        The groups come in the order Odoo gives the values, the last first with
        ``descending``, ``limit`` groups at most (all when 0). A value no record
        has gives no group, and a record holding several values (the tags of a
        contact, ``category_id``) counts in the group of each: the counts then
        add up to more than the records. It counts, it totals no amount. The
        days are cut in the time zone of the call: ``tz`` of ``context``, or of
        `Set Odoo Session Context`, or UTC. Same answer on every series, which
        `Call Odoo Model Method` does not give.

        Example:
        | ${groups}=    `Get Odoo Record Groups`    sale.order    date_order:day    descending=${TRUE}    limit=1
        | ${count}=    `Count Odoo Records`    sale.order    ${groups}[0][domain]
        | Should Be Equal As Integers    ${groups}[0][count]    ${count}
        """
        channel = self._require_channel()
        domain, order = list(domain or []), f"{groupby} desc" if descending else groupby
        arguments = {"domain": domain, "groupby": [groupby], **({"limit": int(limit)} if int(limit) else {})}
        if self._info["series"] >= FORMATTED_GROUPS_FIRST_SERIES:
            method = "formatted_read_group"
            arguments.update(aggregates=[COUNT], order=order)
        else:
            method = "read_group"
            arguments.update(fields=[COUNT], orderby=order, lazy=False)
        try:
            rows = channel.call_model(model, method, arguments, context)
        except OdooRpcError as error:
            if NO_PERIOD_LENGTH in str(error):
                raise missing_period_length(model, groupby) from error
            raise
        if ":" not in groupby and any("__range" in row for row in rows):
            raise missing_period_length(model, groupby)
        return [group_of(row, groupby, domain) for row in rows]
