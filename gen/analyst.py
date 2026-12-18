"""Optional AI analyst: one short plain-English read per region, written by Claude from the build's own numbers.
Runs only when ANTHROPIC_API_KEY is set; cached in data/analyst.json. Refreshed:
  - every 3 h (scheduled),
  - every build (10 min) for a region while the gray line is over its HQ (fast=True),
  - early, at most every 30 min, when conditions change sharply (see changed()): rating, a best band, a new NOAA
    alert, Kp by 2 or more, foF2 by 25 % (and 0.7 MHz), or the data source switching between ionosonde and backup.
Besides the prose, each answer carries a "structured" block of fixed enums for apps (validated here; anything
outside the allowed values becomes null). Any failure returns None and the page simply omits the box."""
import json, os, urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

MODEL = os.environ.get("HF_ANALYST_MODEL", "claude-haiku-5-5")
FAST_MIN, SLOW_MIN = 9, 175          # every build (10 min) in the gray line / 3 h, a little under so a late build still refreshes
EARLY_MIN = 29                       # an early refresh on a sharp change waits at least this long after the last one
VERSION = 4                          # bump to discard cached answers when the requested format changes
BANDS = ["160 m", "80 m", "60 m", "40 m", "30 m", "20 m", "17 m", "15 m", "12 m", "10 m", "6 m"]
ENUMS = {"overall": ["Good", "Fair", "Poor"], "confidence": ["high", "medium", "low"],
         "trend_12h": ["improving", "steady", "worsening", "mixed"],
         "source_agreement": ["agree", "partial", "disagree", "unknown"],
         "trusted_source": ["ionosonde", "glotec_backup", "model", "wspr", "unknown"],
         "risk_type": ["geomagnetic", "radio_blackout", "radiation", "absorption", "aurora", "sporadic_e", "weather",
                       "data_quality", "low_muf", "other"],
         "severity": ["low", "moderate", "high"]}
FIDO_CHANNELS = {"M139": 3245, "M094": 4036, "M165": 5394.5, "M117": 6913, "M116": 7588.5}   # Region 5 designator -> kHz
FIDO_STATE = os.path.join(os.path.dirname(__file__), "..", "data", "fido_state.json")
FIDO_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "fido.txt")
CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "analyst.json")

SYSTEM = ("You are the analyst for an HF radio propagation report used by Army MARS operators in one FEMA region. "
          "Write ONLY from the JSON facts given. Never invent numbers, bands or times. Never say an ionosonde is down, offline or not reporting: the facts only show whether OUR fetch from GIRO worked (ionosonde_fetch_status); if it did not, say the data could not be retrieved at this update and the station may be fine. Plain language, no hype. "
          "Return JSON: {\"summary\": 2-3 sentences on what is workable now and why, "
          "\"changes\": 1-2 sentences on what is changing in the next 12 hours or since the last run, "
          "\"watch\": one sentence on the main risk or uncertainty, including when the data is a backup or stale, "
          "\"sources\": one sentence saying whether the data sources (ionosonde, GloTEC backup, model, WSPR) agree and which to trust, "
          "\"report_card\": one sentence explaining how the last forecast scored and, if misses are visible in the facts, why, "
          "\"alert\": plain-English operator warning ONLY if the facts list an active NOAA watch, warning or alert, naming affected bands and timing; otherwise an empty string, "
          "\"structured\": {\"overall\": \"Good\"|\"Fair\"|\"Poor\", \"confidence\": \"high\"|\"medium\"|\"low\", "
          "\"trend_12h\": \"improving\"|\"steady\"|\"worsening\"|\"mixed\", "
          "\"recommended_bands\": {\"nvis\": band or null, \"regional\": band or null, \"long\": band or null} using band names exactly as in the facts (e.g. \"40 m\"), "
          "\"usable_bands\": {\"nvis\": [bands], \"regional\": [bands], \"long\": [bands]}, "
          "\"source_agreement\": \"agree\"|\"partial\"|\"disagree\"|\"unknown\", \"trusted_source\": \"ionosonde\"|\"glotec_backup\"|\"model\"|\"wspr\"|\"unknown\", "
          "\"risks\": [{\"type\": \"geomagnetic\"|\"radio_blackout\"|\"radiation\"|\"absorption\"|\"aurora\"|\"sporadic_e\"|\"weather\"|\"data_quality\"|\"low_muf\"|\"other\", "
          "\"severity\": \"low\"|\"moderate\"|\"high\", \"when\": short text, \"detail\": one short sentence}], "
          "\"key_numbers_cited\": {name: value} for every number you used in the prose, copied from the facts}}. "
          "If a fact is missing, say it is unavailable; do not guess.")


def _log(msg, key="general"):
    """Last outcome per region, kept in data/analyst_status.txt so it can be read without Actions logs. Never contains the key."""
    path = os.path.join(os.path.dirname(CACHE), "analyst_status.txt")
    try:
        lines = {}
        for l in open(path).read().splitlines():
            if ": " in l and not l.startswith(" "):
                k, v = l.split(": ", 1)
                lines[k] = v
    except Exception:
        lines = {}
    lines[str(key)] = f"{datetime.now(timezone.utc):%Y-%m-%d %H:%MZ} {msg}"[:600]
    try:
        open(path, "w").write("".join(f"{k}: {v}\n" for k, v in sorted(lines.items())))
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
    return _iso(ent["slot"])


def _iso(slot_min):
    return datetime.fromtimestamp(slot_min * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def meta(region_id, fast=False):
    """Everything an app needs to judge the cached analysis: when, why, which model, from which facts, what's next."""
    ent = _load().get(str(region_id))
    if not ent or ent.get("slot", 0) < 10_000_000:
        return None
    slot = ent["slot"]
    return {"written": _iso(slot), "model": ent.get("model") or MODEL, "format_version": ent.get("v"),
            "refresh_reason": ent.get("reason"),
            "next_scheduled_refresh": _iso(slot + (FAST_MIN + 1 if fast else SLOW_MIN + 5)),
            "refresh_policy": {"scheduled_minutes": 180, "gray_line_minutes": 10 if region_id != "nat" else None,
                               "early_on_sharp_change_min_gap_minutes": EARLY_MIN + 1,
                               "sharp_change_rules": CHANGE_RULES},
            "facts": ent.get("facts"), "conditions_at_writing": ent.get("sig")}


CHANGE_RULES = ["overall rating changed", "best band changed on any path class", "a new NOAA alert, watch or warning",
                "Kp moved by 2 or more", "foF2 moved by 25 % and at least 0.7 MHz",
                "data source switched between ionosonde and GloTEC backup", "national: any region's rating changed"]


def changed(old, new):
    """Why conditions now differ sharply from those the cached analysis described ('' if they don't)."""
    if not old or not new:
        return ""
    why = []
    if old.get("rating") != new.get("rating"):
        why.append(f"rating {old.get('rating')} -> {new.get('rating')}")
    for k in ("nvis", "regional", "long"):
        if (old.get("best") or {}).get(k) != (new.get("best") or {}).get(k):
            why.append(f"best {k} band {(old.get('best') or {}).get(k)} -> {(new.get('best') or {}).get(k)}")
    if set(new.get("alerts") or []) - set(old.get("alerts") or []):
        why.append("new NOAA alert")
    ko, kn = old.get("kp"), new.get("kp")
    if ko is not None and kn is not None and abs(kn - ko) >= 2:
        why.append(f"Kp {ko} -> {kn}")
    fo, fn = old.get("foF2"), new.get("foF2")
    if fo and fn and abs(fn - fo) >= 0.7 and abs(fn - fo) / fo >= 0.25:
        why.append(f"foF2 {fo} -> {fn} MHz")
    if old.get("backup") != new.get("backup"):
        why.append("data source switched")
    if old.get("ratings") != new.get("ratings") and old.get("ratings") is not None:
        why.append("a region's rating changed")
    return "; ".join(why)


def _enum(v, key):
    return v if v in ENUMS[key] else None


def _band(v):
    return v if v in BANDS else None


def clean_structured(st, national=False):
    """Keep only allowed values, so an app can switch on them safely."""
    if not isinstance(st, dict):
        return None
    out = {"overall": _enum(st.get("overall"), "overall"), "confidence": _enum(st.get("confidence"), "confidence"),
           "risks": []}
    for r in (st.get("risks") or [])[:8]:
        if isinstance(r, dict) and (r.get("detail") or r.get("severity")):
            out["risks"].append({"type": _enum(r.get("type"), "risk_type") or "other",
                                 "severity": _enum(r.get("severity"), "severity"),
                                 "when": str(r.get("when") or "")[:120] or None, "detail": str(r.get("detail") or "")[:300] or None})
    if national:
        ids = lambda xs: [x for x in (xs or []) if isinstance(x, int) and 1 <= x <= 10]  # noqa: E731
        out.update({"best_regions": ids(st.get("best_regions")), "weakest_regions": ids(st.get("weakest_regions")),
                    "trend_24h": _enum(st.get("trend_24h"), "trend_12h")})
        return out
    rb, ub = st.get("recommended_bands") or {}, st.get("usable_bands") or {}
    out.update({"trend_12h": _enum(st.get("trend_12h"), "trend_12h"),
                "recommended_bands": {k: _band(rb.get(k)) for k in ("nvis", "regional", "long")},
                "usable_bands": {k: [b for b in (ub.get(k) or []) if _band(b)] for k in ("nvis", "regional", "long")},
                "source_agreement": _enum(st.get("source_agreement"), "source_agreement"),
                "trusted_source": _enum(st.get("trusted_source"), "trusted_source"),
                "key_numbers_cited": {str(k)[:40]: v for k, v in (st.get("key_numbers_cited") or {}).items()
                                      if isinstance(v, (int, float, str)) and not isinstance(v, bool)} if isinstance(st.get("key_numbers_cited"), dict) else {}})
    return out


def log_fido(designator, slot_min):
    """Prepend 'date/time  designator' to data/fido.txt (newest first, grows forever). Designator only, never the frequency."""
    try:
        et = datetime.fromtimestamp(slot_min * 60, timezone.utc).astimezone(ZoneInfo("America/New_York"))
        line = f"{et:%Y-%m-%d %H:%M} {et.tzname()}  {designator}\n"
        old = open(FIDO_FILE).read() if os.path.exists(FIDO_FILE) else ""
        open(FIDO_FILE, "w").write(line + old)
    except Exception as e:
        _log(f"fido log: {e}")


def _parse(txt):
    """The JSON object in the reply, forgiving a missing closing brace or two (the model sometimes drops the last one)."""
    t = txt[txt.index("{"):txt.rindex("}") + 1]
    for extra in ("", "}", "}}", "}}}"):
        try:
            return json.loads(t + extra)
        except ValueError:
            continue
    return json.loads(t)              # raise the original error


def analyze(region_id, facts, slot_min, system=None, fast=False, sig=None):
    """slot_min: integer minutes since epoch for the build; sig: the conditions that matter (see changed()).
    Returns the text dict (with "structured") or None."""
    cache = _load()
    ent = cache.get(str(region_id))
    age = slot_min - ent.get("slot", -10**9) if ent else 10**9
    reason = ""
    if ent and ent.get("v") == VERSION:
        if age >= (FAST_MIN if fast else SLOW_MIN):
            reason = "gray_line" if fast else "scheduled"
        elif age >= EARLY_MIN:
            why = changed(ent.get("sig"), sig)
            reason = f"conditions_changed: {why}" if why else ""
        if not reason:
            return ent["text"]
    else:
        reason = "first" if not ent else "format_update"
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        _log("no ANTHROPIC_API_KEY in the build environment")
        return ent["text"] if ent else None
    nat = system is NAT_SYSTEM
    try:
        body = json.dumps({"model": MODEL, "max_tokens": 8000, "thinking": {"type": "disabled"}, "system": system or SYSTEM,
                           "messages": [{"role": "user", "content": json.dumps(facts)}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", body,
                                     {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        out = json.load(urllib.request.urlopen(req, timeout=120))
        txt = "".join(b.get("text", "") for b in out["content"] if b.get("type") == "text")
        text = _parse(txt)
        assert all(k in text for k in (("headline", "net_note") if nat else ("summary", "changes", "watch", "sources", "report_card")))
        text["structured"] = clean_structured(text.get("structured"), national=nat)
    except Exception as e:
        detail = getattr(e, "read", lambda: b"")()[:300] or (locals().get("txt") or str(locals().get("out", ""))[:400])
        stop = (locals().get("out") or {}).get("stop_reason") if isinstance(locals().get("out"), dict) else None
        _log(f"{type(e).__name__}: {e} stop_reason={stop} {detail!r}", region_id)
        return ent["text"] if ent else None
    _log(f"ok ({reason})", region_id)
    cache[str(region_id)] = {"v": VERSION, "slot": slot_min, "text": text, "model": out.get("model") or MODEL,
                             "reason": reason, "facts": facts, "sig": sig}
    print(f"analyst {region_id}: refreshed ({reason})")
    try:
        json.dump(cache, open(CACHE, "w"), indent=1)
    except Exception:
        pass
    return text


NAT_SYSTEM = ("You write the daily summary for a US HF propagation report used by Army MARS operators. Write ONLY from the JSON facts. "
              "Never invent numbers. Plain language. Return JSON: {\"headline\": one sentence, \"best\": 2 sentences on the best regions/bands today, "
              "\"worst\": 1-2 sentences on the weakest areas or risks, \"ahead\": 2 sentences on the next 24 hours including any NOAA watch, "
              "\"net_note\": one ready-to-read sentence for a net announcement, "
              "\"structured\": {\"overall\": \"Good\"|\"Fair\"|\"Poor\", \"confidence\": \"high\"|\"medium\"|\"low\", "
              "\"trend_24h\": \"improving\"|\"steady\"|\"worsening\"|\"mixed\", \"best_regions\": [region numbers], \"weakest_regions\": [region numbers], "
              "\"risks\": [{\"type\": \"geomagnetic\"|\"radio_blackout\"|\"radiation\"|\"absorption\"|\"aurora\"|\"sporadic_e\"|\"weather\"|\"data_quality\"|\"low_muf\"|\"other\", "
              "\"severity\": \"low\"|\"moderate\"|\"high\", \"when\": short text, \"detail\": one short sentence}]}}.")


def analyze_national(facts, slot_min, sig=None):
    return analyze("nat", facts, slot_min, NAT_SYSTEM, sig=sig)
