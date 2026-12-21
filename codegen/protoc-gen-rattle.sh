#!/bin/sh
# protoc runs this as its plugin.
exec python3 -B -s "$(dirname "$0")/plugin.py"
