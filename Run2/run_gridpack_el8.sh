#!/bin/bash
# ExternalLHEProducer interface: GRIDPACK EVENTS SEED THREADS.
# Keep the EL8 gridpack runtime isolated from the parent EL7 cmsRun environment.
set -eo pipefail

INSIDE_EL8=false
if [[ "${1:-}" == "--inside-el8" ]]; then
  INSIDE_EL8=true
  shift
fi
if [[ $# -ne 4 ]]; then
  echo "Usage: $0 GRIDPACK EVENTS SEED THREADS" >&2
  exit 2
fi
[[ "$1" == /* && -s "$1" && -r "$1" ]] || { echo "ERROR: unreadable absolute gridpack path: $1" >&2; exit 3; }
for value in "$2" "$3" "$4"; do
  [[ "$value" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: invalid gridpack argument: $value" >&2; exit 2; }
done

if ! "$INSIDE_EL8"; then
  EL8_HELPER="$(command -v cmssw-el8 || true)"
  EL8_HELPER="${EL8_HELPER:-/cvmfs/cms.cern.ch/common/cmssw-el8}"
  [[ -x "$EL8_HELPER" ]] || { echo "ERROR: CMS cmssw-el8 container helper is required" >&2; exit 4; }
  WORKER_DIR="$(dirname "$1")"
  SCRIPT_PATH="$(readlink -f "$0")"
  unset UNPACKED_IMAGE
  exec "$EL8_HELPER" --bind "${WORKER_DIR}:${WORKER_DIR}" --pwd "$PWD" -- \
    /usr/bin/env -i HOME="${HOME:-/tmp}" PATH=/usr/bin:/bin TMPDIR="${TMPDIR:-/tmp}" \
    /bin/bash "$SCRIPT_PATH" --inside-el8 "$@"
fi

WORKING_DIR="$PWD"
export SCRAM_ARCH=el8_amd64_gcc11
source /cvmfs/cms.cern.ch/cmsset_default.sh
mkdir -p gridpack_runtime
cd gridpack_runtime
if [[ ! -r CMSSW_13_2_5/src ]]; then
  scram p CMSSW CMSSW_13_2_5
fi
cd CMSSW_13_2_5/src
eval "$(scram runtime -sh)"
GENERIC_RUNNER="$CMSSW_RELEASE_BASE/src/GeneratorInterface/LHEInterface/data/run_generic_tarball_cvmfs.sh"
[[ -r "$GENERIC_RUNNER" ]] || { echo "ERROR: missing CMS generic gridpack runner" >&2; exit 4; }
cd "$WORKING_DIR"
# Each concurrent ExternalLHEProducer thread has its own current directory.
exec /bin/bash "$GENERIC_RUNNER" "$@"
