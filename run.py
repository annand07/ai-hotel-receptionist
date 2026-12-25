"""Entry point to launch Aarohi AI Hotel Receptionist."""

from __future__ import annotations

import uvicorn

from backend.config import HOST, PORT
from backend.database import init_db


def main() -> None:
    init_db()
    banner = f"""
====================================================================
  Aarohi AI Hotel Receptionist is starting...
--------------------------------------------------------------------
  Live Call Desk     : http://localhost:{PORT}/
  Staff Dashboard    : http://localhost:{PORT}/dashboard
  Sample Room QR     : http://localhost:{PORT}/room/204
  API Docs (Swagger) : http://localhost:{PORT}/docs
====================================================================
"""
    print(banner)
    uvicorn.run("backend.main:app", host=HOST, port=PORT, reload=False)


if __name__ == "__main__":
    main()
