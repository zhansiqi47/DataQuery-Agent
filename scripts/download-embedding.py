"""从 ModelScope 下载模型，并按文件清单校验 SHA256；不关闭 TLS 校验。"""
import hashlib
import json
from pathlib import Path

import httpx

root = Path(__file__).resolve().parents[1]
target = root / 'docker/embedding/bge-large-zh-v1.5'
target.mkdir(parents=True, exist_ok=True)
base = 'https://modelscope.cn/api/v1/models/BAAI/bge-large-zh-v1.5/repo'
with httpx.Client(follow_redirects=True, timeout=120) as client:
    response = client.get(base + '/files', params={'Revision': 'master', 'Recursive': 'true'})
    response.raise_for_status()
    files = response.json()['Data']['Files']
    manifest = []
    for item in files:
        name = item['Path']
        if not (name.endswith(('.json', '.txt')) or name == 'pytorch_model.bin'):
            continue
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Unexpected model path')
        output = target / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        expected = item['Sha256']
        if output.exists() and hashlib.file_digest(output.open('rb'), 'sha256').hexdigest() == expected:
            print('Already verified:', name, flush=True)
        else:
            partial = output.with_name(output.name + '.partial')
            print('Downloading:', name, item['Size'], flush=True)
            digest = hashlib.sha256()
            with client.stream('GET', base, params={'Revision': 'master', 'FilePath': name}) as stream:
                stream.raise_for_status()
                with partial.open('wb') as handle:
                    for chunk in stream.iter_bytes(1024 * 1024):
                        handle.write(chunk)
                        digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError('SHA256 mismatch: ' + name)
            partial.replace(output)
            print('Verified:', name, flush=True)
        manifest.append(item)
    (target / 'download-manifest.json').write_text(json.dumps({'source': base, 'files': manifest}, ensure_ascii=False, indent=2))
