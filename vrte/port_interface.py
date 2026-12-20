"""Resolve P/R port interfaces without guessing from short names or connectors."""
def resolve_interface(port, direction, interfaces, objects):
    field = 'PROVIDED-INTERFACE-TREF' if direction == 'P' else 'REQUIRED-INTERFACE-TREF'
    opposite = 'REQUIRED-INTERFACE-TREF' if direction == 'P' else 'PROVIDED-INTERFACE-TREF'
    refs = port.findall(field)
    ir = (refs[0].text or '').strip() if refs else ''
    if len(refs)>1 or port.find(opposite) is not None:
        return ir, {}, 'Ambiguous or wrong-direction interface reference', False
    if ir:
        definition = objects.get(ir)
        dest = refs[0].get('DEST')
        if definition is None:
            return ir, {}, 'Interface definition not found: '+ir, False
        if dest and dest != definition.tag:
            return ir, {}, 'Interface DEST mismatch: '+dest+' vs '+definition.tag, False
        if ir not in interfaces:
            return ir, {}, 'Unsupported interface type: '+definition.tag, False
        if not interfaces[ir]:
            return ir, {}, 'Sender-receiver interface has no data elements', False
        return ir, interfaces[ir], '', False

    # Only recover when all explicit data-element references in the matching
    # com-spec name one existing, indexed sender-receiver interface.
    # Never infer from an adjacent port or a short-name resemblance.
    if refs and refs[0].get('DEST') not in (None, '', 'SENDER-RECEIVER-INTERFACE'):
        return '', {}, 'Missing '+field+' (non-S/R DEST)', False
    container = 'PROVIDED-COM-SPECS' if direction == 'P' else 'REQUIRED-COM-SPECS'
    refs = port.findall('./'+container+'//DATA-ELEMENT-REF')
    candidates = set()
    for ref in refs:
        path = (ref.text or '').strip()
        if not path.startswith('/') or ref.get('DEST') not in (None, '', 'VARIABLE-DATA-PROTOTYPE'):
            return '', {}, 'Missing '+field+'; invalid data-element reference: '+path, False
        owner, element = path.rsplit('/', 1)
        definition = objects.get(path)
        if owner not in interfaces or element not in interfaces[owner] or definition is None or definition.tag != 'VARIABLE-DATA-PROTOTYPE':
            return '', {}, 'Missing '+field+'; unresolved data-element reference: '+path, False
        candidates.add(owner)
    if len(candidates)==1:
        ir = next(iter(candidates))
        return ir, interfaces[ir], '', True
    if candidates:
        return '', {}, 'Missing '+field+'; com-spec references multiple interfaces: '+', '.join(sorted(candidates)), False
    return '', {}, 'Missing '+field+'; no explicit data-element reference', False
