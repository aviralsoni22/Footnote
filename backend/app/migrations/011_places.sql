-- Where a passage stands in a file that has no pages, such as "lines 61 to 118".
alter table passages add column place text;
