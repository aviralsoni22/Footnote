-- The first version of the database. Run by app/migrate.py, as the owner of the tables.
--
-- Two database users: the owner creates and fills the tables, and footnote_app answers questions.
-- footnote_app can only read, and only the reports that the current person may see.

create extension if not exists vector;

do $$ begin
    if not exists (select from pg_roles where rolname = 'footnote_app') then
        create role footnote_app login;
    end if;
end $$;

-- ---------- People ----------

create table offices (
    id   int generated always as identity primary key,
    name text not null unique
);

-- A role is what a person may do. A group is what they may see.
create table roles (
    name               text primary key,
    may_manage_reports boolean not null
);

create table users (
    id        int generated always as identity primary key,
    office_id int  not null references offices,
    username  text not null unique,
    role      text not null references roles
);

create table groups (
    id        int generated always as identity primary key,
    office_id int  not null references offices,
    name      text not null,
    unique (office_id, name)
);

create table user_groups (
    user_id  int not null references users on delete cascade,
    group_id int not null references groups on delete cascade,
    primary key (user_id, group_id)
);

-- ---------- Reports ----------

create table reports (
    id              int generated always as identity primary key,
    office_id       int  not null references offices,
    file_name       text not null,
    state           text not null check (state in ('Loading', 'Ready', 'Needs attention')),
    note            text, -- why it needs attention, or what to check
    file_hash       text, -- to notice the same file uploaded twice
    subject         text, -- what it is about: a company, a department or a topic
    code            text, -- short for the subject, and the same for all reports on it
    report_type     text,
    period          text not null default '', -- such as 2026 or 2026 Q2. Empty if it gives none
    year            int, -- the period's year, to match the years a question names
    embedding_model text, -- vectors from different models cannot be compared
    unique (office_id, code, period, report_type),
    check (state <> 'Ready' or
           num_nulls(subject, code, report_type, embedding_model) = 0)
);

-- What else people call a subject, such as a brand a company is known by. One name, one subject.
create table names (
    office_id int  not null references offices,
    name      text not null check (name = lower(name)),
    code    text not null,
    primary key (office_id, name)
);

-- Uploaded files waiting to be read. A row is a job: any server can take it, it survives a restart,
-- and it is deleted once the report is ready or has failed.
create table uploads (
    report_id int         primary key references reports on delete cascade,
    username  text        not null, -- who added it
    spender   text        not null, -- whose daily limit pays for it
    file      bytea       not null,
    tries     int         not null default 0,
    next_try  timestamptz not null default now()
);

-- Questions the page offers for a report.
create table examples (
    report_id     int     not null references reports on delete cascade,
    title         text    not null,
    question      text    not null,
    several_steps boolean not null,
    primary key (report_id, question)
);

create table report_groups (
    report_id int not null references reports on delete cascade,
    group_id  int not null references groups on delete cascade,
    primary key (report_id, group_id)
);

create table passages (
    id           bigint generated always as identity primary key,
    report_id    int  not null references reports on delete cascade,
    label        text not null, -- what the model cites: code, period, page, number
    kind         text not null check (kind in ('text', 'table')),
    section      text,
    statement    text,
    page_index   int  not null,
    printed_page int,
    word_count   int  not null,
    text         text not null,
    unique (report_id, label)
);

-- A long table has several vectors, one for each group of rows.
create table vectors (
    passage_id bigint not null references passages on delete cascade,
    piece      int    not null,
    report_id  int    not null references reports on delete cascade,
    embedding  halfvec(2000) not null,
    primary key (passage_id, piece)
);
create index on vectors (report_id);

-- How often each word appears in each passage, for keyword search.
create table words (
    report_id  int    not null references reports on delete cascade,
    word       text   not null,
    passage_id bigint not null, -- no foreign key: rows are only ever deleted by report
    times      int    not null,
    primary key (report_id, word, passage_id) include (times)
);

-- What the models have cost by day: one row for each person, and one for the whole office, where
-- the person is empty. The app only reaches it through spend().
create table spending (
    office_id int     not null references offices,
    day       date    not null,
    person    text    not null,
    dollars   numeric not null,
    primary key (office_id, day, person)
);

-- ---------- Who may see what ----------

-- The app names the person at the start of each transaction. With no person there are no reports.
-- "security definer" lets this function read the group tables, which footnote_app cannot.
create function visible_reports() returns setof int
language sql stable security definer set search_path = public, pg_temp as $$
    -- Only a person who manages reports sees one that is not ready.
    select reports.id
    from users
    join user_groups on user_groups.user_id = users.id
    join report_groups on report_groups.group_id = user_groups.group_id
    join reports on reports.id = report_groups.report_id and reports.office_id = users.office_id
    join roles on roles.name = users.role
    where (reports.state = 'Ready' or roles.may_manage_reports)
      and users.id = nullif(current_setting('app.user_id', true), '')::int
$$;

create function my_groups() returns setof text
language sql stable security definer set search_path = public, pg_temp as $$
    select name from groups join user_groups on group_id = groups.id
    where user_id = nullif(current_setting('app.user_id', true), '')::int
$$;

-- The groups that can see a report, if the current person can see it.
create function groups_of(report int) returns text[]
language sql stable security definer set search_path = public, pg_temp as $$
    select array_agg(name order by name) from report_groups join groups on groups.id = group_id
    where report_id = report and report in (select visible_reports())
$$;

-- Adds to today's spending, and returns the new totals: the office's, then the person's.
create function spend(amount numeric, who text) returns numeric[]
language sql volatile security definer set search_path = public, pg_temp as $$
    with added as (
        insert into spending
        select office_id, current_date, person, amount from users, unnest(array['', who]) as person
        where id = nullif(current_setting('app.user_id', true), '')::int
        on conflict (office_id, day, person)
        do update set dollars = spending.dollars + excluded.dollars
        returning person, dollars
    )
    select array_agg(dollars order by person) from added
$$;

alter table reports  enable row level security;
alter table passages enable row level security;
alter table vectors  enable row level security;
alter table words    enable row level security;
alter table examples enable row level security;
alter table names    enable row level security;

create policy visible on reports  for select using (id        in (select visible_reports()));
create policy visible on passages for select using (report_id in (select visible_reports()));
create policy visible on vectors  for select using (report_id in (select visible_reports()));
create policy visible on examples for select using (report_id in (select visible_reports()));
create policy visible on words    for select using (report_id in (select visible_reports()));

-- The name of a subject whose reports are all hidden is hidden too.
create policy visible on names for select using (
    (office_id, code) in (select reports.office_id, reports.code from reports)
);

grant usage on schema public to footnote_app;
grant select on reports, passages, vectors, words, names, examples to footnote_app;
grant select (id, username, role) on users to footnote_app;
grant select on roles to footnote_app;
