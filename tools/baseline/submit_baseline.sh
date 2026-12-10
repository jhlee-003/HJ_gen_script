#!/usr/bin/env bash
set -euo pipefail
trap 'echo "ERROR: baseline preparation/submission failed (exit=$?, line=$LINENO)" >&2' ERR

if [[ "$#" -lt 2 || "$#" -gt 5 ]]; then
    echo "Usage: $0 INPUT_DIR OUTPUT_DIR [CAMPAIGN] [FILE_LIMIT] [--dry-run|--submit]" >&2
    echo "  Use EOS directories for one 2022 HJ/ggH sample or 2018 UL HJ/ggH M125 NanoAODv9." >&2
    echo "  CAMPAIGN defaults to the output directory basename; omit FILE_LIMIT for all inputs." >&2
    exit 2
fi
INPUT_LOCATION="$1"
OUTPUT_LOCATION="$2"
CAMPAIGN=""
shift 2
LIMIT=0
MODE=prepare
for ARG in "$@"; do
    case "$ARG" in
        --dry-run) [[ "$MODE" == prepare ]] || exit 2; MODE=dry-run ;;
        --submit) [[ "$MODE" == prepare ]] || exit 2; MODE=submit ;;
        -*) echo "ERROR: unknown option: $ARG" >&2; exit 2 ;;
        *)
            if [[ "$ARG" =~ ^[0-9]+$ ]]; then
                [[ "$LIMIT" == 0 && "$ARG" =~ ^[1-9][0-9]*$ ]] || exit 2
                LIMIT="$ARG"
            else
                [[ -z "$CAMPAIGN" && "$ARG" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || exit 2
                CAMPAIGN="$ARG"
            fi
            ;;
    esac
done
CAMPAIGN="${CAMPAIGN:-$(basename -- "${OUTPUT_LOCATION%/}")}"
[[ "$CAMPAIGN" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || exit 2

HELPER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HELPER_DIR/setup_runtime.sh"
test -x "$NANO2PICO_DIR/run/process_nano.exe"
# The remote schedd cannot read a login node's /tmp proxy.
[[ "${X509_USER_PROXY:-}" == /afs/* && -r "$X509_USER_PROXY" ]] ||
    { echo "ERROR: export X509_USER_PROXY to a readable AFS proxy" >&2; exit 2; }
TIMELEFT="$(voms-proxy-info --file "$X509_USER_PROXY" --timeleft)"
[[ "$TIMELEFT" =~ ^[0-9]+$ && "$TIMELEFT" -ge 1800 ]] ||
    { echo "ERROR: proxy needs at least 30 minutes remaining" >&2; exit 2; }
export X509_USER_PROXY
RUN_DIR="$HELPER_DIR/runs/$CAMPAIGN"
[[ ! -e "$RUN_DIR" ]] ||
    { echo "ERROR: choose a new campaign name; existing campaign is not overwritten" >&2; exit 2; }

# One input directory is one homogeneous sample. No NanoAODs are copied to AFS.
python3 - "$INPUT_LOCATION" "$OUTPUT_LOCATION" "$RUN_DIR" "$HELPER_DIR" "$LIMIT" <<'PREPARE'
import hashlib
import json
import math
import os
from pathlib import Path
import posixpath
import re
import sys
from urllib.parse import urlsplit
import ROOT


def eos_location(value):
    """Return the mounted path and its matching EOS endpoint, without guessing."""
    endpoint = None
    if value.startswith("root://"):
        parsed = urlsplit(value)
        if parsed.query or parsed.fragment or parsed.username or parsed.password:
            raise ValueError("EOS locations must not contain credentials, queries or fragments")
        endpoint = parsed.netloc
        value = "/" + parsed.path.lstrip("/")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", value):
        raise ValueError("Use an absolute EOS directory containing only letters, numbers, underscore, dot, slash and hyphen")
    path = posixpath.normpath(value)
    if path.startswith("/eos/user/"):
        server = "eosuser.cern.ch"
    elif path.startswith("/eos/cms/"):
        server = "eoscms.cern.ch"
    else:
        raise ValueError("Only mounted /eos/user/ and /eos/cms/ directories are supported")
    if endpoint not in (None, server, server + ":1094"):
        raise ValueError("EOS endpoint does not match the mounted path")
    return Path(path), "root://" + server


def infer_sample(input_dir, names):
    """Identify one supported production from input information, never output labels."""
    text = str(input_dir) + "\n" + "\n".join(names)
    years = set(re.findall(r"(?:^|[/_])((?:19|20)\d{2})(?=$|[/_\-])", text, re.M))
    years.update("20" + year for year in re.findall(r"Run3Summer(\d{2})", text))
    years.update("20" + year for year in re.findall(r"(?:RunII(?:Summer|Fall)\d{2}UL|UL20)(\d{2})", text))
    if len(years) != 1 or not years.issubset({"2018", "2022"}):
        raise ValueError("Cannot identify one supported year from inputs (2018 UL or 2022)")
    year = next(iter(years))
    if re.search(r"(?:2022EE|Run3Summer22EE)", text):
        raise ValueError("Only pre-EE 2022 is configured, not 2022EE")
    versions = set(re.findall(r"NanoAODv(\d+)", text))
    expected_version = "9" if year == "2018" else "12"
    if versions and versions != {expected_version}:
        raise ValueError(f"Only NanoAODv{expected_version} is configured for {year}")
    masses = set(re.findall(r"(?:^|[/_])M-?(\d+)(?=$|[/_.\-])", text, re.M))
    if len(masses) > 1:
        raise ValueError("Conflicting Higgs masses in input directory/selected filenames: " + ", ".join(sorted(masses)))
    if len(masses) != 1 or not masses.issubset({"120", "125", "130"}):
        raise ValueError("Cannot identify one supported Higgs mass (120, 125, 130) from inputs")
    kinds = set()
    if ("powhegMiNNLO" in text or "ggF_MiNNLO_NanoAOD" in text or
            re.search(r"(?:^|[/_])HJ(?=$|[/_])", text, re.M)):
        kinds.add("HJ")
    if ("powheg-pythia8" in text or "ggH_qme_central" in text or
            re.search(r"(?:^|[/_])ggH(?=$|[/_])", text, re.M)):
        kinds.add("ggH")
    if len(kinds) != 1:
        raise ValueError("Cannot identify one HJ MiNNLO or central ggH POWHEG sample; inputs are ambiguous or mixed")
    kind, mass = next(iter(kinds)), next(iter(masses))
    if year == "2018":
        if mass != "125":
            raise ValueError("2018 support is currently limited to HJ and central ggH M125")
        if not ("RunIISummer20UL18" in text or "UL2018" in text) or versions != {"9"}:
            raise ValueError("2018 inputs must explicitly identify UL18 and NanoAODv9")
        if kind == "HJ":
            private_hj_path = Path(input_dir).parts[-3:] == ("ggF_MiNNLO_NanoAOD", "2018", "M125")
            if not private_hj_path and "__PrvGrid" not in text:
                raise ValueError("2018 HJ inputs must identify the private-gridpack production")
            dataset = "GluGluHtoZG_ZtoLL_M-125_TuneCP5_13TeV_powhegMiNNLO-pythia8"
            return year, "HJ_M125", dataset, "__PrvGrid"
        dataset = "GluGluHToZG_ZToLL_M-125_TuneCP5_13TeV-powheg-pythia8"
        return year, "ggH_M125", dataset, ""
    generator = "powhegMiNNLO-pythia8" if kind == "HJ" else "powheg-pythia8"
    dataset = f"GluGluHtoZG_Zto2L_M-{mass}_TuneCP5_13p6TeV_{generator}"
    private = kind == "HJ" and ("__PrvGrid" in text or "2022-PrvGrid" in text or
              re.search(r"ggF_MiNNLO_NanoAOD/2022/M(?:120|125|130)(?:/|$)", str(input_dir)))
    return year, f"{kind}_M{mass}", dataset, "__PrvGrid" if private else ""


input_location, output_location, run_dir, helper, limit = sys.argv[1:]
ROOT.gROOT.SetBatch(True)
try:
    inputs, host = eos_location(input_location)
    output, output_host = eos_location(output_location)
except ValueError as error:
    raise SystemExit(str(error))
run = Path(run_dir)
resolved_input, resolved_output = inputs.resolve(), output.resolve()
if (resolved_input == resolved_output or resolved_input in resolved_output.parents or
        resolved_output in resolved_input.parents):
    raise SystemExit("Input and output directories must be separate and must not contain each other")
if not inputs.is_dir():
    raise SystemExit("Input directory is unavailable: " + str(inputs))
# Bounded maxdepth 2: top-level ROOT files and one subdirectory level.
depth = 2
# This walk is bounded to the requested maxdepth; never descend into deeper folders.
files = []
for directory, children, names in os.walk(inputs, onerror=lambda error: (_ for _ in ()).throw(error)):
    level = len(Path(directory).relative_to(inputs).parts)
    if level + 1 >= int(depth):
        children[:] = []
    files.extend(Path(directory) / name for name in names if name.endswith(".root"))
files.sort()
if not files:
    raise SystemExit("No NanoAOD ROOT files found")
if any(output.glob("*.root")):
    raise SystemExit("Output directory already contains ROOT files; archive/remove them or use a fresh output path: " + str(output))
sources = [host + "/" + str(path) for path in files]
if any(not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)) for path in files):
    raise SystemExit("Input paths contain whitespace or unsupported submit-file characters")
sources = sources[:int(limit)] if int(limit) else sources
try:
    year, sample, dataset, gridpack_tag = infer_sample(inputs, [url.rsplit("/", 1)[1] for url in sources])
except ValueError as error:
    raise SystemExit(str(error))
print(f"Identified {year} {sample}: {dataset}", flush=True)
print(f"Input: {inputs}; output: {output}", flush=True)
print(f"{sample}: found {len(files)} files (maxdepth {depth})", flush=True)
print(f"{sample}: selected {len(sources)} files for conversion and normalization", flush=True)
output.mkdir(parents=True, exist_ok=True)
run.parent.mkdir(parents=True, exist_ok=True)
try:
    run.mkdir()  # Atomic reservation: concurrent invocations cannot reuse a campaign.
except FileExistsError:
    raise SystemExit("Campaign directory already exists and is not overwritten: " + str(run))
(run / "logs").mkdir()

sumw, scales, events = 0.0, [0.0] * 9, 0
for index, url in enumerate(sources, 1):
    source = ROOT.TFile.Open(url, "READ")
    if not source or source.IsZombie():
        raise SystemExit("Cannot open NanoAOD: " + url)
    try:
        runs, tree = source.Get("Runs"), source.Get("Events")
        if not runs or runs.GetEntries() < 1 or not tree:
            raise SystemExit("Missing Runs/Events: " + url)
        for name in ("genEventSumw", "LHEScaleSumw"):
            if not runs.GetBranch(name):
                raise SystemExit("Missing " + name + ": " + url)
        events += int(tree.GetEntries())
        for entry in runs:
            value, variations = float(entry.genEventSumw), list(entry.LHEScaleSumw)
            if not math.isfinite(value) or len(variations) != 9:
                raise SystemExit("Invalid Runs normalization metadata: " + url)
            sumw += value
            for i, variation in enumerate(variations):
                variation = float(variation)
                if not math.isfinite(variation):
                    raise SystemExit("Nonfinite LHE scale sum: " + url)
                scales[i] += variation
    finally:
        source.Close()
    if index % 100 == 0 or index == len(sources):
        print(f"Normalization: {index}/{len(sources)} files", flush=True)
if any(not math.isfinite(value) or value == 0 for value in [sumw] + scales):
    raise SystemExit("Zero/nonfinite sample normalization")
weights = {"genEventSumw": sumw}
weights.update({f"LHEScaleSumw{i}": value for i, value in enumerate(scales)})
(run / "normalization.json").write_text(json.dumps({"year": year, "sample": sample, "dataset": dataset, "weights": weights}, indent=2) + "\n")
(run / "inputs.txt").write_text("\n".join(sources) + "\n")

rows = []
pico_label = f"{sample.split('_M', 1)[0]}_{year}_M-{sample.split('_M', 1)[1]}"
if year == "2018":
    nano_tag = "RunIISummer20UL18NanoAODv9__106X_upgrade2018_realistic_v16_L1v1"
    if sample == "ggH_M125":
        nano_tag += "-v1"
else:
    nano_tag = "Run3Summer22NanoAODv12__130X_mcRun3_2022_realistic_v5"
for url in sources:
    # A short ID is only for unique filenames, not a provenance/version check.
    file_id = hashlib.sha256(url.encode()).hexdigest()[:20]
    alias = f"{dataset}__{nano_tag}{gridpack_tag}__{file_id}.root"
    pico = f"pico_baseline_{pico_label}_{file_id}.root"
    rows.append(f"{url}\t{url.rsplit('/', 1)[1]}\t{alias}\t{pico}")
(run / "jobs.tsv").write_text("\n".join(rows) + "\n")
header = f"YEAR = {year}\nSAMPLE = {sample}\nHELPER_DIR = {helper}\nRUN_DIR = {run}\nOUTPUT_DESTINATION = {output_host}/{output}/\n"
template = (Path(helper) / "baseline.sub").read_text()
queue = f"\nqueue source_url, source_name, nano_name, pico_name from {run}/jobs.tsv\n"
(run / "baseline.sub").write_text(header + template + queue)
print(f"{sample}: {events:,} events, signed sumw={sumw:.12g}; prepared {len(rows)} jobs", flush=True)
PREPARE

case "$MODE" in
    submit) condor_submit "$RUN_DIR/baseline.sub" ;;
    dry-run) condor_submit -dry-run "$RUN_DIR/baseline.classad" "$RUN_DIR/baseline.sub" ;;
    prepare) echo "Prepared: $RUN_DIR/baseline.sub (not submitted)" ;;
esac
