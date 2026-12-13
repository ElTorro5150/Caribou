# Steve's interactive console palette. This file is never used by scripts.
case $- in *i*) ;; *) return ;; esac
[[ ${TERM:-dumb} != dumb && -t 0 && -t 1 && -z ${NO_COLOR+x} ]] || return
[[ ${STEVE_TERMINAL_LOADED:-} != "${BASHPID}" ]] || return
STEVE_TERMINAL_LOADED=$BASHPID
STEVE_TERMINAL_DIR=${BASH_SOURCE[0]%/*}
if [[ -z ${LANG:-} && -z ${LC_ALL:-} ]]; then
    export LANG=C.UTF-8
fi

# Run the output highlighter before loading the line editor in its child shell.
if [[ -n ${SSH_TTY:-} && -z ${STEVE_COLOR_SESSION:-} && -z ${STEVE_NO_HIGHLIGHT:-} && -z ${BASH_EXECUTION_STRING:-} && -t 2 && ! -e $HOME/.local/lib/steve-terminal/disabled ]]; then
    history -a
    exec /usr/bin/python3 -B "$STEVE_TERMINAL_DIR/highlight.py"
fi

# OSC defaults make reset/uncolored application text green on genuine black.
# The enclosing session restores the client's profile defaults on logout.
builtin printf '\033]10;#7ee787\007\033]11;#000000\007\033[0;38;2;126;231;135;48;2;0;0;0m'
PS1='\[\e[0;38;2;100;149;237;48;2;0;0;0m\]\u@\h:\w\$ \[\e[38;2;126;231;135m\]'

printf() {
    if [[ $# -gt 0 && $1 != -v && $1 == *===W* && -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR+x} ]]; then
        local _steve_marker _steve_color='' _steve_result
        builtin printf -v _steve_marker "$@"
        _steve_result=$?
        (( _steve_result == 0 )) || return "$_steve_result"
        if [[ $_steve_marker =~ ^[[:space:]]*===W[[:space:]]*[0-9]+[[:space:]]+START===[[:space:]]*$ ]]; then
            _steve_color='\033[38;2;255;218;106m'
        elif [[ $_steve_marker =~ ^[[:space:]]*===W[[:space:]]*[0-9]+[[:space:]]+END([[:space:]].*)?===[[:space:]]*$ ]]; then
            _steve_color='\033[38;2;203;166;247m'
            if [[ $_steve_marker =~ [[:space:]](launch_)?status=([-+]?[0-9]+)=== ]] && [[ ! ${BASH_REMATCH[2]} =~ ^[-+]?0+$ ]]; then
                _steve_color='\033[38;2;255;107;107m'
            fi
        fi
        if [[ -n $_steve_color ]]; then
            builtin printf '%b%s\033[38;2;126;231;135m' "$_steve_color" "$_steve_marker"
        else
            builtin printf '%s' "$_steve_marker"
        fi
    else
        builtin printf "$@"
    fi
}

if [[ -z ${BLE_VERSION:-} && -r $STEVE_TERMINAL_DIR/blesh/ble.sh ]]; then
    # System-installed code is read-only; ble.sh needs an existing user cache
    # before loading, otherwise it falls back to writing beside its own code.
    _steve_cache_root=${XDG_CACHE_HOME:-$HOME/.cache}
    if [[ -L $_steve_cache_root ]] || ! (umask 077; command mkdir -p -- "$_steve_cache_root") 2>/dev/null ||
        [[ ! -d $_steve_cache_root || ! -O $_steve_cache_root || ! -w $_steve_cache_root || ! -x $_steve_cache_root ]]; then
        builtin printf '%s\n' 'Steve syntax colors unavailable: user cache is not writable.' >&2
        unset _steve_cache_root
        return
    fi
    unset _steve_cache_root
    source "$STEVE_TERMINAL_DIR/blesh/ble.sh" --attach=none --rcfile /dev/null
    if declare -F ble-face >/dev/null; then
        for _steve_face in syntax_command syntax_function_name command_builtin_dot command_builtin command_alias command_function command_file command_keyword command_jobs command_directory; do
            ble-face -s "$_steve_face" 'fg=#cba6f7'
        done
        for _steve_face in syntax_default syntax_quoted syntax_quotation syntax_escape syntax_expr syntax_varname syntax_delimiter syntax_param_expansion syntax_document syntax_document_begin argument_option; do
            ble-face -s "$_steve_face" 'fg=#7ee787'
        done
        ble-face -s syntax_error 'fg=#ff6b6b'
        ble-face -s argument_error 'fg=#ff6b6b'
        bleopt highlight_filename= highlight_variable= complete_auto_complete= edit_bell=
        unset _steve_face

        # Color literal marker format strings without evaluating user input.
        function ble/cmdinfo/cmd:printf/chroma {
            ble/progcolor/default
            local i ret "${_ble_syntax_progcolor_vars[@]/%/=}"
            for ((i=1;i<${#comp_words[@]};i++)); do
                if [[ ${comp_words[i]} =~ ===W[0-9]+[[:space:]]+START=== && ${tree_words[i]} ]]; then
                    ble/progcolor/load-word-data "${tree_words[i]}"
                    ble/color/gspec2g 'fg=#ffda6a'
                    ble/progcolor/set-wattr "$ret"
                fi
            done
        }
        ble-attach
    fi
fi
