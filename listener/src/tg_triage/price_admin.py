"""Owner-only price settings. Keep the roles integration at the two HTTP entry points."""
import sqlite3
from urllib.parse import parse_qs

from . import model_prices as feed, price_settings as prices, pricing_catalog as rates, secret_ipc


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
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return names - {None}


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
        handler._json(200, dict(result, csrf_token=context[0], writable=writable, partial=partial, now=now))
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
            feed.ask()
            handler._json(202, {"asked": True})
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
