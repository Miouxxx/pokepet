# Pokepet Zsh Hook optionnel (#51)
# Ajoute dans ~/.zshrc pour activer :
#   source ~/.local/share/pokepet/integrations/pokepet-hook.zsh
#
# Déclenche `pokepet celebrate` ou `pokepet fail` après une commande de build/push/test.

typeset -g _POKEPET_LAST_CMD=""
typeset -g _POKEPET_WATCH_REGEX='^(make|cmake|ninja|gcc|g\+\+|clang|cargo|pytest|npm run build|pnpm build|git push|docker build|yay|paru)\b'

_pokepet_preexec() {
  _POKEPET_LAST_CMD="$1"
}

_pokepet_precmd() {
  local rc=$?
  local cmd="$_POKEPET_LAST_CMD"
  _POKEPET_LAST_CMD=""
  [[ -z "$cmd" ]] && return
  if [[ "$cmd" =~ $_POKEPET_WATCH_REGEX ]]; then
    if (( rc == 0 )); then
      (pokepet celebrate >/dev/null 2>&1 &)
    else
      (pokepet fail >/dev/null 2>&1 &)
    fi
  fi
}

autoload -Uz add-zsh-hook
add-zsh-hook preexec _pokepet_preexec
add-zsh-hook precmd _pokepet_precmd
