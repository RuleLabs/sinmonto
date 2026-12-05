"""Sonde A3 : mêmes entrées -> mêmes sorties, quel que soit PYTHONHASHSEED.
Exclut trace_id (uuid4, hors déterminisme : docs/core-spec.md, section 5)."""
import sys, json, hashlib, uuid
from decimal import Decimal
sys.path.insert(0, ".")
from sinmonto import DecisionEngine, Effect, Fact, Field, ManualClock, Rule, Signal

_n = [1000]
def nid():
    _n[0] += 1
    return uuid.UUID(int=_n[0])

TS = Decimal("1700000000")
def mk_fact(entity, payload, ftype="evt"):
    return Fact(fact_id=nid(), entity_id=entity, fact_type=ftype, _payload=payload, timestamp=TS)
def mk_signal(fact):
    return Signal(signal_id=nid(), fact=fact, signal_type="evt", timestamp=TS)

engine = DecisionEngine(clock=ManualClock(TS))

# 40 règles, priorités volontairement égales par paquets, champs de noms variés
names = [f"champ_{c}" for c in "abcdefghijklmnopqrstuvwxyz"] + ["amount", "vip", "country", "kind", "tier", "risk"]
for i in range(40):
    f1, f2, f3 = names[i % len(names)], names[(i * 7 + 3) % len(names)], names[(i * 11 + 5) % len(names)]
    cond = (Field(f1) > 10) & ((Field(f2) == "x") | ~(Field(f3) == True))
    prio = (i // 8) * 10                      # 8 règles à égalité par paquet
    def make_action(i=i):
        def action(ctx, fact):
            out = [Effect(f"eff_{i}", {"i": i}, f"r{i}"), {f"k{i % 5}": i}]
            if i % 13 == 0 and fact.fact_type == "evt":   # cascade vers une autre entité
                out.append(Signal(signal_id=nid(), fact=Fact(
                    fact_id=nid(), entity_id=fact.entity_id + "_child", fact_type="derived",
                    _payload={"champ_a": 99, "from": i}, timestamp=TS), signal_type="derived", timestamp=TS))
            return out
        return action
    engine.add_rule(Rule(f"r{i}", priority=prio, condition=cond, action=make_action()))
engine.compile()

def ctree(t):
    return [t.kind, t.description, t.result, t.actual_value, [ctree(c) for c in t.children]]

out = []
for k in range(40):
    payload = {n: (11 + (k * 3 + j) % 9 if j % 2 else ("x" if (k + j) % 3 == 0 else True)) for j, n in enumerate(names)}
    d = engine.evaluate(mk_signal(mk_fact(f"user_{k % 6}", payload)))
    out.append({
        "effects": [(e.effect_type, dict(e.payload), e.rule_id) for e in d.effects],
        "order": list(d.trace.evaluation_order),
        "traces": [(r.rule_id, r.matched, r.hop, str(r.trigger_signal_id), str(r.duration_ms), ctree(r.condition_tree)) for r in d.trace.rule_traces],
        "ver": d.context_version, "err": d.has_errors,
    })
ctxs = {}
for e in sorted({f"user_{k % 6}" for k in range(40)} | {f"user_{k % 6}_child" for k in range(40)}):
    c = engine._context_store.get_latest(e)
    if c is not None:
        ctxs[e] = [c.version, list(c.values.items()), [str(u) for u in c.causality], str(c.timestamp)]
blob = json.dumps([out, ctxs], default=str)        # sans sort_keys : l'ordre fait partie de la sortie
print(hashlib.sha256(blob.encode()).hexdigest(), len(blob), "octets,", sum(len(o["effects"]) for o in out), "effets,", sum(1 for o in out for t in o["traces"] if t[2] > 0), "traces de hop>0")
