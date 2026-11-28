# Retention (RR-23, T-45)

`retention.json` keeps app logs, the audit export and database backups for **at least 180 days**, in the India region.
`prune.py` deletes files older than that window and nothing younger. Nothing is scheduled or provisioned here.

```
python deploy/retention/prune.py --class app-logs                 # dry run, root from RENEWALS_LOG_DIR
python deploy/retention/prune.py --class backups --root DIR --apply
```

Safety rules (tested in `tests/test_rr23_hosting_retention.py`): dry run unless `--apply`; a window below 180 days is
refused; only matching regular files directly in the root are touched (no sub-folders, no symbolic links); the root
must not be a system folder or inside the repository.

If a backup is missed (`BackupMissed`) or the disk fills (`DiskNearlyFull`), do not shorten the window to make room:
grow the volume or move older files to the India archive store, and note it in the incident record. Whether 180 days
is the right figure, and whether backups fall under it: to confirm with an insurance professional / the customer's
compliance team.
