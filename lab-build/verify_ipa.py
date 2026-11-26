#!/usr/bin/env python3
"""Verify the candidate IPA offline before allowing manual PlumeImpactor signing."""
import argparse, hashlib, plistlib, zipfile
from pathlib import Path, PurePosixPath

def verify(path):
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        if len(set(names))!=len(names) or any(PurePosixPath(n).is_absolute() or '..' in PurePosixPath(n).parts for n in names):
            raise ValueError('Unsafe archive')
        if z.testzip() is not None: raise ValueError('Damaged archive')
        root='Payload/TTActualidad.app/'
        assert root+'Info.plist' in names,'Missing Info.plist'
        info=plistlib.loads(z.read(root+'Info.plist'))
        expected={'CFBundleIdentifier':'com.fabricelop.ttactualidad.native','CFBundleVersion':'118','CFBundleShortVersionString':'0.4.93'}
        for k,v in expected.items():
            if str(info.get(k))!=v: raise ValueError(f'{k}: expected {v}, found {info.get(k)}')
        executable=info.get('CFBundleExecutable','')
        if not executable or '/' in executable or root+executable not in names: raise ValueError('Missing executable')
        with z.open(root+executable) as f:
            if f.read(4) not in (b'\xcf\xfa\xed\xfe',b'\xfe\xed\xfa\xcf',b'\xca\xfe\xba\xbe',b'\xca\xfe\xba\xbf',b'\xbe\xba\xfe\xca',b'\xbf\xba\xfe\xca'): raise ValueError('Missing Mach-O executable')
        if root+'Assets.car' not in names: raise ValueError('Missing assets')
        if info.get('NSSupportsLiveActivities') is not False: raise ValueError('Live Activities must remain disabled in lab candidate')
        if any(n.startswith(root+'PlugIns/') and '.appex/' in n for n in names): raise ValueError('Unexpected extension in isolated candidate')
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('ipa',type=Path);a=p.parse_args()
    digest=verify(a.ipa)
    print('IPA metadata and structure validated; signature and device installation not verified.')
    print('SHA256='+digest)
