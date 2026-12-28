-- The numbers an embedding model gave for a question, so that asking it about other reports does not
-- wait for that model again. They are the same for everyone, so no rule on who may read them.
create table question_vectors (
    key      text        primary key, -- a hash of the question and the model
    vector   bytea       not null,
    saved_at timestamptz not null default now()
);
create index on question_vectors (saved_at);
grant select, insert on question_vectors to footnote_app;

create or replace function forget_old(hours float8, most int) returns void
language sql volatile security definer set search_path = public, pg_temp as $$
    delete from saved_answers where saved_at <= now() - make_interval(secs => hours * 3600);
    delete from saved_answers where key in (
        select key from saved_answers order by saved_at desc offset most
    );
    delete from question_vectors where saved_at <= now() - make_interval(secs => hours * 3600);
    delete from question_vectors where key in (
        select key from question_vectors order by saved_at desc offset most
    );
$$;
