-- Answers are kept for a while, so that the same question does not wait for the model again.
-- The question itself is never stored, only a hash of it (see app/saved.py).
create table saved_answers (
    key      text        primary key,
    groups   int[]       not null, -- all the groups of the person who asked, no more and no fewer
    reports  int[]       not null, -- those the person chose
    cited    bigint[]    not null, -- the passages behind the answer
    answer   jsonb       not null,
    saved_at timestamptz not null default now()
);
create index on saved_answers (saved_at);

-- Only people with exactly the same groups share an answer, and only while they may still read every
-- passage it cites. The app user reads "passages" here under its own rule, so this cannot be wider.
alter table saved_answers enable row level security;
create policy visible on saved_answers using (
    groups = array(select id from my_group_ids() as id order by id)
    and cardinality(cited) > 0
    and cardinality(cited) = (select count(*) from passages where passages.id = any(cited))
);
grant select, insert, delete on saved_answers to footnote_app;

-- A replaced report gets a new id. Any other change to who may read a report changes its version. Both
-- are part of the key, so an answer that was still being written cannot be found afterwards either.
alter table reports add version int not null default 1;

create function forget_answers() returns trigger language plpgsql as $$ begin
    delete from saved_answers where old.id = any(reports);
    return null;
end $$;
create trigger forget_answers after delete or update of version on reports
    for each row execute function forget_answers();

create function pages_changed() returns trigger language plpgsql as $$ begin
    update reports set version = version + 1 where id in (select report_id from changed);
    return null;
end $$;
create trigger pages_changed after update on passages referencing new table as changed
    for each statement execute function pages_changed();

create function groups_changed() returns trigger language plpgsql as $$ begin
    update reports set version = version + 1 where id in (old.report_id, new.report_id);
    return null;
end $$;
create trigger groups_changed after insert or update or delete on report_groups
    for each row execute function groups_changed();

-- Deletes what is too old, and the oldest of what is too much. Anyone's, so it runs as the owner.
create function forget_old(hours float8, most int) returns void
language sql volatile security definer set search_path = public, pg_temp as $$
    delete from saved_answers where saved_at <= now() - make_interval(secs => hours * 3600);
    delete from saved_answers where key in (
        select key from saved_answers order by saved_at desc offset most
    );
$$;
