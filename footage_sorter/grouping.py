"""Group items into scenes (time + look + people) and faces into people.

Both are incremental: when footage is added to an existing event, existing scene and
person IDs never change (so files already handed to editors keep their names).
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np


def _unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-6)


# ---------------------------------------------------------------- people

def cluster_people(faces: list[tuple[str, np.ndarray, float]], persons: dict, threshold: float):
    """faces: [(item_id, embedding, score)]. persons: {pid: {"centroid": list, "n": int, ...}} (updated in place).
    Returns ({item_id: set(pid)}, [pid for each input face, in input order])."""
    cents = {pid: _unit(p["centroid"]) for pid, p in persons.items() if p.get("centroid") is not None}
    counts = {pid: int(p.get("n", 1)) for pid, p in persons.items()}
    next_num = 1 + max([int(pid[1:]) for pid in persons] or [0])
    assign: dict[str, set] = {}
    face_pid = []
    order = sorted(range(len(faces)), key=lambda i: -faces[i][2])
    for idx in order:
        item_id, emb, score = faces[idx]
        emb = _unit(emb)
        best, best_sim = None, -1.0
        for pid, c in cents.items():
            s = float(np.dot(c, emb))
            if s > best_sim:
                best, best_sim = pid, s
        if best is not None and best_sim >= threshold:
            n = counts[best]
            cents[best] = _unit(cents[best] * n + emb)
            counts[best] = n + 1
            pid = best
        else:
            pid = f"P{next_num:02d}"
            next_num += 1
            cents[pid] = emb
            counts[pid] = 1
        face_pid.append((idx, item_id, pid))

    # merge pass: two new clusters that drifted together
    new_ids = [p for p in cents if p not in persons]
    merged = {}
    for a in new_ids:
        for b in list(cents):
            if b == a or b in merged or a in merged:
                continue
            if float(np.dot(cents[a], cents[b])) >= threshold + 0.05 and (b in persons or int(b[1:]) < int(a[1:])):
                merged[a] = b
                n = counts[a] + counts[b]
                cents[b] = _unit(cents[b] * counts[b] + cents[a] * counts[a])
                counts[b] = n
                break
    per_face = [None] * len(faces)
    for idx, item_id, pid in face_pid:
        while pid in merged:
            pid = merged[pid]
        assign.setdefault(item_id, set()).add(pid)
        per_face[idx] = pid
    for pid in cents:
        if pid in merged:
            continue
        rec = persons.setdefault(pid, {"name": "", "n": 0})
        rec["centroid"] = cents[pid].tolist()
        rec["n"] = counts[pid]
    return assign, per_face


# ---------------------------------------------------------------- scenes

def assign_scenes(items: list, features: dict, people: dict, scenes: dict,
                  gap_minutes: float, similarity: float) -> dict:
    """items: MediaItem list (with shoot_time). features: {item_id: vec or None}.
    people: {item_id: set(pid)}. scenes: existing {sid: {...}} (updated in place).
    Returns {item_id: sid} for the given items."""
    gap = timedelta(minutes=gap_minutes)
    open_scenes = []  # dicts: sid, centroid, n, start, end, people
    from datetime import datetime
    for sid, s in scenes.items():
        open_scenes.append({
            "sid": sid,
            "centroid": _unit(s["centroid"]) if s.get("centroid") else None,
            "n": int(s.get("n", 1)),
            "start": datetime.fromisoformat(s["start"]),
            "end": datetime.fromisoformat(s["end"]),
            "people": set(s.get("people", [])),
            "new": False,
        })
    next_num = 1 + max([int(sid[1:]) for sid in scenes] or [0])
    result = {}
    for it in sorted(items, key=lambda x: x.shoot_time):
        t = it.shoot_time
        t_end = it.end_time or t
        vec = features.get(it.fingerprint)
        ppl = people.get(it.fingerprint, set())
        best, best_score = None, -1.0
        for sc in open_scenes:
            # in time reach of the scene (allowing overlap with other cameras' clips)
            if t > sc["end"] + gap or t_end < sc["start"] - gap:
                continue
            if vec is None or sc["centroid"] is None:
                score = similarity  # nothing to compare: time decides
            else:
                score = float(np.dot(sc["centroid"], vec))
                if ppl and sc["people"] & ppl:
                    score += 0.06  # same people -> more likely the same moment/place
            # prefer the scene that is closest in time when scores tie
            closeness = -abs((t - sc["end"]).total_seconds()) / 1e7
            if score + closeness > best_score:
                best, best_score = sc, score + closeness
        if best is not None and best_score >= similarity - 1e-3:
            sc = best
            if vec is not None:
                sc["centroid"] = vec if sc["centroid"] is None else _unit(sc["centroid"] * min(sc["n"], 20) + vec)
            sc["n"] += 1
            sc["start"] = min(sc["start"], t)
            sc["end"] = max(sc["end"], t_end)
            sc["people"] |= ppl
        else:
            sc = {"sid": None, "centroid": vec, "n": 1, "start": t, "end": t_end, "people": set(ppl), "new": True}
            open_scenes.append(sc)
        result[it.fingerprint] = sc

    # small new scenes (1 file) next to a bigger one: fold into the neighbour in time
    new_sc = [s for s in open_scenes if s["new"]]
    for s in new_sc:
        if s["n"] > 1:
            continue
        neigh = [o for o in open_scenes if o is not s and o["n"] > 1 and o.get("absorbed") is None
                 and s["start"] <= o["end"] + gap / 2 and s["end"] >= o["start"] - gap / 2]
        if neigh:
            tgt = max(neigh, key=lambda o: (float(np.dot(o["centroid"], s["centroid"]))
                                            if o["centroid"] is not None and s["centroid"] is not None else 0))
            sim = (float(np.dot(tgt["centroid"], s["centroid"]))
                   if tgt["centroid"] is not None and s["centroid"] is not None else similarity)
            if sim >= similarity - 0.12:
                s["absorbed"] = tgt
                tgt["start"] = min(tgt["start"], s["start"])
                tgt["end"] = max(tgt["end"], s["end"])
                tgt["n"] += 1

    def final(sc):
        while sc.get("absorbed") is not None:
            sc = sc["absorbed"]
        return sc

    # number new scenes in time order
    for sc in sorted([s for s in open_scenes if s["new"] and s.get("absorbed") is None], key=lambda s: s["start"]):
        sc["sid"] = f"S{next_num:02d}"
        next_num += 1
    for sc in open_scenes:
        if sc.get("absorbed") is not None:
            continue
        rec = scenes.setdefault(sc["sid"], {"name": ""})
        rec["centroid"] = sc["centroid"].tolist() if sc["centroid"] is not None else None
        rec["n"] = sc["n"]
        rec["start"] = sc["start"].isoformat()
        rec["end"] = sc["end"].isoformat()
        rec["people"] = sorted(sc["people"])
    return {fid: final(sc)["sid"] for fid, sc in result.items()}
