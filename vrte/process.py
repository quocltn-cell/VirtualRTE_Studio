"""Start external native tools without inheriting PyInstaller DLL search paths."""
import os
import subprocess
import sys
import threading

_spawn_lock = threading.Lock()

def external_popen(args, **kwargs):
    if os.name != 'nt':
        return subprocess.Popen(args, **kwargs)
    kwargs['creationflags'] = kwargs.get('creationflags', 0) | subprocess.CREATE_NO_WINDOW
    if not getattr(sys, 'frozen', False):
        return subprocess.Popen(args, **kwargs)
    import ctypes
    from ctypes import wintypes
    from pathlib import Path
    bundle = Path(sys._MEIPASS).resolve()
    env = dict(kwargs.get('env') or os.environ)
    clean = []
    for part in env.get('PATH', '').split(os.pathsep):
        if part:
            try:
                p = Path(part.strip('"')).resolve()
                if p == bundle or bundle in p.parents:
                    continue
            except OSError:
                pass
        clean.append(part)
    env['PATH'] = os.pathsep.join(clean)
    kwargs['env'] = env
    with _spawn_lock:
        set_dir = ctypes.windll.kernel32.SetDllDirectoryW
        set_dir.argtypes = [wintypes.LPCWSTR]
        set_dir.restype = wintypes.BOOL
        if not set_dir(None):
            raise ctypes.WinError()
        try:
            return subprocess.Popen(args, **kwargs)
        finally:
            set_dir(str(bundle))
