"""Every route, as each role, against a real Postgres. Models are stand-ins."""

import json
import threading
import time
from collections import namedtuple

import openai
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import database as app_database
from app import llm, server
from app.ask import Answer
from app.config import Settings
from app.database import StoreError
from app.llm import KeyRefused, LLMError, NoProvider, NoReply, Reply
from app.load import DEMO
from tests.test_database import SETTINGS, VECTORS, database, owner  # noqa: F401, they are fixtures
from tests.test_upload import annual_report, fake_embed

PAGE = {"loc": "Revenue was 331,839 million [ACME-2026-1-1]."}
Vectors = namedtuple("Vectors", "vectors")


def model(text, cost=0.001):
    return lambda instructions, message, **options: Reply(text, "fake", "fake", 9, 9, cost, 0.1)


def broken(error):
    def fail(*given, **options):
        raise error

    return fail


@pytest.fixture
def client(owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(server, "embed", fake_embed)
    monkeypatch.setattr(server, "ask_model", model(PAGE["loc"]))
    monkeypatch.setattr(app_database, "embed", lambda *given, **options: Vectors(VECTORS[:1]))
    with TestClient(server.app, raise_server_exceptions=False) as client:
        yield client


PASSWORDS = {person["username"]: person["password"] for person in DEMO["people"]}


def log_in(client, username):
    typed = {"username": username, "password": PASSWORDS[username]}
    response = client.post("/sign-in", json=typed)
    assert response.status_code == 200
    return response


def report_ids(owner):  # noqa: F811
    return dict(owner.execute("select code, id from reports").fetchall())


def ask(client, ids, question="What was Acme's revenue?", **more):
    response = client.post("/ask", json={"question": question, "report_ids": ids, **more})
    if response.status_code != 200:
        return response.status_code, response.json()["detail"]
    return [json.loads(line) for line in response.text.splitlines()]


def spent(owner):  # noqa: F811
    row = owner.execute("select dollars from spending where person = ''").fetchone()
    return float(row[0]) if row else 0


# ---------- Health and login ----------


def test_health(client, monkeypatch):
    assert client.get("/health").json() == {"status": "ok"}
    monkeypatch.setattr(server.app.state.pool, "connection", broken(StoreError("run docker")))
    response = client.get("/health")
    assert response.status_code == 503
    assert "docker" not in response.text


def test_a_server_without_its_database_is_alive_but_not_ready(client, monkeypatch):
    monkeypatch.setattr(server.app.state.pool, "connection", broken(StoreError("away")))
    assert client.get("/alive").json() == {"status": "ok"}
    assert client.get("/health").status_code == 503


def test_a_restarted_database_costs_nobody_an_error(client, owner):  # noqa: F811
    log_in(client, "employee")
    assert client.get("/reports").status_code == 200
    closed = owner.execute(
        "select count(pg_terminate_backend(pid, 5000)) from pg_stat_activity "
        "where datname = current_database() and usename = 'footnote_app'"
    ).fetchone()
    assert closed[0] > 0
    assert client.get("/reports").status_code == 200


def test_a_stop_waits_for_a_running_answer(owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(app_database, "embed", lambda *given, **options: Vectors(VECTORS[:1]))
    asked = threading.Event()

    def slow(*given, **options):
        asked.set()
        time.sleep(0.5)
        return model(PAGE["loc"], cost=0.003)(*given)

    monkeypatch.setattr(server, "ask_model", slow)
    with TestClient(server.app) as client:
        log_in(client, "employee")
        library = server.Library(server.app.state.pool, "employee", SETTINGS)
        server.set_aside(library)
        chosen = library.choose([report_ids(owner)["ACME"]])
        # The person leaves after the first line, so only the server knows about the answer.
        next(server.events(lambda say: server.answer("Revenue?", chosen, False, say), chosen))
        assert asked.wait(5)
    assert spent(owner) == pytest.approx(0.003)


def test_a_stop_does_not_wait_for_ever(owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        server, "get_settings", lambda: SETTINGS.model_copy(update={"stop_seconds": 0})
    )
    free = threading.Event()
    started = time.perf_counter()
    with TestClient(server.app):
        server.in_background(free.wait, 20)
    assert time.perf_counter() - started < 10
    free.set()


def test_several_servers_need_one_session_secret():
    with pytest.raises(ValueError, match="same SESSION_SECRET"):
        Settings(_env_file=None, servers=2)
    assert Settings(_env_file=None, servers=2, session_secret="s" * 32).servers == 2


def test_every_other_route_needs_a_login(client):
    calls = [("get", "/me"), ("get", "/reports"), ("get", "/reports/1/pages/1")]
    calls += [("delete", "/reports/1"), ("post", "/ask"), ("post", "/reports")]
    for method, path in calls:
        assert client.request(method, path).status_code == 401, path


def test_login_and_logout(client):
    log_in(client, "manager")
    me = client.get("/me").json()
    assert ".html" in me["file_types"] and me["upload_megabytes"] > 0
    assert me["role"] == "Report manager"
    assert me["groups"] == ["Everyone", "Finance"]
    assert me["may_manage_reports"]
    client.post("/logout")
    assert client.get("/me").status_code == 401


def test_a_changed_cookie_is_refused(client):
    log_in(client, "employee")
    cookie = client.cookies["session"]
    client.cookies.clear()
    client.cookies.set("session", "x" + cookie[1:])
    assert client.get("/me").status_code == 401


def test_a_login_ends(client, monkeypatch):
    log_in(client, "employee")
    later = time.time() + SETTINGS.session_hours * 60 * 60 + 1
    monkeypatch.setattr(server.time, "time", lambda: later)
    assert client.get("/reports").status_code == 401


def test_other_rights_end_a_login(client, owner):  # noqa: F811
    log_in(client, "employee")
    owner.execute("update users set session_version = session_version + 1")
    assert client.get("/reports").status_code == 401


def test_another_site_cannot_change_anything(client):
    log_in(client, "employee")
    for site in ("cross-site", "same-site"):
        assert client.post("/logout", headers={"sec-fetch-site": site}).status_code == 403
    assert client.post("/logout", headers={"sec-fetch-site": "same-origin"}).status_code == 204


def test_the_cookie_is_out_of_reach_of_scripts_and_other_sites(client):
    response = log_in(client, "employee")
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


# ---------- Reading ----------


def test_each_role_lists_and_reads_only_its_own_reports(client, owner):  # noqa: F811
    ids = report_ids(owner)
    seen = {"employee": {"ACME", "KO"}, "manager": {"ACME", "KO", "BUDG"}}
    for username, codes in seen.items():
        log_in(client, username)
        assert {report["code"] for report in client.get("/reports").json()} == codes
        for code, number in ids.items():
            status = client.get(f"/reports/{number}/pages/1").status_code
            assert status == (200 if code in codes else 404)
    assert client.get(f"/reports/{ids['ACME']}/pages/99").status_code == 404
    page = client.get(f"/reports/{ids['ACME']}/pages/1").json()
    assert page["subject"] == "Acme Inc."
    assert [passage["id"] for passage in page["passages"]] == [
        f"ACME-2026-1-{n}" for n in (1, 2, 3)
    ]


# ---------- Asking ----------


def test_an_answer_arrives_step_by_step_with_its_page(client, owner):  # noqa: F811
    log_in(client, "employee")
    acme = report_ids(owner)["ACME"]
    first, *steps, last = ask(client, [acme])
    assert first == {"reports": [acme]}
    assert [*steps] == [
        {"step": "Searching the chosen reports"},
        {"step": "Reading what was found"},
    ]
    [source] = last["answer"]["sources"]
    assert source["figures"] == ["331,839"]
    assert last["answer"]["proved"] == ["331,839"]
    assert (source["report_id"], source["page_index"]) == (acme, 1)
    assert last["answer"]["warnings"] == []
    assert spent(owner) == pytest.approx(0.001)


@pytest.mark.parametrize(
    ("answer", "marked"),
    [
        ("On June 30, 2026 it had 223,000 people.", ["223,000"]),
        ("On 30 June it had 223,000 people.", ["223,000"]),
        ("Its year ends on June 30, 2026.", ["30"]),  # the date is the answer
        ("It opened 30 shops.", ["30"]),
        ("On 30.06.2026 it had 223,000 people.", ["223,000"]),
        ("On May 5, 1,250 people left.", ["1,250"]),
    ],
)
def test_a_date_is_not_marked_as_a_figure(answer, marked):
    text = "As of June 30, 2026, we employed 223,000 people. 1,250 left. We opened 30 shops."
    if "shops" not in answer:
        text = text.replace(" We opened 30 shops.", "")
    found = Answer(Reply(answer, "fake", "fake", 1, 1, 0, 0), False, [], [])
    assert server.figures_used(found, {"id": "A-1", "text": text, "decimal_mark": "."}) == marked


@pytest.mark.parametrize(
    ("answer", "refused", "warnings", "proved"),
    [
        ("On June 30, 2026 it kept $1,250 million, or 4.5% [A-1].", False, [], ["1,250", "4.5"]),
        ("The 10-K for 2026 names 7 shops [A-1].", False, [], []),
        ("It kept 1,250 and 999 [A-1].", False, ["gives 999, which is not there"], []),
        ("It kept 1 250 million [A-1].", False, [], ["1 250"]),  # whole, not 250 alone
        ("NOT FOUND: only 1,250 is given.", True, [], []),
    ],
)
def test_only_checked_figures_count_as_proved(answer, refused, warnings, proved):
    reply = Reply(answer, "fake", "fake", 1, 1, 0, 0)
    found = Answer(reply, refused, [{"report_type": "10-K"}], warnings)
    assert server.proved_figures(found) == proved


def test_a_figure_with_an_unconfirmed_year_is_not_proved(client, owner, monkeypatch):  # noqa: F811
    log_in(client, "employee")
    owner.execute("update reports set decimal_mark = '.'")
    figures = [
        {"label": label, "value": value, "unit": unit, "period": "2026", "id": passage}
        for label, value, unit, passage in (
            ("revenue", "331,839", "million", "ACME-2026-1-1"),  # neither passage names a year
            ("total assets", "5", "", "ACME-2026-1-3"),
        )
    ]
    request = json.dumps({"calculations": [{"operation": "ratio", "figures": figures}] * 2})
    monkeypatch.setattr(server, "ask_model", model(request))
    answer = ask(client, [report_ids(owner)["ACME"]])[-1]["answer"]
    assert "times" in answer["text"]
    assert answer["proved"] == []  # so no green line and no yellow marks
    assert len(answer["warnings"]) == len(set(answer["warnings"])) == 2
    assert "331,839 for 2026, but we could not confirm the year" in answer["warnings"][0]


def test_the_agent_shows_its_steps(client, owner, monkeypatch):  # noqa: F811
    log_in(client, "employee")
    read = {"tool": "statement", "subject": "ACME", "which": "balance sheet"}
    replies = [{"tools": [read]}, {"answer": "Total assets were 5 [ACME-2026-1-3]."}]
    monkeypatch.setattr(
        server, "ask_model", lambda *given, **o: model(json.dumps(replies.pop(0)))(*given)
    )
    events = ask(client, [report_ids(owner)["ACME"]], several_steps=True)
    assert events[1] == {"step": "Read the balance sheet of ACME"}
    assert events[-1]["answer"]["text"].startswith("Total assets were 5")
    assert spent(owner) == pytest.approx(0.002)


def test_a_hidden_report_never_reaches_the_model(client, owner, monkeypatch):  # noqa: F811
    log_in(client, "employee")
    ids, read = report_ids(owner), []

    def spy(instructions, message, **options):
        read.append(message)
        return model("NOT FOUND: nothing.")(instructions, message)

    monkeypatch.setattr(server, "ask_model", spy)
    assert ask(client, [ids["PAY"]])[0] == 400
    events = ask(client, [ids["PAY"], ids["ACME"]], "What is the revenue bonus?")
    assert events[0] == {"reports": [ids["ACME"]]}
    assert "777" not in "".join(read)
    assert "331,839" in "".join(read)


def test_bad_questions_are_refused_before_anything_is_spent(client, owner):  # noqa: F811
    log_in(client, "employee")
    acme = report_ids(owner)["ACME"]
    assert ask(client, [])[0] == 400
    assert ask(client, [acme], "  ")[0] == 400
    assert ask(client, [acme], "x" * 1001)[0] == 400
    assert spent(owner) == 0


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (LLMError("Check OPENROUTER_API_KEY"), "The model did not answer"),
        (StoreError("start Docker Desktop"), "cannot reach its reports"),
        (RuntimeError("C:/secret"), "Something went wrong"),
    ],
)
def test_failures_give_a_plain_message(client, owner, monkeypatch, error, says):  # noqa: F811
    log_in(client, "employee")
    monkeypatch.setattr(server, "ask_model", broken(error))
    last = ask(client, [report_ids(owner)["ACME"]])[-1]
    assert says in last["error"]
    assert str(error) not in last["error"]
    assert spent(owner) == pytest.approx(0.01)  # the cost is unknown, so the full amount stays


def test_a_cut_off_reply_asks_the_person_to_try_again(client, owner, monkeypatch):  # noqa: F811
    log_in(client, "employee")
    partial = Reply("Rev", "fake", "fake", 9, 4000, 0.002, 9.0)
    monkeypatch.setattr(server, "ask_model", broken(NoReply("Please ask again.", partial)))
    last = ask(client, [report_ids(owner)["ACME"]])[-1]
    assert last == {"error": "Please ask again."}
    assert spent(owner) == pytest.approx(0.002)


def test_many_questions_at_once_cannot_pass_the_daily_limit(client, owner, monkeypatch):  # noqa: F811
    log_in(client, "employee")
    client.app.state.settings = SETTINGS.model_copy(
        update={"daily_spending_limit": 0.03, "daily_limit_per_person": 1}
    )
    ready = threading.Barrier(3, timeout=10)

    def wait(*given, **options):
        ready.wait()  # so three are running at the same moment
        return model(PAGE["loc"], cost=0.01)(*given)

    monkeypatch.setattr(server, "ask_model", wait)
    acme, results = report_ids(owner)["ACME"], []
    threads = [
        threading.Thread(target=lambda: results.append(ask(client, [acme]))) for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    refused = [result for result in results if result[0] == 429]
    assert len(refused) == 5
    assert "budget" in refused[0][1]
    assert spent(owner) == pytest.approx(0.03)


def test_one_person_cannot_use_up_the_budget_of_everyone(client, owner):  # noqa: F811
    client.app.state.settings = SETTINGS.model_copy(update={"daily_limit_per_person": 0.01})
    log_in(client, "employee")
    acme = report_ids(owner)["ACME"]
    assert ask(client, [acme])[-1]["answer"]
    client.post("/logout")
    log_in(client, "manager")  # switching roles does not start it again
    status, problem = ask(client, [acme], "And now?")
    assert (status, "your share" in problem) == (429, True)
    client.cookies.clear()  # someone else
    log_in(client, "employee")
    assert ask(client, [acme], "Another question?")[-1]["answer"]  # the first is saved, so free
    assert spent(owner) == pytest.approx(0.002)


def test_one_slow_call_is_given_up(monkeypatch):
    monkeypatch.setattr(
        llm, "get_settings", lambda: Settings(_env_file=None, llm_timeout_seconds=0.05)
    )
    started = time.perf_counter()
    with pytest.raises(LLMError, match="too long"):
        llm.in_time(lambda: time.sleep(0.5))
    assert time.perf_counter() - started < 0.4
    with pytest.raises(openai.OpenAIError):  # other errors still come through
        llm.in_time(broken(openai.OpenAIError("no")))


# ---------- Strangers ----------

SECRETS = {"page_secret": "p" * 32, "session_secret": "s" * 32, "session_https_only": True}


def public(client, **more):
    """As on the internet, behind our page."""
    client.app.state.settings = SETTINGS.model_copy(
        update={name: SecretStr(v) if "secret" in name else v for name, v in SECRETS.items()} | more
    )


def from_page(client, address, secret="p" * 32):
    client.headers |= {"X-Page-Secret": secret, "X-Visitor-Address": address}


def test_a_public_server_answers_only_our_page(client):
    public(client)
    assert client.get("/health").status_code == 200  # for the host's own checks
    for secret in ("", "wrong", "é"):
        headers = {"X-Page-Secret": secret.encode(), "X-Visitor-Address": "1.1.1.1"}
        assert client.get("/demo-accounts", headers=headers).status_code == 403
    from_page(client, "1.1.1.1")
    log_in(client, "employee")


def test_clearing_cookies_does_not_start_the_daily_share_again(client, owner):  # noqa: F811
    public(client, daily_limit_per_person=0.01)
    acme = report_ids(owner)["ACME"]
    # The second is the first in another form. The last two are one home.
    addresses = ["1.1.1.1", "::ffff:1.1.1.1", "2.2.2.2", "2001:db8::1", "2001:db8::2"]
    results = []
    for address in addresses:
        client.cookies.clear()
        from_page(client, address)
        log_in(client, "employee")
        # A new question each time, because a saved answer is free.
        results.append(ask(client, [acme], f"From {address}?")[0] == 429)
    assert results == [False, True, False, False, True]
    kept = str(owner.execute("select person from spending").fetchall())
    assert "1.1.1.1" not in kept


def test_logins_and_questions_are_limited_by_the_minute(client, owner):  # noqa: F811
    time.sleep(max(0, time.time() % 60 - 50))  # not across the end of a minute
    public(client, logins_per_minute=2, questions_per_minute=2, daily_limit_per_person=1)
    acme = report_ids(owner)["ACME"]
    from_page(client, "1.1.1.1")
    codes = [
        client.post("/sign-in", json={"username": "x", "password": "x"}).status_code
        for _ in range(3)
    ]
    assert codes == [403, 403, 429]
    from_page(client, "2.2.2.2")
    log_in(client, "employee")
    results = [ask(client, [acme]) for _ in range(3)]
    assert results[2][0] == 429
    assert "wait a minute" in results[2][1]
    owner.execute("update attempts set minute = minute - interval '2 hours'")
    assert ask(client, [acme])[-1]["answer"]
    assert owner.execute("select count(*) from attempts").fetchone()[0] == 1  # old ones are gone


def test_a_huge_question_is_turned_away_unread(client):
    log_in(client, "employee")
    body = b" " * 200_000
    assert client.post("/ask", content=body).status_code == 413
    assert client.post("/ask", content=iter([body])).status_code == 411  # does not say how long


def test_a_public_server_does_not_start_half_protected():
    Settings(_env_file=None, **SECRETS)
    for change in (
        {"session_secret": ""},
        {"page_secret": "short"},
        {"page_secret": "s" * 32},
        {"session_https_only": False},
    ):
        with pytest.raises(ValueError, match="PAGE_SECRET") as error:
            Settings(_env_file=None, openrouter_api_key="test-key", **(SECRETS | change))
        assert "test-key" not in str(error.value)
        assert "s" * 32 not in str(error.value)


def test_no_private_provider_is_said_plainly(client, owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "ask_model", broken(NoProvider("no one")))
    log_in(client, "employee")
    acme = report_ids(owner)["ACME"]
    for several_steps in (False, True):
        last = ask(client, [acme], several_steps=several_steps)[-1]
        assert "try again in a minute" in last["error"], last
    assert spent(owner) == 0


def test_a_refused_key_is_said_plainly_and_costs_nobody_anything(client, owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "ask_model", broken(KeyRefused("Check OPENROUTER_API_KEY")))
    log_in(client, "employee")
    for several_steps in (False, True):
        last = ask(client, [report_ids(owner)["ACME"]], several_steps=several_steps)[-1]
        assert last == {"error": server.KEY_REFUSED}
    assert spent(owner) == 0


# ---------- Adding and removing ----------


def send(client, content, name="GOOGL.html", group="Everyone"):
    return client.post("/reports", content=content, headers={"X-File-Name": name, "X-Group": group})


def loaded(client, report_id):
    for _ in range(100):
        report = next(r for r in client.get("/reports").json() if r["id"] == report_id)
        if report["state"] != "Loading":
            return report
        time.sleep(0.05)
    raise AssertionError("still loading")


def test_a_manager_adds_a_report_asks_about_it_and_removes_it(client, owner, tmp_path):  # noqa: F811
    log_in(client, "manager")
    response = send(client, annual_report(tmp_path).read_bytes(), "My%20report.html")
    assert response.status_code == 202
    report = loaded(client, response.json()["id"])
    assert (report["state"], report["file_name"]) == ("Ready", "My report.html")
    assert report["groups"] == ["Everyone"]
    assert ask(client, [report["id"]], "Alphabet revenue?")[-1]["answer"]
    texts = [p["text"] for p in client.get(f"/reports/{report['id']}/pages/1").json()["passages"]]
    assert "| Revenues | 350 |" in "\n".join(texts)
    assert "fiscal year 2026" not in "\n".join(texts)  # our own line, not the report's
    assert client.delete(f"/reports/{report['id']}").status_code == 204
    assert client.get(f"/reports/{report['id']}/pages/1").status_code == 404


def test_what_someone_switched_off_has_spent_still_counts(client, owner, tmp_path, monkeypatch):  # noqa: F811
    def switch_off(*given, **options):
        owner.execute("update users set active = false where username = 'manager'")
        return fake_embed(*given, **options)

    monkeypatch.setattr(server, "embed", switch_off)
    log_in(client, "manager")
    report_id = send(client, annual_report(tmp_path).read_bytes()).json()["id"]
    log_in(client, "admin")
    assert loaded(client, report_id)["state"] == "Ready"
    for _ in range(100):  # the amount set aside is replaced by the real cost, just after
        if 0 < spent(owner) < SETTINGS.agent_max_cost:
            break
        time.sleep(0.05)
    assert 0 < spent(owner) < SETTINGS.agent_max_cost


def test_who_may_add_and_remove(client, owner):  # noqa: F811
    ids = report_ids(owner)
    log_in(client, "employee")
    assert send(client, b"%PDF", "x.pdf").status_code == 403  # refused before the file is looked at
    assert client.delete(f"/reports/{ids['ACME']}").status_code == 403
    log_in(client, "manager")
    old = send(client, b"words", "old.doc")
    assert old.status_code == 400 and "save it as .docx or PDF" in old.json()["detail"]
    assert send(client, b"<html/>", group="Leadership").status_code == 403
    assert client.delete(f"/reports/{ids['PAY']}").status_code == 403
    assert report_ids(owner) == ids
    assert spent(owner) == 0


def test_a_public_demo_can_turn_off_changes(client, owner):  # noqa: F811
    client.app.state.settings = SETTINGS.model_copy(update={"allow_changes": False})
    ids = report_ids(owner)
    log_in(client, "admin")
    assert not client.get("/me").json()["may_manage_reports"]
    assert send(client, b"<html/>").status_code == 403
    assert client.delete(f"/reports/{ids['ACME']}").status_code == 403
    assert report_ids(owner) == ids


def test_examples_are_only_for_reports_the_person_can_see(client, owner):  # noqa: F811
    ids = report_ids(owner)
    for code in ("ACME", "PAY"):
        owner.execute("insert into examples values (%s, %s, 'Q?', false)", [ids[code], code])
    for username, titles in (("employee", ["ACME"]), ("admin", ["ACME", "PAY"])):
        log_in(client, username)
        assert [example["title"] for example in client.get("/examples").json()] == titles


def test_files_that_cannot_be_used(client, owner, monkeypatch):  # noqa: F811
    log_in(client, "manager")
    assert send(client, b"PK", "report.xlsx").status_code == 400
    broken_file = loaded(client, send(client, b"not a page").json()["id"])
    assert broken_file["state"] == "Needs attention"
    assert "could not be read" in broken_file["note"]
    client.app.state.settings = SETTINGS.model_copy(update={"upload_megabytes": 0})
    assert send(client, b"<html/>").status_code == 413


def test_the_same_file_twice_is_paid_for_once(client, owner, tmp_path):  # noqa: F811
    log_in(client, "manager")
    file = annual_report(tmp_path).read_bytes()
    first, second = send(client, file).json(), send(client, file).json()
    assert (first["is_new"], second) == (True, {"id": first["id"], "is_new": False})
    assert loaded(client, first["id"])["state"] == "Ready"
    for _ in range(100):  # the cost is saved just after the report is ready
        if spent(owner) < 0.01:
            break
        time.sleep(0.05)
    assert spent(owner) == pytest.approx(0.001)


def test_logs_have_a_request_id_and_no_private_text(client, owner, monkeypatch, capsys):  # noqa: F811
    server.set_up_logs()  # so that it writes to what this test reads
    log_in(client, "manager")
    monkeypatch.setattr(server, "ask_model", broken(RuntimeError("salary is 98,000")))
    response = client.post(
        "/ask", json={"question": "Secret revenue?", "report_ids": [report_ids(owner)["ACME"]]}
    )
    send(client, b"private text", "secret-plan.html")
    logs = capsys.readouterr().err
    lines = [line for line in logs.splitlines() if response.headers["X-Request-Id"] in line]
    assert any("POST /ask 200" in line for line in lines)
    assert any("A question failed: RuntimeError" in line for line in lines)
    for private in ("98,000", "Secret", "secret-plan", "private text"):
        assert private not in logs
