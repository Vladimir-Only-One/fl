import os
import subprocess
import sys
import threading
import uvicorn

if __name__ == "__main__":
    # Initialize the schema and catalog before accepting requests.
    if os.getenv("AUTO_INIT_DB", "1") == "1":
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        subprocess.run([sys.executable, "-m", "app.admin", "seed"], check=True)
    if os.getenv("FL_PROBE_ON_START") == "1":
        from app.fl_probe import probe
        threading.Thread(target=probe, daemon=True).start()
    host = "0.0.0.0" if os.getenv("AMVERA") == "1" or os.getenv("APP_ENV") == "production" else os.getenv("HOST", "127.0.0.1")
    uvicorn.run("app.main:app", host=host, port=int(os.getenv("PORT","8000")), access_log=False)
