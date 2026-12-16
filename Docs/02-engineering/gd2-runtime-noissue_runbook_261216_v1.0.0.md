# GĐ2 worker on gw-01

## Owner inputs

Use the reviewed checkout and complete Listener wheel stage from the **same commit**. Stop an existing GĐ2 stack before upgrades. Redeploy **gd2store together with the worker** because the upload read packet carries `capture_sha`. The main venv must include Pillow for gd2store. The main Listener needs working Code Repro clones, Knowledge, the Codex App Server socket (four slots, keep one for GĐ2), and live GitHub credentials for the approved private repo.

On the Owner workstation, copy [export_state.mjs](../../deploy/gd2/export_state.mjs) into a private directory with Playwright and Chromium installed. Run each command separately and sign in manually. Use the **same company GitHub account** twice in fresh contexts, then the approved Nexora owner account.

```sh
node export_state.mjs --target github --out qa.json
node export_state.mjs --target github --out writer.json
node export_state.mjs --target nexora --out nexora.json
```

Transfer the three exports securely into root-only `/run/gd2-input` (0700, files 0600, tmpfs), outside Git. Provide two more reviewed files there, without credentials.

- `capture.json` needs a fresh 32-lowercase-hex `approval`, UTC epoch seconds `start` and `end`, optional `max_jobs` (default 1, includes retries), and `views`. Each view pins its four-field action, dashboard path, selectors, masks, safe labels, static hashes, reads and identity digests per [capture.mjs](../../listener/editor/capture.mjs).
- `actions.json` is a list of 1–32 matching actions. Each has `action` (`select_tab` or `filter_local`), distinct `target_ref`, `subject_ref`, `control_ref` and a repo-relative Webapp source `path`. Keep the same approved policy through capture and upload. Changing its digest invalidates existing tickets.

## Deploy and capture

Run as root from the trusted checkout. Set `LISTENER_STAGE` to the complete reviewed stage. Run each block interactively and stop on unexpected failures. The [main deploy driver](../../deploy/README.md) backs up the stopped Listener including SQLite. Keep its backup ID. Before upgrading an existing stack, also save its stopped DB, approval files, runtime and units, preserving owners and modes.

```sh
PY=/opt/agentfleet/listener/.venv/bin/python
gd2() { "$PY" -B deploy/gd2/provision.py "$@"; }
IN=/run/gd2-input
CFG=/etc/tg-triage/listener.toml
# On upgrades only, run gd2 stop before backing up.
backup=$(mktemp -d /var/backups/agentfleet/gd2.XXXXXXXX)
cp -a "$CFG" "$backup/"
loginctl show-user tglistener -p Linger
"$PY" deploy/agentfleet_deploy.py --service listener --stage "${LISTENER_STAGE:?set LISTENER_STAGE}"
gd2 preflight
```

On first install expect missing linger, directories and staged browser checks. If the user namespace probes fail with an AppArmor denial, review the executable-wide exception for **all users of /usr/bin/bwrap** and run the following step explicitly. Leave the global sysctl unchanged. Skip this step if both probes work. Resolve any existing conflicting profile with the host administrator.

```sh
gd2 apparmor install --dry-run
gd2 apparmor install
```

Stage the reviewed local runtime with system Node 22. Install creates static units, directories and linger, and leaves GĐ2 stopped. Require a clean second preflight including isolated blank Chromium launches under 994 and 966.

```sh
gd2 stage --source "$PWD" --playwright /home/startechai/Listener-T3P-261213/runtime
gd2 install --policy "$IN/capture.json" --actions "$IN/actions.json"
gd2 preflight
systemd-analyze verify /etc/systemd/system/tg-gd2-*.service /etc/systemd/system/tg-gd2-*.socket
```

Copy only [the example's gd2 table](../../config/listener.example.toml) into `$CFG` with both flags false. Preserve root:tglistener 0640. Set `actor` to the exact exported login, verify `repo` against GH_REPO and `repo_id` against GitHub, and match `listener_db_path` to `storage.db_path`. Install checks the exported identities and distinct sessions offline. GitHub verifies both page identities at upload. Discard input copies of the three browser exports after installation.

```sh
gd2 install-state --qa "$IN/qa.json" --writer "$IN/writer.json" --nexora "$IN/nexora.json"
# Edit [gd2] now to enabled = true and publish = false.
gd2 start --actors-only
gd2 start
gd2 status
journalctl -u 'tg-gd2-*' --since '10 minutes ago' --no-pager
sqlite3 -readonly /var/lib/tg-gd2/gd2.sqlite3 'SELECT issue_number,state,reason,verdict,before_sha,after_sha FROM gd2_jobs'
```

Both actors, both proxy sockets and the worker must be active. Proxy services can idle until the first connection. Check an eligible GĐ1 Bug with a successful Code Repro run reaches `captured`, with distinct hashes. Have the Owner inspect the redacted PNGs under `/data/agentfleet/gd2-evidence/worker/pairs` privately and confirm the issue is unchanged. Review **all** pending jobs before publishing.

## Publish and roll back

After Owner approval, run `gd2 stop`, set `publish = true` in the live config, then run `gd2 start` and repeat the checks. Confirm `published` and a single GĐ2 section with two images on the issue. Investigate held jobs before retrying. After reboot reinstall fresh states and explicitly start again. Units have no boot target. Every CLI command supports `--dry-run`.

For rollback run `gd2 rollback` and set both flags false. This stops/disables GĐ2, stops transient tg-editor units and removes the three installed tmpfs files. Use `gd2 rollback --remove-linger --remove-apparmor` only when both were added solely for GĐ2. The profile can also be removed independently with `gd2 apparmor remove`. Revoke sessions and remove any input copies. Retain DB, claims, evidence and backups for reconciliation. Rollback leaves published edits in place. If reverting main code too, follow the main driver rollback procedure after GĐ2 stops.

## Related documents

[Runtime master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](code-repro-runtime-noissue_engineering_261213_v1.0.0.md)

## Changelog

2026-12-16 12:15 ICT · v1.0.0 · Initial GĐ2 worker rollout and rollback.
