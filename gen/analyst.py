"""Optional AI analyst: one short plain-English read per region, written by Claude from the build's own numbers.
Runs only when ANTHROPIC_API_KEY is set; refreshed every 3 h, or every 15 min for a region while the gray line is over its HQ (fast=True), cached in data/analyst.json.
Any failure returns None and the page simply omits the box."""
import json, os, urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

MODEL = os.environ.get("HF_ANALYST_MODEL", "claude-haiku-5-5")
FAST_MIN, SLOW_MIN = 14, 175         # a little under 15 min / 3 h so a build a minute late still refreshes
FIDO_CHANNELS = {"M139": 3245, "M094": 4036, "M165": 5394.5, "M117": 6913, "M116": 7588.5}   # Region 5 designator -> kHz
FIDO_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "fido.txt")
FIDO_ADD = (" Also return \"fido\": the ONE best Region 5 channel designator for the next few hours. Region 5 channels are for in-region (NVIS, 0-300 mi) work, "
            "so a channel ABOVE the NVIS path MUF (facts.region5_channels.nvis_path_muf_mhz) or above the foF2 forecast for the coming hours will skip over the region and is not usable. "
            "Choose only from channels marked usable_now=true: take the highest one that still sits comfortably below the NVIS path MUF and the near-term foF2 forecast (higher is better for absorption/noise), "
            "and above the lowest usable frequency/absorption limit. Return just the designator, e.g. \"M117\", never the frequency.")


def fido_facts(nvis_muf):
    """Channel table for the prompt: MHz, and whether each is under the NVIS path MUF right now (all usable if the MUF is unknown)."""
    ch = {d: {"mhz": round(k / 1000, 3), "usable_now": (nvis_muf is None or k / 1000 <= nvis_muf)} for d, k in FIDO_CHANNELS.items()}
    if not any(v["usable_now"] for v in ch.values()):      # night with a very low MUF: the lowest channel is the only sensible choice
        ch[min(FIDO_CHANNELS, key=FIDO_CHANNELS.get)]["usable_now"] = True
    return {"nvis_path_muf_mhz": nvis_muf, "channels": ch}


CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "analyst.json")

SYSTEM = ("You are the analyst for an HF radio propagation report used by Army MARS operators in one FEMA region. "
          "Write ONLY from the JSON facts given. Never invent numbers, bands or times. Never say an ionosonde is down, offline or not reporting: the facts only show whether OUR fetch from GIRO worked (ionosonde_fetch_status); if it did not, say the data could not be retrieved at this update and the station may be fine. Plain language, no hype. "
          "Return JSON: {\"summary\": 2-3 sentences on what is workable now and why, "
          "\"changes\": 1-2 sentences on what is changing in the next 12 hours or since the last run, "
          "\"watch\": one sentence on the main risk or uncertainty, including when the data is a backup or stale, "
          "\"sources\": one sentence saying whether the data sources (ionosonde, GloTEC backup, model, WSPR) agree and which to trust, "
          "\"report_card\": one sentence explaining how the last forecast scored and, if misses are visible in the facts, why, "
          "\"alert\": plain-English operator warning ONLY if the facts list an active NOAA watch, warning or alert, naming affected bands and timing; otherwise an empty string}. "
          "If a fact is missing, say it is unavailable; do not guess.")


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


def written_iso(region_id):
    """ISO UTC time the cached analysis for this region was written, or ''."""
    ent = _load().get(str(region_id))
    if not ent or ent.get("slot", 0) < 10_000_000:  # older cache entries counted hours, not minutes
        return ""
    return datetime.fromtimestamp(ent["slot"] * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _log_fido(designator, slot_min):
    """Prepend 'date/time  designator' to data/fido.txt (newest first, grows forever). Designator only, never the frequency."""
    try:
        et = datetime.fromtimestamp(slot_min * 60, timezone.utc).astimezone(ZoneInfo("America/New_York"))
        line = f"{et:%Y-%m-%d %H:%M} {et.tzname()}  {designator}\n"
        old = open(FIDO_FILE).read() if os.path.exists(FIDO_FILE) else ""
        open(FIDO_FILE, "w").write(line + old)
    except Exception as e:
        _log(f"fido log: {e}")


def analyze(region_id, facts, slot_min, system=None, fast=False):
    """slot_min: integer minutes since epoch for the build; returns dict or None."""
    cache = _load()
    ent = cache.get(str(region_id))
    if ent and ent.get("v") == 3 and slot_min - ent.get("slot", -10**9) < (FAST_MIN if fast else SLOW_MIN):
        return ent["text"]
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        _log("no ANTHROPIC_API_KEY in the build environment")
        return ent["text"] if ent else None
    try:
        body = json.dumps({"model": MODEL, "max_tokens": 2500, "thinking": {"type": "disabled"}, "system": (system or SYSTEM) + (FIDO_ADD if str(region_id) == "5" else ""),
                           "messages": [{"role": "user", "content": json.dumps(facts)}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", body,
                                     {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        out = json.load(urllib.request.urlopen(req, timeout=40))
        txt = "".join(b.get("text", "") for b in out["content"] if b.get("type") == "text")
        raw = txt
        text = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
        if str(region_id) == "5":
            text["fido"] = str(text.get("fido", "")).strip().upper()
            assert text["fido"] in FIDO_CHANNELS, f"bad fido designator {text['fido']!r}"
            ok = [d for d, v in facts["region5_channels"]["channels"].items() if v["usable_now"]]
            assert text["fido"] in ok, f"fido {text['fido']} is above the NVIS MUF; usable: {ok}"
        assert all(k in text for k in (("headline", "net_note") if system is NAT_SYSTEM else ("summary", "changes", "watch", "sources", "report_card")))
    except Exception as e:
        detail = getattr(e, "read", lambda: b"")()[:300] or (locals().get("txt") or str(locals().get("out", ""))[:400])
        _log(f"region {region_id}: {type(e).__name__}: {e} {detail!r}")
        return ent["text"] if ent else None
    _log("ok")
    if str(region_id) == "5":
        _log_fido(text["fido"], slot_min)
    cache[str(region_id)] = {"v": 3, "slot": slot_min, "text": text}
    try:
        json.dump(cache, open(CACHE, "w"), indent=1)
    except Exception:
        pass
    return text


NAT_SYSTEM = ("You write the daily summary for a US HF propagation report used by Army MARS operators. Write ONLY from the JSON facts. "
              "Never invent numbers. Plain language. Return JSON: {\"headline\": one sentence, \"best\": 2 sentences on the best regions/bands today, "
              "\"worst\": 1-2 sentences on the weakest areas or risks, \"ahead\": 2 sentences on the next 24 hours including any NOAA watch, "
              "\"net_note\": one ready-to-read sentence for a net announcement}.")


def analyze_national(facts, slot_min):
    return analyze("nat", facts, slot_min, NAT_SYSTEM)
