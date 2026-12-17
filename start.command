#!/bin/bash
# Finder opens this script in Terminal. Compatible with the system Bash 3.2.
set -eu
unset PYTHONHOME PYTHONPATH
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

failed() {
    local status=$?
    if [ "$status" -ne 0 ] && [ "$status" -ne 130 ]; then
        printf '\nНе удалось запустить Синхро. Проверьте сообщение выше, интернет и права записи в папку.\n'
        if [ -t 0 ]; then read -r -p "Нажмите Enter, чтобы закрыть окно. " _ || true; fi
    fi
}
trap failed EXIT

compatible() {
    [ -x "$1" ] && "$1" -I -c 'import sys, sqlite3, ssl, venv, ensurepip
sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 14)))' >/dev/null 2>&1
}

find_python() {
    local version exe
    for version in 3.13 3.14 3.12 3.11 3; do
        for exe in "/Library/Frameworks/Python.framework/Versions/$version/bin/python$version" \
                   "/opt/homebrew/opt/python@$version/bin/python$version" \
                   "/usr/local/opt/python@$version/bin/python$version" \
                   "$(command -v "python$version" || true)"; do
            # The macOS stub can trigger an unrelated Xcode installation dialog.
            if [ "$exe" != /usr/bin/python3 ] && compatible "$exe"; then
                python="$exe"
                return 0
            fi
        done
    done
    return 1
}

install_python() {
    # Astral python-build-standalone, hashes pinned from the release SHA256SUMS.
    local arch hash runtime archive actual tmp
    case "$(uname -s)-$(uname -m)" in
        Darwin-arm64)
            arch=aarch64
            hash=7a2384641584ab9984221fcb0fc9265df465922af71be71410529e2a9c3f0540 ;;
        Darwin-x86_64)
            arch=x86_64
            hash=d27d59a722db9f69926eb6d9564071247221f45a04da920ea7f3001c97e32f9b ;;
        *) echo "Для этой платформы установите Python 3.11–3.14." >&2; return 1 ;;
    esac
    runtime="$PWD/.mac-python-3.13.18-$arch"
    python="$runtime/bin/python3"
    if compatible "$python"; then return 0; fi

    echo "Загружаю Python 3.13 для этого проекта…"
    tmp="$(mktemp -d "$PWD/.mac-python-tmp.XXXXXX")"
    archive="$tmp/python.tar.gz"
    curl -fL --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 20 \
        "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.13.18%2B20261110-${arch}-apple-darwin-install_only_stripped.tar.gz" \
        -o "$archive"
    actual="$(shasum -a 256 "$archive")"
    if [ "${actual%% *}" != "$hash" ]; then
        echo "Контрольная сумма Python не совпала. Установка остановлена." >&2
        return 1
    fi
    tar -xzf "$archive" -C "$tmp"
    if [ -e "$runtime" ]; then
        echo "В папке $runtime уже есть повреждённая установка. Сохраните её под другим именем." >&2
        return 1
    fi
    mv "$tmp/python" "$runtime"
    rm -f "$archive"
    rmdir "$tmp"
    compatible "$python"
}

venv="$PWD/.venv-macos"
runner="$venv/bin/python"
if ! compatible "$runner" || ! "$runner" -I -c 'import sys; sys.exit(sys.prefix == sys.base_prefix)'; then
    find_python || install_python
    echo "Подготавливаю окружение Синхро…"
    "$python" -I -m venv "$venv"
fi
"$runner" -I -m pip --version >/dev/null 2>&1 || "$runner" -I -m ensurepip --upgrade
"$runner" -I -m pip install --disable-pip-version-check --no-input -q -r requirements.txt
"$runner" -I -m pip check
echo "Оставьте Терминал открытым. Для остановки нажмите Control+C."
"$runner" app.py --auto-port --open
