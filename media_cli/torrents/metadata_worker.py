"""Private metadata-only helper; native session lifetime stays off the UI process."""
import json
import sys
import os

from .metadata import _native_inventory


def main():
    try:
        request = json.load(sys.stdin)
        files = _native_inventory(request['magnet'], timeout=request['timeout'])
        result, status = {'files': files}, 0
    except Exception as error:
        result, status = {'error': str(error)[:500]}, 1
    print(json.dumps(result), flush=True)
    return status


if __name__ == '__main__':
    # This helper owns no terminal. Avoid application terminal-restoration
    # hooks appending escape sequences to the JSON response at interpreter exit.
    os._exit(main())
