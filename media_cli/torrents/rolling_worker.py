"""Private bounded-stream worker. The parent owns its lifetime and directory."""

import json
import logging
import os
import sys
import threading

from .rolling_cache import NativePieces, PieceCache, start_server, warm_cache
from .runtime import TorrentRuntimeConfig


def main():
    source = server = None
    stopped = threading.Event()
    output_lock = threading.Lock()

    def emit(message):
        with output_lock:
            sys.stdout.write(json.dumps(message) + "\n")
            sys.stdout.flush()

    class Logs(logging.Handler):
        def emit(self, record):
            emit({"log": record.getMessage()[:500], "level": record.levelno})

    logging.getLogger("media_cli.torrents.rolling_cache").addHandler(Logs())
    try:
        request = json.loads(sys.stdin.readline())
        logging.getLogger("media_cli.torrents.rolling_cache").setLevel(
            logging.DEBUG if request.get("debug") else logging.WARNING
        )
        config = TorrentRuntimeConfig(**request["config"])
        source = NativePieces(request["stream"], request["root"], config)
        cache = PieceCache(
            os.path.join(request["root"], "pieces"),
            source.size,
            seconds=config.rewind_seconds,
            behind=config.rewind_mb * 1024**2,
            ahead=config.ahead_mb * 1024**2,
        )
        cache.on_evict = source.expire
        warm_cache(source, cache, config, lambda message: emit({"progress": message}))
        server, url = start_server(source, cache, stopped)
        emit({"ready": url})
        for line in sys.stdin:
            message = json.loads(line)
            if message.get("stop"):
                break
            cache.advance(float(message.get("position", 0)), float(message.get("duration", 0)))
        return 0
    except Exception as error:
        emit({"error": str(error)[:400]})
        return 1
    finally:
        stopped.set()
        if server is not None:
            server.shutdown()
            server.server_close()
        if source is not None:
            with source.lock:
                source.close_native()


if __name__ == "__main__":
    os._exit(main())
