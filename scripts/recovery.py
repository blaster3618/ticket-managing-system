"""Encrypted, matched PostgreSQL/private-file backups and isolated restore rehearsal.
Run with PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE set. Never prints credentials.
Stop all app/scan/cleanup writers before backup. Restore only creates a NEW database.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
import psycopg
from psycopg import sql


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def database_state(database):
    state = {}
    with psycopg.connect(dbname=database, connect_timeout=5) as connection:
        connection.execute("SET TIME ZONE 'UTC'")
        tables = connection.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()
        for (name,) in tables:
            checksum, count = hashlib.sha256(), 0
            # ponytail: database sorts full rows for a small pilot; use PK streaming for large datasets.
            with connection.cursor(name="backup_rows") as cursor:
                cursor.execute(sql.SQL("SELECT row_to_json(t)::text FROM {} t ORDER BY 1").format(sql.Identifier(name)))
                for (row,) in cursor:
                    checksum.update(row.encode("utf-8") + b"\n")
                    count += 1
            state[name] = {"count":count, "sha256":checksum.hexdigest()}
    return state


def checked_files(root, manifest):
    for name, expected in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file() or digest(path) != expected:
            raise ValueError("Backup integrity check failed: " + name)


def checked_attachments(root, database):
    with psycopg.connect(dbname=database, connect_timeout=5) as connection:
        rows = connection.execute("SELECT storage_key, size FROM tickets_attachment WHERE scan_status='approved'").fetchall()
    for key, size in rows:
        path = root / key
        if not re.fullmatch(r"[0-9a-f]{32}", key) or path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            raise ValueError("Approved attachment missing or wrong size: " + key)


def backup(args):
    if not args.quiesced:
        raise ValueError("Stop app, scanner retry and cleanup writers first; then pass --quiesced.")
    root = args.files.resolve()
    if not root.is_dir(): raise ValueError("Private attachment directory is missing.")
    output = args.output.resolve()
    if output.exists(): raise ValueError("Refusing to overwrite an existing backup.")
    output.parent.mkdir(parents=True, exist_ok=True)
    database = os.environ["PGDATABASE"]
    with tempfile.TemporaryDirectory(prefix="portal-backup-", dir=output.parent) as folder:
        temp = Path(folder)
        before = database_state(database)
        checked_attachments(root, database)
        subprocess.run([str(args.pg_bin / "pg_dump"), "--format=custom", "--no-owner", "--no-acl", "--file", str(temp / "database.dump"), database], check=True)
        manifest = {"version":1, "created_at":datetime.now(timezone.utc).isoformat(), "database":database, "tables":before, "files":{"database.dump":digest(temp / "database.dump")}}
        files = sorted(root.iterdir())
        if any(not file.is_file() or file.is_symlink() or not re.fullmatch(r"[0-9a-f]{32}",file.name) for file in files):
            raise ValueError("Private storage must contain regular UUID files only.")
        archive_path = temp / "backup.tar"
        with tarfile.open(archive_path,"w") as archive:
            archive.add(temp / "database.dump", arcname="database.dump")
            for file in files:
                name = "attachments/" + file.name
                manifest["files"][name] = digest(file)
                archive.add(file, arcname=name)
            (temp / "manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
            archive.add(temp / "manifest.json",arcname="manifest.json")
        if before != database_state(database) or files != sorted(root.iterdir()) or any(digest(file) != manifest["files"]["attachments/"+file.name] for file in files):
            raise ValueError("Data changed during backup. Stop writers and retry.")
        encrypted = temp / "backup.age"
        subprocess.run([str(args.age),"--encrypt","--recipients-file",str(args.recipients),"--output",str(encrypted),str(archive_path)],check=True)
        encrypted.rename(output)
    print("Encrypted backup:", output)


def restore(args):
    if not re.fullmatch(r"support_(restore|pilot)_[a-z0-9_]+",args.database):
        raise ValueError("Restore target must start with support_restore_ or support_pilot_.")
    if args.database == os.environ.get("PGDATABASE") or args.files.exists():
        raise ValueError("Use a new database and a new attachment directory.")
    args.files.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="portal-restore-",dir=args.files.parent) as folder:
        temp = Path(folder)
        subprocess.run([str(args.age),"--decrypt","--identity",str(args.identity),"--output",str(temp / "backup.tar"),str(args.backup)],check=True)
        with tarfile.open(temp / "backup.tar") as archive:
            for member in archive.getmembers():
                if not member.isfile() or not (member.name in {"database.dump","manifest.json"} or re.fullmatch(r"attachments/[0-9a-f]{32}",member.name)):
                    raise ValueError("Unexpected backup member.")
            archive.extractall(temp / "data", filter="data")
        root = temp / "data"
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        if manifest["version"] != 1: raise ValueError("Unsupported backup version.")
        checked_files(root,manifest)
        with psycopg.connect(dbname="postgres",autocommit=True,connect_timeout=5) as connection:
            connection.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(args.database)))
        subprocess.run([str(args.pg_bin / "pg_restore"),"--exit-on-error","--single-transaction","--no-owner","--no-acl","--dbname",args.database,str(root / "database.dump")],check=True)
        if database_state(args.database) != manifest["tables"]:
            raise ValueError("Restored database does not match the backup manifest.")
        source = root / "attachments"
        source.mkdir(exist_ok=True)
        checked_attachments(source, args.database)
        source.rename(args.files)
        (args.files.parent / (args.database + "-verified.json")).write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    print("Verified isolated restore:",args.database,"files:",args.files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--age",type=Path,required=True)
    parser.add_argument("--pg-bin",type=Path,required=True)
    sub = parser.add_subparsers(dest="command",required=True)
    save = sub.add_parser("backup")
    save.add_argument("--files",type=Path,required=True)
    save.add_argument("--output",type=Path,required=True)
    save.add_argument("--recipients",type=Path,required=True)
    save.add_argument("--quiesced",action="store_true")
    load = sub.add_parser("restore")
    load.add_argument("--backup",type=Path,required=True)
    load.add_argument("--identity",type=Path,required=True)
    load.add_argument("--database",required=True)
    load.add_argument("--files",type=Path,required=True)
    args = parser.parse_args()
    try:
        (backup if args.command == "backup" else restore)(args)
    except (ValueError, OSError, subprocess.CalledProcessError, psycopg.Error) as error:
        raise SystemExit(str(error))

if __name__ == "__main__": main()
