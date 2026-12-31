-- Whether a visitor of a public demo added this report, so that it goes when the demo is put back.
alter table reports add by_visitor boolean not null default false;
