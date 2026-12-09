#!/usr/bin/env bash
fusermount -u "$(dirname "$0")/workspace" && echo "unmounted"
