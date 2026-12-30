import os
import re
import stat
from itertools import islice
from pathlib import Path
from datetime import timedelta
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from config.maintenance import shared_access, MaintenanceBusy
from django.utils import timezone
from tickets.models import Attachment


def _orphan_candidates(root):
    # Stream names in small batches rather than issuing a query for every old upload.
    with os.scandir(root) as entries:
        keys = (entry.name for entry in entries if re.fullmatch(r"[0-9a-f]{32}", entry.name))
        while batch := list(islice(keys, 500)):
            referenced = (
                Attachment.objects.filter(storage_key__in=batch).order_by().values_list("storage_key", flat=True)
            )
            for key in set(batch).difference(referenced):
                yield root / key


def _remove_if_abandoned(path, cutoff):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or info.st_mtime >= cutoff
    ):
        return False
    # Uploads reserve their random key in the database before writing the file.
    # Recheck only deletion candidates in case another writer arrived during the scan.
    if Attachment.objects.filter(storage_key=path.name).exists() or path.lstat() != info:
        return False
    path.unlink()
    return True


class Command(BaseCommand):
    help = "Remove private orphan files older than 24h and recover interrupted upload metadata."

    def handle(self, **options):
        try:
            with shared_access(connection):
                self.cleanup()
        except MaintenanceBusy as error:
            raise CommandError(str(error)) from error

    def cleanup(self):
        root = Path(settings.PRIVATE_ATTACHMENT_ROOT)
        if (
            not root.is_absolute()
            or not root.name
            or root.resolve() != root
            or Path(settings.BASE_DIR).is_relative_to(root)
            or root == Path.home()
        ):
            raise CommandError("Private attachments must use a dedicated, absolute, unlinked directory.")
        cutoff = timezone.now() - timedelta(hours=24)
        recovered = Attachment.objects.filter(scan_status="pending", created_at__lt=cutoff).update(
            scan_status="scan_failed"
        )
        removed = 0
        failed = 0
        if root.exists():
            for path in _orphan_candidates(root):
                try:
                    if _remove_if_abandoned(path, cutoff.timestamp()):
                        removed += 1
                except FileNotFoundError:
                    pass  # Another cleanup already removed it.
                except OSError:
                    failed += 1
        self.stdout.write(f"Recovered {recovered} pending uploads; removed {removed} abandoned files.")
        if failed:
            raise CommandError(f"Could not inspect or remove {failed} abandoned files.")
