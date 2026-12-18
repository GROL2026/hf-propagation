"""JSON Schemas for the /api/v1 files, inferred from the files this build wrote (all 10 regions merged).

Written to /api/v1/schema/<name>.schema.json and listed in index.json. They describe the shape (keys, types, nesting)
an app can expect; they never forbid extra keys, because version 1 only ever adds fields. Standard library only.
"""
import json
import os

NAMES = {                      # schema name -> files it is inferred from (relative to /api/v1/)
    "index": ["index.json"],
    "latest": ["latest.json"],
    "national": ["national.json"],
    "region": [f"regions/{n}.json" for n in range(1, 11)],
    "nvis_summary": [f"regions/{n}/nvis_summary.json" for n in range(1, 11)],
    "ionosondes": ["ionosondes.json"],
    "reference": ["reference.json"],
    "fido": ["fido.json"],
}
MAP_KEYS = 40                  # a dict with more keys than this is treated as a map (e.g. keyed by state or time)


def _t(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    return "object"


def infer(values):
    """One schema covering every value in `values`."""
    types = sorted({_t(v) for v in values})
    if "integer" in types and "number" in types:
        types.remove("integer")
    sch = {"type": types[0] if len(types) == 1 else types}
    objs = [v for v in values if isinstance(v, dict)]
    if objs:
        keys = {}
        for o in objs:
            for k, v in o.items():
                keys.setdefault(k, []).append(v)
        if len(keys) > MAP_KEYS:
            sch["additionalProperties"] = infer([v for vs in keys.values() for v in vs])
        else:
            sch["properties"] = {k: infer(vs) for k, vs in keys.items()}
    arrs = [v for v in values if isinstance(v, list)]
    if arrs:
        items = [x for a in arrs for x in a]
        if items:
            sch["items"] = infer(items[:5000])
    strs = [v for v in values if isinstance(v, str)]
    if strs and len(strs) == len(values) and all(len(s) == 20 and s[10] == "T" and s.endswith("Z") for s in strs[:50]):
        sch["format"] = "date-time"
    return sch


def write(base):
    """Write the schemas under base/schema/ and return {name: url}."""
    out = {}
    for name, files in NAMES.items():
        docs = []
        for f in files:
            try:
                docs.append(json.load(open(os.path.join(base, f))))
            except (OSError, ValueError):
                continue
        if not docs:
            continue
        sch = {"$schema": "https://json-schema.org/draft/2020-12/schema",
               "$id": f"https://hf.fairclouds.com/api/v1/schema/{name}.schema.json",
               "title": f"HF Conditions /api/v1 {name} file", "description": "Inferred from the published files. Extra keys may appear; ignore keys you do not know.",
               **infer(docs)}
        os.makedirs(os.path.join(base, "schema"), exist_ok=True)
        with open(os.path.join(base, "schema", f"{name}.schema.json"), "w") as fh:
            json.dump(sch, fh, separators=(",", ":"))
        out[name] = f"/api/v1/schema/{name}.schema.json"
    return out
