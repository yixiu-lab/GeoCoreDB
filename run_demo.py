"""Launch only the Wuhan teaching database on a dedicated loopback port."""
import os
import socket

import uvicorn
from data.wuhan_demo import DEMO, build


if __name__ == '__main__':
    with socket.socket() as probe:
        if probe.connect_ex(('127.0.0.1', 8017)) == 0:
            raise SystemExit('Port 8017 is in use. Check http://127.0.0.1:8017/')
    build()
    os.environ['GEOCOREDB_PATH'] = str(DEMO)
    uvicorn.run('server:app', host='127.0.0.1', port=8017)
