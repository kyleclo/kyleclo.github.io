from scripts.scholar_operation import identity, fingerprint
def approved(item):
    item["approval_fingerprint"] = fingerprint(identity(item))
    return item
