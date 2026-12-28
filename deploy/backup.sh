#!/bin/sh
# Runs in the "backup" container. It keeps the newest BACKUPS_KEPT backups, and never deletes a database.
#   sh /backup.sh                 makes a backup every BACKUP_HOURS
#   sh /backup.sh now             makes one at once
#   sh /backup.sh restore         lists the backups
#   sh /backup.sh restore FILE    puts one back, after a question
cd "${BACKUPS_IN:-/backups}" || exit 1 # another folder only for the tests
umask 077 # on Linux, only the administrator can read the files

COUNTS="select (select count(*) from reports) || ' reports, ' || (select count(*) from passages) || ' passages, '
    || (select count(distinct (report_id, page_index)) from passages where not exists (
        select from report_groups where (report_id, group_id) = (passages.report_id, passages.group_id)))
    || ' pages marked private, ' || (select count(*) from users) || ' people'"

# Counts and copies the same moment, even while people work. Saved answers stay out: they would come
# back for reports that were removed since. They only save time, so nothing is lost.
backup() {
    name=footnote-$(date -u +%Y%m%d-%H%M%S)
    psql -qAt -v ON_ERROR_STOP=1 <<SQL || return 1
begin isolation level repeatable read;
select pg_export_snapshot() as snapshot \gset
\setenv SNAPSHOT :snapshot
\! pg_dump -Fc --snapshot="\$SNAPSHOT" --exclude-table-data=saved_answers --exclude-table-data=question_vectors -f unfinished.dump
\if :SHELL_ERROR
    select 1/0 as "pg_dump failed";
\endif
\o unfinished.txt
$COUNTS;
SQL
    pg_restore -f /dev/null unfinished.dump || return 1 # reads all of it, to be sure that it can be read
    mv unfinished.txt "$name.txt" && mv unfinished.dump "$name.dump" || return 1
    echo "Backup made: $name.dump, $(cat "$name.txt")"
    remove_old
}

# Runs only after a good backup. Looks only at files with exactly the names that backup() gives, and goes
# by the time in the name.
remove_old() {
    [ "$BACKUPS_KEPT" -ge 1 ] 2>/dev/null || { echo "BACKUPS_KEPT must be 1 or more. No old backup was removed."; return; }
    find . -maxdepth 1 -type f -regextype posix-extended -regex '\./footnote-[0-9]{8}-[0-9]{6}\.dump' |
        sort -r | tail -n "+$((BACKUPS_KEPT + 1))" | while read -r old; do
            rm -f "$old" "${old%.dump}.txt" && echo "Old backup removed: $old"
        done
}

# Fills a new database first, and swaps the two only if it holds what the backup held.
restore() {
    [ -f "$1" ] || { echo "Choose one of these:"; ls -r footnote-*.dump; exit 1; }
    expected=$(cat "${1%.dump}.txt")
    time=$(date -u +%Y%m%d_%H%M%S)
    echo "Now:       $(psql -At -c "$COUNTS" 2>&1)"
    echo "In backup: $expected"
    echo "Everything since the backup is undone. Removed reports come back, and pages marked private since"
    echo "then are open again. The database of now is kept, as footnote_before_$time."
    printf 'Type yes to put %s back: ' "$1"
    read -r answer
    [ "$answer" = yes ] || { echo "Nothing was changed."; exit 1; }

    set -e
    psql -q -d postgres -c "create database footnote_new_$time"
    pg_restore --exit-on-error -d "footnote_new_$time" "$1"
    found=$(psql -At -d "footnote_new_$time" -c "$COUNTS")
    echo "Restored:  $found"
    [ "$found" = "$expected" ] || { echo "This is not what the backup held. Nothing was changed."; exit 1; }
    psql -qAt -v ON_ERROR_STOP=1 -v before="footnote_before_$time" -v new="footnote_new_$time" -d postgres <<'SQL' || failed=yes
alter database footnote allow_connections false;
select count(pg_terminate_backend(pid, 5000)) as closed from pg_stat_activity where datname = 'footnote' \gset
begin;
alter database footnote rename to :"before";
alter database :"new" rename to footnote;
commit;
SQL
    if [ "$failed" ]; then
        psql -q -d postgres -c "alter database footnote allow_connections true"
        echo "The two could not be swapped. Nothing was changed."
        exit 1
    fi
    psql -q -d postgres -c "alter database footnote_before_$time allow_connections true"
    echo "Done. The servers find the restored database by themselves."
}

[ "$1" = now ] && { backup; exit; }
[ "$1" = restore ] && { restore "$2"; exit; }
while true; do
    if [ -z "$(find . -name 'footnote-*.dump' -mmin "-$((BACKUP_HOURS * 60))")" ]; then
        backup || echo "BACKUP FAILED. Trying again in a minute."
    fi
    sleep 60
done
