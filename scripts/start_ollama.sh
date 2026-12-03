#!/usr/bin/env sh
# Uruchamia Ollamę w tle (natywnie, nie w Dockerze), jeśli jeszcze nie działa.
# Adres bierze z LLM_BASE_URL w .env (domyślnie http://localhost:11434/v1).
set -e
[ -f .env ] && . ./.env
ROOT=${LLM_BASE_URL:-http://localhost:11434/v1}
ROOT=${ROOT%/}
ROOT=${ROOT%/v1}

if curl -sf "$ROOT/api/version" > /dev/null; then
  echo "Ollama już działa: $ROOT"
  exit 0
fi
case "$ROOT" in
  http://localhost:*|http://127.0.0.1:*) ;;
  *) echo "LLM_BASE_URL wskazuje na zdalny serwer ($ROOT) - nie uruchamiam lokalnej Ollamy"; exit 0 ;;
esac
command -v ollama > /dev/null || { echo "Brak polecenia ollama: https://ollama.com/download"; exit 1; }

echo "Uruchamiam ollama serve w tle (log: .ollama.log)"
nohup ollama serve > .ollama.log 2>&1 &
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 1
  if curl -sf "$ROOT/api/version" > /dev/null; then
    echo "Ollama działa: $ROOT"
    exit 0
  fi
done
echo "Ollama nie odpowiada po 10 s - sprawdź .ollama.log"
exit 1
