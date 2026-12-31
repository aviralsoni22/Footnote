"""The web server: log in, list reports, ask, read a cited page, add and remove reports.

From the backend folder:  uv run uvicorn app.server:app
Then open http://127.0.0.1:8000/docs to try each route.

Every route works through a Library, which holds only what the logged-in person may see.
"""

import hmac
import json
import logging
import secrets
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager
from contextvars import ContextVar, copy_context
from ipaddress import ip_address, ip_network
from pathlib import Path
from queue import SimpleQueue
from threading import Event, Thread, current_thread
from typing import Annotated
from urllib.parse import unquote

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from app import saved
from app.agent import run_agent
from app.ask import CITATION, NO_ANSWER, Answer, answer_question
from app.calculator import YEAR
from app.charts import is_chart
from app.config import get_settings
from app.database import (
    ChosenReports,
    Library,
    NotAllowed,
    StoreError,
    clear_errors,
    connect,
    count_attempt,
)
from app.embeddings import embed
from app.files import FILE_TYPES, REFUSED
from app.llm import KeyRefused, LLMError, NoProvider, ask_model
from app.load import DEMO
from app.numbers import numbers_in, printed_numbers, whole_numbers
from app.passwords import BadPassword, Hasher, TooBusy
from app.people import (
    DEMO_ADMIN,
    DEMO_NAMES,
    BadChange,
    add_group,
    add_person,
    change_person,
    list_people,
    put_demo_back,
    reset_password,
)
from app.person_types import delete_type, save_type
from app.private import mark_pages
from app.rules import DATE
from app.search import QuestionError
from app.sign_in import Door, SignInRefused
from app.upload import BELONGS_TO_DEMO, begin_report, load_next, remove_report

log = logging.getLogger("footnote")
NOT_WORKING = "FootNote cannot reach its reports right now. Please try again in a minute."
MODEL_NOT_WORKING = "The model did not answer. Please ask again."
NO_PROVIDER = (
    "The AI service that keeps nothing you send is busy right now. FootNote does not use one that "
    "keeps your text, so please try again in a minute."
)
KEY_REFUSED = (
    "The AI service refused this server's key, or its credit is used up. Please tell your admin."
)
MANY_SIGNING_IN = "Many people are signing in right now. Please try again in a minute."
WENT_WRONG = "Something went wrong. Please try again."


ONE_JSON_A_LINE = "application/x-ndjson"
REMEMBER_BROWSER_SECONDS = 30 * 24 * 60 * 60  # that someone signed in here. Not the login itself
MOST_REQUEST_BYTES = 100_000  # for everything but an uploaded file
CHECK_UPLOADS_SECONDS = 10  # how often to look for an upload another server left unfinished
CHANGES = {"people", "types", "groups", "reports"}  # what a visitor of a public demo can change

running: set[Thread] = set()  # answers being written, and the upload worker
request_id: ContextVar[str] = ContextVar("request_id", default="-")


class WithRequestId(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True


def set_up_logs() -> None:
    """One line for each event. Questions, answers, file names and report text are never logged."""
    handler = logging.StreamHandler()
    handler.addFilter(WithRequestId())
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(request_id)s] %(message)s")
    )
    log.handlers, log.propagate = [handler], False
    log.setLevel(logging.INFO)


def log_failure(what: str, error: Exception) -> None:
    """Where it failed, but not the error's own message, which can quote a report."""
    places = "".join(traceback.format_tb(error.__traceback__)[-4:])
    log.error("%s: %s\n%s", what, type(error).__name__, places)


@asynccontextmanager
async def lifespan(app: FastAPI):
    set_up_logs()
    app.state.settings = get_settings()
    app.state.pool = connect(app.state.settings)
    app.state.door = Door(app.state.pool, app.state.settings, Hasher(app.state.settings))
    app.state.new_upload, app.state.stopping = Event(), Event()
    # When to put a public demo back, and first of all now.
    app.state.put_back_at = time.time() if app.state.settings.demo_put_back_minutes > 0 else None
    saved.if_possible(lambda: saved.forget_old(app.state.pool, app.state.settings))
    if app.state.settings.allow_changes:  # looking for uploads would keep a hosted database awake
        in_background(load_uploads, app.state)
    yield
    app.state.stopping.set()
    app.state.new_upload.set()
    # Let answers finish even if the person has left, so that their cost is counted. An upload that
    # is cut off starts again on another server.
    end = time.monotonic() + app.state.settings.stop_seconds
    for thread in list(running):
        thread.join(max(0, end - time.monotonic()))
    app.state.pool.close()


app = FastAPI(title="FootNote", lifespan=lifespan)
app.add_middleware(  # keeps the login in a signed cookie, which the page's scripts cannot read
    SessionMiddleware,
    secret_key=get_settings().session_secret.get_secret_value() or secrets.token_hex(),
    max_age=REMEMBER_BROWSER_SECONDS,
    https_only=get_settings().session_https_only,
)


def in_background(work: Callable, *given) -> None:
    def run() -> None:
        try:
            work(*given)
        finally:
            running.discard(current_thread())

    thread = Thread(target=run, daemon=True)
    running.add(thread)
    thread.start()


def owner_connection(settings) -> psycopg.Connection:
    """For adding and removing reports. Questions never use it."""
    with clear_errors():
        address = settings.database_owner_url.get_secret_value()
        return psycopg.connect(address, connect_timeout=5, autocommit=True)


# ---------- Messages people see when something fails ----------


@app.exception_handler(NotAllowed)
def not_allowed(request: Request, error: NotAllowed):
    return JSONResponse({"detail": str(error)}, 403)


@app.exception_handler(StoreError)
def database_failed(request: Request, error: StoreError):
    log.error("%s", error)  # the message is for the person who runs the server
    return JSONResponse({"detail": NOT_WORKING}, 503)


@app.exception_handler(QuestionError)
def bad_question(request: Request, error: QuestionError):
    return JSONResponse({"detail": str(error)}, 400)


@app.exception_handler(BadChange)
@app.exception_handler(BadPassword)
def bad_change(request: Request, error: BadChange | BadPassword):
    return JSONResponse({"detail": str(error)}, 400)


@app.exception_handler(SignInRefused)
def sign_in_refused(request: Request, error: SignInRefused):
    log.warning("A password was refused, from %s", visitor_of(request) or "this computer")
    if error.wait_seconds:
        return JSONResponse(
            {"detail": str(error)}, 429, headers={"Retry-After": str(error.wait_seconds)}
        )
    return JSONResponse({"detail": str(error)}, 403)


@app.exception_handler(TooBusy)
def too_busy(request: Request, error: TooBusy):
    return JSONResponse({"detail": MANY_SIGNING_IN}, 503)


@app.exception_handler(RequestValidationError)
def bad_request(request: Request, error: RequestValidationError):
    problems = [f"{item['loc'][-1]}: {item['msg']}" for item in error.errors()]
    return JSONResponse({"detail": "; ".join(problems)}, 422)


@app.middleware("http")
async def log_request(request: Request, call_next):
    """Give each request an id, so that all its log lines can be found together."""
    request_id.set(secrets.token_hex(4))
    started = time.perf_counter()
    try:
        response = refuse(request) or await call_next(request)
    except Exception as error:  # noqa: BLE001
        log_failure("A request failed", error)
        response = JSONResponse({"detail": WENT_WRONG}, 500)
    milliseconds = (time.perf_counter() - started) * 1000
    log.info(
        "%s %s %s, %.0f ms", request.method, request.url.path, response.status_code, milliseconds
    )
    response.headers["X-Request-Id"] = request_id.get()
    return response


# ---------- Strangers ----------


def refuse(request: Request) -> JSONResponse | None:
    """Turn away what does not come from our page, or is too large to be a question."""
    settings, path = request.app.state.settings, request.url.path
    secret = settings.page_secret.get_secret_value()
    given = request.headers.get("x-page-secret", "")
    if (
        secret
        and path not in ("/alive", "/health")
        and not hmac.compare_digest(secret.encode(), given.encode())
    ):
        return JSONResponse({"detail": "Please use the web page."}, 403)
    # The browser says where a request comes from, and a page cannot change that.
    if request.method != "GET" and request.headers.get("sec-fetch-site") not in (
        None,  # not a browser, so nobody's cookie is at risk
        "same-origin",
    ):
        return JSONResponse({"detail": "Please use the web page."}, 403)
    is_file = request.method == "POST" and path == "/reports"
    if "transfer-encoding" in request.headers and not is_file:
        return JSONResponse({"detail": "Please say how long the request is."}, 411)
    if int(request.headers.get("content-length") or 0) > MOST_REQUEST_BYTES and not is_file:
        return JSONResponse({"detail": "The request is too long."}, 413)
    return None


def visitor_of(request: Request) -> str:
    """Who is calling, by a scrambled address. Empty if the page did not vouch for one.

    Clearing cookies does not change it. One home often has a whole /64 of new-style addresses, so
    those count as one.
    """
    if not request.app.state.settings.page_secret.get_secret_value():
        return ""
    try:
        address = ip_address(request.headers.get("x-visitor-address", ""))
        address = getattr(address, "ipv4_mapped", None) or address
        home = str(ip_network(f"{address}/{64 if address.version == 6 else 32}", strict=False))
    except ValueError:
        home = "unknown"  # all of these share one limit
    return scramble(request, home)


def scramble(request: Request, text: str) -> str:
    """The same each time, but nobody who reads the database can tell what it was."""
    key = request.app.state.settings.session_secret.get_secret_value().encode()
    return hmac.new(key, text.encode(), "sha256").hexdigest()[:16]


def limit(request: Request, kind: str, most: int) -> None:
    """Stop someone who logs in or asks again and again."""
    visitor = visitor_of(request)
    if visitor and count_attempt(request.app.state.pool, visitor, kind) > most:
        raise HTTPException(
            429, "That was a lot in one minute. Please wait a minute and try again."
        )


# ---------- Logging in ----------


def start_session(request: Request, username: str) -> None:
    library = Library(request.app.state.pool, username, request.app.state.settings)
    request.session.update(
        username=username,
        version=library.session_version,
        ends=time.time() + library.settings.session_hours * 60 * 60,
    )
    # Kept when they sign in as somebody else, so that does not start a visitor's daily limit again.
    # Clearing cookies does, unless the page says which address they come from (page_secret).
    request.session.setdefault("visitor", secrets.token_hex(8))


def person_of(request: Request) -> Library:
    """Whoever is logged in, even if they may do nothing yet but choose their own password."""
    session, settings = request.session, request.app.state.settings
    if not session.get("username") or session.get("ends", 0) < time.time():
        raise HTTPException(401, "Please log in.")
    try:
        library = Library(request.app.state.pool, session["username"], settings)
    except NotAllowed as error:  # they were switched off after they logged in
        raise HTTPException(401, "Please log in.") from error
    # A demo account is worth nothing on a server for real people.
    is_off = library.is_demo and (library.is_replaced or not settings.demo_login)
    if session["version"] != library.session_version or is_off:
        raise HTTPException(401, "Please log in.")
    if library.is_demo:  # many visitors share one demo person, so each has their own limit
        library.spender = visitor_of(request) or session["visitor"]
    library.may_manage_reports &= settings.allow_changes
    library.may_manage_people &= settings.allow_changes and (
        settings.demo_admin or not library.is_demo
    )
    return library


def library_of(request: Request) -> Library:
    """The reports of whoever is logged in."""
    library = person_of(request)
    if library.must_change_password:
        raise NotAllowed("Please choose your own password first.")
    state, minutes = request.app.state, library.settings.demo_put_back_minutes
    if minutes > 0 and request.method != "GET" and request.url.path.split("/")[1] in CHANGES:
        state.put_back_at = state.put_back_at or time.time() + minutes * 60
        state.new_upload.set()  # so that load_uploads knows how long it may wait
    return library


MyLibrary = Annotated[Library, Depends(library_of)]
Me = Annotated[Library, Depends(person_of)]


@app.get("/alive")
def alive() -> dict:
    """The program runs. If this fails, start it again."""
    return {"status": "ok"}


@app.get("/health")
def health(request: Request):
    """It can answer questions. If this fails, send people to another server, but do not start this one
    again: the database may be away, and that would not bring it back."""
    with clear_errors(), request.app.state.pool.connection() as connection:
        connection.execute("select from reports limit 0")
    return {"status": "ok"}


@app.get("/demo-accounts")
def demo_accounts(request: Request) -> list[dict]:
    """The accounts anyone may use, to show on the login screen. None where real people work."""
    if not request.app.state.settings.demo_login:
        return []
    with clear_errors(), request.app.state.pool.connection() as connection:
        rows = connection.execute(
            "select username, types.name as type from users join types on types.id = type_id "
            "where is_dummy and active and not has_passwords()"
        ).fetchall()
    types = {row["username"]: row["type"] for row in rows}
    return [
        {name: person[name] for name in ("username", "password")}
        | {"type": types[person["username"]]}
        for person in DEMO["people"]
        if person["username"] in types
    ]


class SignIn(BaseModel):
    username: str
    password: str


@app.post("/sign-in")
def sign_in(typed: SignIn, request: Request) -> dict:
    limit(request, "login", request.app.state.settings.logins_per_minute)
    account, address = scramble(request, typed.username.strip().casefold()), visitor_of(request)
    # Someone who signed in from this browser before does not wait because a stranger guesses.
    if address and request.session.get("known") == account:
        account = ""
    username = request.app.state.door.enter(typed.username, typed.password, account, address)
    start_session(request, username)
    request.session["known"] = scramble(request, username)
    library = person_of(request)
    with library.connection() as connection:
        connection.execute("select note_login()")
    log.info("%s signed in", username)
    return me(library)


class NewPassword(BaseModel):
    old: str
    new: str


@app.post("/password", status_code=204)
def change_password(typed: NewPassword, request: Request, library: Me) -> None:
    """Every other browser this person is signed in with has to sign in again."""
    if library.is_demo and library.username in DEMO_NAMES:
        raise NotAllowed("Everyone shares this demo account, so its password stays as it is.")
    account, address = scramble(request, library.username), visitor_of(request)
    request.app.state.door.change(library, typed.old, typed.new, account, address)
    start_session(request, library.username)
    log.info("%s changed their password", library.username)


@app.post("/logout", status_code=204)
def logout(request: Request) -> None:
    request.session.pop("username", None)


@app.get("/me")
def me(library: Me) -> dict:
    return {
        "username": library.username,
        "type": library.type,
        "role": library.role,
        "is_demo": library.is_demo,
        "may_manage_reports": library.may_manage_reports,
        "may_manage_people": library.may_manage_people,
        "must_change_password": library.must_change_password,
        "groups": library.groups(),
        "narrower_groups": library.narrower_groups() if library.may_manage_reports else {},
        "file_types": FILE_TYPES,
        "upload_megabytes": library.settings.upload_megabytes,
        "chart_pages": library.settings.chart_pages,
        "chart_dollars": library.settings.chart_dollars,
        "put_back_minutes": library.settings.demo_put_back_minutes,
    }


# ---------- People ----------


def admin_of(library: MyLibrary) -> Library:
    if not library.may_manage_people:
        raise NotAllowed("You cannot manage people here.")
    return library


Admin = Annotated[Library, Depends(admin_of)]


class NewPerson(BaseModel):
    username: str
    type: str


class ChangedPerson(BaseModel):
    type: str
    active: bool


class WantedType(BaseModel):
    name: str
    role: str
    groups: list[str]


class NewGroup(BaseModel):
    name: str


@app.get("/people")
def people(admin: Admin) -> dict:
    with owner_connection(admin.settings) as connection:
        return list_people(connection, admin.username)


@app.post("/people", status_code=201)
def new_person(wanted: NewPerson, request: Request, admin: Admin) -> dict:
    hasher = request.app.state.door.hasher
    with owner_connection(admin.settings) as connection:
        added = add_person(connection, hasher, admin.username, wanted.username, wanted.type)
    log.info("%s added %s: %s", admin.username, added["username"], wanted.model_dump())
    return added


@app.put("/people/{username}", status_code=204)
def changed_person(username: str, wanted: ChangedPerson, admin: Admin) -> None:
    with owner_connection(admin.settings) as connection:
        change_person(connection, admin.username, username, wanted.type, wanted.active)
    log.info("%s changed %s: %s", admin.username, username, wanted.model_dump())


@app.post("/people/{username}/temporary-password")
def temporary_password(username: str, request: Request, admin: Admin) -> dict:
    hasher = request.app.state.door.hasher
    with owner_connection(admin.settings) as connection:
        given = reset_password(connection, hasher, admin.username, username)
    log.info("%s gave %s a temporary password", admin.username, username)
    return given


@app.post("/demo/put-back", status_code=204)
def demo_back(admin: Admin) -> None:
    with owner_connection(admin.settings) as connection:
        put_demo_back(connection, admin.settings, admin.username)
    log.info("%s put the demo back as it was", admin.username)


@app.post("/types", status_code=204)
def new_type(wanted: WantedType, admin: Admin) -> None:
    with owner_connection(admin.settings) as connection:
        save_type(connection, admin.username, None, wanted.name, wanted.role, wanted.groups)
    log.info("%s added the type %s", admin.username, wanted.model_dump())


@app.put("/types/{type_id}", status_code=204)
def changed_type(type_id: int, wanted: WantedType, admin: Admin) -> None:
    with owner_connection(admin.settings) as connection:
        save_type(connection, admin.username, type_id, wanted.name, wanted.role, wanted.groups)
    log.info("%s changed the type %s: %s", admin.username, type_id, wanted.model_dump())


@app.delete("/types/{type_id}", status_code=204)
def deleted_type(type_id: int, admin: Admin) -> None:
    with owner_connection(admin.settings) as connection:
        delete_type(connection, admin.username, type_id)
    log.info("%s deleted the type %s", admin.username, type_id)


@app.post("/groups", status_code=204)
def new_group(wanted: NewGroup, admin: Admin) -> None:
    with owner_connection(admin.settings) as connection:
        add_group(connection, admin.username, wanted.name)
    log.info("%s added the group %r", admin.username, wanted.name)


# ---------- Reading ----------


@app.get("/reports")
def reports(library: MyLibrary) -> list[dict]:
    # A note is about what to check or mark, so it is only for those who can.
    hidden = {"embedding_model", "version"} | (set() if library.may_manage_reports else {"note"})
    return [{k: v for k, v in r.items() if k not in hidden} for r in library.reports()]


@app.get("/examples")
def examples(library: MyLibrary) -> list[dict]:
    return library.examples()


@app.get("/reports/{report_id}/pages/{page_index}")
def page(report_id: int, page_index: int, library: MyLibrary) -> dict:
    """The text and tables of one page, to show beside the answer that cites it."""
    passages = library.page(report_id, page_index)
    if not passages:
        raise HTTPException(404, "There is no such page.")
    about = ("report_id", "subject", "period", "report_type", "page_index", "printed_page", "place")
    return {name: passages[0][name] for name in about} | {
        "passages": as_printed(passages),
        "has_picture": library.picture(report_id, page_index) is not None,
    }


@app.get("/reports/{report_id}/pages/{page_index}/picture")
def picture(report_id: int, page_index: int, library: MyLibrary) -> Response:
    """The page as it is printed. Never kept by the browser, because a page can become private."""
    found = library.picture(report_id, page_index)
    if not found:
        raise HTTPException(404, "There is no picture of this page.")
    return Response(found, media_type="image/png", headers={"Cache-Control": "no-store"})


def as_printed(passages: list[dict]) -> list[dict]:
    """The passages without the lines we added or repeated to help the search."""
    shown, before = [], []
    for passage in passages:
        lines = passage["text"].splitlines()[1:]  # the first says which report and section it is
        if passage["kind"] == "table":  # a table repeats the lines just above it
            lines = [line for line in lines if line.startswith("|") or line not in before]
        before = lines
        shown.append({"id": passage["id"], "text": "\n".join(lines)})
    return shown


# ---------- Asking ----------


class Question(BaseModel):
    question: str
    report_ids: list[int]
    several_steps: bool = False  # use the agent, which is slower and costs more
    ask_again: bool = False  # ask the model, even if the answer was saved


@app.post("/ask")
def ask(asked: Question, library: MyLibrary, request: Request) -> StreamingResponse:
    """Answer from the chosen reports only.

    Sends one JSON object on each line as things happen: first {"reports": [ids]}, then
    {"step": "..."} for each step, and last either {"answer": {...}} or {"error": "..."}.
    """
    limit(request, "question", library.settings.questions_per_minute)
    most = library.settings.question_characters
    question = " ".join(asked.question.split())
    if not question or len(question) > most:
        raise QuestionError(f"Please ask a question of up to {most} characters.")
    chosen = library.choose(asked.report_ids)
    key = saved.key_of(question, asked.several_steps, chosen)
    if asked.ask_again:
        saved.drop(library, key)
    elif found := saved.find(library, key):  # free, so it does not touch the daily limits
        log.info("Gave a saved answer")
        return StreamingResponse(events(lambda say: found, chosen), media_type=ONE_JSON_A_LINE)
    set_aside(library)

    def work(say: Callable[[str], None]) -> dict:
        new = answer(question, chosen, asked.several_steps, say)
        saved.save(chosen, key, new)
        return new

    return StreamingResponse(events(work, chosen), media_type=ONE_JSON_A_LINE)


def answer(
    question: str, chosen: ChosenReports, several_steps: bool, say: Callable[[str], None]
) -> dict:
    settings, cost = chosen.library.settings, None
    try:
        partly_private = chosen.some_are_private()  # asked first, so that no paid answer is lost
        if several_steps:

            def think(instructions: str, message: str):
                return ask_model(instructions, message, max_tokens=settings.agent_reply_tokens)

            found = run_agent(question, chosen, think, settings, on_step=say)
        else:

            def write(instructions: str, message: str):
                say("Reading what was found")
                return ask_model(instructions, message)

            say("Searching the chosen reports")
            found = answer_question(question, chosen, write)
        cost = found.reply.cost
        if found.warnings == [NO_ANSWER]:
            raise QuestionError(found.reply.text)  # it says to ask again
        return as_json(found) | {"partly_private": partly_private}
    except LLMError as error:
        cost = error.cost  # 0 if nothing ran, so trying again does not use up their share
        raise
    finally:
        settle(chosen.library, cost)


def events(work: Callable[[Callable[[str], None]], dict], chosen: ChosenReports) -> Iterator[str]:
    """Run the work in a thread, and pass on each event as it comes.

    The work goes on to the end even if the person leaves, so its cost is always counted.
    """
    waiting = SimpleQueue()

    def run() -> None:
        try:
            last = {"answer": work(lambda step: waiting.put({"step": step}))}
        except QuestionError as error:
            last = {"error": str(error)}
        except LLMError as error:
            log.warning("%s", error)
            last = {"error": NO_PROVIDER if isinstance(error, NoProvider) else MODEL_NOT_WORKING}
            if isinstance(error, KeyRefused):
                last = {"error": KEY_REFUSED}
        except StoreError as error:
            log.error("%s", error)
            last = {"error": NOT_WORKING}
        except Exception as error:  # noqa: BLE001
            log_failure("A question failed", error)
            last = {"error": WENT_WRONG}
        waiting.put(last)

    in_background(copy_context().run, run)
    event = {"reports": chosen.ids()}
    yield json.dumps(event) + "\n"
    while "answer" not in event and "error" not in event:
        event = waiting.get()
        yield json.dumps(event, ensure_ascii=False) + "\n"


def as_json(found: Answer) -> dict:
    about = ("id", "report_id", "subject", "period", "report_type", "section")
    return {
        "text": found.reply.text,
        "refused": found.refused,
        "warnings": found.warnings,
        "proved": proved_figures(found),
        "reads_chart": any(map(is_chart, found.sources)),
        "worked_out": [
            {
                "id": r.id,
                "formula": r.formula,
                "notes": r.notes,
                "sources": [c["id"] for c in r.sources],
            }
            for r in found.calculations
        ],
        "sources": [
            {name: chunk[name] for name in (*about, "kind", "page_index", "printed_page", "place")}
            | {"figures": figures_used(found, chunk)}
            for chunk in found.sources
        ],
        "model": found.reply.model,
        "provider": found.reply.provider,
        "cost": found.reply.cost,
        "seconds": round(found.reply.seconds, 1),
    }


def proved_figures(found: Answer) -> list[str]:
    """The figures in the answer that the page may mark as proved.

    Every number was checked against its page, or worked out from numbers that were. One failed
    check is a warning, and then nothing is marked. A model read the charts, so they prove nothing.
    """
    if found.refused or found.warnings or any(map(is_chart, found.sources)):
        return []
    text = DATE.sub("", CITATION.sub("", found.reply.text))
    for name in {chunk["report_type"] for chunk in found.sources}:
        text = text.replace(name, "")  # its digits are not a figure
    figures = dict.fromkeys(whole_numbers(text))
    return [figure for figure in figures if len(figure) > 1 and not YEAR.fullmatch(figure)]


def figures_used(found: Answer, chunk: dict) -> list[str]:
    """The numbers behind the answer, as this passage prints them, for the page to highlight."""
    answer, mark, text = CITATION.sub("", found.reply.text), chunk["decimal_mark"], chunk["text"]
    without_dates = DATE.sub("", answer)
    if found.calculations or numbers_in(without_dates):  # else a date is itself the answer
        answer, text = without_dates, DATE.sub("", text)
    claims = numbers_in(answer)
    claims = {claim for claim in claims if claim >= 10 or claim % 1}  # not the 3 of "3 years"
    for result in found.calculations:
        for figure in result.figures:
            if not figure.result and figure.chunk["id"] == chunk["id"]:
                claims.add(abs(figure.value))
    copied = {text for text in whole_numbers(answer) if len(text) > 1}
    printed, _ = printed_numbers(text, mark)
    return [
        text
        for text, value in printed.items()
        if (text in copied or value in claims) and not YEAR.fullmatch(text)
    ]


# ---------- The daily spending limits ----------


def set_aside(library: Library) -> None:
    """Count the most a question may cost before asking it, so many at once cannot pass the limit."""
    settings = library.settings
    office, person = library.spend(settings.agent_max_cost)
    if office > settings.daily_spending_limit:
        problem = "Today's budget for questions is used up."
    elif person > settings.daily_limit_per_person:
        problem = "You have used your share of today's budget."
    else:
        return
    library.spend(-settings.agent_max_cost)
    raise HTTPException(429, f"{problem} It starts again at midnight UTC.")


def settle(library: Library, cost: float | None) -> None:
    """Replace the amount set aside with the real cost. If that is unknown, the amount stays."""
    if cost is None:
        return
    try:
        library.spend(cost - library.settings.agent_max_cost)
    except StoreError as error:  # the answer is ready, so do not lose it over this
        log.error("The cost was not saved: %s", error)


# ---------- Adding and removing reports ----------


@app.post("/reports", status_code=202)
async def add(
    request: Request,
    library: MyLibrary,
    x_file_name: Annotated[str, Header()],
    x_group: Annotated[str, Header()],
    x_readers: Annotated[str, Header()] = "",
) -> dict:
    """The body is the file itself. Loading goes on afterwards: /reports shows how it went.

    X-Readers is the group that may read it until its pages are marked, if not all of X-Group.
    The headers are percent-encoded. A person's right to add reports is checked before the file
    is read, and reading stops as soon as the file is too large.
    """
    if not library.may_manage_reports:
        raise NotAllowed("You cannot add reports here.")
    name = Path(unquote(x_file_name).replace("\\", "/")).name[:200]
    if reason := REFUSED.get(Path(name).suffix.lower()):
        raise HTTPException(400, reason)
    if Path(name).suffix.lower() not in FILE_TYPES:
        kinds = ", ".join(dict.fromkeys(FILE_TYPES.values()))
        raise HTTPException(400, f"Only these files can be read: {kinds}.")
    settings, state = library.settings, request.app.state
    file = bytearray()
    async for part in request.stream():
        file += part
        if len(file) > settings.upload_megabytes * 1_000_000:
            raise HTTPException(413, f"The file is larger than {settings.upload_megabytes} MB.")
    return await run_in_threadpool(
        save_upload, library, state, name, unquote(x_group), unquote(x_readers), bytes(file)
    )


def save_upload(library: Library, state, name: str, group: str, readers: str, file: bytes) -> dict:
    set_aside(library)
    is_new = False
    try:
        with owner_connection(library.settings) as connection:
            report_id, is_new = begin_report(
                connection,
                library.settings,
                library.username,
                name,
                group,
                file,
                library.spender,
                readers,
            )
    finally:
        if not is_new:
            settle(library, 0)
    state.new_upload.set()
    return {"id": report_id, "is_new": is_new}


def load_uploads(state) -> None:
    """Load waiting files one at a time, for as long as the server runs.

    ponytail: one at a time for each server. Start more servers if files wait too long.
    """

    def pay(username: str, spender: str, cost: float | None) -> None:
        # Someone switched off while the file was read has still spent this.
        library = Library(state.pool, username, state.settings, must_be_active=False)
        library.spender = spender
        settle(library, cost)

    while True:
        state.new_upload.clear()
        if state.stopping.is_set():  # looked at after the clear, or a stop could go unheard
            return
        wait_seconds = CHECK_UPLOADS_SECONDS
        try:
            if state.put_back_at and state.put_back_at <= time.time():
                put_back(state)
            with owner_connection(state.settings) as connection:
                was_busy = load_next(connection, state.settings, pay, embed, ask_model)
                if not was_busy and state.settings.servers == 1:
                    wait_seconds = seconds_until_work(connection, state.put_back_at)
        except StoreError as error:  # /health says what is wrong
            log.warning("%s", error)
            was_busy = False
        except Exception as error:  # noqa: BLE001
            log_failure("Loading a report failed", error)
            was_busy = False
        saved.if_possible(lambda: saved.forget_old(state.pool, state.settings))
        if not was_busy:
            state.new_upload.wait(wait_seconds)


def seconds_until_work(connection: psycopg.Connection, put_back_at: float | None) -> float | None:
    """How long one server alone can leave the database asleep. None if only a new upload ends it."""
    [retry] = connection.execute(
        "select extract(epoch from min(next_try) - now())::float8 from uploads"
    ).fetchone()
    waits = [put_back_at - time.time()] if put_back_at else []
    waits += [retry] if retry is not None else []
    return max(1, min(waits)) if waits else None


def put_back(state) -> None:
    """A public demo as it was at the start. A change made meanwhile starts the clock again."""
    due, state.put_back_at = state.put_back_at, None
    try:
        with owner_connection(state.settings) as connection:
            put_demo_back(connection, state.settings, DEMO_ADMIN)
        log.info("The demo is as it was")
    except NotAllowed as error:
        log.warning("%s", error)
    except Exception:
        state.put_back_at = due  # try again soon
        raise


def check_not_of_demo(library: Library, report_id: int) -> None:
    """Visitors of a public demo may change only what a visitor added."""
    if library.settings.demo_put_back_minutes <= 0:
        return
    with library.connection() as connection:  # sees only what this person may see
        row = connection.execute(
            "select by_visitor from reports where id = %s", [report_id]
        ).fetchone()
    if row and not row["by_visitor"]:
        raise NotAllowed(BELONGS_TO_DEMO)


class Marked(BaseModel):
    first_page: int  # counted from the start of the file, not as printed
    last_page: int
    group: str


@app.get("/reports/{report_id}/pages")
def pages(report_id: int, library: MyLibrary) -> list[dict]:
    """What to choose from when marking private pages."""
    if not library.may_manage_reports:
        raise NotAllowed("You cannot change reports here.")
    return library.pages(report_id)


@app.post("/reports/{report_id}/private-pages", status_code=204)
def mark(report_id: int, marked: Marked, library: MyLibrary) -> None:
    if not library.may_manage_reports:
        raise NotAllowed("You cannot change reports here.")
    check_not_of_demo(library, report_id)
    with owner_connection(library.settings) as connection:
        mark_pages(
            connection,
            library.user_id,
            report_id,
            marked.first_page,
            marked.last_page,
            marked.group,
        )


@app.delete("/reports/{report_id}", status_code=204)
def remove(report_id: int, library: MyLibrary) -> None:
    if not library.may_manage_reports:
        raise NotAllowed("You cannot remove reports here.")
    check_not_of_demo(library, report_id)
    with owner_connection(library.settings) as connection:
        remove_report(connection, library.username, report_id)
