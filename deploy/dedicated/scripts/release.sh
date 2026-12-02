#!/usr/bin/env bash
# What a release needs after its migrations on this host (docs/10 §8.2; FR-REL-004), for this host's
# school only (SOS_DEDICATED_TENANT_ID):
#   sudo /opt/schoolos/deploy/dedicated/scripts/release.sh check    # read-only: what is still to do
#   sudo /opt/schoolos/deploy/dedicated/scripts/release.sh apply    # run the steps (safe to repeat)
# upgrade.sh runs both once the new release is healthy. By hand: after an upgrade that said a step is
# left, or after an upgrade by an older upgrade.sh that does not know this script.
# Runs `python -m app.release` in a one-off container of the active release (the migrate service, which
# alone can read the schema version). Exit codes are the command's: 0 nothing left, 1 something is, 3 refused.
set -euo pipefail
export SOS_SCRIPT=release
# shellcheck source=lib.sh
. "$(dirname "$(readlink -f "$0")")/lib.sh"

case "${1:-}" in
  check | apply) ;;
  *) die "usage: release.sh check|apply" ;;
esac
(($# == 1)) || die "usage: release.sh check|apply"

require_root
load_host_env
render_compose_env
set +e
sos_compose run --rm --no-deps migrate "python -m app.release $1"
rc=$?
set -e
info "release $1 finished with exit code $rc"
exit "$rc"
