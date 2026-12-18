#!/bin/sh
usage_text='The theme playground: the Qt UI'"'"'s theme QML (zynqt/qml, the +theme directories) with fake models,
no zynthian behind it, and a sidebar to change theme, layout, window size and scale, chains, pads
and the scroll feel (SnapParams.qml) live; "Copy params" prints the values. docs/desktop.md.

Usage: theme_playground.sh [--theme NAME] [--preset N]

Runs with the system'"'"'s python3 when it has PySide6, else with uv (PySide6 from PyPI;
PLAYGROUND_PYSIDE overrides the requirement, default PySide6>=6.10).'
set -eu
case "${1:-}" in -h|--help) echo "$usage_text"; exit 0 ;; esac
here=$(cd "$(dirname "$0")/.." && pwd)
script="$here/zynqt/playground/playground.py"
unset CMAKE_GENERATOR
if python3 -c 'import PySide6.QtQuick' 2>/dev/null; then
	exec python3 "$script" "$@"
fi
exec uv run -q --no-project --with "${PLAYGROUND_PYSIDE:-PySide6>=6.10}" python3 "$script" "$@"
