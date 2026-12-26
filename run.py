"""Start NorthStar: python run.py"""
import os
import threading
import webbrowser

from waitress import serve

from northstar import create_app
from northstar.reminders import start_scheduler

app = create_app()

if __name__ == "__main__":
    start_scheduler(app)
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "127.0.0.1")
    print(f"NorthStar is running. Open http://localhost:{port}")
    if os.environ.get("OPEN_BROWSER") == "1":
        threading.Timer(1.5, webbrowser.open, [f"http://localhost:{port}"]).start()
    serve(app, host=host, port=port, threads=8)
