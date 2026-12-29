-- A passage can also say what a chart shows. See app/charts.py.

alter table passages drop constraint passages_kind_check;
alter table passages add constraint passages_kind_check check (kind in ('text', 'table', 'chart'));
