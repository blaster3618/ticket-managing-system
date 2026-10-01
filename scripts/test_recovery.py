from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import scripts.recovery as recovery
from scripts.recovery import digest, checked_files

class BackupIntegrityTest(unittest.TestCase):
    def test_approved_attachments_must_exist_with_matching_size(self):
        key = "a" * 32
        with tempfile.TemporaryDirectory() as folder, patch.object(recovery, "psycopg") as pg:
            root = Path(folder)
            pg.connect.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = [(key, 4)]
            with self.assertRaises(ValueError): recovery.checked_attachments(root, "pilot")
            (root / key).write_bytes(b"bad")
            with self.assertRaises(ValueError): recovery.checked_attachments(root, "pilot")
            (root / key).write_bytes(b"good")
            recovery.checked_attachments(root, "pilot")
            query = pg.connect.return_value.__enter__.return_value.execute.call_args.args[0]
            self.assertIn("scan_status='approved'", query)

    def test_changed_or_traversing_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            file=root/"database.dump";file.write_bytes(b"snapshot")
            manifest={"files":{"database.dump":digest(file)}}
            checked_files(root,manifest)
            file.write_bytes(b"tampered")
            with self.assertRaises(ValueError): checked_files(root,manifest)
            with self.assertRaises(ValueError): checked_files(root,{"files":{"../outside":"bad"}})

if __name__ == "__main__": unittest.main()
