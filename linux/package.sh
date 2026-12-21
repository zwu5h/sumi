#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output=${1:-"$root/linux/build/dist"}
mkdir -p "$output"
output=$(CDPATH= cd -- "$output" && pwd)
version=$(cat "$root/linux/VERSION")
name="sumi-linux-$version"
stage=$(mktemp -d "$root/linux/build/package.XXXXXX")
trap 'rm -rf "$stage"' EXIT HUP INT TERM
target="$stage/$name"
mkdir -p "$target/build" "$target/licenses"
cp "$root/linux/"appearance.py "$root/linux/"backend.py "$root/linux/"sumi.py "$root/linux/"VERSION "$target/"
cp "$root/linux/build/"dom.js "$root/linux/build/"runtime.cjs "$target/build/"
cp "$root/docs/linux.md" "$target/README.md"
cp "$root/Sources/Sumi/Resources/sumi-logo.png" "$target/"
install -m 755 "$root/linux/launch.sh" "$target/sumi"
# Preserve the license notices of bundled JavaScript dependencies.
(cd "$root/linux/node_modules" && find . -type f \( -iname 'license*' -o -iname 'copying*' \) \
    ! -path '*/.bin/*' -exec cp --parents -t "$target/licenses" -- {} +)
tar -C "$stage" -czf "$output/$name.tar.gz" "$name"
(cd "$output" && sha256sum "$name.tar.gz" > SHA256SUMS.txt)
