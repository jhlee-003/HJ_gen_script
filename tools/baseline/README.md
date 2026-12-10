# NanoAOD to baseline pico on lxplus

The workflow runs the existing nano2pico converter, keeps events passing the
same baseline as before, and transfers one final pico per NanoAOD to EOS.
There is no truth matching, merging, category/BDT selection, or branch slimming.

## Directory-based command

Run from `~/HJ_gen_script/tools/baseline`:

```bash
bash submit_baseline.sh INPUT_DIR OUTPUT_DIR [CAMPAIGN] [FILE_LIMIT] [--dry-run|--submit]
```

Only the input NanoAOD directory and output pico directory are required.
Year and sample selectors are no longer command arguments. Supported inputs
are 2022 HJ MiNNLO/central ggH POWHEG at M120/M125/M130 (NanoAODv12), and
2018 UL HJ MiNNLO and central ggH POWHEG at M125 (NanoAODv9).

- `INPUT_DIR`: the existing NanoAOD directory, not an individual ROOT file.
- `OUTPUT_DIR`: the chosen destination for the final baseline picos.
- `CAMPAIGN`: optional unique label for submission files and logs. It defaults
  to the output directory basename, for example `HJ_2022_M-130_pico`.
- `FILE_LIMIT`: optional positive number of files, not events. It selects the
  first N sorted inputs; omitting it selects all discovered files.
- No mode flag: prepare files and normalization only.
- `--dry-run`: prepare and check Condor submission syntax; no jobs execute.
- `--submit`: prepare and submit the actual jobs.

Input/output locations may be mounted absolute `/eos/user/...` or
`/eos/cms/...` paths, or their matching `root://eosuser.cern.ch/...` and
`root://eoscms.cern.ch/...` URLs. URLs still require the corresponding EOS
mount for discovery and output checks. Arbitrary redirectors, credentials,
query strings, spaces and submit-file delimiters are not accepted.

The source and destination must be separate directories, neither containing
the other. Existing campaign folders and ROOT files in the output directory
are never overwritten. Use a fresh campaign label and an empty output path;
do not delete an existing production just to rerun these examples.

## Identify the sample safely

The script infers year, Higgs mass and HJ-versus-central sample type from
the input directory and selected NanoAOD basenames, never from the output name.
The inferred dataset is printed before normalization and recorded in
`normalization.json`; verify it before submitting.

Recognized input conventions include:

| Input example | Inferred sample |
| --- | --- |
| `/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M120` | HJ MiNNLO, 2022, M120 |
| `/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M125` | HJ MiNNLO, 2022, M125 |
| `/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M130` | HJ MiNNLO, 2022, M130 |
| `/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2018/M125` with UL18 NanoAODv9 filenames | HJ MiNNLO, 2018 UL, M125 |
| `/eos/user/j/junhyuk/ggH_qme_central/2022_M120` | Central POWHEG, 2022, M120 |
| `/eos/user/j/junhyuk/ggH_qme_central/2022_M130` | Central POWHEG, 2022, M130 |
| CMS EOS dataset path containing `Run3Summer22NanoAODv12/GluGluHtoZG_Zto2L_M-125_..._powheg-pythia8` | Central POWHEG, 2022, M125 |
| CMS EOS dataset path containing `RunIISummer20UL18NanoAODv9/GluGluHToZG_ZToLL_M-125_TuneCP5_13TeV-powheg-pythia8` | Central POWHEG, 2018 UL, M125 |

An input can be elsewhere if its path or original filenames identify the
same supported production. UUID filenames are supported when their input
directory identifies year, mass and generator. Ambiguous inputs, unsupported
years/masses and conflicting mass/generator labels are rejected instead of
being silently renamed. Naming checks are not a substitute for validating
the true production provenance of the files.

The 2018 route also requires explicit UL18 and NanoAODv9 markers; a directory
named only `2018_M125` cannot distinguish UL from pre-UL inputs. The central alias
preserves `GluGluHToZG_ZToLL_M-125_TuneCP5_13TeV-powheg-pythia8` and
the HJ alias uses `GluGluHtoZG_ZtoLL_M-125_TuneCP5_13TeV_powhegMiNNLO-pythia8`.
Both aliases include `RunIISummer20UL18NanoAODv9`; the worker's input path is
`NanoAODv9/nano/2018/mc`.

Discovery is bounded to **maxdepth 2** for every input: top-level ROOT files
and one subdirectory level, not deeper folders. This replaces the former
HJ-only maxdepth-1 rule. Point at a single mass directory, not the parent
`2022` directory containing M120/M125/M130. There is no cluster-number filter
or automatic skipping of existing outputs. Old `HJ`/`both` multi-sample
selectors are removed: use separate invocations and output directories.

## Example: HJ M130

With a valid proxy and an empty destination:

```bash
cd ~/HJ_gen_script/tools/baseline
export X509_USER_PROXY="$HOME/tmp/x509up"
unset XrdSecPROTOCOL

bash submit_baseline.sh \
  /eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M130 \
  /eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/pico/HJ_2022_M-130_pico \
  --dry-run
```

The default campaign is `HJ_2022_M-130_pico`. After the dry-run succeeds:

```bash
condor_submit runs/HJ_2022_M-130_pico/baseline.sub
```

The new run layout is `runs/CAMPAIGN/`, without an extra sample subdirectory.
Old prepared campaigns keep their previous layout; do not mix their submit
files or normalization JSONs with a new campaign.

For a limited central M120 sample with an explicit campaign label:

```bash
bash submit_baseline.sh \
  /eos/user/j/junhyuk/ggH_qme_central/2022_M120 \
  /eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/pico/ggH_2022_M-120_pico \
  ggh_m120_check 100 --dry-run

condor_submit runs/ggh_m120_check/baseline.sub
```

Do not run `--submit` on the same campaign after a dry-run: submit the
already-prepared `baseline.sub` as above. To prepare and submit in one step,
use `--submit` instead of `--dry-run` on the first invocation. A dry-run checks
submission syntax, not CMSSW, EOS access from workers or physics validity.

## Example: central ggH 2018 UL M125

After updating the repository, export the usual proxy and run:

```bash
cd ~/HJ_gen_script/tools/baseline
export X509_USER_PROXY="$HOME/tmp/x509up"
unset XrdSecPROTOCOL

bash submit_baseline.sh \
  /eos/cms/store/mc/RunIISummer20UL18NanoAODv9/GluGluHToZG_ZToLL_M-125_TuneCP5_13TeV-powheg-pythia8/NANOAODSIM/106X_upgrade2018_realistic_v16_L1v1-v1 \
  /eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/pico/ggH_2018_M-125_pico \
  --dry-run

# Only after successful preparation and dry-run:
condor_submit runs/ggH_2018_M-125_pico/baseline.sub
```

With no file limit, this normalizes and processes all ROOT files within
maxdepth 2 of the supplied dataset directory. The output directory must not
already contain ROOT files. The inferred sample/batch label is `ggH_M125` /
`baseline_ggH_M125_2018`, and output names start with
`pico_baseline_ggH_2018_M-125_`. 2018 and 2022 normalization are never combined.
The existing signed-weight and nine-scale-entry metadata checks still apply;
if preparation rejects this real dataset's metadata, inspect it rather than
inventing missing scale weights. A real CERN conversion is not covered by
the local offline fixtures.

## Conversion, baseline and normalization

Preparation reads `Runs` metadata from exactly the selected inputs and
calculates their common signed `genEventSumw` and nine `LHEScaleSumw` sums.
All generated events in those files contribute BEFORE baseline cuts.
Unselected files are not opened for normalization. Missing, nonfinite, zero
or non-nine metadata stops preparation. Independently normalized subsets
must not simply be appended as one yield sample.

Each Condor job stages one NanoAOD and the common normalization JSON into
worker scratch. A parser-compatible, mass-specific POWHEG or MiNNLO filename
is used locally; the source file is not renamed. The worker calls the
existing `run/process_nano.exe` with `--nent -1` and `--norm`, then keeps:

```text
use_event && (zg_cutBitMap==3582 || zg_cutBitMap==3583 ||
              zg_cutBitMap==3070 || zg_cutBitMap==3071)
```

Both states of the blinding bit are accepted for MC. All pico branches and
stored weights, including nano2pico's `w_nnlo`, are retained unchanged.
This revision changes submission arguments and sample identification, not
the converter, baseline cuts, corrections or cross-section prescriptions.

Picos are named `pico_baseline_HJ_2022_M-130_<id>.root`, for example, or
`pico_baseline_ggH_2022_M-120_<id>.root`. The ID comes from the source URL.
The generated submit header supplies the inferred year/sample, and the
batch name remains mass-specific (for example `baseline_HJ_M130_2022`).

Only final picos are transferred to the chosen EOS directory. NanoAODs and
raw picos are temporary worker-scratch files. stdout/stderr and Condor
event logs are stored under `runs/CAMPAIGN/logs/`, not streamed.

## Runtime and proxy

The setup still uses your existing
`/afs/cern.ch/user/j/junhyuk/nano2pico_sequoia_v1` checkout and
`CMSSW_15_0_17` / `el9_amd64_gcc12`. Build once if needed:

```bash
cd ~/HJ_gen_script/tools/baseline
source setup_runtime.sh
cd "$NANO2PICO_DIR"
scons -j2
```

Workers execute from that shared checkout to find relative correction data;
software is not packaged or rebuilt per job. Keep the checkout and baseline
helpers unchanged while jobs are queued/running. Intermediate processing
is local, but workers still access shared AFS scripts/software.

Use a persistent AFS proxy, not a login node's `/tmp`:

```bash
mkdir -p "$HOME/tmp"
chmod 700 "$HOME/tmp"
export X509_USER_PROXY="$HOME/tmp/x509up"
voms-proxy-init --voms cms --valid 168:00 --out "$X509_USER_PROXY"
```

Export the path in every submitting shell and renew before expiry.
Preparation requires at least 30 minutes remaining; production needs enough
lifetime for queueing and execution. Do not force `XrdSecPROTOCOL=gsi`.

## Files and offline checks

| File | Role |
| --- | --- |
| `submit_baseline.sh` | Directory interface, metadata inference, normalization, manifests and submission. |
| `baseline.sub` | Condor resource/transfer settings and mass-specific batch label. |
| `run_baseline.sh` | Existing per-file conversion and baseline selection, unchanged. |
| `setup_runtime.sh` | Existing CMSSW/nano2pico setup, unchanged. |

```bash
python3 tools/baseline/tests/test_baseline.py
```

Tests use temporary fixtures, not CERN services. ROOT-dependent checks skip
when PyROOT is unavailable. A real pilot and weight/physics checks are still
required for a new production.
