"""How long the web channel waits: as long as the page works, never a fixed time.

A wait of Browser ends as soon as its condition holds, but gives up after its timeout (10 s by default) whatever the
page is doing: a web client that takes 12 s to start fails there (measured on Odoo 20, 2026-12-27). Every call of the
library to Browser goes through `OdooWebWaits._browser`, which waits again while the page still works, and fails as
soon as before when the page is at rest (one attempt more when it has just come to rest: three timeouts at most).

Limits, each measured on a local server: a page that asks its server something more than once a second, or whose clock
is paused, never looks at rest, so a failure takes the longest wait; with ``auto_closing_level=MANUAL`` the run ends
only once an answer no gesture brought (a click that failed) times out; a request the page gives up then sends again
to the same address counts as lost; past 250 requests before the first promise or failure, an answer just received
leaves no sign.
"""

import json
import re
import threading
import time
from concurrent.futures import wait
from contextlib import contextmanager
from typing import Any, Callable, Optional

from robot.api import logger
from robot.errors import TimeoutExceeded
from robot.libraries.BuiltIn import BuiltIn
from robot.utils import escape

from .http_log import masked_url
from .rpc import OdooRpcError

# Odoo stops a request itself after 120 s (limit_time_real, by default): past that, no answer is on its way.
LONGEST_WAIT = 120
_LONGEST = f"{LONGEST_WAIT}s"
_USUAL_WAIT = 10
_PAGE_ANSWERS_WITHIN = 30
# A page at rest says so in 0.1 s: one that took longer was frozen, and what it got meanwhile was not looked for.
_FROZEN = 1.0
# The timeout of a test reaches Python between two slices of a wait, never during one (Windows). Also the least time
# between two attempts: an error that comes at once (a selector that names two elements) is not played in a storm.
_SLICE = 0.5

# Read-only waits, played again as they are.
_WAITS = frozenset({"Wait For Elements State", "Wait For Function", "Wait For Condition"})
# Reads, and the typing of a value: they fail while they wait for their element, before any effect.
_SAFE_TWICE = frozenset({"Get Text", "Get Property", "Get Attribute", "Get Attribute Names", "Get Checkbox State",
                         "Fill Text", "Fill Secret"})
# What Playwright logs as the click leaves, then once it is done: what is late is the page the click leads to.
_CLICKING = "performing click action"
_CLICKED = "click action done"
_CUT = "content over the limit has been removed"
_REPLACED = ("execution context was destroyed", "because of a navigation")
# What Chromium, Firefox and WebKit say of a request cut by the network, which brought no answer.
_NOT_REACHED = ("failed to fetch", "networkerror when attempting to fetch", "load failed")
# What Chromium and Firefox say of a page the network cut, which a second request may well obtain.
_PAGE_CUT = ("net::ERR_CONNECTION_", "net::ERR_EMPTY_RESPONSE", "net::ERR_NETWORK_CHANGED", "NS_ERROR_NET_",
             "NS_ERROR_CONNECTION_REFUSED")
_TRIES = 3
_GIVEN_UP = re.compile(r"Timeout ([\d.]+)ms exceeded")
_AWAITS_ITS_SERVER = "Odoo awaits its server"
_START_LOST = "the web client lost a request it starts with"
_PAGE_LOST = "the browser did not obtain the page "

# A browser keeps the traces of 250 requests, then none: a long session would lose the sign of a fresh answer.
_KEEP_TRACES = "performance.setResourceTimingBufferSize(100000); "
PAGE_SHOWN = "() => { " + _KEEP_TRACES + "return performance.timeOrigin; }"
_PAGE_CLOCK = "() => { " + _KEEP_TRACES + "return [performance.timeOrigin, performance.now()]; }"


def ends_the_test(failure: BaseException) -> bool:
    """``True`` for the timeout of the test or an interruption, which no wait may outlive.

    Before Robot Framework 7.5 the timeout is an ordinary ``Exception`` without the attributes of a failed keyword."""
    return isinstance(failure, TimeoutExceeded) or bool(getattr(failure, "timeout", False)
                                                        or getattr(failure, "dont_continue", False))


def click_never_left(failure: Exception) -> bool:
    """``True`` when the log of Playwright proves that a click only waited for its element: it may be played again."""
    said = str(failure)
    return "exceeded" in said and "Call log" in said and not any(sign in said for sign in (_CLICKING, _CLICKED, _CUT))


def choice_never_made(failure: Exception) -> bool:
    """``True`` when the choice in a list only waited for its option. Browser reads the list again after the choice:
    any other failure may follow a choice that is made, whose page may be sending it."""
    return "selectOption: Timeout" in str(failure)


# The gestures that may have acted when they fail, each with the proof that it has not.
_NEVER_ACTED = {"Click": click_never_left, "Check Checkbox": click_never_left, "Select Options By": choice_never_made}


def request_lost_script(url: str, origin: float, since: float) -> str:
    """A page function: ``true`` once the request sent to ``url`` after ``since`` is over, answered or cut by the
    network, or once the page that sent it is gone."""
    return (f"() => performance.timeOrigin !== {origin!r} || performance.getEntriesByName({json.dumps(url)})"
            f".some((entry) => entry.startTime >= {since!r} && entry.responseEnd > 0)")


def seconds_since_given_up(failure: Exception, lasted: float) -> float:
    """How long Browser went on after its timeout, in an attempt that ``lasted`` so many seconds: Odoo may have answered
    meanwhile. Next to nothing since its keyword on failure is played once the wait is over."""
    given_up = _GIVEN_UP.search(str(failure))
    return max(0.0, lasted - float(given_up[1]) / 1000) if given_up else 0.0


@contextmanager
def one_failure_gesture(browser):
    """The keyword on failure of ``browser`` (a screenshot, or what the user registered) is played once, for the
    failure that ends the wait. At each attempt it lasted up to 2 s while the page loaded, and an attempt played again
    left the warning of its screenshot in a green run. The setting of the user is never touched."""
    gesture, failed = getattr(browser, "keyword_error", None), []
    if gesture is None:
        yield
        return
    browser.keyword_error = failed.append
    try:
        yield
    except Exception as failure:
        if failed and not ends_the_test(failure):
            gesture(failed[-1])
        raise
    finally:
        browser.keyword_error = gesture


def activity_script(since_given_up: float = 0.0, left: Optional[float] = None) -> str:
    """A page function that says what the page is still doing, ``""`` at rest.

    An answer counts when it came less than a second before the attempt gave up, ``since_given_up`` seconds ago.
    ``left`` is the time origin of a page a click has left: while it is the one shown, the next page is awaited.
    The page is looked at twice, 100 ms apart: what it was still doing at the first look counts, since the failed
    attempt ended before it."""
    leaving = f"if (performance.timeOrigin === {left!r}) return 'the next page has not come yet'; " if left else ""
    # A browser that did not reach the server shows a page of its own, blank and at rest, which keeps the address lost.
    lost = ("const lost = location.protocol === 'chrome-error:' ? "
            "(performance.getEntriesByType('navigation')[0] || {}).name "
            ": document.URL.startsWith('about:neterror') ? location.href : ''; "
            f"if (lost) return {_PAGE_LOST!r} + lost; ")
    return ("async () => { " + _KEEP_TRACES + lost + "const doing = () => { " + leaving +
            "if (document.readyState !== 'complete') return 'the page is still loading'; "
            "if (document.querySelector('body.o_web_client') && "
            "!document.querySelector('nav.o_main_navbar, .o_action_manager')) "
            "return performance.getEntriesByType('resource').some((entry) => entry.responseStatus === 0 && "
            "['script', 'fetch', 'xmlhttprequest'].includes(entry.initiatorType) && "
            f"entry.name.startsWith(location.origin)) ? {_START_LOST!r} : "
            "'the web client has not started yet'; "
            f"if (document.querySelector('.o_loading_indicator, .o_blockUI')) return {_AWAITS_ITS_SERVER!r}; "
            "const last = performance.getEntriesByType('resource')"
            ".reduce((latest, entry) => Math.max(latest, entry.responseEnd), 0); "
            f"if (last && performance.now() - last < {1000 * (1 + since_given_up):.0f}) "
            "return 'the page has just received an answer'; "
            "return ''; }; "
            "const first = doing(), asked = performance.now(); "
            "await new Promise((resolve) => setTimeout(resolve, 100)); "
            "const late = performance.now() - asked - 100; "
            "return doing() || first || (late > 200 ? 'the browser is busy' : ''); }")


def server_awaited_script(seconds: float = 5) -> str:
    """A page function that lasts until Odoo awaits no answer any more, or ``seconds``: ``""`` in the first case.

    From Odoo 19 on, the client shows a view it has already seen from its own cache, then replaces it once the server
    has answered. Its loading indicator counts the requests from their start and shows itself 250 ms later: the count is
    read, and the indicator shown when it is not found. A few frames more let the answer reach the screen."""
    return ("async () => { const requests = () => { "
            "let level = [((window.odoo || {}).__WOWL_DEBUG__ || {}).root].map((root) => root && root.__owl__); "
            "for (let depth = 0; depth < 6; depth++) { const next = []; for (const node of level.filter(Boolean)) { "
            "const ids = node.component && node.component.rpcIds; if (ids instanceof Set) return ids; "
            "next.push(...Object.values(node.children || {})); } level = next; } return null; }; "
            "const ids = requests(); let still = 0; const end = performance.now() + "
            f"{seconds * 1000:g}; "
            "while (performance.now() < end) { "
            "const awaited = ids ? ids.size : document.querySelector('.o_loading_indicator') ? 1 : 0; "
            "still = awaited ? 0 : still + 1; if (still > 3) return ''; "
            "await new Promise((resolve) => { requestAnimationFrame(resolve); setTimeout(resolve, 100); }); } "
            f"return {json.dumps(_AWAITS_ITS_SERVER)}; }}")


def wait_while_working(attempt: Callable, activity: Callable, limit: float = LONGEST_WAIT,
                       clock: Callable = time.monotonic, repeatable: Callable = lambda failure: True,
                       pause: Callable = time.sleep) -> Any:
    """Play ``attempt`` until it succeeds, again each time it fails while ``activity`` names what the page does, told
    how many seconds ago the attempt gave up.

    A page at rest lets the failure through unchanged, like a failure that is not ``repeatable``; past ``limit``
    seconds a page that still works fails too. A page that has come to rest since the last look gets one attempt
    more: Playwright looks for an element twice a second only, so what came with the end of the work may be missed.
    So does, once, a page that was frozen: it took more than a second to say, after the timeout, that it is at rest."""
    started, was_working, thawed = clock(), False, False
    while True:
        attempted = clock()
        try:
            return attempt()
        except Exception as failure:
            if ends_the_test(failure) or not repeatable(failure):
                raise
            lasted = clock() - attempted
            at_once = _SLICE - lasted
            doing, waited = activity(seconds_since_given_up(failure, lasted)), clock() - started
            frozen = not thawed and seconds_since_given_up(failure, clock() - attempted) > _FROZEN
            if not doing and not was_working and not frozen:
                logger.info(f"Gave up after {waited:.1f} s: the page is at rest")
                raise
            if doing and waited >= limit:
                raise OdooRpcError(f"The page was still working after {waited:.0f} s ({doing}), the longest the "
                                   f"library waits: {failure}") from failure
            rest = "the page that answers again" if frozen else "the page that has just come to rest"
            logger.info(f"Waited {waited:.1f} s, waiting on: {doing or rest}")
            was_working, thawed = bool(doing), thawed or frozen
            if at_once > 0:
                pause(at_once)


def _within(seconds: float, done: Callable) -> bool:
    """``True`` as soon as ``done(slice)`` holds, ``False`` after ``seconds``."""
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if done(max(0.0, min(left, _SLICE))):
            return True
        if left <= 0:
            return False


def _answer_within(call: Callable, seconds: float) -> tuple:
    """``(answered, value, error)`` of ``call``, which a page that never yields would hold for ever."""
    outcome = []

    def play():
        try:
            outcome.append((True, call(), None))
        except Exception as error:
            outcome.append((True, None, error))

    worker = threading.Thread(target=play, daemon=True)
    worker.start()

    def over(slice_: float) -> bool:
        worker.join(slice_)
        return not worker.is_alive()

    return outcome[0] if _within(seconds, over) else (False, None, None)


class OdooWebWaits:
    """The one door of the library to Browser, whose waits last as long as the page works."""

    _left_page: Optional[float] = None
    _awaited_page: Optional[float] = None
    _sent: Optional[tuple] = None

    def _browser(self, name: str, *args):
        if name == "Get Element Count":
            self._wait_for_a_page_loaded_elsewhere()
            return self._run_browser(name, *args)
        if name in _WAITS:
            return self._wait_for_the_page(name, *args)
        if name == "Wait For":
            return wait_while_working(lambda: self._answer_of(args[0]),
                                      lambda ago: self._request_activity(args[0]) or self._page_activity(ago),
                                      repeatable=lambda failure: not args[0].done())
        if name == "Promise To" and args[0] == "Wait For Response" and len(args) == 2:
            return self._promised_answer(args[1])
        if name == "Http":
            return self._request(*args)
        if name == "Go To" and len(args) == 1:
            loaded = self._load_the_page(args[0])
            self._hold_the_page_awaited()  # the library waits for what it looks for there
            return loaded
        if name in _NEVER_ACTED:
            return self._play_gesture(name, *args)
        if name in _SAFE_TWICE:
            return self._wait_while_working(lambda: self._run_browser(name, *args), self._page_activity)
        return self._run_browser(name, *args)

    def _wait_while_working(self, attempt: Callable, activity: Callable, **options):
        with one_failure_gesture(self._browser_library()):
            return wait_while_working(attempt, activity, **options)

    def _request(self, route: str, method: str, body: str):
        """The answer to a request sent by the page. Browser's ``Http`` has no timeout: played as a keyword, a server
        that never answers held the run for ever, the timeout of the test included."""
        from Browser.utils.data_types import RequestMethod
        logger.info(f"{method} {route}")
        for tries in range(1, _TRIES + 1):
            answered, answer, error = _answer_within(
                lambda: self._browser_library().http(route, RequestMethod[method], body), LONGEST_WAIT)
            if not answered:
                raise OdooRpcError(f"{route}: no answer of Odoo within {LONGEST_WAIT} s, the longest the library waits")
            if error is None:
                return answer
            if not any(sign in str(error).lower() for sign in _NOT_REACHED):
                raise error
            # The library only reads through the page: a request the network cut is sent again without any risk.
            logger.warn(f"{route}: the browser did not reach Odoo ({tries} of {_TRIES})")
            time.sleep(_SLICE)
        raise OdooRpcError(f"{route}: the browser did not reach Odoo, {_TRIES} times in a row: is the server up and "
                           f"the page shown still one of Odoo? {error}") from error

    def _count_once_shown(self, selector: str) -> int:
        """How many elements ``selector`` names, once there is one or the page is at rest: a count taken while the page
        still loads (after a ``Reload``) would say that what it is about to show does not exist."""
        def found() -> int:
            count = self._browser("Get Element Count", selector)
            if not count:
                raise LookupError(f"Nothing shown yet for {selector}")
            return count

        try:
            return wait_while_working(found, self._page_activity)
        except LookupError:
            return 0

    def _hold_the_page_awaited(self) -> None:
        self._awaited_page = self._ask_page(PAGE_SHOWN)[1]

    def _wait_for_a_page_loaded_elsewhere(self) -> None:
        """A count never waits: on a page the user loaded (``Reload``, ``Go To``), it would answer 0, or count the rows
        the client repaints before the server answers. Such a page is awaited once, before the first count on it."""
        answered, shown, _error = self._ask_page(PAGE_SHOWN)
        if not answered or shown is None or shown == self._awaited_page:
            return
        started = time.monotonic()
        try:
            while (doing := self._page_activity()) and (waited := time.monotonic() - started) < LONGEST_WAIT:
                logger.info(f"The page was just loaded, waited {waited:.1f} s, waiting on: {doing}")
                time.sleep(_SLICE)
        except OdooRpcError as unreached:
            logger.info(f"Nothing to count: {unreached}")
        self._hold_the_page_awaited()

    def _wait_for_the_page(self, name: str, *args):
        try:
            return self._wait_while_working(lambda: self._run_browser(name, *args),
                                            lambda ago: self._page_activity(ago, self._left_page))
        finally:
            self._left_page = None

    def _wait_for_the_server(self) -> None:
        """The view just shown is the server's once Odoo awaits no answer any more."""
        started = time.monotonic()
        while True:
            answered, doing, _error = self._ask_page(server_awaited_script())
            if answered and doing != _AWAITS_ITS_SERVER:
                return
            waited = time.monotonic() - started
            doing = doing or "the browser does not answer"
            if waited >= LONGEST_WAIT:
                raise OdooRpcError(f"The view is shown, but the page was still working after {waited:.0f} s ({doing}), "
                                   "the longest the library waits")
            logger.info(f"The view is shown, waited {waited:.1f} s more, waiting on: {doing}")

    def _expect_next_page(self) -> None:
        """The gesture that follows replaces the page: while the one shown stays, the next wait awaits the other.

        Odoo 20 logs out through a request of its own, which leaves the page as it is until the answer."""
        self._left_page = self._ask_page(PAGE_SHOWN)[1]

    def _ask_page(self, script: str) -> tuple:
        return _answer_within(lambda: self._browser_library().evaluate_javascript(None, script), _PAGE_ANSWERS_WITHIN)

    @staticmethod
    def _run_browser(name: str, *args):
        # run_keyword reads its arguments as Robot data: unescaped, a typed value
        # or a script would lose its backslashes, resolve ${...} and bind name=.
        return BuiltIn().run_keyword(f"Browser.{name}",
                                     *(escape(arg) if isinstance(arg, str) else arg for arg in args))

    @staticmethod
    def _browser_library():
        return BuiltIn().get_library_instance("Browser")

    def _play_gesture(self, name: str, *args):
        try:
            return self._wait_while_working(lambda: self._run_browser(name, *args), self._page_activity,
                                            repeatable=_NEVER_ACTED[name])
        except Exception as failure:
            if name != "Click" or ends_the_test(failure) or _CLICKED not in str(failure):
                self._left_page = None
                raise
            # What follows awaits that page by itself: a page being left answers once the next one has come.
            logger.info("The click is done, the page it leads to is late")

    def _promised_answer(self, matcher: str):
        """The answer ``matcher`` tells, and for a route the request itself: Odoo shows nothing while it awaits some
        answers (a message posted), and a request sent without its answer is work in progress."""
        self._sent = None
        if "=>" not in matcher:
            page = self._ask_page(_PAGE_CLOCK)[1]
            sent = self._own_promise(self._run_browser("Promise To", "Wait For Request", matcher, _LONGEST))
        promise = self._own_promise(self._run_browser("Promise To", "Wait For Response", matcher, _LONGEST))
        if "=>" not in matcher:
            self._sent = (promise, sent, page)
        return promise

    def _own_promise(self, promise):
        # Browser waits at the end of a test for every promise left: a click that failed would cost its whole timeout.
        getattr(self._browser_library(), "_unresolved_promises", set()).discard(promise)
        return promise

    def _request_activity(self, promise) -> str:
        asked, sent, page = self._sent or (None, None, None)
        if asked is not promise or promise.done() or not sent.done() or sent.exception():
            return ""
        url = (sent.result() or {}).get("url")
        lost = url and page and self._ask_page(request_lost_script(url, *page))[1]
        return "" if lost else _AWAITS_ITS_SERVER

    def _answer_of(self, promise):
        usual = self._browser_library().get_timeout(None) / 1000 or _USUAL_WAIT
        if not _within(usual, lambda slice_: bool(wait([promise], timeout=slice_).done)):
            raise TimeoutError(f"No answer of Odoo to this gesture within {usual:g} s")
        return self._run_browser("Wait For", promise)

    def _page_activity(self, since_given_up: float = 0.0, left: Optional[float] = None) -> str:
        """What the page shown is still doing, ``""`` when it is at rest or gone."""
        answered, doing, error = self._ask_page(activity_script(since_given_up, left))
        if not answered:
            return "the browser does not answer"
        if error is not None:
            return "the page is being replaced" if any(m in str(error).lower() for m in _REPLACED) else ""
        doing = str(doing or "")
        if doing == _START_LOST:
            self._load_the_page_again()
        if doing.startswith(_PAGE_LOST):
            return self._obtain_the_page_lost(doing[len(_PAGE_LOST):])
        return doing

    def _load_the_page_again(self) -> None:
        """Without its script or its menus the web client never starts and the page stays blank (measured on Odoo 16, 19
        and 20): it holds nothing a reload would lose."""
        logger.warn("A script or a call the web client starts with was cut by the network before any answer: the page "
                    "stays blank, it is loaded again")
        try:
            self._run_browser("Reload", _LONGEST)
        except Exception as failure:
            if ends_the_test(failure):
                raise
            logger.info(f"The page could not be loaded again: {failure}")

    def _obtain_the_page_lost(self, address: str) -> str:
        """The page a gesture led to (a change of company, a logout) never came: it is asked by its address, with GET.
        A reload would send again the body of the form the page was the answer to."""
        doing = _PAGE_LOST + str(masked_url(address))
        logger.warn(f"The network cut a page before any answer: {doing}, it is asked again")
        self._load_the_page(address)
        self._left_page = None
        return doing

    def _load_the_page(self, address: str):
        """Browser's ``Go To`` only reads: played again when the network cut it."""
        with one_failure_gesture(self._browser_library()):
            for tries in range(1, _TRIES + 1):
                try:
                    return self._run_browser("Go To", address, _LONGEST)
                except Exception as failure:
                    if ends_the_test(failure) or not any(sign in str(failure) for sign in _PAGE_CUT):
                        raise
                    logger.warn(f"{masked_url(address)}: the browser did not reach Odoo ({tries} of {_TRIES})")
                    if tries == _TRIES:
                        raise OdooRpcError(f"{masked_url(address)}: the browser did not reach Odoo, {_TRIES} times in "
                                           f"a row: is the server up?") from failure
                    time.sleep(_SLICE)
