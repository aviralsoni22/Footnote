-- A picture of each page of a PDF report, to show beside an answer.

create table page_pictures (
    report_id  int   not null references reports on delete cascade,
    page_index int   not null,
    picture    bytea not null, -- PNG
    primary key (report_id, page_index)
);

-- A picture shows the whole page, so it is only for people who may read every passage on it.
create function page_is_open(report int, page int) returns boolean
language sql stable security definer set search_path = public, pg_temp as $$
    select report in (select visible_reports()) and coalesce((
        select bool_and(group_id in (select my_group_ids())) from passages
        where report_id = report and page_index = page
    ), false)
$$;

alter table page_pictures enable row level security;
create policy visible on page_pictures for select using (page_is_open(report_id, page_index));
grant select on page_pictures to footnote_app;
