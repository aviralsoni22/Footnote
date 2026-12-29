-- Real accounts: people with a password of their own. The demo's people have none, so with the role
-- picker off nobody can sign in as them.
alter table roles add may_manage_people boolean not null default false;
update roles set may_manage_people = true where name = 'Admin';

alter table users
    add active               boolean not null default true, -- people are switched off, never deleted
    add must_change_password boolean not null default false,
    -- Part of the login cookie. It goes up when a password or somebody's rights change, or the person is
    -- switched off, so every cookie they had stops working.
    add session_version      int     not null default 1;
grant select (active, must_change_password, session_version) on users to footnote_app;

-- In a table of their own that footnote_app cannot read, so no mistake in a query can show one.
create table passwords (
    user_id int         primary key references users on delete cascade,
    hash    text        not null, -- Argon2id, with its settings and salt
    set_at  timestamptz not null default now()
);

-- A person who is switched off is in no group, so an answer still being written sees nothing more.
create or replace function my_group_ids() returns setof int
language sql stable security definer set search_path = public, pg_temp as $$
    select group_id from user_groups join users on users.id = user_id
    where active and user_id = nullif(current_setting('app.user_id', true), '')::int
$$;

create or replace function my_groups() returns setof text
language sql stable security definer set search_path = public, pg_temp as $$
    select name from groups where id in (select my_group_ids())
$$;

create or replace function visible_reports() returns setof int
language sql stable security definer set search_path = public, pg_temp as $$
    -- Only a person who manages reports sees one that is not ready.
    select reports.id
    from users
    join user_groups on user_groups.user_id = users.id
    join report_groups on report_groups.group_id = user_groups.group_id
    join reports on reports.id = report_groups.report_id and reports.office_id = users.office_id
    join roles on roles.name = users.role
    where (reports.state = 'Ready' or roles.may_manage_reports) and users.active
      and users.id = nullif(current_setting('app.user_id', true), '')::int
$$;
