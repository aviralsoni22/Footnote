-- Who changed whose access, and when. It can only grow, whoever tries.
create table access_changes (
    id        bigint      generated always as identity primary key,
    office_id int         not null, -- no reference, so that nothing deletes from here
    at        timestamptz not null default now(),
    who       text        not null,
    what      text        not null, -- the person, type or group
    before    text        not null, -- in plain words. Empty for something new
    after     text        not null  -- empty for something deleted
);
create index on access_changes (office_id, id);

create function keep_changes() returns trigger language plpgsql as $$ begin
    raise exception 'The record of access changes cannot be changed or deleted.';
end $$;
create trigger keep_changes before update or delete or truncate on access_changes
    for each statement execute function keep_changes();

alter table users add last_login timestamptz;

create function note_login() returns void
language sql volatile security definer set search_path = public, pg_temp as $$
    update users set last_login = now()
        where id = nullif(current_setting('app.user_id', true), '')::int
$$;
