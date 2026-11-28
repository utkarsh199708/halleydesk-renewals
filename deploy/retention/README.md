# Retention (RR-23, T-45)

`retention.json` keeps app logs, the audit export and database backups for **at least 180 days**, in the India region.
`prune.py` deletes files older than that window and nothing younger. Nothing is scheduled or provisioned here.

The continuous database backup is Litestream (`deploy/litestream.yml`, RR-98), whose own `retention: 4320h` keeps
180 days of restore points in the object store; `prune.py` never touches it. The `backups` class covers local backup
files only (manual snapshots, and Postgres dumps once RR-21 lands). Restore drills: `deploy/restore_drill.py` and
`docs/adr/hosting.md`.

```
python deploy/retention/prune.py --class app-logs                 # dry run, root from RENEWALS_LOG_DIR
python deploy/retention/prune.py --class backups --root DIR --apply
```

Safety rules (tested in `tests/test_rr23_hosting_retention.py`): dry run unless `--apply`; a window below 180 days is
refused; `--now` (for tests) may not be later than the real clock; only matching regular files directly in the root are touched (no sub-folders, no symbolic links); the root
must not be a system folder or inside the repository.

If a backup is missed (`BackupMissed`) or the disk fills (`DiskNearlyFull`), do not shorten the window to make room:
grow the volume or move older files to the India archive store, and note it in the incident record. Whether 180 days
is the right figure, and whether backups fall under it: to confirm with an insurance professional / the customer's
compliance team.
