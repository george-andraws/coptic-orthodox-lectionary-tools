"""PK6 audit retirement, after PK2/PK11; no third current Reader appointment.

Historical source tables stay immutable. The inverse authenticates the exact
retirement/note and complete affected daily arrays before restoring prior views.
"""
import repair_engine

SPEC = 'repairs/pk6_release.json'
_LAYER = repair_engine.load_layer(SPEC)

FIXTURE = _LAYER.fixture_cfg['path']
FIXTURE_SHA256 = _LAYER.fixture_cfg['sha256']
PROOF = _LAYER.proof_cfg['path']
PROOF_SHA256 = _LAYER.proof_cfg['sha256']
ERROR_ID = 'rid_51b705f0fe56936ed731'
JOEL_ID = 'rid_4bd7efb34bc72cf518de'


def baseline():
    return _LAYER.baseline()


def authenticate():
    return _LAYER.authenticate()


def project_reverse(rows):
    return _LAYER.project_reverse(rows, authenticate_fn=authenticate)


def restore_reverse(rows):
    return _LAYER.restore_reverse(rows, authenticate_fn=authenticate)


def project_daily(rows, date):
    return _LAYER.project_daily(rows, date, authenticate_fn=authenticate)


def restore_daily(rows, date):
    return _LAYER.restore_daily(rows, date, authenticate_fn=authenticate)
