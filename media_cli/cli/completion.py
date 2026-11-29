"""Static shell completion scripts for anyplay (and dynamic CLI names)."""

import os
from pathlib import Path

from ..constants import APP_NAME
from ..state.theme_catalog import THEME_NAMES
from ..state.config import DEFAULT_CONFIG, CONFIG_CHOICES, CONFIG_MINIMUMS
from ..ui.selection_style import STYLES as SELECTION_STYLES
from ..provider_manifest import available_provider_metadata

BASE_COMMANDS = (
    "search", "downloads", "anilist", "history", "continue",
    "auth", "companion", "providers", "completion", "config", "logs", "health", "service", "theme", "order",
)
ANILIST_LISTS = (
    "airing", "watching", "planning", "completed", "dropped", "paused", "rewatching",
    "search",
)
AUTH_ACTIONS = ("login", "logout", "status", "token")
COMPANION_ACTIONS = ("pair", "status")
SERVICE_ACTIONS = ("install", "start", "restart", "stop", "status", "check")
SERVICE_OPTIONS = ("--help", "--debug")
SHELLS = ("bash", "zsh", "fish")
QUALITIES = ("best", "1080p", "720p", "480p")
PLAYERS = ("mpv", "rex", "mpvrx", "mpvrex", "vlc", "next")
DOWNLOADERS = ("auto", "yt-dlp", "ffmpeg")
TRANSLATION_TYPES = ("sub", "dub", "raw")
SPINNERS = ("braille", "dots", "line", "arc", "simple")
ANILIST_SORTS = ("recent", "title", "score", "progress")
BOOLEANS = ("true", "false")

PROVIDERS = tuple(sorted(available_provider_metadata()))
SEARCH_PROVIDERS = PROVIDERS + ("animethemes",)
PROVIDER_PREFIXES = tuple(provider + ":" for provider in SEARCH_PROVIDERS)
COMMANDS = BASE_COMMANDS

ROOT_OPTIONS = ("-p", "--player", "--incognito", "-h", "--help", "-v", "--version", "--debug", "--plain", "--no-tui")

SEARCH_OPTIONS = (
    "-e", "--episode", "-q", "--quality", "--dub", "--sub", "-b", "--binge",
    "-p", "--player", "-s", "--sources", "--print-url", "-d", "--download",
    "--aniskip", "--no-aniskip", "--auto-skip", "--no-auto-skip",
    "--auto-download", "--no-auto-download", "--auto-delete", "--no-auto-delete",
    "--downloader", "--download-dir", "--dir",
    "--sub-langs", "--audio-langs", "--no-subs",
    "-t", "--sync", "--no-sync",
    "--cover", "--no-cover", "--json", "--history", "--clear-history",
    "-P", "--provider", "--incognito", "--debug", "--plain", "--no-tui",
    "-h", "--help",
)

DOWNLOAD_OPTIONS = SEARCH_OPTIONS

DOWNLOADS_OPTIONS = (
    "--download-dir", "--dir",
    "-p", "--player",
    "--cover", "--no-cover",
    "--debug", "--plain", "--no-tui", "-h", "--help",
)

ANILIST_OPTIONS = (
    "-P", "--provider", "--dub", "--sub",
    "--cover", "--no-cover", "--json",
    "--incognito", "--debug", "--plain", "--no-tui", "-h", "--help",
)

RESUME_OPTIONS = (
    "-q", "--quality", "--dub", "--sub", "-b", "--binge",
    "-p", "--player", "-s", "--sources", "--print-url",
    "--aniskip", "--no-aniskip", "--auto-skip", "--no-auto-skip",
    "-t", "--sync", "--no-sync",
    "--cover", "--no-cover", "--incognito",
    "--debug", "--plain", "--no-tui", "-h", "--help",
)

AUTH_OPTIONS = ("--raw", "--debug", "--plain", "--no-tui", "-h", "--help")
COMPANION_OPTIONS = ("--debug", "--plain", "--no-tui", "-h", "--help")

PROVIDERS_OPTIONS = ("--debug", "--plain", "--no-tui", "-h", "--help")

COMPLETION_OPTIONS = ("install", "--debug", "--plain", "--no-tui", "-h", "--help")

CONFIG_ACTIONS = ("set", "get")
CONFIG_OPTIONS = ("set", "get", "--expanded", "-e", "--editor", "--debug", "--plain", "--no-tui", "-h", "--help")
LOGS_OPTIONS = ("--tail", "--debug", "--plain", "--no-tui", "-h", "--help")
CONFIG_KEYS = tuple(DEFAULT_CONFIG)
CONFIG_KEY_SUGGESTIONS = tuple(dict.fromkeys((*CONFIG_KEYS, *(key.replace('_', '-') for key in CONFIG_KEYS))))
CONFIG_VALUES = {
    **{key: ('true', 'false') for key, value in DEFAULT_CONFIG.items() if isinstance(value, bool)},
    **{key: tuple(dict.fromkeys((str(value), str(CONFIG_MINIMUMS[key]))))
       for key, value in DEFAULT_CONFIG.items() if type(value) is int},
    **CONFIG_CHOICES,
    'selection_style': SELECTION_STYLES,
    'quality': QUALITIES,
    'provider': tuple(dict.fromkeys((*PROVIDERS, 'anilist', 'animethemes'))),
}


def _bash_config_completion():
    cases = '\n'.join(f'            {key}) COMPREPLY=( $(compgen -W "{_words(values)}" -- "$cur") ) ;;'
                      for key, values in CONFIG_VALUES.items())
    return r'''    if [[ "$cmd" == config ]]; then
        if [[ $COMP_CWORD -eq 3 && ( "${COMP_WORDS[2]}" == set || "${COMP_WORDS[2]}" == get ) ]]; then
            COMPREPLY=( $(compgen -W "@KEYS@" -- "$cur") )
            return 0
        fi
        if [[ $COMP_CWORD -eq 4 && "${COMP_WORDS[2]}" == set ]]; then
            local config_key="${COMP_WORDS[3]//-/_}"
            case "$config_key" in
@CASES@
                download_dir) COMPREPLY=( $(compgen -d -- "$cur") ) ;;
                search_image_path) COMPREPLY=( $(compgen -f -- "$cur") ) ;;
                editor) COMPREPLY=( $(compgen -c -- "$cur") ) ;;
            esac
            return 0
        fi
    fi
'''.replace('@KEYS@', _words(CONFIG_KEY_SUGGESTIONS)).replace('@CASES@', cases)


def _zsh_config_completion():
    cases = '\n'.join(f"          {key}) compadd -- {_words(values)} ;;" for key, values in CONFIG_VALUES.items())
    return r'''    if [[ $CURRENT -eq 4 && ( "$words[3]" == set || "$words[3]" == get ) ]]; then
      compadd -- @KEYS@
    elif [[ $CURRENT -eq 5 && "$words[3]" == set ]]; then
      local config_key="${words[4]//-/_}"
      case "$config_key" in
@CASES@
          download_dir) _files -/ ;;
          search_image_path) _files ;;
          editor) _command_names ;;
          *) _message 'configuration value' ;;
      esac
    else
      _arguments '*:: :((@OPTIONS@))'
    fi'''.replace('@KEYS@', _words(CONFIG_KEY_SUGGESTIONS)).replace('@CASES@', cases).replace('@OPTIONS@', _words(CONFIG_OPTIONS))


def _fish_config_completion():
    helper = '__' + APP_NAME.replace('-', '_') + '_config_arg'
    lines = [f'''function __{APP_NAME.replace('-', '_')}_is_command
    set -l words (commandline -opc)
    test (count $words) -ge 2; and test \"$words[2]\" = \"$argv[1]\"
end''', f'''function {helper} --argument-names position
    set -l words (commandline -opc)
    test (count $words) -eq $position; and test "$words[2]" = config; and contains -- "$words[3]" set get
end''',
             f"complete -c {APP_NAME} -f -n '{helper} 3' -a '{_words(CONFIG_KEY_SUGGESTIONS)}'",
             f"complete -c {APP_NAME} -f -n '{helper} 4'"]
    for key, values in CONFIG_VALUES.items():
        condition = f"{helper} 4; and test (commandline -opc)[3] = set; and contains -- (commandline -opc)[4] {key} {key.replace('_', '-')}"
        lines.append(f"complete -c {APP_NAME} -f -n '{condition}' -a '{_words(values)}'")
    for key, action in [('download_dir', "-a '(__fish_complete_directories)'"),
                        ('search_image_path', '-F'), ('editor', "-a '(__fish_complete_command)' ")]:
        condition = f"{helper} 4; and test (commandline -opc)[3] = set; and contains -- (commandline -opc)[4] {key} {key.replace('_', '-')}"
        lines.append(f"complete -c {APP_NAME} -n '{condition}' {action}")
    return lines


def _words(values):
    return " ".join(values)


def _case_words(values):
    return "|".join(values) or "__none__"


def bash_completion():
    fn_name = f"_{APP_NAME.replace('-', '_')}_completion"
    return f"""# {APP_NAME} bash completion
{fn_name}()
{{
    local cur prev cmd
    COMPREPLY=()
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    prev="${{COMP_WORDS[COMP_CWORD-1]}}"
    cmd="${{COMP_WORDS[1]}}"

    if [[ $COMP_CWORD -eq 1 ]]; then
        COMPREPLY=( $(compgen -W "{_words(COMMANDS)} {_words(ROOT_OPTIONS)}" -- "$cur") )
        return 0
    fi

    {_bash_config_completion()}
    case "$prev" in
        -q|--quality)
            COMPREPLY=( $(compgen -W "{_words(QUALITIES)}" -- "$cur") )
            return 0
            ;;
        -p|--player)
            COMPREPLY=( $(compgen -W "{_words(PLAYERS)}" -- "$cur") )
            return 0
            ;;
        -P|--provider)
            COMPREPLY=( $(compgen -W "{_words(PROVIDERS)}" -- "$cur") )
            return 0
            ;;
        --downloader)
            COMPREPLY=( $(compgen -W "{_words(DOWNLOADERS)}" -- "$cur") )
            return 0
            ;;
        --download-dir|--dir)
            COMPREPLY=( $(compgen -d -- "$cur") )
            return 0
            ;;
        -e|--editor)
            if [[ "$cmd" == "config" ]]; then
                COMPREPLY=( $(compgen -c -- "$cur") )
                return 0
            fi
            ;;
        install)
            if [[ "$cmd" == "completion" ]]; then
                COMPREPLY=( $(compgen -W "{_words(SHELLS)}" -- "$cur") )
                return 0
            fi
            ;;
        token)
            if [[ "$cmd" == "auth" ]]; then
                COMPREPLY=( $(compgen -W "{_words(AUTH_OPTIONS)}" -- "$cur") )
                return 0
            fi
            ;;
    esac

    case "$cmd" in
        search)
            if [[ $COMP_CWORD -eq 2 ]]; then
                COMPREPLY=( $(compgen -W "{_words(PROVIDER_PREFIXES)} {_words(SEARCH_OPTIONS)}" -- "$cur") )
                [[ ${{#COMPREPLY[@]}} -eq 1 && ${{COMPREPLY[0]}} == *: ]] && compopt -o nospace
            else
                COMPREPLY=( $(compgen -W "{_words(SEARCH_OPTIONS)}" -- "$cur") )
            fi
            ;;
        downloads)
            COMPREPLY=( $(compgen -W "{_words(DOWNLOADS_OPTIONS)}" -- "$cur") )
            ;;
        anilist)
            COMPREPLY=( $(compgen -W "{_words(ANILIST_LISTS)} {_words(ANILIST_OPTIONS)}" -- "$cur") )
            ;;
        history|continue)
            COMPREPLY=( $(compgen -W "{_words(RESUME_OPTIONS)}" -- "$cur") )
            ;;
        auth)
            COMPREPLY=( $(compgen -W "{_words(AUTH_ACTIONS)} {_words(AUTH_OPTIONS)}" -- "$cur") )
            ;;
        theme)
            if [[ $COMP_CWORD -eq 2 ]]; then
                COMPREPLY=( $(compgen -W "list preview --help" -- "$cur") )
            elif [[ ${{COMP_WORDS[2]}} == preview ]]; then
                COMPREPLY=( $(compgen -W "{_words(THEME_NAMES)}" -- "$cur") )
            fi
            ;;
        service)
            if [[ $COMP_CWORD -eq 2 ]]; then
                COMPREPLY=( $(compgen -W "{_words(SERVICE_ACTIONS)} {_words(SERVICE_OPTIONS)}" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "{_words(SERVICE_OPTIONS)}" -- "$cur") )
            fi
            ;;
        companion)
            if [[ $COMP_CWORD -eq 2 ]]; then
                COMPREPLY=( $(compgen -W "{_words(COMPANION_ACTIONS)} {_words(COMPANION_OPTIONS)}" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "{_words(COMPANION_OPTIONS)}" -- "$cur") )
            fi
            ;;
        health)
            COMPREPLY=( $(compgen -W "reports report latest all anipm reanime anikoto animepahe anidb anizone animegg gotaku animexin lucifer animekhor movies torrent animethemes --seed --verify catalogue extraction http mpv --translation sub dub both --delete --help --debug --plain" -- "$cur") )
            ;;
        order)
            COMPREPLY=( $(compgen -W "mal: anilist: --help --debug" -- "$cur") )
            ;;
        providers)
            COMPREPLY=( $(compgen -W "{_words(PROVIDERS_OPTIONS)}" -- "$cur") )
            ;;
        completion)
            COMPREPLY=( $(compgen -W "{_words(SHELLS)} {_words(COMPLETION_OPTIONS)}" -- "$cur") )
            ;;
        config)
            COMPREPLY=( $(compgen -W "{_words(CONFIG_OPTIONS)}" -- "$cur") )
            ;;
        logs)
            COMPREPLY=( $(compgen -W "{_words(LOGS_OPTIONS)}" -- "$cur") )
            ;;
    esac
}}
complete -F {fn_name} {APP_NAME}
"""


def zsh_completion():
    return f"""#compdef {APP_NAME}

local -a commands
commands=(
  'order:Show anime release order'
  'search:Search and watch anime'
  'downloads:Browse downloaded episodes'
  'anilist:Browse or search AniList'
  'history:Browse watch history'
  'continue:Continue the last watched title'
  'auth:Login or logout from AniList'
  'companion:Pair or check the Android WebView companion'
  'health:List saved provider health reports'
  'theme:List or preview themes'
  'service:Manage scheduled History refresh'
  'providers:List available providers'
  'completion:Generate shell completion'
  'config:Manage or open configuration'
  'logs:Show diagnostic logs'
)

case $words[2] in
  order)
    _arguments '*:: :((mal\\: anilist\\: --help --debug))'
    ;;
  health)
    _arguments '*:: :((reports report latest all anipm reanime anikoto animepahe anidb anizone animegg gotaku animexin lucifer animekhor movies torrent animethemes --seed --verify catalogue extraction http mpv --translation sub dub both --delete --help --debug --plain))'
    ;;
  anilist)
    _arguments '*:: :(({_words(ANILIST_LISTS)} {_words(ANILIST_OPTIONS)}))'
    ;;
  auth)
    _arguments '*:: :(({_words(AUTH_ACTIONS)} {_words(AUTH_OPTIONS)}))'
    ;;
  theme)
    _arguments '*:: :((list preview {_words(THEME_NAMES)} --help))'
    ;;
  service)
    if [[ $CURRENT -eq 3 ]]; then
      _arguments '*:: :(({_words(SERVICE_ACTIONS)} {_words(SERVICE_OPTIONS)}))'
    else
      _arguments '*:: :(({_words(SERVICE_OPTIONS)}))'
    fi
    ;;
  companion)
    if [[ $CURRENT -eq 3 ]]; then
      _arguments '*:: :(({_words(COMPANION_ACTIONS)} {_words(COMPANION_OPTIONS)}))'
    else
      _arguments '*:: :(({_words(COMPANION_OPTIONS)}))'
    fi
    ;;
  providers)
    _arguments '*:: :(({_words(PROVIDERS_OPTIONS)}))'
    ;;
  completion)
    _arguments '*:: :(({_words(SHELLS)} {_words(COMPLETION_OPTIONS)}))'
    ;;
  config)
{_zsh_config_completion()}
    ;;
  logs)
    _arguments '*:: :(({_words(LOGS_OPTIONS)}))'
    ;;
  search)
    if [[ $CURRENT -eq 3 && $words[CURRENT] != -* ]]; then
      compadd -S '' -- {_words(PROVIDER_PREFIXES)}
    else
      _arguments '*:: :(({_words(SEARCH_OPTIONS)}))'
    fi
    ;;
  downloads)
    _arguments '*:: :(({_words(DOWNLOADS_OPTIONS)}))'
    ;;
  history|continue)
    _arguments '*:: :(({_words(RESUME_OPTIONS)}))'
    ;;
  *)
    _describe 'command' commands
    ;;
esac
"""


def fish_completion():
    lines = [f"# {APP_NAME} fish completion", f"complete -e -c {APP_NAME}", *_fish_config_completion()]
    for command in COMMANDS:
        lines.append(
            f"complete -c {APP_NAME} -n '__fish_use_subcommand' -a {command}"
        )
    for option in ROOT_OPTIONS:
        lines.append(f"complete -c {APP_NAME} -n '__fish_use_subcommand' -a {option}")
    for item in ANILIST_LISTS:
        lines.append(
            f"complete -c {APP_NAME} -n "
            "'__fish_seen_subcommand_from anilist' -a "
            f"{item}"
        )
    for item in AUTH_ACTIONS:
        lines.append(
            f"complete -c {APP_NAME} -n "
            "'__fish_seen_subcommand_from auth' -a "
            f"{item}"
        )
    lines.append(f"complete -c {APP_NAME} -n '__fish_seen_subcommand_from order' -a 'mal: anilist: --help --debug'")
    lines.append(f"complete -c {APP_NAME} -n '__fish_seen_subcommand_from theme; and not __fish_seen_subcommand_from list preview' -a 'list preview --help'")
    lines.append(f"complete -c {APP_NAME} -n '__fish_seen_subcommand_from theme; and __fish_seen_subcommand_from preview' -a '{_words(THEME_NAMES)}'")
    for item in SERVICE_ACTIONS:
        lines.append(
            f"complete -c {APP_NAME} -n "
            f"'__fish_seen_subcommand_from service; and not __fish_seen_subcommand_from {_words(SERVICE_ACTIONS)}' -a {item}"
        )
    for item in COMPANION_ACTIONS:
        lines.append(
            f"complete -c {APP_NAME} -n "
            "'__fish_seen_subcommand_from companion; and not __fish_seen_subcommand_from pair status' -a "
            f"{item}"
        )
    lines.append(
        f"complete -c {APP_NAME} -n '__fish_seen_subcommand_from health' -a 'reports report latest all anipm reanime anikoto animepahe anidb anizone animegg gotaku animexin lucifer animekhor movies torrent animethemes --seed --verify catalogue extraction http mpv --translation sub dub both --delete'"
    )
    for item in SHELLS:
        lines.append(
            f"complete -c {APP_NAME} -n "
            "'__fish_seen_subcommand_from completion' -a "
            f"{item}"
        )
    for item in CONFIG_ACTIONS:
        lines.append(
            f"complete -c {APP_NAME} -n "
            "'__fish_seen_subcommand_from config; and test (count (commandline -opc)) -eq 2' -a "
            f"{item}"
        )
    for item in PROVIDERS:
        lines.append(
            f"complete -c {APP_NAME} -n "
            "'__fish_seen_argument -l provider' -a "
            f"{item}"
        )

    command_options = {
        "search": SEARCH_OPTIONS,
        "downloads": DOWNLOADS_OPTIONS,
        "anilist": ANILIST_OPTIONS,
        "history": RESUME_OPTIONS,
        "continue": RESUME_OPTIONS,
        "auth": AUTH_OPTIONS,
        "companion": COMPANION_OPTIONS,
        "service": SERVICE_OPTIONS,
        "providers": PROVIDERS_OPTIONS,
        "completion": COMPLETION_OPTIONS,
        "config": CONFIG_OPTIONS,
        "logs": LOGS_OPTIONS,
    }
    for prefix in PROVIDER_PREFIXES:
        lines.append(
            f"complete -c {APP_NAME} -n "
            f"'__fish_seen_subcommand_from search; and test (count (commandline -opc)) -eq 2' -a '{prefix}'"
        )
    for command, options in command_options.items():
        for option in options:
            lines.append(
                f"complete -c {APP_NAME} -n "
                f"'__fish_seen_subcommand_from {command}"
                + ("; and test (count (commandline -opc)) -eq 2" if command == "config" else "")
                + f"' -a {option}"
            )
    script = "\n".join(lines) + "\n"
    for command in COMMANDS:
        script = script.replace(f'__fish_seen_subcommand_from {command};', f'__{APP_NAME.replace("-", "_")}_is_command {command};')
        script = script.replace(f"__fish_seen_subcommand_from {command}'", f"__{APP_NAME.replace('-', '_')}_is_command {command}'")
    return script


def generate_completion(shell):
    shell = str(shell or "").lower()
    if shell == "bash":
        return bash_completion()
    if shell == "zsh":
        return zsh_completion()
    if shell == "fish":
        return fish_completion()
    raise ValueError(f"Unsupported shell: {shell}")


def handle_completion_command(args):
    if getattr(args, "completion_install", False):
        path = install_completion(args.completion_shell)
        print(f"Installed {args.completion_shell} completion:")
        print(path)
        if args.completion_shell == "bash":
            print(f"Restart your shell, or run: source {path}")
        elif args.completion_shell == "zsh":
            print("Ensure ~/.zfunc is in fpath, then run: compinit")
        elif args.completion_shell == "fish":
            print("Restart fish, or run: exec fish")
        return
    print(generate_completion(args.completion_shell), end="")


def completion_install_path(shell, home=None):
    shell = str(shell or "").lower()
    root = Path(home).expanduser() if home is not None else Path.home()
    prefix = os.environ.get("PREFIX", "")

    if shell == "bash":
        if prefix and os.path.isdir(os.path.join(prefix, "share/bash-completion/completions")):
            return Path(prefix) / f"share/bash-completion/completions/{APP_NAME}"
        return root / f".local/share/bash-completion/completions/{APP_NAME}"
    if shell == "zsh":
        if prefix and os.path.isdir(os.path.join(prefix, "share/zsh/site-functions")):
            return Path(prefix) / f"share/zsh/site-functions/_{APP_NAME}"
        return root / f".zfunc/_{APP_NAME}"
    if shell == "fish":
        return root / f".config/fish/completions/{APP_NAME}.fish"
    raise ValueError(f"Unsupported shell: {shell}")


def install_completion(shell, home=None):
    shell = str(shell or "").lower()
    path = completion_install_path(shell, home=home)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = generate_completion(shell)
    path.write_text(content, encoding="utf-8")

    # If on Termux or multi-location environment, ensure fallback paths are also populated
    root = Path(home).expanduser() if home is not None else Path.home()
    if shell == "bash":
        alt_path = root / f".local/share/bash-completion/completions/{APP_NAME}"
        if alt_path != path:
            try:
                alt_path.parent.mkdir(parents=True, exist_ok=True)
                alt_path.write_text(content, encoding="utf-8")
            except Exception:
                pass
    elif shell == "zsh":
        alt_path = root / f".zfunc/_{APP_NAME}"
        if alt_path != path:
            try:
                alt_path.parent.mkdir(parents=True, exist_ok=True)
                alt_path.write_text(content, encoding="utf-8")
            except Exception:
                pass

    return path
