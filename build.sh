#!/bin/bash
set -euo pipefail
export LC_ALL=C ZERO_AR_DATE=1 PYTHONDONTWRITEBYTECODE=1
export SDKROOT="$(xcrun --sdk macosx --show-sdk-path)"
export CC="$(xcrun --find clang)" CXX="$(xcrun --find clang++)"
export MACOSX_DEPLOYMENT_TARGET=11.0
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
root=$PWD
export TMPDIR="$root/temp"
mkdir temp tools src
python3 -B qualify.py tools
get() {
  curl --proto '=https' --proto-redir '=https' -fsSL --max-time 300 --retry 2 --max-filesize "$3" "$1" -o "$2"
  echo "$4  $2" | shasum -a 256 -c -
}
get https://github.com/Kitware/CMake/releases/download/v3.31.10/cmake-3.31.10-macos-universal.tar.gz cmake.tgz 79508153 be9f3faeeaf7921cc2d77cea711dd5e6f72c63af2810cacd9205b3ce8d1593c9
get https://github.com/ninja-build/ninja/releases/download/v1.13.1/ninja-mac.zip ninja.zip 314009 da7797794153629aca5570ef7c813342d0be214ba84632af886856e8f0063dd9
tar -xzf cmake.tgz -C tools --strip-components=1
unzip -q ninja.zip -d tools
cmake=$(find "$root/tools" -type f -path '*/bin/cmake')
test -x "$cmake"
test "$("$root/tools/ninja" --version)" = 1.13.1
"$cmake" --version | grep -Fx 'cmake version 3.31.10'
rev=0c42aeff9e2ec4aa41952ef24fd6b56789d3e404
git -C src init -q
git -C src remote add origin https://github.com/llvm/llvm-project.git
git -C src sparse-checkout init --cone
git -C src sparse-checkout set llvm cmake third-party
git -C src fetch --no-tags --depth=1 https://github.com/lyphstyles/llvm-project.git "$rev"
git -C src checkout -q --detach "$rev"
test "$(git -C src rev-parse HEAD)" = "$rev"
test "$(git -C src rev-parse HEAD^{tree})" = 07c77c2e397c2b18c28f64b0fde37eb6117cd2c2
test -z "$(git -C src status --porcelain --ignored --untracked-files=all)"
test "$(du -sk src/.git | cut -f1)" -lt 524288
"$cmake" -G Ninja -C "$root/producer.cmake" -S src/llvm -B b \
  -DCMAKE_MAKE_PROGRAM="$root/tools/ninja" -DCMAKE_IGNORE_PREFIX_PATH='/usr/local;/opt/homebrew' \
  -DCMAKE_FIND_FRAMEWORK=LAST
python3 -B qualify.py precheck
"$root/tools/ninja" -C b -j2 llvm-config
cfg=$root/b/bin/llvm-config
set -- core analysis target executionengine mcjit passes linker irreader x86
if ! "$cfg" --link-static --libfiles "$@" >first.txt 2>missing.txt; then
  python3 -B qualify.py plan
  "$root/tools/ninja" -C b -j2 $(cat targets.txt)
fi
"$cfg" --link-static --libfiles "$@" >archives.txt
"$cfg" --link-static --libnames "$@" >names.txt
"$cfg" --link-static --system-libs "$@" >system.txt
"$cfg" --version --host-target --targets-built --has-rtti --assertion-mode
python3 -B qualify.py package
test -z "$(git -C src status --porcelain --ignored --untracked-files=all)"
