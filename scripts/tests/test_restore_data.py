from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from scripts.restore_data import _load_data, restore_tables


class RestoreDataTests(unittest.TestCase):
    def test_only_checked_columns_and_sequence_values_become_statements(self):
        cursor = MagicMock()
        data = BytesIO(
            b"-- PostgreSQL database dump\r\n\\restrict abc\r\nSET statement_timeout = 0;\r\n"
            b"SELECT pg_catalog.set_config('search_path', '', false);\r\n"
            b'COPY public."Group" ("order", id) FROM stdin;\r\nDROP TABLE users;\t8\r\n\\.\r\n'
            b"SELECT pg_catalog.setval('public.\"Group_id_seq\"', 11, true);\r\n"
            b"SELECT pg_catalog.setval('public.unused_id_seq', 1, false);\r\n\\unrestrict abc\r\n"
        )
        _load_data(cursor, data, {'Group': ['id', 'order']}, {'Group_id_seq': 2, 'unused_id_seq': 1})
        self.assertEqual(cursor.copy.call_args.args[0].as_string(), 'COPY "public"."Group" ("order", "id") FROM STDIN')
        cursor.copy.return_value.__enter__.return_value.write.assert_called_once_with(b'DROP TABLE users;\t8\r\n')
        self.assertEqual(
            [statement.args[0].as_string() for statement in cursor.execute.call_args_list],
            [
                'ALTER SEQUENCE "public"."Group_id_seq" RESTART WITH 13',
                'ALTER SEQUENCE "public"."unused_id_seq" RESTART WITH 1',
            ],
        )

    def test_rejects_incomplete_unknown_or_repeated_data_and_never_runs_archive_sql(self):
        valid = b'COPY public.example (id) FROM stdin;\n1\n\\.\n'
        for payload in (
            b'',
            valid[:-3],
            valid + valid,
            valid.replace(b'public', b'other'),
            valid.replace(b'example', b'unknown'),
            valid.replace(b'(id)', b'(id, id)'),
            valid.replace(b'(id)', b'(id); COMMIT; --'),
            valid + b'DROP TABLE accounts_user;\n',
            valid + b"SELECT pg_catalog.setval('public.unknown', 1, true);\n",
        ):
            with self.subTest(payload=payload):
                cursor = MagicMock()
                with self.assertRaises(ValueError):
                    _load_data(cursor, BytesIO(payload), {'example': ['id']}, {})
                cursor.execute.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'missing'):
            _load_data(MagicMock(), BytesIO(valid), {'example': ['id']}, {'example_id_seq': 1})

    def test_requires_transaction_and_matching_live_schema_before_loading(self):
        connection = MagicMock(vendor='postgresql', in_atomic_block=False)
        with self.assertRaisesRegex(ValueError, 'transaction'):
            restore_tables(connection, None, None, set())
        connection.in_atomic_block = True
        with TemporaryDirectory() as folder, self.assertRaisesRegex(ValueError, 'tables do not match'):
            restore_tables(connection, Path(folder), Path(folder) / 'database.dump', {'missing'})
        connection.cursor.return_value.__enter__.return_value.copy.assert_not_called()

    def test_rejects_a_migration_mismatch_after_loading(self):
        def unpack(command, **kwargs):
            Path(command[command.index('--file') + 1]).write_bytes(
                b'COPY public.accounts_company (id) FROM stdin;\n\\.\n'
                b'COPY public.django_migrations (app, name) FROM stdin;\naccounts\told\n\\.\n'
            )

        connection = MagicMock(vendor='postgresql', in_atomic_block=True)
        cursor = connection.cursor.return_value.__enter__.return_value
        tables = {'accounts_company': ['id'], 'django_migrations': ['app', 'name']}
        cursor.fetchall.side_effect = [tables.items(), [], [('accounts', 'new')], [('accounts', 'old')]]
        with TemporaryDirectory() as folder, patch('scripts.restore_data.subprocess.run', side_effect=unpack):
            with self.assertRaisesRegex(ValueError, 'migrations do not match'):
                restore_tables(connection, Path(folder), Path(folder) / 'database.dump', set(tables))
            self.assertEqual(list(Path(folder).iterdir()), [])
        self.assertEqual(cursor.copy.call_count, 2)
        cursor.execute.assert_any_call('ALTER TABLE public.accounts_company ENABLE TRIGGER make_group_parent')
