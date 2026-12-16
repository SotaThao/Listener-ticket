# GĐ2 worker on gw-01

## Owner inputs

Use the reviewed checkout and complete Listener wheel stage from the **same commit**. Stop an existing GĐ2 stack before upgrades. Redeploy **gd2store together with the worker** because the upload read packet carries `capture_sha`. Install the declared Pillow wheel from the trusted offline cache in the main venv before running the deploy driver. Retain a copy of the previous venv for rollback. The main Listener needs working Code Repro clones, Knowledge, the Codex App Server socket (four slots, keep one for GĐ2), and live GitHub credentials for the approved private repo.

For gw-01 acceptance use a separate, interactive session on the gateway. In the approved environment, copy [export_state.mjs](../../deploy/gd2/export_state.mjs) into a private directory with Playwright and Chromium installed. Run each command separately and sign in manually. Use the **same company GitHub account** twice in fresh contexts, then the approved Nexora owner account.

```sh
node export_state.mjs --target github --out qa.json
node export_state.mjs --target github --out writer.json
node export_state.mjs --target nexora --out nexora.json
```

Transfer the three exports securely into root-only `/run/gd2-input` (0700, files 0600, tmpfs), outside Git. Provide two more reviewed files there, without credentials.

- `capture.json` needs a fresh 32-lowercase-hex `approval`, UTC epoch seconds `start` and `end`, optional `max_jobs` (default 1, includes retries), and `views`. Each view pins its four-field action, dashboard path, selectors, masks, safe labels, static hashes, reads and identity digests per [capture.mjs](../../listener/editor/capture.mjs).
- `actions.json` is a list of 1–32 matching actions. Each has `action` (`select_tab` or `filter_local`), distinct `target_ref`, `subject_ref`, `control_ref` and a repo-relative Webapp source `path`. Keep the same approved policy through capture and upload. Changing its digest invalidates existing tickets.

**Issue a fresh approval for cutover.** Play claims moved from `/var/lib/gd2play/bug` to `/var/lib/gd2play/claims`. Under `/data/agentfleet/gd2-evidence`, store claims and receipts moved from `bug-canary` to `worker`. The new directories cannot account for old approvals. Install rejects an ID already used in either new claim directory or the new receipts. Keep old receipts intact. Use `start` to resume an existing approved run.

## Bug intake and planning

Use a fresh approval before new messages arrive. Set `max_jobs` to the approved total including retries. Discovery checks the current Telegram group policy, creation and publication times and a successful Code Repro run. The Listener records only Bug plans when both switches are enabled in live mode. Restart it after changing the intake switch. The worker uses the configured model provider and the Knowledge catalog. It reads a reviewed subset of the BE `test-generator` skill at the pinned commit. A skill digest change requires review. Git proof comes from the selected Webapp file. Codegraph observations are optional hints. Verify the skill commit, hash, line numbers, knowledge SHA and source citation in the worker plan before authorizing publication. A stale binding requires operator reconciliation.

## Service list acceptance on gw-01

The reviewed D2 demonstration is opt-in. In the approved view set `captureMode` to `services-d2`, `path` to `/dashboard/pos/settings/services`, `query` to `gel`, and `reference` to the ordered list of two different lowercase SHA-256 hashes of the **masked PNG files** from the reviewed offline fixture. Never derive the references from a live capture. Keep the approved GETs, identity pins and static hashes. The four action fields are `filter_local`, `service-search`, `gel` and `other`, in the order `action`, `target_ref`, `control_ref`, `subject_ref`. Set the matching planner path to `src/components/dashboard/views/pos/PosServicesView.tsx`.

Playwright selects Card view locally, checks that Gel Demo and Wax Demo appear, then filters and verifies that only Gel Demo remains. The masked strip can extend below the 900 px viewport, up to the vault limit of 2,304 px. Missing controls, changed images or an unstable page stop the whole pair. A rejected pair cannot establish a verdict. Other views keep the existing viewport capture. Exercise the isolated regression test with `node --test tests/editor_capture.test.mjs` from `listener` with Playwright available.

Keep `publish = false` during acceptance. Confirm the identity and store bindings separately before issuing a fresh grant. Count retries against the approved total of two reads.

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

On first install, expect missing GD2 directories, masks, group, private binary and linger. Resolve other failures first. Check that `telegram.session_path` is `/var/lib/agentfleet/tg/gateway.session`. Stage requires all `tg-gd2-*` and user `tg-editor-*` units stopped and a clean runtime checkout matching `build.json`. Install creates the vault parent if missing, the private group, static units, tmpfiles and isolation drop-ins for Listener and Admin. It enables linger and leaves GD2 stopped.

```sh
gd2 stage --listener-stage "$LISTENER_STAGE" --source "$PWD" --playwright /home/startechai/Listener-T3P-261213/runtime
gd2 install --policy "$IN/capture.json" --actions "$IN/actions.json"
systemd-analyze verify /etc/systemd/system/tg-gd2-*.service /etc/systemd/system/tg-gd2-*.socket tg-triage.service tg-triage-admin.service
systemctl restart tg-triage.service tg-triage-admin.service
gd2 preflight
```

### Preflight checklist

- **B1** — Check `systemctl show tg-gd2-worker.service -p ReadWritePaths -p ReadOnlyPaths -p SupplementaryGroups`. Require write access to `/var/lib/tg-gd2` and `/run/agentfleet`, group `agentfleet`, and read-only `/var/lib/agentfleet/tg`. The planner opens `ollama.lock` read/write and creates foreground markers.
- **Listener and Admin isolation** — Both services run as uid 994. Restart both to apply `InaccessiblePaths=-/run/tg-gd2`. The leading dash permits boot when the tmpfs directory is absent. Preflight and install-state require both services running with the directory masked. If tmpfiles recreated it after either service started, restart both and repeat preflight before copying sessions.
- **R1** — Check `stat -c '%U:%G %a' /opt/agentfleet/gd2/bin/bwrap` returns `root:tg-gd2-bwrap 750` and `getent group tg-gd2-bwrap` lists only tglistener and gd2play. After a stale-group warning, drain user units and restart `user@994.service` before retrying. Restage and reinstall after system bwrap upgrades.

Both browser launchers use `--unshare-user --disable-userns` and drop capabilities. For each sandbox, preflight checks the actual UID (994 for upload, 966 for capture), checks capability sets, then tries `unshare(CLONE_NEWUSER)` using the system Python 3.12+ bindings. **Stop if nested namespace creation succeeds**, the probe is unavailable, or a UID changes. Require both offline Chromium launches to pass.

Only for an AppArmor denial creating the initial namespace with the **private copy**, apply the exception below. Resolve any competing attachment first. The system binary and sysctl stay unchanged. Require a clean preflight before continuing.

```sh
gd2 apparmor install --dry-run
gd2 apparmor install
gd2 preflight
```

Copy and uncomment only [the example's gd2 table](../../config/listener.example.toml) in `$CFG` with both flags false. Preserve root:tglistener 0640. Set `actor` to the exact exported login, verify `repo` against GH_REPO and `repo_id` against GitHub, and match `listener_db_path` to `storage.db_path`. Install checks the exported identities and distinct sessions offline. GitHub verifies both page identities at upload. Discard input copies of the three browser exports after installation.

```sh
gd2 install-state --qa "$IN/qa.json" --writer "$IN/writer.json" --nexora "$IN/nexora.json"
# Edit [gd2] now to enabled = true and publish = false.
# Restart the Listener to record fresh Bug plans, including subsequent clarifications.
systemctl restart tg-triage.service
gd2 start --actors-only
gd2 start
gd2 status
journalctl -u 'tg-gd2-*' --since '10 minutes ago' --no-pager
sqlite3 -readonly /var/lib/tg-gd2/gd2.sqlite3 'SELECT issue_number,state,reason,verdict,before_sha,after_sha FROM gd2_jobs'
```

Both actors, both proxy sockets and the worker must be active. Proxy services can idle until the first connection. Check an eligible GĐ1 Bug with a successful Code Repro run reaches `captured`, with distinct hashes. Have the Owner inspect the redacted PNGs under `/data/agentfleet/gd2-evidence/worker/pairs` privately and confirm the issue is unchanged. Review **all** pending jobs before publishing.

## Publish and roll back

After Owner approval, run `gd2 stop`, set `publish = true` in the live config, then run `gd2 start` and repeat the checks. Confirm `published` and a single GĐ2 section with two images on the issue. Investigate held jobs before retrying. After reboot reinstall fresh states and explicitly start again. Units have no boot target. Every CLI command supports `--dry-run`.

Run `gd2 rollback` and set both flags false. Rollback attempts all three tmpfs deletions first, stops and disables GD2, stops transient editors, revokes private bwrap access and removes its managed group. It removes both isolation drop-ins only after state is gone. Resolve any failure, verify the exports are gone and run `systemctl restart tg-triage.service tg-triage-admin.service` to apply removal. Use `gd2 rollback --remove-linger --remove-apparmor` if both were added solely for GD2. The profile can also be removed with `gd2 apparmor remove`. Revoke sessions and discard input copies. Retain DB, claims, evidence and backups for reconciliation. Rollback leaves published edits in place. For a main code rollback, follow the main driver procedure after GD2 stops.

## Related documents

[Runtime master](../00-master/code-repro-runtime-noissue_master_261204_v1.0.0.md) · [Product](../01-product/code-repro-runtime-noissue_product_261204_v1.0.0.md) · [Engineering](code-repro-runtime-noissue_engineering_261213_v1.0.0.md)

## Changelog

2026-12-16 ICT · Added the D2 masked strip contract for the approved service list fixture.

2026-12-16 12:48 ICT · Added boot-safe Listener and Admin isolation and nested user namespace checks.

2026-12-16 12:35 ICT · Review fixes for private bwrap, model lock, isolation and credential removal.

2026-12-16 12:15 ICT · v1.0.0 · Initial GĐ2 worker rollout and rollback.

2026-12-16 ICT · v1.0.1 · Clarify intake activation, dependencies, claim budget and planning provenance.
