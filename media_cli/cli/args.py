"""Command-line parsing and help formatting for Anime Providers CLI."""

import sys

from ..constants import APP_NAME
from .args_common import (
    ANILIST_COMMAND_TARGETS,
    COMPLETION_SHELLS,
    CLIParser,
    CommandHelpFormatter,
    MinimalHelpFormatter,
    __version__,
    _add_anilist_options,
    _add_debug_option,
    _add_player_option,
    _add_plain_option,
    _add_mpv_window_option,
    _configure_help_parser,
    _provider_command_names,
    _set_cli_defaults,
)
from .args_subcommands import register_all_subcommands


def build_command_parser(search_provider=None):
    parser = _configure_help_parser(CLIParser(
        prog=APP_NAME,
        usage=f"{APP_NAME} <command> [options]",
        description="Watch anime and media from multiple providers with optional AniList integration.",
        add_help=False,
        epilog=(
            "Quick start:\n"
            f"  {APP_NAME} search frieren\n"
            f'  {APP_NAME} search animexin:"renegade immortal"\n'
            f"  {APP_NAME} search frieren -e 1 --download\n"
            f"  {APP_NAME} continue\n"
            f"  {APP_NAME} downloads\n"
            f"  {APP_NAME} anilist watching\n\n"
            f"Run '{APP_NAME} <command> --help' for command-specific help.\n\n"
            "Examples:\n"
            f"  {APP_NAME} search --help\n"
            f"  {APP_NAME} downloads --help\n"
            f"  {APP_NAME} anilist --help"
        ),
        formatter_class=CommandHelpFormatter,
    ))
    _set_cli_defaults(parser)
    commands = parser.add_subparsers(dest="command", prog=APP_NAME, metavar="<command>", title="Main commands")
    global_options = parser.add_argument_group("Global options")
    global_options.add_argument(
        "-h", "--help", action="help", help="Show this help message and exit"
    )
    global_options.add_argument(
        "-v", "--version", action="version", version=f"%(prog)s {__version__}", help="Show program's version number and exit"
    )
    global_options.add_argument("--incognito", action="store_true", help="Do not save activity or update AniList")
    _add_debug_option(global_options)
    _add_plain_option(global_options)
    _add_mpv_window_option(global_options)
    _add_player_option(global_options)

    register_all_subcommands(commands, search_provider)
    for command_parser in commands.choices.values():
        if command_parser.prog.endswith(" config"):
            continue
        if "--incognito" not in command_parser._option_string_actions:
            command_parser.add_argument("--incognito", action="store_true",
                                        help="Do not save activity or update AniList")
    return parser


def build_anilist_search_parser():
    parser = _configure_help_parser(CLIParser(
        prog=f"{APP_NAME} anilist search",
        usage=f"{APP_NAME} anilist search <query> [options]",
        description="Search anime on AniList.",
        epilog=(
            "Examples:\n"
            f"  {APP_NAME} anilist search erased\n"
            f'  {APP_NAME} anilist search "attack on titan"'
        ),
        add_help=False,
        formatter_class=MinimalHelpFormatter,
    ))
    _set_cli_defaults(parser)
    parser._positionals.title = "Arguments"
    parser.add_argument("query", nargs="*", help="Anime title to search")
    _add_anilist_options(parser, search=True)
    parser.set_defaults(command="anilist", anilist="search")
    return parser


def parse_cli_args(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # Recognize global privacy mode on either side of a subcommand. Preserve
    # literal query arguments after --.
    boundary = argv.index("--") if "--" in argv else len(argv)
    incognito = "--incognito" in argv[:boundary]
    argv = [arg for arg in argv[:boundary] if arg != "--incognito"] + argv[boundary:]
    # Extract this session option before command detection. Subparser defaults
    # must not erase a choice made before a command (including AniList search).
    boundary = argv.index("--") if "--" in argv else len(argv)
    player_parser = CLIParser(prog=APP_NAME, add_help=False)
    _add_player_option(player_parser)
    player_args, remaining = player_parser.parse_known_args(argv[:boundary])
    argv = remaining + argv[boundary:]
    meaningful = [arg for arg in argv if arg != "--debug"]

    if meaningful[:2] == ["anilist", "search"]:
        debug_enabled = "--debug" in argv
        nested_argv = meaningful[2:]
        if debug_enabled:
            nested_argv.append("--debug")
        parser = build_anilist_search_parser()
        args = parser.parse_args(nested_argv)
        args.incognito = incognito
        if player_args.player is not None:
            args.player = player_args.player
        return args, parser
    parser = build_command_parser()
    search_provider = None
    command_index = next((i for i, word in enumerate(argv) if not word.startswith("-")), None)
    if command_index is not None and argv[command_index] in _provider_command_names() | {"animethemes"}:
        import shlex
        provider = argv[command_index]
        rest = argv[command_index + 1:]
        if rest[:1] == ["search"]:
            rest = rest[1:]
        prefix = provider + ":"
        if rest and not rest[0].startswith("-"):
            rest = [prefix + rest[0], *rest[1:]]
        else:
            rest = [prefix, *rest]
        if player_args.player is not None:
            rest.extend(["-p", player_args.player])
        parser._command_suggestion = shlex.join([APP_NAME, *argv[:command_index], "search", *rest])
    if command_index is not None and argv[command_index] == "search":
        # Skip option values so only the first query word can select a provider.
        search_parser = parser._subparsers._group_actions[0].choices["search"]
        index = command_index + 1
        while index < len(argv):
            word = argv[index]
            if word == "--":
                index += 1
                break
            if not word.startswith("-"):
                break
            option = search_parser._option_string_actions.get(word.split("=", 1)[0])
            index += 2 if option and option.nargs != 0 and "=" not in word else 1
        if index < len(argv) and ":" in argv[index]:
            search_provider, _, query_start = argv[index].partition(":")
            valid = _provider_command_names() | {"animethemes"}
            if search_provider not in valid:
                import shlex
                from .suggestions import suggest
                matches = suggest(search_provider, valid)
                print(f"\n\033[31mUnknown provider:\033[0m {search_provider}\n")
                if matches:
                    print("Did you mean:")
                    for match in matches[:1]:
                        corrected = list(argv)
                        corrected[index] = f"{match}:{query_start}"
                        print(f"  {shlex.join([APP_NAME, *corrected])}")
                    print()
                print(f"Run '{APP_NAME} providers' to list providers.\n")
                parser.exit(2)
            argv[index:index + 1] = [query_start] if query_start else []
            parser = build_command_parser(search_provider)
    args, extra = parser.parse_known_args(argv)
    if search_provider and search_provider != "animethemes":
        explicit_provider = getattr(args, "provider", None)
        if explicit_provider and explicit_provider != search_provider:
            parser.error("provider prefix conflicts with --provider")
        args.provider = search_provider

    removed_flags = {"--sidecar-subs", "--embed-subs"}
    if any(arg in removed_flags for arg in extra):
        parser.error("subtitle sidecar/embed mode flags were removed; downloads now embed subtitles into MKV automatically")

    if extra:
        if getattr(args, "download", False):
            args.extra_args = extra
        else:
            import shlex
            error_parser = parser._subparsers._group_actions[0].choices.get(args.command, parser)
            error_parser.error(f"unrecognized arguments: {shlex.join(extra)}")

    if args.command is None:
        # Bare invocation uses the same defaults as an explicit search command.
        args = parser.parse_args(["search", *argv])
    if args.command == "theme":
        if (args.theme_action == "preview") != bool(args.theme_name):
            parser.error("Use theme list or theme preview <name>")
    if args.command == "health":
        from ..health.profiles import PROFILES
        if args.health_verify is not None and args.health_action not in (*PROFILES, "all"):
            parser.error("--verify requires a supported provider health check")
        if args.health_action in PROFILES and args.health_verify is not None and args.health_verify not in PROFILES[args.health_action]["levels"]:
            parser.error("This provider health check currently supports: " + ", ".join(PROFILES[args.health_action]["levels"]))
        if args.health_seed is not None and (args.health_action not in (*PROFILES, "all") or not 0 <= args.health_seed < 2**63):
            parser.error("--seed requires a supported provider health check and a nonnegative 63-bit integer")
        if args.health_translation is not None and args.health_action not in (*PROFILES, "all"):
            parser.error("--translation requires a provider health check or health all")
        if args.health_delete and args.health_action != "report":
            parser.error("--delete requires health report <id or latest>")
        if args.health_action == "report" and not args.health_report_id:
            parser.error("health report requires a report ID or latest")
        if args.health_action == "reports" and args.health_report_id:
            parser.error("health reports does not accept a report ID")
        if args.health_action in (*PROFILES, "all") and args.health_report_id:
            parser.error("Provider health checks do not accept a report ID")
    elif args.command == "anilist":
        target = str(args.target or "menu").lower()
        if target == "search":
            parser.error("anilist search requires a query")
        args.anilist = ANILIST_COMMAND_TARGETS[target]
        del args.target
    elif args.command == "auth":
        args.login = args.action == "login"
        args.logout = args.action == "logout"
        args.auth_status = args.action == "status"
        args.auth_token = args.action == "token"
        args.auth_token_raw = bool(args.raw)
        if args.raw and args.action != "token":
            parser.error("auth --raw is only valid with auth token")
        del args.action
    elif args.command == "config":
        if getattr(args, "expanded", False) and (getattr(args, "action", None) or getattr(args, "editor", None) is None):
            parser.error("--expanded requires config -e and cannot be used with get/set")
        args.config_action = getattr(args, "action", None)
        args.config_key = getattr(args, "key", None)
        args.config_value = getattr(args, "value", None)
        args.config_editor = getattr(args, "editor", None)
        if hasattr(args, "action"):
            del args.action
    elif args.command == "completion":
        values = list(args.completion_args)
        if values[0] == "install":
            if len(values) != 2 or values[1] not in COMPLETION_SHELLS:
                parser.error("completion install requires bash, zsh, or fish")
            args.completion_install = True
            args.completion_shell = values[1]
        else:
            if len(values) != 1 or values[0] not in COMPLETION_SHELLS:
                parser.error("completion requires bash, zsh, or fish")
            args.completion_shell = values[0]
        del args.completion_args
    elif args.command == "logs":
        args.logs = True
    args.incognito = incognito or bool(getattr(args, "incognito", False))
    if player_args.player is not None:
        args.player = player_args.player
    return args, parser
