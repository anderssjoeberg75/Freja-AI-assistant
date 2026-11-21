#!/bin/sh
# Installs Freja's versioned git hooks into .git/hooks (keeps graphify's own hooks).
cd "$(git rev-parse --show-toplevel)" || exit 1
cp scripts/hooks/pre-push .git/hooks/pre-push
chmod +x .git/hooks/pre-push
echo "Installed .git/hooks/pre-push"
