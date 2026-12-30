#!/bin/sh
# Writes down that the guard refused an automatic compaction, because the mod did not answer it.
# One line in trims.log of the session's folder, in the same form as the mod's own; see the README.
# The guard refuses whether this works or not. No conversation text: of the transcript only the
# token counts of the last answer are read.
input=$(tr -d '\r\n')

field() { printf '%s' "$input" | sed -n "s/.*\"$1\" *: *\"\([^\"]*\)\".*/\1/p"; }
slashes() { sed 's/\\\\*/\//g'; }

[ -z "$(field agent_id)" ] || exit 0          # an agent in the background; the mod does not note those either
id=$(field session_id)
case "$id" in '' | *[!A-Za-z0-9-]*) exit 0 ;; esac

folder=$(sed -n 's/.*"data_folder" *: *"\([^"]*\)".*/\1/p' "$(dirname "$0")/../config.json" 2>/dev/null)
folder=$(printf '%s' "${folder:-${USERPROFILE:-$HOME}/.joro/context}" | slashes)/$id
log=$folder/trims.log

transcript=$(field transcript_path | slashes)
tokens=$(tail -c 3000000 "$transcript" 2>/dev/null | grep -o '"usage":{[^}]*' | awk -F'[:,]' '
  { sum = 0
    for (i = 1; i < NF; i++) if ($i ~ /"(input_tokens|cache_creation_input_tokens|cache_read_input_tokens)"/) sum += $(i + 1)
    if (sum) last = sum }
  END { print last }')

if [ -e "$folder/memory.json" ]; then
  why='the mod did not answer, although it worked in this session before'
else
  why='the mod did not answer; it never kept anything for this session, so it may not be loaded'
fi

mkdir -p "$folder" || exit 0
if [ "$(wc -c < "$log" 2>/dev/null || echo 0)" -gt 60000 ]; then
  tail -n 200 "$log" > "$log.tmp" && mv "$log.tmp" "$log"
fi
printf '{"at":"%s","result":"refused","by":"guard","tokens":%s,"why":"%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${tokens:-null}" "$why" >> "$log"
