import logging
import os

import uvicorn

from app.ingestion.validation import limit_from_env


class PrivateLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info or record.exc_text:
            record.msg = "Refyn encountered an internal error."
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        return True


if __name__ == "__main__":
    logging.getLogger("uvicorn.error").addFilter(PrivateLogFilter())
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "10000")),
        workers=1,
        proxy_headers=False,
        access_log=False,
        ws="none",
        http="h11",
        h11_max_incomplete_event_size=16 * 1024,
        limit_concurrency=limit_from_env("MAX_CONNECTIONS", 32),
        backlog=32,
        timeout_keep_alive=3,
        timeout_graceful_shutdown=25,
    )
