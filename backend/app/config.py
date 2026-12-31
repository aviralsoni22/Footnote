"""Settings, read from environment variables or backend/.env. Nothing else names a model."""

from functools import cache
from pathlib import Path

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND = Path(__file__).resolve().parent.parent
DATA = BACKEND.parent / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,  # an error about one setting would print them all, key included
    )

    openrouter_api_key: SecretStr = SecretStr("")  # SecretStr prints as ***, so logs stay safe
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "mistralai/mistral-5-flash"
    # Send text only to companies that neither keep it nor train on it. These are OpenRouter's own
    # options, so turn it off for another service.
    private_providers_only: bool = True
    llm_timeout_seconds: float = 45  # for one call, tries again included
    llm_reply_tokens: int = 4000  # includes any hidden reasoning, which can be most of it

    # The wording below is the one measured. Changing it would make old scores and vectors stale.
    # Changing the embedding model means rebuilding the index. The question prefix is the wording
    # this model expects, and a model with a short input limit needs a smaller piece size.
    embedding_model: str = "qwen/qwen3-embedding-8b"
    embedding_piece_tokens: int = 8000  # longer tables are embedded in groups of rows
    embedding_question_prefix: str = (
        "Instruct: Given a question about a company's annual report, "
        "retrieve passages that answer it\nQuery: "
    )

    # Limits for one question asked of the agent. It stops at the first one it reaches.
    agent_max_steps: int = 8  # model calls
    agent_max_tool_calls: int = 20
    agent_reply_tokens: int = 4000  # for one step, including any hidden reasoning
    agent_max_tokens: int = 80_000  # in and out, over all steps
    agent_max_cost: float = 0.01  # US dollars
    agent_max_seconds: float = 120

    # Each subject named in a question adds about 9 passages for the model to read.
    max_subjects: int = 5

    # The same question on the same reports gets the saved answer for this long. 0 saves nothing.
    saved_answer_hours: float = 24
    saved_answers_most: int = 10_000  # beyond this, the oldest go first

    upload_megabytes: int = 50
    pdf_pages: int = 1000  # the most in one file. These three count for text files too
    pdf_seconds: int = 300  # to read one and make its pictures
    pdf_memory_mb: int = 1500  # for reading one, on Linux
    # Charts in a PDF are described once, when it is added.
    chart_model: str = "mistralai/mistral-5-flash"  # must accept pictures
    chart_pages: int = 20  # the most pages with charts in one file; 0 reads none
    chart_dollars: float = 0.02  # no further chart is read once a file has cost this much
    upload_tries: int = 3  # if the server stops or the model service is away
    question_characters: int = 1000
    daily_spending_limit: float = 0.25  # US dollars for each office, starting again at midnight UTC

    daily_limit_per_person: float = 0.05  # so that one person cannot use up the whole amount
    # For each address, on a server that strangers can reach. See page_secret.
    logins_per_minute: int = 10
    questions_per_minute: int = 10

    # Turn off where strangers can log in, so that nobody can remove the reports.
    allow_changes: bool = True

    command_line_user: str = "admin"  # whose reports the commands use, as there is no sign-in

    # Passwords. The memory, rounds and lanes are the least that OWASP advises for Argon2id. When one
    # goes up, each password is saved again the next time its owner signs in.
    password_least_characters: int = 15
    password_memory_kib: int = 19_456
    password_rounds: int = 2
    password_lanes: int = 1
    passwords_at_once: int = 4  # how many may be checked together, as each one takes that memory

    # Wrong passwords. After the free tries a person waits 1 second, then 2, 4 and so on. A wait always
    # ends, or else a stranger could shut somebody out by guessing.
    free_tries_per_account: int = 5
    free_tries_per_address: int = 50  # an office often shares one
    longest_wait_seconds: int = 300
    temporary_password_hours: int = 72  # one that an admin made, until its owner chooses their own
    session_hours: float = 12  # then everyone signs in again

    # A demo: the login screen shows accounts that anyone may use. Off unless you ask for it, and always
    # off in a database where a real person has a password.
    demo_login: bool = False
    # Let the demo's Admin change people and types.
    demo_admin: bool = False
    # For a public demo where visitors may change things. This many minutes after the first change, and at
    # each start, the demo goes back to how it was: whatever visitors added is deleted, and until then
    # they cannot change the reports it began with. 0 never does this.
    # ponytail: each server keeps its own time, so use one server for such a demo.
    demo_put_back_minutes: int = 0
    demo_uploads_most: int = 20  # how many reports visitors may have added at the same time

    servers: int = 1  # how many copies of this server share the work
    stop_seconds: int = 120  # how long to let running answers finish before a stop
    # Signs the login cookie. If empty, a new one is made at each start and everyone logs in again.
    session_secret: SecretStr = SecretStr("")
    session_https_only: bool = False  # turn on wherever the site uses https
    # The same long random text as on the web page's side. With it, the server answers only the page,
    # and believes what the page says about a visitor's address. Needed wherever strangers can reach
    # the server.
    page_secret: SecretStr = SecretStr("")

    # The app reads as footnote_app, which sees only what the current person may see. The
    # owner is used only to set up the database, and to add and remove reports. The local database
    # accepts this computer alone, so it needs no password. A hosted one does: put its full address
    # in .env.
    database_url: SecretStr = SecretStr("postgresql://footnote_app@127.0.0.1:5433/footnote")
    database_owner_url: SecretStr = SecretStr("postgresql://footnote_owner@127.0.0.1:5433/footnote")
    database_connections: int = 10
    database_seconds: int = 15  # the longest one query may take

    @model_validator(mode="after")
    def check_public_server(self):
        """Refuse to start half protected."""
        secrets = [self.page_secret.get_secret_value(), self.session_secret.get_secret_value()]
        if secrets[0] and (min(map(len, secrets)) < 32 or secrets[0] == secrets[1]):
            raise ValueError(
                "PAGE_SECRET and SESSION_SECRET must differ and have 32 letters or more."
            )
        if secrets[0] and not self.session_https_only:
            raise ValueError("With PAGE_SECRET, also set SESSION_HTTPS_ONLY=true.")
        strangers_change = secrets[0] and self.demo_login and self.allow_changes
        if strangers_change and self.demo_put_back_minutes <= 0:
            raise ValueError(
                "Strangers could change this demo for good. Set ALLOW_CHANGES=false, or "
                "DEMO_PUT_BACK_MINUTES=60 so that it goes back to how it was."
            )
        if self.servers > 1 and not secrets[1]:
            raise ValueError(
                "With more than one server, set the same SESSION_SECRET on all of them. Otherwise a "
                "login on one is not known on the others."
            )
        return self


@cache
def get_settings() -> Settings:
    return Settings()
