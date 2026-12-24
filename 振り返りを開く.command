#!/bin/zsh
# ダブルクリックで、まだ解析していない録画を解析し、閲覧画面をブラウザで開く。
cd "$(dirname "$0")" || exit 1
exec /usr/bin/python3 -m aoe_review "$@"
