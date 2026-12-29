-- Signing in. footnote_app cannot read the password table, only run the functions below. A server that
-- never changes reports then needs no other database user.

-- Wrong passwords, for each account and each address, so that several servers count together.
-- "who" is scrambled: people sometimes type a password where the name goes.
create table failed_sign_ins (
    who   text        primary key,
    times int         not null,
    last  timestamptz not null default now()
);

-- Whether real people use this database. The role picker is then off.
create function has_passwords() returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
    select exists (select from passwords)
$$;

-- Counts one more try for each of these, before the password is checked, so that many at the same time
-- all count. Or, after more tries than are free, returns how many seconds to wait. The wait doubles.
create function count_try(callers text[], free int[], longest int) returns int
language plpgsql security definer set search_path = public, pg_temp as $$
declare wait int; begin
    delete from failed_sign_ins where last < now() - interval '1 day';
    -- Always in the same order, so that two servers cannot wait for each other.
    perform from failed_sign_ins where who = any(callers) order by who for update;
    select max(ceil(extract(epoch from last - clock_timestamp())
                    + least(longest, power(2, least(times - most, 20)))))
        into wait from failed_sign_ins join unnest(callers, free) as given(caller, most) on caller = who
        where times >= most;
    if wait > 0 then return wait; end if;
    insert into failed_sign_ins select caller, 1, clock_timestamp()
        from unnest(callers) as caller order by caller
        on conflict (who) do update set times = failed_sign_ins.times + 1, last = excluded.last;
    return 0;
end $$;

-- The password was right. The account starts again. An address only gets this one try back, or else
-- someone with an account of their own could guess for ever.
create function forget_try(account text, address text) returns void
language sql volatile security definer set search_path = public, pg_temp as $$
    delete from failed_sign_ins where who = account;
    update failed_sign_ins set times = greatest(times - 1, 0) where who = address;
$$;

create function saved_password(name text)
returns table (user_id int, hash text, is_temporary boolean, set_at timestamptz)
language sql stable security definer set search_path = public, pg_temp as $$
    select users.id, hash, must_change_password, set_at from users
    join passwords on user_id = users.id where username = name and active
$$;

-- For the current person, and only while the old one is still theirs.
create function replace_password(old_hash text, new_hash text, is_new_password boolean)
returns void language plpgsql security definer set search_path = public, pg_temp as $$
declare person int := nullif(current_setting('app.user_id', true), '')::int; begin
    update passwords set hash = new_hash, set_at = case when is_new_password then now() else set_at end
        where user_id = person and hash = old_hash;
    if found and is_new_password then
        update users set must_change_password = false, session_version = session_version + 1
            where id = person;
    end if;
end $$;

revoke execute on function count_try, forget_try, saved_password, replace_password from public;
grant execute on function count_try, forget_try, saved_password, replace_password to footnote_app;
