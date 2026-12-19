"""Scope VFB timing fragments by composition instance and resolve explicit EOC edges.

Timing containers can repeat across modular exports. They are not SWC definitions.
The original XML files are never modified. Only explicit successor references
are interpreted; collection order is not treated as runnable execution order.
"""
from collections import defaultdict

def text(e, path):
    return (e.findtext(path) or '').strip()

def collect_vfb_edges(fragments, composition_instances, prototype_chains, runnables):
    edges, warnings, errors = [], [], []
    nodes = defaultdict(set)
    pending = []
    by_ref = defaultdict(list)
    for r in runnables:
        by_ref[r['ref']].append(r)

    def warn(subject, reason, source):
        warnings.append({'category':'VFB timing','subject':subject,
                         'reason':reason,'detail':source})

    for timing_path, timing, source in fragments:
        default_base = text(timing, 'COMPONENT-REF')
        for con in timing.findall('.//EXECUTION-ORDER-CONSTRAINT'):
            con_name = text(con, 'SHORT-NAME')
            con_path = timing_path + '/' + con_name
            base = text(con, 'BASE-COMPOSITION-REF') or default_base
            scopes = composition_instances.get(base, [])
            if not scopes:
                warn(con_path, 'Composition scope not resolved: ' + (base or '(missing)'), source)
                continue
            for scope in scopes:
                prefix = scope + '/' if scope else ''
                for item in con.findall('./ORDERED-ELEMENTS/EOC-EXECUTABLE-ENTITY-REF'):
                    item_name = text(item, 'SHORT-NAME')
                    node_path = con_path + '/' + item_name
                    executable = text(item, 'EXECUTABLE-REF')
                    contexts = [(x.text or '').strip() for x in item.findall('.//CONTEXT-COMPONENT-REF')]
                    target = text(item, './COMPONENT-IREF/TARGET-COMPONENT-REF')
                    wanted = tuple(contexts + ([target] if target else []))
                    candidates = []
                    for r in by_ref.get(executable, []):
                        inst = r['instance']
                        if scope and not inst.startswith(prefix):
                            continue
                        chain = prototype_chains.get(inst, ())
                        # A reference must match the component prototype chain; a
                        # unique runnable reference alone is insufficient if IREF exists.
                        if wanted and (len(chain)<len(wanted) or chain[-len(wanted):]!=wanted):
                            continue
                        candidates.append(inst + ':' + r['name'])
                    if not item_name or len(candidates)!=1:
                        warn(node_path, 'Executable/context unresolved or ambiguous: '+executable, source)
                        continue
                    key = (scope, node_path)
                    nodes[key].add(candidates[0])
                    for successor in item.findall('./SUCCESSOR-REFS/SUCCESSOR-REF'):
                        ref = (successor.text or '').strip()
                        if ref:
                            pending.append((key, (scope, ref), source))
                if not con.findall('./ORDERED-ELEMENTS/EOC-EXECUTABLE-ENTITY-REF'):
                    warn(con_path, 'Unsupported VFB execution-order representation', source)
    for key, values in nodes.items():
        if len(values)>1:
            errors.append('Conflicting VFB executable mapping '+key[1]+' in '+(key[0] or '<top>')+': '+str(sorted(values)))
    for a,b,source in pending:
        aa,bb = nodes.get(a,set()),nodes.get(b,set())
        if len(aa)!=1 or len(bb)!=1:
            warn(a[1], 'Successor reference unresolved or ambiguous: '+b[1], source)
            continue
        edges.append([next(iter(aa)),next(iter(bb))])
    return [list(e) for e in dict.fromkeys(map(tuple,edges))], warnings, errors
