#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Please run \"Install (Mac).command\" first."
  read -r -p "Press Enter to close…" _
  exit 1
fi
exec .venv/bin/python -m footage_sorter
