import re
import time
from pathlib import Path
from datetime import timedelta
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone
from tickets.models import Attachment

class Command(BaseCommand):
    help="Remove private orphan files older than 24h and recover interrupted upload metadata."
    def handle(self,**options):
        cutoff=timezone.now()-timedelta(hours=24)
        recovered=Attachment.objects.filter(scan_status="pending",created_at__lt=cutoff).update(scan_status="scan_failed")
        removed=0
        root=Path(settings.PRIVATE_ATTACHMENT_ROOT)
        if root.exists():
            for path in root.iterdir():
                if path.is_file() and re.fullmatch(r"[0-9a-f]{32}",path.name) and path.stat().st_mtime<time.time()-86400:
                    if not Attachment.objects.filter(storage_key=path.name).exclude(scan_status__in=["rejected","storage_failed"]).exists():
                        path.unlink();removed+=1
        self.stdout.write(f"Recovered {recovered} pending uploads; removed {removed} abandoned files.")
