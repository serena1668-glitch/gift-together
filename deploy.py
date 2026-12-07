
import os
import server
from pathlib import Path
from http.server import ThreadingHTTPServer

# Optional persistent database location
if os.environ.get("GIFT_DB_PATH"):
    server.DB = Path(os.environ["GIFT_DB_PATH"])

server.initialize()
server.catalog()

port = int(os.environ.get("PORT", 8765))

httpd = ThreadingHTTPServer(
    ("0.0.0.0", port),
    server.Handler
)

print(f"Gift Together running on port {port}", flush=True)
httpd.serve_forever()
