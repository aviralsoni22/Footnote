-- Each passage carries the group that may read it, so pages can be kept from some of the people who
-- see the rest of the report. The search rows carry a copy, so that no search has to look it up.
--
-- Every passage starts with its report's group, so nothing becomes more open. The app gives a report
-- one group. If someone gave one several, this picks one of them, which is never more open.
alter table passages add group_id int references groups;
alter table vectors  add group_id int;
alter table words    add group_id int;
alter table names    add group_id int references groups; -- of the passage that prints the name

update passages set group_id =
    (select min(group_id) from report_groups where report_id = passages.report_id);
update vectors set group_id = passages.group_id from passages where passages.id = passage_id;
update words   set group_id = passages.group_id from passages where passages.id = passage_id;
update names   set group_id = (
    select min(report_groups.group_id) from reports join report_groups on report_id = reports.id
    where (reports.office_id, reports.code) = (names.office_id, names.code)
);
delete from names where group_id is null; -- of a subject that has no report any more

alter table passages alter group_id set not null;
alter table vectors  alter group_id set not null;
alter table words    alter group_id set not null;
alter table names    alter group_id set not null;

-- Keyword search reads only this index, so the group has to be in it.
alter table words drop constraint words_pkey,
    add primary key (report_id, word, passage_id) include (times, group_id);

-- The copies cannot differ from the passage, whoever changes it.
create function copy_group() returns trigger language plpgsql as $$ begin
    update vectors set group_id = new.group_id where passage_id = new.id;
    update words set group_id = new.group_id
        where report_id = new.report_id and passage_id = new.id;
    return null;
end $$;
create trigger copy_group after update of group_id on passages
    for each row execute function copy_group();

create function my_group_ids() returns setof int
language sql stable security definer set search_path = public, pg_temp as $$
    select group_id from user_groups
    where user_id = nullif(current_setting('app.user_id', true), '')::int
$$;

-- For each of a person's groups, their other groups that leave someone of it out. Only those can
-- keep pages of a report private: marking them for a group that everyone is in would open them.
create function narrower_groups() returns table (wide text, narrow text)
language sql stable security definer set search_path = public, pg_temp as $$
    select wide.name, narrow.name from groups as wide join groups as narrow on narrow.id <> wide.id
    where wide.id in (select my_group_ids()) and narrow.id in (select my_group_ids())
      and exists (
          select from user_groups where group_id = wide.id
              and user_id not in (select user_id from user_groups where group_id = narrow.id)
      )
    order by 1, 2
$$;

-- Whether any of these reports has passages this person may not read. Never which or how many.
create function some_are_private(chosen int[]) returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
    select exists (
        select from passages
        where report_id = any(chosen) and report_id in (select visible_reports())
          and group_id not in (select my_group_ids())
    )
$$;

-- A person must be in the report's group and in the passage's own. As arrays, not "in", because
-- then Postgres guesses the number of rows better: with "in", one search took 80 ms, not 21.
drop policy visible on passages;
drop policy visible on vectors;
drop policy visible on words;
drop policy visible on names;
create policy visible on passages for select using (
    report_id = any(array(select visible_reports())) and group_id = any(array(select my_group_ids()))
);
create policy visible on vectors for select using (
    report_id = any(array(select visible_reports())) and group_id = any(array(select my_group_ids()))
);
create policy visible on words for select using (
    report_id = any(array(select visible_reports())) and group_id = any(array(select my_group_ids()))
);
create policy visible on names for select using (
    (office_id, code) in (select reports.office_id, reports.code from reports)
    and group_id = any(array(select my_group_ids()))
);

-- A person can read the names of their own groups, and no others.
alter table groups enable row level security;
create policy visible on groups for select using (id = any(array(select my_group_ids())));
grant select on groups to footnote_app;

-- Who may read an upload until its pages are marked, if not everyone who sees the report.
alter table uploads add readers_id int references groups;
