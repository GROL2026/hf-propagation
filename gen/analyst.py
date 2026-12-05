"""Optional AI analyst: one short plain-English read per region, written by Claude from the build's own numbers.
Runs only when ANTHROPIC_API_KEY is set; refreshed every REFRESH_H hours and cached in data/analyst.json.
Any failure returns None and the page simply omits the box."""
import json, os, urllib.request

MODEL = os.environ.get("HF_ANALYST_MODEL", "claude-haiku-5-5")
REFRESH_H = 3
CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "analyst.json")

SYSTEM = ("You are the analyst for an HF radio propagation report used by Army MARS operators in one FEMA region. "
          "Write ONLY from the JSON facts given. Never invent numbers, bands or times. Plain language, no hype. "
          "Return JSON: {\"summary\": 2-3 sentences on what is workable now and why, "
          "\"changes\": 1-2 sentences on what is changing in the next 12 hours or since the last run, "
          "\"watch\": one sentence on the main risk or uncertainty, including when the data is a backup or stale}.")


def _log(msg):
    """Last problem, kept in data/analyst_status.txt so it can be read without Actions logs. Never contains the key."""
    try:
        open(os.path.join(os.path.dirname(CACHE), "analyst_status.txt"), "w").write(msg + "\n")
    except Exception:
        pass


def _load():
    try:
        return json.load(open(CACHE))
    except Exception:
        return {}


def analyze(region_id, facts, slot_hour):
    """slot_hour: integer hours since epoch for the build; returns dict or None."""
    cache = _load()
    ent = cache.get(str(region_id))
    if ent and slot_hour - ent.get("slot", -99) < REFRESH_H:
        return ent["text"]
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        _log("no ANTHROPIC_API_KEY in the build environment")
        return ent["text"] if ent else None
    try:
        body = json.dumps({"model": MODEL, "max_tokens": 2000, "thinking": {"type": "disabled"}, "system": SYSTEM,
                           "messages": [{"role": "user", "content": json.dumps(facts)}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", body,
                                     {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        out = json.load(urllib.request.urlopen(req, timeout=40))
        txt = "".join(b.get("text", "") for b in out["content"] if b.get("type") == "text")
        raw = txt
        text = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
        assert all(k in text for k in ("summary", "changes", "watch"))
    except Exception as e:
        detail = getattr(e, "read", lambda: b"")()[:300] or (locals().get("txt") or str(locals().get("out", ""))[:400])
        _log(f"region {region_id}: {type(e).__name__}: {e} {detail!r}")
        return ent["text"] if ent else None
    _log("ok")
    cache[str(region_id)] = {"slot": slot_hour, "text": text}
    try:
        json.dump(cache, open(CACHE, "w"), indent=1)
    except Exception:
        pass
    return text
