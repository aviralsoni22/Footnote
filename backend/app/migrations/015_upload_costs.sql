-- What the earlier tries of an upload cost in US dollars. Empty if that is not known.
alter table uploads add spent float8 default 0;
