"""One public request to check FL.ru connectivity. No retries or credentials."""
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = "https://www.fl.ru/projects/category/ai-iskusstvenniy-intellekt/"

def probe():
    request = Request(URL, headers={"User-Agent": "FLOrdersConnectivityCheck/1.0"})
    try:
        with urlopen(request, timeout=15) as response:
            body = response.read(2_000_000)
            status = response.status
            has_orders = bool(re.search(rb"/projects/[0-9]+/", body))
            print(f"FL_PROBE status={status} bytes={len(body)} order_links={has_orders}", flush=True)
    except HTTPError as exc:
        print(f"FL_PROBE status={exc.code}", flush=True)
    except (URLError, TimeoutError, OSError) as exc:
        print(f"FL_PROBE network_error={type(exc).__name__}", flush=True)

if __name__ == "__main__":
    probe()
