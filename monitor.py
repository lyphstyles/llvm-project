import os, time, shutil, subprocess, signal
from pathlib import Path

G=1<<30
def free():
    return shutil.disk_usage('.').free

start=free()
if start<16*G: raise SystemExit('Need 16 GiB available')
def cancel(*_):
    raise SystemExit('cancelled')
signal.signal(signal.SIGTERM,cancel)
signal.signal(signal.SIGINT,cancel)
deadline=time.monotonic()+315*60
child=subprocess.Popen(['/bin/bash','build.sh'],start_new_session=True)
try:
    while child.poll() is None:
        rows=subprocess.check_output(['ps','-axo','pgid=,rss='],text=True).splitlines()
        rss=sum(int(size) for group,size in (line.split() for line in rows) if int(group)==child.pid)*1024
        space=free()
        if rss>8*G or space<4*G or start-space>12*G or time.monotonic()>deadline:
            raise SystemExit(f'Runner stop rss={rss} available={space}')
        time.sleep(5)
    if child.returncode: raise SystemExit(child.returncode)
finally:
    try:
        os.killpg(child.pid,signal.SIGTERM)
        time.sleep(2)
        os.killpg(child.pid,signal.SIGKILL)
    except ProcessLookupError: pass
