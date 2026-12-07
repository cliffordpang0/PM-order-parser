"""Start or reopen the local PM Parser UI."""
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.request
import json
import webbrowser

ROOT = Path(__file__).resolve().parent
URL = 'http://127.0.0.1:8765'

def running():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL + '/api/health', timeout=4) as response:
            return json.loads(response.read()).get('service') == 'pm-order-parser'
    except (OSError, ValueError):
        return False

def open_when_ready():
    for _ in range(20):
        if running():
            webbrowser.open(URL)
            return
        time.sleep(.5)
    print('If the browser did not open, visit ' + URL, flush=True)

def main():
    if running():
        webbrowser.open(URL)
        print('Opened the existing PM Parser server: ' + URL)
        return
    threading.Thread(target=open_when_ready, daemon=True).start()
    try:
        subprocess.run([sys.executable, str(ROOT/'app.py')], cwd=ROOT, check=True)
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError:
        print('Server could not start. Check that port 8765 is available.')

if __name__ == '__main__':
    main()
