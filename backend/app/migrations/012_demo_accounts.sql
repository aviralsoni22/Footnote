-- The demo's accounts sign in like everyone else. Their passwords are shown on the login screen, so they
-- work only in a demo: never without DEMO_LOGIN, and never where a real person has a password.
alter table users add is_dummy boolean not null default false;
grant select (is_dummy) on users to footnote_app;

-- Whether real people use this database.
create or replace function has_passwords() returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
    select exists (select from passwords join users on id = user_id where not is_dummy)
$$;

drop function saved_password(text); -- it returns one more thing now
create function saved_password(name text)
returns table (user_id int, hash text, is_temporary boolean, set_at timestamptz, is_dummy boolean)
language sql stable security definer set search_path = public, pg_temp as $$
    select users.id, hash, must_change_password, set_at, users.is_dummy from users
    join passwords on user_id = users.id
    where username = name and active and not (users.is_dummy and has_passwords())
$$;
revoke execute on function saved_password from public;
grant execute on function saved_password to footnote_app;
