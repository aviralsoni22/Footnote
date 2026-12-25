-- How a report prints numbers: "." as in 1,234.56, "," as in 1.234,56, or "" if it is not clear.
-- Reports loaded before this stay unclear until they are loaded again.
alter table reports add decimal_mark text not null default '';
