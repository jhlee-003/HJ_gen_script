#!/bin/bash
set -euo pipefail

if [[ $# -ne 6 ]]; then
  echo "Usage: $0 CONDOR_PROCESS_ID NUMBER_OF_EVENTS ENV_FILE NUMBER_OF_THREADS JOB_OFFSET STAGEOUT_FILE" >&2
  exit 2
fi
PROCESS_ID=$1
NEVENTS=$2
NAMES=$3
NTHREADS=$4
JOB_OFFSET=$5
STAGEOUT_FILE=$6

[[ "$PROCESS_ID" =~ ^[0-9]+$ ]] || { echo "ERROR: invalid Condor process ID" >&2; exit 2; }
[[ "$NEVENTS" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: invalid event count" >&2; exit 2; }
[[ "$NTHREADS" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: invalid thread count" >&2; exit 2; }
[[ "$JOB_OFFSET" =~ ^[0-9]+$ ]] || { echo "ERROR: invalid job offset" >&2; exit 2; }
[[ "$STAGEOUT_FILE" =~ ^[A-Za-z0-9._-]+[.]root$ ]] || { echo "ERROR: invalid stageout filename" >&2; exit 2; }
[[ -f "$NAMES" ]] || { echo "ERROR: missing naming file: $NAMES" >&2; exit 2; }

JOB_INDEX=$((PROCESS_ID + JOB_OFFSET))
JOBNUM=$((JOB_INDEX + 1))
source "./$NAMES"
: "${PRODUCER_SCRIPT:?}" "${NANOAOD_NAME:?}"
[[ "$PRODUCER_SCRIPT" =~ ^[A-Za-z0-9._-]+[.]sh$ && -f "$PRODUCER_SCRIPT" ]] || { echo "ERROR: missing or invalid producer" >&2; exit 2; }
[[ -n "${X509_USER_PROXY:-}" && -r "$X509_USER_PROXY" ]] || { echo "ERROR: Condor did not provide a readable X.509 proxy" >&2; exit 3; }

export NTHREADS
bash "./$PRODUCER_SCRIPT" "$JOB_INDEX" "$NEVENTS" "$NAMES"

PRODUCED_ROOT="${NANOAOD_NAME}__job-${JOBNUM}.root"
[[ -s "$PRODUCED_ROOT" ]] || { echo "ERROR: missing final output: $PRODUCED_ROOT" >&2; exit 20; }
[[ ! -e "$STAGEOUT_FILE" ]] || { echo "ERROR: output already exists: $STAGEOUT_FILE" >&2; exit 20; }
mv -- "$PRODUCED_ROOT" "$STAGEOUT_FILE"
echo "Output ready for HTCondor stageout to EOS: $STAGEOUT_FILE"
