import sys
import webbrowser
from threading import Timer

from werkzeug.serving import make_server

from clinic import create_app
from clinic.demo import seed

if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        if "--empty" not in sys.argv:
            seed()
    # AirPlay Receiver on macOS often occupies port 5000. Let the OS choose
    # a free port, then open the browser only after the server has bound it.
    port = 0 if "--auto-port" in sys.argv else 5000
    with make_server("127.0.0.1", port, app, threaded=True) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Синхро · {url}", flush=True)
        if "--open" in sys.argv:
            Timer(0.5, webbrowser.open, args=(url,)).start()
        server.serve_forever()
