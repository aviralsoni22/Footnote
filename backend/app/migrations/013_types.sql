-- A type, such as Finance analyst, has a role (what its people may do) and groups (what they may read).
-- Each person has one type, and access comes from nowhere else.
create table types (
    id        int  generated always as identity primary key,
    office_id int  not null references offices,
    name      text not null,
    role      text not null references roles
);
create unique index on types (office_id, lower(name));
create table type_groups (
    type_id  int not null references types on delete cascade,
    group_id int not null references groups on delete cascade,
    primary key (type_id, group_id)
);
grant select on types to footnote_app;

-- Everybody keeps the access they have: one type for each role and set of groups that people have now.
create temp table access on commit drop as
    select users.id as user_id, office_id, role, array(
        select name from groups join user_groups on group_id = groups.id
        where user_groups.user_id = users.id order by groups.id) as groups
    from users;
create temp table named on commit drop as
    select user_id, office_id, role, case
        when 1 = (select count(distinct groups) from access as other
                  where (other.office_id, other.role) = (access.office_id, access.role)) then role
        when groups = '{}' then role || ', no group'
        else role || ', ' || array_to_string(groups, ' and ') end as name
    from access;
insert into types (office_id, name, role) select distinct office_id, name, role from named;
alter table users add type_id int references types;
update users set type_id = types.id from named join types using (office_id, name) where users.id = user_id;
alter table users alter type_id set not null;
insert into type_groups select distinct type_id, group_id from users join user_groups on user_id = id;

alter table users drop column role;
drop table user_groups;
-- Who is in which group. All the access rules read this, so they follow the type of a person.
create view user_groups as
    select users.id as user_id, group_id from users join type_groups using (type_id);
grant select (type_id) on users to footnote_app;

create or replace function visible_reports() returns setof int
language sql stable security definer set search_path = public, pg_temp as $$
    -- Only a person who manages reports sees one that is not ready.
    select reports.id
    from users
    join types on types.id = users.type_id
    join roles on roles.name = types.role
    join type_groups on type_groups.type_id = types.id
    join report_groups on report_groups.group_id = type_groups.group_id
    join reports on reports.id = report_groups.report_id and reports.office_id = users.office_id
    where (reports.state = 'Ready' or roles.may_manage_reports) and users.active
      and users.id = nullif(current_setting('app.user_id', true), '')::int
$$;
