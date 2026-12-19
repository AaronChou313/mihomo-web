"""Download a checksum-pinned upstream test fixture outside the checkout."""
import gzip
import hashlib
import io
import os
from pathlib import Path
import platform
import sys
import urllib.request
import zipfile

digests = {
    'darwin-arm64': '1a7a20eca63fbbaec90137717465bfde488d0db2a3a79b8fadebf9b2545b6e4c',
    'darwin-amd64': '089b033be801ff365b6558851115238b443b237433aa0841bc3fa41ad75a3927',
    'windows-amd64': 'f6b855de8722781caea62686f0301f89625fc558d48c1103ffdd98dad7f7f488',
    'linux-amd64': '223fab877e5795ce780ba39902e5f0b1113c1256ae244a7160f1165e017e9ccc',
}
target = platform.system().lower() + '-' + ('arm64' if platform.machine().lower() == 'arm64' else 'amd64')
win = sys.platform == 'win32'
name = f'mihomo-{target}-v1.19.34.' + ('zip' if win else 'gz')
url = 'https://github.com/MetaCubeX/mihomo/releases/download/v1.19.34/' + name
with urllib.request.urlopen(url, timeout=90) as response:
    data = response.read()
if hashlib.sha256(data).hexdigest() != digests[target]:
    raise RuntimeError('Unexpected upstream digest')
dest = Path(os.environ['RUNNER_TEMP'])/'core'
dest.mkdir(exist_ok=True)
binary = dest/('mihomo.exe' if win else 'mihomo')
if win:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        binary.write_bytes(archive.read(next(n for n in archive.namelist() if n.endswith('.exe'))))
else:
    binary.write_bytes(gzip.decompress(data))
binary.chmod(0o755)
with open(os.environ['GITHUB_PATH'],'a',encoding='utf-8') as path:
    print(dest,file=path)
