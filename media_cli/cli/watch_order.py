"""Plain terminal watch-order command; never launches the full-screen app."""
import sys
from .args_common import _help_color_enabled
from ..services.watch_order import AmbiguousTitle, WatchOrderError, fetch_order, resolve_target, order_lines


def handle_order_command(args):
    color = _help_color_enabled()
    try:
        order = fetch_order(resolve_target(' '.join(args.order_query)))
    except AmbiguousTitle as exc:
        print(str(exc))
        for match in exc.matches:
            target = f"anilist:{match['anilist']}" if match['anilist'] else f"mal:{match['mal']}"
            print(match['title'])
            print(f"\033[38;5;240m  {target}\033[0m" if color else f"  {target}")
        return 2
    except WatchOrderError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print('\n'.join(order_lines(order, color=color)))
    return 0
