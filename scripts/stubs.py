"""Stand-ins for the services outside hint, for the browser and integration tests in CI: `STUBS=1 scripts/dev.sh up`.

* ADR (its CKAN API, under /adr/), with no datasets: every list is empty, and every lookup of one dataset or resource
  is "Not found". The app asks ADR for datasets as soon as it opens, and CI cannot reach the dev ADR.
* The flow that error reports go to (POST /flow), which accepts every report.

Standard library only.

    python scripts/stubs.py [port]      (8080 when not given)
"""

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# The CKAN actions that list something: they answer an empty list
EMPTY_LISTS = {
    "package_search": {"count": 0, "results": []},
    "organization_list_for_user": [],
    "dataset_version_list": [],
    "package_activity_list": [],
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        sys.stderr.write("stubs: " + format % args + "\n")

    def _answer(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json;charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        path = self.path.split("?")[0]
        action = re.fullmatch(r"/adr/api/3/action/(\w+)", path)
        if path == "/flow" and self.command == "POST":
            self._answer(200, {"statusCode": 200, "description": "OK"})
        elif action and action.group(1) in EMPTY_LISTS:
            self._answer(200, {"success": True, "result": EMPTY_LISTS[action.group(1)]})
        else:
            self._answer(404, {"success": False, "error": {"message": "Not found", "__type": "Not Found Error"}})

    do_GET = do_POST = _handle


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    print(f"stubs on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
