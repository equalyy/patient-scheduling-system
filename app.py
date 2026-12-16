import sys
import webbrowser
from threading import Timer

from clinic import create_app
from clinic.demo import seed

if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        if "--empty" not in sys.argv:
            seed()
    if "--open" in sys.argv:
        Timer(1.3, webbrowser.open, args=("http://127.0.0.1:5000/",)).start()
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
