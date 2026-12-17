import os
import threading
import uvicorn

if __name__ == "__main__":
    if os.getenv("FL_PROBE_ON_START") == "1":
        from app.fl_probe import probe
        threading.Thread(target=probe, daemon=True).start()
    host=os.getenv("HOST", "0.0.0.0" if os.getenv("APP_ENV")=="production" else "127.0.0.1")
    uvicorn.run("app.main:app", host=host, port=int(os.getenv("PORT","8000")), access_log=False)
