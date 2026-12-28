"""Load only existing portal tables from a managed PostgreSQL backup."""

from pathlib import Path
import re
import subprocess
import tempfile

from psycopg import sql


_NAME = r'(?:[a-z_][a-z0-9_]*|"[A-Za-z_][A-Za-z0-9_]*")'
_COPY = re.compile(rf'COPY public\.({_NAME}) \(({_NAME}(?:, {_NAME})*)\) FROM stdin;')
_SEQUENCE = re.compile(rf"SELECT pg_catalog\.setval\('public\.({_NAME})', (-?[0-9]+), (true|false)\);")


def _load_data(cursor, source, tables, sequences):
    # Never execute the SQL in pg_restore's output. Only forward COPY payloads as data.
    pending = tables.copy()
    remaining = sequences.copy()
    for raw in source:
        line = raw.rstrip(b'\r\n').decode('utf-8')
        if not line or line.startswith(('--', 'SET ', '\\restrict ', '\\unrestrict ')):
            continue
        if line == "SELECT pg_catalog.set_config('search_path', '', false);":
            continue
        if match := _COPY.fullmatch(line):
            name = match[1].strip('"')
            columns = [field.strip('"') for field in match[2].split(', ')]
            if sorted(columns) != sorted(pending.pop(name, ())):
                raise ValueError('Unexpected table, repeated table or incompatible columns in backup.')
            copy = sql.SQL('COPY {} ({}) FROM STDIN').format(
                sql.Identifier('public', name), sql.SQL(', ').join(map(sql.Identifier, columns))
            )
            with cursor.copy(copy) as output:
                for row in source:
                    if row.rstrip(b'\r\n') == b'\\.':
                        break
                    output.write(row)
                else:
                    raise ValueError('Incomplete COPY data in backup.')
        elif match := _SEQUENCE.fullmatch(line):
            name = match[1].strip('"')
            if name not in remaining:
                raise ValueError('Unexpected or repeated sequence in backup.')
            increment = remaining.pop(name)
            next_value = int(match[2]) + (increment if match[3] == 'true' else 0)
            # ALTER SEQUENCE rolls back with the data, whereas setval does not.
            cursor.execute(
                sql.SQL('ALTER SEQUENCE {} RESTART WITH {}').format(
                    sql.Identifier('public', name), sql.Literal(next_value)
                )
            )
        else:
            raise ValueError('Unsupported PostgreSQL backup format.')
    if pending or remaining:
        raise ValueError('Backup is missing tables or sequences.')


def restore_tables(connection, pg_bin, dump, expected_tables):
    if connection.vendor != 'postgresql' or not connection.in_atomic_block:
        raise ValueError('Restore requires a PostgreSQL transaction.')

    with tempfile.TemporaryDirectory(dir=dump.parent) as folder, connection.cursor() as cursor:
        cursor.execute("""
            SELECT c.relname, array_agg(a.attname ORDER BY a.attnum)
            FROM pg_catalog.pg_class c JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
              AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = ''
            GROUP BY c.relname
        """)
        tables = dict(cursor.fetchall())
        if tables.keys() != expected_tables or not {'accounts_company', 'django_migrations'} <= tables.keys():
            raise ValueError('Backup tables do not match this installation.')
        cursor.execute("SELECT sequencename, increment_by FROM pg_catalog.pg_sequences WHERE schemaname = 'public'")
        sequences = dict(cursor.fetchall())
        migrations = 'SELECT app, name FROM public.django_migrations ORDER BY app, name'
        cursor.execute(migrations)
        applied = cursor.fetchall()

        data = Path(folder) / 'data.sql'
        subprocess.run(
            [str(pg_bin / 'pg_restore'), '--data-only', '--no-owner', '--no-acl', '--file', str(data), str(dump)],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        cursor.execute('SET CONSTRAINTS ALL DEFERRED')
        cursor.execute(sql.SQL('TRUNCATE {}').format(sql.SQL(', ').join(sql.Identifier('public', t) for t in tables)))
        # The backup already contains each group's parent entity.
        cursor.execute('ALTER TABLE public.accounts_company DISABLE TRIGGER make_group_parent')
        with data.open('rb') as source:
            _load_data(cursor, source, tables, sequences)
        cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        cursor.execute('ALTER TABLE public.accounts_company ENABLE TRIGGER make_group_parent')
        cursor.execute(migrations)
        if cursor.fetchall() != applied:
            raise ValueError('Backup migrations do not match this installation.')
