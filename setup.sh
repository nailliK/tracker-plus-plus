#!/bin/bash
# Gets what build.sh and update.sh need: the compiler and Python for the tests.
# Run it once. Running it again only gets what's missing.
cd "$(dirname "$0")" || exit 1
fail() { echo "STOPPED: $1"; exit 1; }
GCC=gcc-arm-none-eabi-10.3-2021.10
SUM=""
case "$(uname -s)-$(uname -m)" in
    Darwin-*) FILE=$GCC-mac.tar.bz2; SUM=fb613dacb25149f140f73fe9ff6c380bb43328e6bf813473986e9127e2bc283b ;;
    Linux-x86_64) FILE=$GCC-x86_64-linux.tar.bz2 ;;
    Linux-aarch64) FILE=$GCC-aarch64-linux.tar.bz2 ;;
    *) fail "this needs a Mac or Linux (on Windows, use WSL)." ;;
esac
for c in git make curl python3; do command -v $c > /dev/null || fail "$c isn't installed."; done

if [ ! -x "toolchain/$GCC/bin/arm-none-eabi-gcc" ]; then
    echo "== Compiler (about 150 MB)"
    mkdir -p toolchain
    curl -fL --proto =https -o toolchain/gcc.partial \
        "https://developer.arm.com/-/media/Files/downloads/gnu-rm/10.3-2021.10/$FILE" || fail "couldn't download the compiler."
    if [ -n "$SUM" ] && [ "$(shasum -a 256 toolchain/gcc.partial | cut -d' ' -f1)" != "$SUM" ]; then
        rm -f toolchain/gcc.partial; fail "the compiler download is damaged. Run setup.sh again."
    fi
    tar -xjf toolchain/gcc.partial -C toolchain || fail "couldn't unpack the compiler."
    rm -f toolchain/gcc.partial
fi
"toolchain/$GCC/bin/arm-none-eabi-gcc" --version > /dev/null 2>&1 ||
    fail "the compiler doesn't run. On a Mac with Apple silicon, install Rosetta: softwareupdate --install-rosetta"

if ! venv/bin/python -c "import unicorn, numpy, elftools" 2>/dev/null; then
    echo "== Python for the tests"
    python3 -m venv venv && venv/bin/python -m pip install -q unicorn==2.1.4 numpy pyelftools || fail "couldn't set up Python."
fi
echo "Ready. Now run ./build.sh"
