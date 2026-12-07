#!/usr/bin/env sh
# Uruchamia Ollamę w tle (natywnie, nie w Dockerze), jeśli jeszcze nie działa.
# Zawsze lokalnie (Ollama obsługuje też embeddingi), niezależnie od LLM_BASE_URL.
# Inny adres: OLLAMA_URL=http://localhost:PORT make ollama
set -e
ROOT=${OLLAMA_URL:-http://localhost:11434}

if curl -sf "$ROOT/api/version" > /dev/null; then
  echo "Ollama już działa: $ROOT"
  exit 0
fi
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
