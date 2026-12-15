"""V7 provenance helpers; old experiments are read-only inputs."""
import hashlib
import json
from pathlib import Path

FROZEN = ('bp-benchmark-v1', 'bp-benchmark-v2-verified', 'bp-benchmark-v3-verified',
          'bp-prediction-v4', 'bp-prediction-v5', 'bp-workspace-v6-verified')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_info(root, path):
    path = Path(path).resolve()
    return dict(path=path.relative_to(root).as_posix(), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def verify_frozen(root):
    entries = {}
    for folder in FROZEN:
        lock = read(root/'outputs'/folder/'experiment.lock.json')
        for key in ('implementation', 'source_files', 'files'):
            for item in lock.get(key, []):
                path = (root/item['path']).resolve()
                if not path.is_relative_to(root) or file_info(root, path)['sha256'] != item['sha256']:
                    raise ValueError('Frozen input changed: '+item['path'])
                entries[item['path']] = item
    return [entries[k] for k in sorted(entries)]


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def lock_run(root, directory, identity):
    out = (root/directory).resolve()
    if not out.is_relative_to(root) or out == root:
        raise ValueError('Experiment output must be a project subdirectory')
    identity = dict(identity)
    identity['fingerprint'] = fingerprint(identity)
    out.mkdir(parents=True, exist_ok=True)
    path = out/'experiment.lock.json'
    if path.exists():
        if read(path) != identity:
            raise ValueError('Inputs changed: use a new --run-dir: '+str(out))
    else:
        with path.open('x', encoding='utf-8') as stream:
            json.dump(identity, stream, ensure_ascii=False, indent=2)
    return out, identity
