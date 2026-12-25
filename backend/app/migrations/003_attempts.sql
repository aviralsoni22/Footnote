-- How often each visitor logs in or asks, by the minute, so that one cannot do it without end.
-- "who" is a scrambled address, never the address itself.
create table attempts (
    who    text        not null,
    what   text        not null,
    minute timestamptz not null,
    times  int         not null,
    primary key (who, what, minute)
);

-- Counts one more, forgets old ones, and returns how many there were in this minute.
create function count_attempt(visitor text, kind text) returns int
language sql volatile security definer set search_path = public, pg_temp as $$
    delete from attempts where minute < now() - interval '1 hour';
    insert into attempts values (visitor, kind, date_trunc('minute', now()), 1)
    on conflict (who, what, minute) do update set times = attempts.times + 1
    returning times
$$;
