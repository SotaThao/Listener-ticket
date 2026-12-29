"""Owner-only price settings. Keep the roles integration at the two HTTP entry points."""
import secrets
import sqlite3
from urllib.parse import parse_qs

from . import microbig_models, model_prices as feed, price_settings as prices, pricing_catalog as rates, secret_ipc


def read_settings(handler):
    data = handler._call_secret_helper("prices")
    settings = prices.Settings(data["events"])
    if data["revision"] != settings.revision:
        raise ValueError()
    if not data["events"]:
        settings.note = "Chưa lưu thay đổi nào. Đang dùng giá có sẵn."
    return settings


def available(handler):
    try:
        return read_settings(handler), True
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError, secret_ipc.RemoteError):
        return prices.Settings(note="Không đọc được lịch sử. Tạm dùng giá có sẵn."), False


def selected_models(handler):
    from . import admin
    names = set()
    try:
        vendors = {path.parent.name for path in admin.microbig_models.VENDORS.glob("*/vendor.json")}
    except OSError:
        vendors = set()

    def add(choice):
        if choice:
            model = choice.get("model")
            if feed.valid_model(model):
                provider = choice.get("connection")
                prefix = model.partition(":")[0]
                if provider == "vendor" or provider is None and prefix in vendors:
                    provider = prefix
                names.add(rates.normalize_model(model, provider))

    try:
        for choice in handler._call_secret_helper("price_models")["choices"]:
            add(choice)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, secret_ipc.RemoteError):
        pass
    try:
        if admin._models_enabled(admin._REPORTS):
            for choice in admin.microbig_models.settings(admin._REPORTS)["selected"].values():
                add(choice)
            for choice in admin.microbig_models.price_agent_settings(admin._REPORTS)["selected"].values():
                add(choice)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return names - {None}


def _price_agent_summary():
    from . import admin
    try:
        if admin._models_enabled(admin._REPORTS):
            data = microbig_models.price_agent_settings(admin._REPORTS)
            return dict(configured=True, selected=data["selected"], saved=bool(data.get("saved")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return dict(configured=False, selected=microbig_models.price_agent_defaults(), saved=False)


def _check_targets(handler, now):
    settings, _ = available(handler)
    catalog = settings.catalog()
    rows, _ = turns(handler)
    used = set(selected_models(handler))
    for turn in rows:
        name = rates.normalize_model(turn["model"], turn["provider"])
        est = prices.estimate(turn, catalog)
        if est["billing_mode"] == "zero" and not turn["model_calls"]:
            continue
        if feed.valid_model(name):
            used.add(name)
    targets = []
    for name in sorted(used):
        card = catalog.at(name, now)
        if card and card.is_local:
            continue
        targets.append({
            "model": name,
            "platform": card.platform if card else None,
            "missing": card is None,
            "current": prices.card_prices(card),
        })
    return targets


def _sync_agent_results(handler, actor, now):
    data = feed.read()
    if data.get("version") != 2 or data.get("status") != "done":
        return {"id": data.get("id"), "applied": [], "skipped": []}
    results = data.get("results") or {}
    agent_label = (data.get("agent") or {}).get("label") or (data.get("agent") or {}).get("model") or "Agent"
    check_id = data["id"]
    applied, skipped = [], []
    settings = read_settings(handler)
    for model in sorted(results):
        entry = results[model]
        catalog = settings.catalog()
        if catalog.at(model, now) is not None:
            skipped.append(model)
            continue
        vals = entry["prices"]
        if vals[1] is None or vals[1] > vals[0]:
            skipped.append(model)
            continue
        change = {
            "action": "agent_price",
            "model": model,
            "platform": entry["platform"],
            "prices": vals,
            "source": entry["source"],
            "agent": agent_label,
            "check_id": check_id,
        }
        try:
            response = handler._call_secret_helper("price_change", {"revision": settings.revision, "actor": actor, "change": change})
        except secret_ipc.RemoteError as error:
            if error.code in ("settings_changed", "bad_format"):
                settings = read_settings(handler)
                skipped.append(model)
                continue
            raise
        settings = read_settings(handler)
        if response.get("revision"):
            applied.append(model)
    return {"id": check_id, "applied": applied, "skipped": skipped}


def get_agent(handler):
    sid = handler._sid()
    context = handler.server.sessions.context(sid)
    if context is None:
        handler._secret_error("unauthorized", status=401)
        return
    if not handler.server.sessions.price_owner(sid):
        handler._secret_error("forbidden", status=403)
        return
    from . import admin
    try:
        if not admin._models_enabled(admin._REPORTS):
            handler._json(200, {"configured": False})
            return
        result = microbig_models.price_agent_view(admin._REPORTS)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError):
        handler._unavailable()
    else:
        handler._json(200, dict(result, configured=True, csrf_token=context[0]))


def post_agent(handler):
    handler.close_connection = True
    sid, actor = handler._change_allowed()
    if sid is None:
        return
    if not handler.server.sessions.price_owner(sid):
        handler._secret_error("forbidden", status=403)
        return
    if not handler.server.project_posts.acquire(blocking=False):
        handler._json(429, {"error": "busy"}, retry_after=1)
        return
    from . import admin
    try:
        try:
            args = handler._read_secret_body(16384)
            if args is None:
                return
            password = args.pop("confirm_password", None)
            fields = {"revision", "action", "selected", "catalog"}
            if "only" in args:
                fields.add("only")
            if (args.keys() != fields or args.get("action") not in admin.MODEL_ACTIONS
                    or not isinstance(args.get("revision"), str) or not admin._REPORT_ID.fullmatch(args["revision"])):
                raise ValueError()
            correct, retry = handler._reauthenticate(sid, password)
            del password
        except (secret_ipc.RemoteError, ValueError, TypeError):
            handler._json(400, {"error": "bad_request"})
            return
        if not handler.server.sessions.price_owner(sid):
            handler._json(401, {"error": "unauthorized"})
        elif retry:
            handler._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
        elif not correct:
            handler._json(401, {"error": "reauth_failed"})
        else:
            try:
                if not admin._models_enabled(admin._REPORTS):
                    raise microbig_models.Conflict()
                microbig_models.price_agent_change(admin._REPORTS, args, actor)
            except microbig_models.CheckCooldown as exc:
                handler._json(429, {"error": "check_cooldown", "retry_after": exc.retry_after},
                              retry_after=exc.retry_after)
            except microbig_models.CheckRunning:
                handler._json(409, {"error": "check_running"})
            except microbig_models.Conflict:
                handler._json(409, {"error": "settings_changed"})
            except ValueError:
                handler._json(400, {"error": "invalid_selection"})
            except (OSError, KeyError, TypeError, AttributeError, RecursionError):
                handler._unavailable()
            else:
                handler._json(202 if args["action"] == "check" else 200, {"accepted": True})
    finally:
        handler.server.project_posts.release()


def turns(handler):
    from . import admin
    with handler._databases() as (found, databases, missing):
        rows = []
        for _, db in databases:
            if admin._columns(db, "classification_runs"):
                for row in db.execute(f"SELECT {admin._cost_columns(db)}, model_calls FROM classification_runs"):
                    rows.append(dict(row, ts=float(row["created_at"] or 0), auth=row["auth_kind"]))
        for source in found:
            for stage, path in admin._agent_logs(source):
                rows.extend(admin._load_usage(path, None, stage, source, missing))
    return rows, bool(missing)


def get(handler):
    sid = handler._sid()
    context = handler.server.sessions.context(sid)
    if context is None:
        handler._secret_error("unauthorized", status=401)
        return
    if not handler.server.sessions.price_owner(sid):
        handler._secret_error("forbidden", status=403)
        return
    try:
        now = handler.server.clock()
        query = parse_qs(handler.path.partition("?")[2], max_num_fields=1, keep_blank_values=True)
        settings, writable = available(handler)
        data = feed.read()
        if "model" in query:
            name = query["model"][0]
            prices.require(feed.valid_model(name))
            handler._json(200, {"match": prices.proposal(settings, settings.catalog(), name, data, now, search=True)})
            return
        selected = prices.month(query.get("month", [prices.local_month(now)])[0])
        rows, partial = turns(handler)
        result = prices.summarize(settings, rows, selected_models(handler), selected, now, data)
        handler._json(200, dict(result, price_agent=_price_agent_summary(),
                                csrf_token=context[0], writable=writable, partial=partial, now=now))
    except (OSError, sqlite3.Error):
        handler._unavailable()
    except (ValueError, TypeError, OverflowError):
        handler._secret_error("bad_request")


def post(handler):
    handler.close_connection = True
    sid, actor = handler._change_allowed()
    if sid is None:
        return
    if not handler.server.sessions.price_owner(sid):
        handler._secret_error("forbidden", status=403)
        return
    if not handler.server.project_posts.acquire(blocking=False):
        handler._secret_error("busy", retry_after=1)
        return
    try:
        body = handler._read_secret_body(secret_ipc.MAX_VALUE)
        if body is None:
            return
        if handler.path == "/api/prices/check":
            prices.require(not body)
            now = handler.server.clock()
            current_feed = feed.read()
            if (current_feed.get("version") == 2 and current_feed.get("status") == "running"
                    and 0 <= now - (current_feed.get("started_at") or 0) < 300):
                handler._json(409, {"error": "check_running", "id": current_feed.get("id")})
                return
            targets = _check_targets(handler, now)
            check_id = secrets.token_hex(12)
            payload = {"id": check_id, "asked_at": int(now), "models": targets}
            if not feed.ask(payload):
                handler._json(429, {"error": "rate_limited", "retry_after": 15}, retry_after=15)
                return
            handler._json(202, {"asked": True, "id": check_id, "count": len(targets), "agent": _price_agent_summary()["selected"]})
            return
        if handler.path == "/api/prices/sync-check":
            prices.require(not body)
            now = handler.server.clock()
            outcome = _sync_agent_results(handler, actor, now)
            handler._json(200, outcome)
            return
        preview = handler.path == "/api/prices/preview"
        if not preview:
            correct, retry = handler._reauthenticate(sid, body.pop("confirm_password", None))
            if retry:
                handler._secret_error("locked", retry, status=429)
                return
            if not correct:
                handler._secret_error("reauth_failed", status=401)
                return
        if not handler.server.sessions.price_owner(sid):
            handler._secret_error("unauthorized", status=401)
            return
        token = body.pop("preview", None)
        prices.require(body.keys() == {"revision", "change"} and type(body["change"]) is dict)
        settings = read_settings(handler)
        if settings.revision != body["revision"]:
            raise secret_ipc.RemoteError("settings_changed")
        now, change = handler.server.clock(), body["change"]
        before = settings.catalog()
        if change.get("proposal") is not None:
            prices.require(feed.valid_model(change.get("model")))
            match = prices.proposal(settings, before, change["model"], feed.read(), now)
            if not match or change["proposal"] != match["signature"]:
                raise secret_ipc.RemoteError("settings_changed")
        flags = settings.apply(dict(actor=actor, at=now, change=change), preview=preview)
        result = dict(count=0, delta=0, partial=False, flags=flags)
        if change["action"] in ("price", "withdraw"):
            rows, partial = turns(handler)
            result.update(prices.impact(rows, change["model"], before, settings.catalog()), partial=partial)
        proof = prices.digest([actor, body["revision"], dict(change, confirmed=False), result])
        if preview:
            handler._json(200, dict(result, preview=proof))
        elif token != proof:
            raise secret_ipc.RemoteError("settings_changed")
        else:
            response = handler._call_secret_helper("price_change", dict(body, actor=actor))
            handler._json(200, {"revision": response["revision"]})
    except secret_ipc.RemoteError as error:
        handler._secret_error(error.code, error.retry_after)
    except (OSError, sqlite3.Error):
        handler._unavailable()
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as error:
        message = str(error) if isinstance(error, prices.ValidationError) else ""
        handler._json(400, {"error": "bad_request", "message": message})
    finally:
        handler.server.project_posts.release()
