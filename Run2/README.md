# 2018 UL M125 private HJ MiNNLO production

Run from this directory. The producer follows the existing DY-style structure:
a generated per-job shell script runs sequential `cmsDriver.py` and `cmsRun`
commands, with a separate CMSSW environment for each required release.

## Files and gridpack

```text
Run2/
  ProduceHJ_M-125_TuneCP5_2018.sh
  run_gridpack_el8.sh
  condor_convert_wrapper.sh
  HJ_el8_amd64_gcc11_CMSSW_13_2_5_HJ_MiNNLO_Run2_M125_Private.tgz
  config/
    HJ_M-125_TuneCP5_2018_FullSim.env
    HJ_M-125_TuneCP5_2018_fragment.py
    HJ_M-125_TuneCP5_2018_condor.sub
  tests/check_private_gridpack.py
```

Copy the actual Run2 gridpack into this directory. It must contain executable
`pwhg_main` and `runcmsgrid.sh`, and `powheg.input` with `hmass=125` and both
beam energies set to 6500 GeV. Renaming a 13.6 TeV gridpack is insufficient:
the producer checks those card values before starting CMSSW. The supplied
archive is never rewritten; its approved generation settings, including any
`fakevirt` setting, are preserved. The producer logs the archive SHA-256.

The fragment uses HJ MiNNLO shower matching (`SpaceShower:pTmaxMatch=1` and
`TimeShower:pTmaxMatch=1`), the Run2 CP5 import, PS weights, 13 TeV, H -> Z gamma,
and Z -> ee/mumu/tautau with `mZ > 50 GeV`. There are no analysis selections.

## Central production settings

These settings were transcribed from the seven supplied McM setup PDFs.
All seven cmsRun stages use `SCRAM_ARCH=slc7_amd64_gcc700` in an EL7 container.

| Stage | CMSSW | Global tag | Step |
| --- | --- | --- | --- |
| LHE/GEN | CMSSW_10_6_28_patch1 | 106X_upgrade2018_realistic_v4 | LHE,GEN |
| SIM | CMSSW_10_6_17_patch1 | 106X_upgrade2018_realistic_v11_L1v1 | SIM |
| DIGIPremix | CMSSW_10_6_17_patch1 | 106X_upgrade2018_realistic_v11_L1v1 | DIGI,DATAMIX,L1,DIGI2RAW |
| HLT | CMSSW_10_2_16_UL | 102X_upgrade2018_realistic_v15 | HLT:2018v32 |
| RECO | CMSSW_10_6_17_patch1 | 106X_upgrade2018_realistic_v11_L1v1 | RAW2DIGI,L1Reco,RECO,RECOSIM,EI |
| MiniAODv2 | CMSSW_10_6_20 | 106X_upgrade2018_realistic_v16_L1v1 | PAT |
| NanoAODv9 | CMSSW_10_6_26 | 106X_upgrade2018_realistic_v16_L1v1 | NANO |

The chain preserves `Run2_2018`, `DB:Extended`, the
`Realistic25ns13TeVEarly2018Collision` beamspot in GEN and SIM,
`premix_stage2`, `run2_miniAOD_UL`, and the NanoAOD era
`Run2_2018,run2_nanoAOD_106Xv2`. HLT explicitly sets
`process.source.bypassVersionCheck=True` when reading the newer DIGI file.
The premix input is:

```text
/Neutrino_E-10_gun/RunIISummer20ULPrePremix-UL18_106X_upgrade2018_realistic_v11_L1v1-v2/PREMIX
```

The PDFs' validation event counts, McM working directories, proxy creation,
and central fragment download are replaced by private-job inputs. The
MiniAOD/NanoAOD PDFs point to M120 validation datasets despite being saved in
the M125 directory. This workflow instead reads its own preceding M125 output
at every step. The requested event count is set in LHE/GEN; downstream stages
process all input events with `--number -1` and do not inherit validation
`--number_out` targets. NanoAOD uses `NANOAODSIM` event content and datatier,
preserving the earlier private-production choice; the PDF uses `NANOEDMAODSIM`
event content. Outputs have no timestamps.

Source request IDs, available through the McM `get_setup` endpoint:

- `HIG-RunIISummer20UL18wmLHEGEN-02939`
- `HIG-RunIISummer20UL18SIM-03289`
- `HIG-RunIISummer20UL18DIGIPremix-03270`
- `HIG-RunIISummer20UL18HLT-03289`
- `HIG-RunIISummer20UL18RECO-03289`
- `HIG-RunIISummer20UL18MiniAODv2-03289`
- `HIG-RunIISummer20UL18NanoAODv9-03460`

## EL8 gridpack inside the EL7 simulation chain

The gridpack's build/runtime (`el8_amd64_gcc11`, CMSSW_13_2_5) differs from
the 2018 simulation releases. `ExternalLHEProducer` calls the copied
`run_gridpack_el8.sh` helper instead of running the EL8 binary directly in EL7.
The helper uses the official CMS `cmssw-el8` container launcher, clears the
inherited CMSSW environment, and runs the standard CMS generic gridpack runner
in the EL8 runtime. Only the LHE file crosses back into the 2018 GEN stage;
the central cmsRun releases above stay unchanged. Concurrent LHE threads keep
separate working directories, using the archive's absolute worker-local path.

The worker must have CVMFS, Apptainer/Singularity, and the CMS `cmssw-el8`
helper, with permission to launch the EL8 container from the outer EL7 job.
The Condor configuration selects EL7. For a local run on a newer OS, the
producer enters `cmssw-el7` automatically. CMS source references:

- [CMS container usage](https://cms-sw.github.io/singularity.html)
- [CMS OS-environment launcher](https://github.com/cms-sw/cmssw-osenv/blob/master/cmssw-env)
- [CMSSW generic gridpack runner](https://github.com/cms-sw/cmssw/blob/CMSSW_10_6_28_patch1/GeneratorInterface/LHEInterface/data/run_generic_tarball_cvmfs.sh)

## Pilot and stageout on lxplus

Default: **10 requested events, one job, two threads**, 5000 MB memory,
8000000 KB disk, `tomorrow` job flavour. The naming file selects the producer,
gridpack, fragment and all seven output names. Job indices start at zero and
filenames/run numbers at one. An offset is added before that conversion.
The wrappers inherit the submitted X.509 proxy.

The final NanoAOD is transferred from worker scratch directly to:

```text
/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2018/M125/
```

The filename includes the Condor cluster ID and job number. Only this final
ROOT file is declared for transfer. Failed jobs are held on their exit code;
successful jobs must produce a nonempty Events tree before input cleanup.
There is one local Condor event log per cluster, with per-process stdout and
stderr paths. CERN transforms may put stdout/stderr on EOS; query `Out`/`Err`
from the job ad to find their actual locations.

After copying and checking the gridpack, on lxplus:

```bash
cd ~/HJ_gen_script/Run2
mkdir -p logs/M125
export X509_USER_PROXY="$HOME/tmp/x509up"
voms-proxy-info --file "$X509_USER_PROXY" --timeleft
condor_submit -dry-run /tmp/HJ_M125_2018.classad config/HJ_M-125_TuneCP5_2018_condor.sub
condor_submit config/HJ_M-125_TuneCP5_2018_condor.sub
```

Renew a missing/expired proxy in the shared AFS path before submission, as
for the 2022 jobs. Increase production counts only after the pilot finishes
with exit code zero and its NanoAOD event count is checked.

For a local pilot inside a fresh worker directory containing the inputs:

```bash
NTHREADS=2 bash ProduceHJ_M-125_TuneCP5_2018.sh 0 10 config/HJ_M-125_TuneCP5_2018_FullSim.env
```

## Checks

```bash
python3 tests/check_private_gridpack.py
python3 tests/check_private_gridpack.py --check-gridpacks
```

The first command checks syntax, the seven central configurations, generated
job arguments and file flow, failure propagation, fragment and container
dispatch, and mocked Condor output handling. It permits the as-yet absent
gridpack. The second additionally requires and inspects the real archive.
Neither command executes the gridpack, CMSSW, containers or a batch submission.
A real pilot is needed to validate CVMFS/container access, external premix
reads, the supplied gridpack and final EOS stageout.
