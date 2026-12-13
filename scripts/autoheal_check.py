# Starts autonomous runs and reports whether each healed with no human calls (only start + polling).
import json, sys, time, urllib.request
B = "http://localhost:8000/api"
def req(path, body=None):
    r = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, headers={"content-type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=600))
llm = sys.argv[1]; faults = sys.argv[2].split(",")
for fault in faults:
    t0 = time.time()
    run = req("/demo/start", {"fault": fault, "autoheal": True, "llm": llm, "step_delay_ms": 0})
    rid = run["run_id"]
    while True:
        s = req(f"/runs/{rid}")["run"]
        settled = s["status"] == "done" and (s["heal"] and s["heal"][-1]["status"] != "running")
        if settled or time.time() - t0 > 900: break
        time.sleep(1)
    snap = req(f"/runs/{rid}")
    ev = {e["id"]: e for e in snap["events"]}
    a = req(f"/runs/{rid}/analysis?branch=main")
    det = ev[a["detections"][0]] if a["detections"] else None
    print(f"\n== fault={fault} llm={llm} · {time.time()-t0:.1f}s · active_branch={s['active_branch']}")
    print("  detección:", det and det["error"]["message"][:120])
    for h in s["heal"]:
        root = ev[h["root_event"]]
        print(f"  intento {h['attempt']}: raíz={root['key']} ({root['type']}) fuente={h['source']} → {h['status']}; corregido={json.dumps(h['corrected_output'])[:80]}")
        print(f"    {h['explanation'][:160]}")
    if s["active_branch"] != "main":
        ab = req(f"/runs/{rid}/analysis?branch={s['active_branch']}")
        print("  rama curada: detecciones =", len(ab["detections"]), "· final =", json.dumps([b for b in s["branches"] if b["branch_id"] == s["active_branch"]][0]["final_output"])[:140])
        cmp = req(f"/runs/{rid}/compare?original=main&counterfactual={s['active_branch']}")
        print(f"  reutilizados={len(cmp['reused'])} re-ejecutados={len(cmp['reexecuted'])} cambiados={len(cmp['changed'])}")
