#!/bin/bash
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "Usage: $0 JOB_NUMBER NUMBER_OF_EVENTS ENV_FILE" >&2
  echo "JOB_NUMBER starts at zero; output numbering starts at one. NTHREADS defaults to 2." >&2
  exit 2
fi
[[ "$1" =~ ^[0-9]+$ ]] || { echo "ERROR: invalid job index" >&2; exit 2; }
[[ "$2" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: invalid event count" >&2; exit 2; }
[[ -f "$3" ]] || { echo "ERROR: missing environment file: $3" >&2; exit 2; }
source "$3"
: "${HIGGS_MASS:?}" "${PRODUCER_SCRIPT:?}" "${GRIDPACK_FILENAME:?}" "${Fragment_filename:?}" "${BASE_TAG:?}"
: "${GEN_NAME:?}" "${SIM_NAME:?}" "${DIGI_NAME:?}" "${HLT_NAME:?}" "${AOD_NAME:?}" "${MINIAOD_NAME:?}" "${NANOAOD_NAME:?}"
if [[ "$HIGGS_MASS" != 125 || "$PRODUCER_SCRIPT" != ProduceHJ_M-125_TuneCP5_2018.sh \
    || "$Fragment_filename" != HJ_M-125_TuneCP5_2018_fragment.py \
    || "$GRIDPACK_FILENAME" != HJ_el8_amd64_gcc11_CMSSW_13_2_5_HJ_MiNNLO_Run2_M125_Private.tgz \
    || "$BASE_TAG" != *"_M-125_"* || "$BASE_TAG" != *"__RunIISummer20UL18__PrvGrid" ]]; then
  echo "ERROR: this 2018 M125 producer requires the matching Run2 environment, fragment, and gridpack" >&2
  exit 3
fi
NTHREADS=${NTHREADS:-2}
[[ "$NTHREADS" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: invalid NTHREADS" >&2; exit 2; }
(( $2 >= NTHREADS )) || { echo "ERROR: request at least NTHREADS events for concurrent LHE generation" >&2; exit 2; }
[[ -s "$GRIDPACK_FILENAME" && -r "$GRIDPACK_FILENAME" ]] || { echo "ERROR: missing, empty, or unreadable gridpack: $GRIDPACK_FILENAME" >&2; exit 3; }
export GRIDPACK_PATH="$(pwd -P)/$GRIDPACK_FILENAME"

# Reject a renamed Run3 gridpack: the card must actually describe M125 at 13 TeV.
tar -xOf "$GRIDPACK_PATH" powheg.input | awk '
  { sub(/[!#].*$/, ""); gsub(/[dD]/, "e", $2) }
  tolower($1) == "hmass" { mass = $2 + 0 }
  tolower($1) == "ebeam1" { beam1 = $2 + 0 }
  tolower($1) == "ebeam2" { beam2 = $2 + 0 }
  END {
    if (mass != 125 || beam1 != 6500 || beam2 != 6500) {
      print "ERROR: Run2 gridpack requires hmass=125 and ebeam1=ebeam2=6500" > "/dev/stderr"
      exit 3
    }
  }'

JOBNUM=$(($1 + 1))
NEVENTS=$2
TAG="${BASE_TAG}__job-${JOBNUM}"
WORKER_DIR="$(pwd -P)"
echo "GRIDPACK_PATH = $GRIDPACK_PATH"
sha256sum -- "$GRIDPACK_PATH"
echo "Running 2018 M125 job $JOBNUM with $NEVENTS events and $NTHREADS threads"

mkdir -p config job_scripts
[[ -e "$Fragment_filename" ]] && mv -- "$Fragment_filename" config/
[[ -f "config/$Fragment_filename" ]] || { echo "ERROR: missing fragment" >&2; exit 3; }
[[ -f run_gridpack_el8.sh ]] || { echo "ERROR: missing EL8 gridpack helper" >&2; exit 3; }

# Keep the literal DY-style sequence: cmsDriver.py followed directly by cmsRun.
cat <<EndOfTestFile > job_scripts/"$TAG"_cmd.sh
#!/bin/bash
set -euo pipefail

echo "--------------------------------LHE,GEN-----------------------------------------"
export SCRAM_ARCH=slc7_amd64_gcc700
[[ \$- == *u* ]] && U_WAS_ON=1 || U_WAS_ON=0; set +u; source /cvmfs/cms.cern.ch/cmsset_default.sh; ((U_WAS_ON)) && set -u
if [ -r CMSSW_10_6_28_patch1/src ]; then
  echo release CMSSW_10_6_28_patch1 already exists
else
  scram p CMSSW CMSSW_10_6_28_patch1
fi
cd CMSSW_10_6_28_patch1/src
eval \`scram runtime -sh\`
mkdir -p Configuration/GenProduction/python Configuration/GenProduction/data
cp ../../config/$Fragment_filename Configuration/GenProduction/python/
cp ../../run_gridpack_el8.sh Configuration/GenProduction/data/
chmod +x Configuration/GenProduction/data/run_gridpack_el8.sh
scram b -j $NTHREADS
cd ../..

Output_filename="${GEN_NAME}__job-${JOBNUM}.root"
cmsDriver.py Configuration/GenProduction/python/$Fragment_filename \
  --eventcontent RAWSIM,LHE \
  --customise Configuration/DataProcessing/Utils.addMonitoring \
  --datatier GEN,LHE \
  --conditions 106X_upgrade2018_realistic_v4 \
  --beamspot Realistic25ns13TeVEarly2018Collision \
  --step LHE,GEN \
  --geometry DB:Extended \
  --era Run2_2018 \
  --customise_commands "process.source.numberEventsInLuminosityBlock=cms.untracked.uint32(200); process.source.firstRun=cms.untracked.uint32(${JOBNUM}); from IOMC.RandomEngine.RandomServiceHelper import RandomNumberServiceHelper; RandomNumberServiceHelper(process.RandomNumberGeneratorService).populate()" \
  --python_filename "${TAG}__LHE__cfg.py" \
  --fileout "file:\$Output_filename" \
  --number $NEVENTS \
  --nThreads $NTHREADS \
  --no_exec --mc
cmsRun -j FrameworkJobReport.xml "${TAG}__LHE__cfg.py"

echo "-----------------------------------SIM------------------------------------------"
export SCRAM_ARCH=slc7_amd64_gcc700
[[ \$- == *u* ]] && U_WAS_ON=1 || U_WAS_ON=0; set +u; source /cvmfs/cms.cern.ch/cmsset_default.sh; ((U_WAS_ON)) && set -u
if [ -r CMSSW_10_6_17_patch1/src ]; then
  echo release CMSSW_10_6_17_patch1 already exists
else
  scram p CMSSW CMSSW_10_6_17_patch1
fi
cd CMSSW_10_6_17_patch1/src
eval \`scram runtime -sh\`
scram b -j $NTHREADS
cd ../..

Input_filename="${GEN_NAME}__job-${JOBNUM}.root"
Output_filename="${SIM_NAME}__job-${JOBNUM}.root"
cmsDriver.py \
  --eventcontent RAWSIM \
  --customise Configuration/DataProcessing/Utils.addMonitoring \
  --datatier GEN-SIM \
  --conditions 106X_upgrade2018_realistic_v11_L1v1 \
  --beamspot Realistic25ns13TeVEarly2018Collision \
  --step SIM \
  --geometry DB:Extended \
  --era Run2_2018 \
  --customise_commands "from IOMC.RandomEngine.RandomServiceHelper import RandomNumberServiceHelper; RandomNumberServiceHelper(process.RandomNumberGeneratorService).populate()" \
  --python_filename "${TAG}__SIM__cfg.py" \
  --fileout "file:\$Output_filename" \
  --filein "file:\$Input_filename" \
  --number -1 \
  --nThreads $NTHREADS \
  --runUnscheduled --no_exec --mc
cmsRun -j FrameworkJobReport.xml "${TAG}__SIM__cfg.py"
rm -f -- "\$Input_filename" "${GEN_NAME}__job-${JOBNUM}_inLHE.root"

echo "--------------------------------DIGIPREMIX--------------------------------------"
Input_filename="${SIM_NAME}__job-${JOBNUM}.root"
Output_filename="${DIGI_NAME}__job-${JOBNUM}.root"
cmsDriver.py \
  --eventcontent PREMIXRAW \
  --customise Configuration/DataProcessing/Utils.addMonitoring \
  --datatier GEN-SIM-DIGI \
  --conditions 106X_upgrade2018_realistic_v11_L1v1 \
  --step DIGI,DATAMIX,L1,DIGI2RAW \
  --procModifiers premix_stage2 \
  --geometry DB:Extended \
  --datamix PreMix \
  --era Run2_2018 \
  --customise_commands "from IOMC.RandomEngine.RandomServiceHelper import RandomNumberServiceHelper; RandomNumberServiceHelper(process.RandomNumberGeneratorService).populate()" \
  --python_filename "${TAG}__DIGIPREMIX__cfg.py" \
  --fileout "file:\$Output_filename" \
  --filein "file:\$Input_filename" \
  --number -1 \
  --nThreads $NTHREADS \
  --pileup_input "dbs:/Neutrino_E-10_gun/RunIISummer20ULPrePremix-UL18_106X_upgrade2018_realistic_v11_L1v1-v2/PREMIX" \
  --runUnscheduled --no_exec --mc
cmsRun -j FrameworkJobReport.xml "${TAG}__DIGIPREMIX__cfg.py"
rm -f -- "\$Input_filename"

echo "------------------------------------HLT-----------------------------------------"
export SCRAM_ARCH=slc7_amd64_gcc700
[[ \$- == *u* ]] && U_WAS_ON=1 || U_WAS_ON=0; set +u; source /cvmfs/cms.cern.ch/cmsset_default.sh; ((U_WAS_ON)) && set -u
if [ -r CMSSW_10_2_16_UL/src ]; then
  echo release CMSSW_10_2_16_UL already exists
else
  scram p CMSSW CMSSW_10_2_16_UL
fi
cd CMSSW_10_2_16_UL/src
eval \`scram runtime -sh\`
scram b -j $NTHREADS
cd ../..

Input_filename="${DIGI_NAME}__job-${JOBNUM}.root"
Output_filename="${HLT_NAME}__job-${JOBNUM}.root"
cmsDriver.py \
  --eventcontent RAWSIM \
  --customise Configuration/DataProcessing/Utils.addMonitoring \
  --datatier GEN-SIM-RAW \
  --conditions 102X_upgrade2018_realistic_v15 \
  --customise_commands "process.source.bypassVersionCheck = cms.untracked.bool(True)" \
  --step HLT:2018v32 \
  --geometry DB:Extended \
  --era Run2_2018 \
  --python_filename "${TAG}__HLT__cfg.py" \
  --fileout "file:\$Output_filename" \
  --filein "file:\$Input_filename" \
  --number -1 \
  --nThreads $NTHREADS \
  --no_exec --mc
cmsRun -j FrameworkJobReport.xml "${TAG}__HLT__cfg.py"
rm -f -- "\$Input_filename"

echo "-----------------------------------RECO-----------------------------------------"
export SCRAM_ARCH=slc7_amd64_gcc700
[[ \$- == *u* ]] && U_WAS_ON=1 || U_WAS_ON=0; set +u; source /cvmfs/cms.cern.ch/cmsset_default.sh; ((U_WAS_ON)) && set -u
cd CMSSW_10_6_17_patch1/src
eval \`scram runtime -sh\`
cd ../..

Input_filename="${HLT_NAME}__job-${JOBNUM}.root"
Output_filename="${AOD_NAME}__job-${JOBNUM}.root"
cmsDriver.py \
  --eventcontent AODSIM \
  --customise Configuration/DataProcessing/Utils.addMonitoring \
  --datatier AODSIM \
  --conditions 106X_upgrade2018_realistic_v11_L1v1 \
  --step RAW2DIGI,L1Reco,RECO,RECOSIM,EI \
  --geometry DB:Extended \
  --era Run2_2018 \
  --python_filename "${TAG}__AOD__cfg.py" \
  --fileout "file:\$Output_filename" \
  --filein "file:\$Input_filename" \
  --number -1 \
  --nThreads $NTHREADS \
  --runUnscheduled --no_exec --mc
cmsRun -j FrameworkJobReport.xml "${TAG}__AOD__cfg.py"
rm -f -- "\$Input_filename"

echo "--------------------------------MiniAODv2---------------------------------------"
export SCRAM_ARCH=slc7_amd64_gcc700
[[ \$- == *u* ]] && U_WAS_ON=1 || U_WAS_ON=0; set +u; source /cvmfs/cms.cern.ch/cmsset_default.sh; ((U_WAS_ON)) && set -u
if [ -r CMSSW_10_6_20/src ]; then
  echo release CMSSW_10_6_20 already exists
else
  scram p CMSSW CMSSW_10_6_20
fi
cd CMSSW_10_6_20/src
eval \`scram runtime -sh\`
scram b -j $NTHREADS
cd ../..

Input_filename="${AOD_NAME}__job-${JOBNUM}.root"
Output_filename="${MINIAOD_NAME}__job-${JOBNUM}.root"
cmsDriver.py \
  --era Run2_2018 \
  --customise Configuration/DataProcessing/Utils.addMonitoring \
  --procModifiers run2_miniAOD_UL \
  --step PAT \
  --geometry DB:Extended \
  --conditions 106X_upgrade2018_realistic_v16_L1v1 \
  --datatier MINIAODSIM \
  --eventcontent MINIAODSIM \
  --python_filename "${TAG}__MiniAODv2__cfg.py" \
  --fileout "file:\$Output_filename" \
  --filein "file:\$Input_filename" \
  --number -1 \
  --nThreads $NTHREADS \
  --runUnscheduled --no_exec --mc
cmsRun -j FrameworkJobReport.xml "${TAG}__MiniAODv2__cfg.py"
rm -f -- "\$Input_filename"

echo "--------------------------------NanoAODv9---------------------------------------"
export SCRAM_ARCH=slc7_amd64_gcc700
[[ \$- == *u* ]] && U_WAS_ON=1 || U_WAS_ON=0; set +u; source /cvmfs/cms.cern.ch/cmsset_default.sh; ((U_WAS_ON)) && set -u
if [ -r CMSSW_10_6_26/src ]; then
  echo release CMSSW_10_6_26 already exists
else
  scram p CMSSW CMSSW_10_6_26
fi
cd CMSSW_10_6_26/src
eval \`scram runtime -sh\`
scram b -j $NTHREADS
cd ../..

Input_filename="${MINIAOD_NAME}__job-${JOBNUM}.root"
Output_filename="${NANOAOD_NAME}__job-${JOBNUM}.root"
cmsDriver.py \
  --eventcontent NANOAODSIM \
  --customise Configuration/DataProcessing/Utils.addMonitoring \
  --datatier NANOAODSIM \
  --conditions 106X_upgrade2018_realistic_v16_L1v1 \
  --step NANO \
  --era Run2_2018,run2_nanoAOD_106Xv2 \
  --python_filename "${TAG}__NanoAODv9__cfg.py" \
  --fileout "file:\$Output_filename" \
  --filein "file:\$Input_filename" \
  --number -1 \
  --nThreads $NTHREADS \
  --no_exec --mc
cmsRun -j FrameworkJobReport.xml "${TAG}__NanoAODv9__cfg.py"

[[ -s "\$Output_filename" ]] || { echo "ERROR: missing final NanoAOD" >&2; exit 20; }
root -l -b -q -e "TFile f(\"\$Output_filename\"); if(f.IsZombie()){gSystem->Exit(21);} auto t=(TTree*)f.Get(\"Events\"); if(t == nullptr || t->GetEntries()==0){gSystem->Exit(21);} std::cout << \"Events = \" << t->GetEntries() << std::endl; gSystem->Exit(0);"
rm -f -- "\$Input_filename"
rm -f -- "${TAG}__LHE__cfg.py" "${TAG}__SIM__cfg.py" "${TAG}__DIGIPREMIX__cfg.py" \
  "${TAG}__HLT__cfg.py" "${TAG}__AOD__cfg.py" "${TAG}__MiniAODv2__cfg.py" "${TAG}__NanoAODv9__cfg.py"
echo "Production completed: \$Output_filename"
EndOfTestFile

echo "Made ${TAG}_cmd.sh"
chmod +x "job_scripts/${TAG}_cmd.sh"

# Condor selects EL7. Local runs from a newer OS enter the same CMS environment.
OS_MAJOR="$(. /etc/os-release; printf '%s' "${VERSION_ID%%.*}")"
if [[ "$OS_MAJOR" == 7 ]]; then
  "./job_scripts/${TAG}_cmd.sh"
else
  EL7_HELPER="$(command -v cmssw-el7 || true)"
  EL7_HELPER="${EL7_HELPER:-/cvmfs/cms.cern.ch/common/cmssw-el7}"
  [[ -x "$EL7_HELPER" ]] || { echo "ERROR: CMS cmssw-el7 container helper is required" >&2; exit 4; }
  unset UNPACKED_IMAGE
  "$EL7_HELPER" --bind "${WORKER_DIR}:${WORKER_DIR}" --pwd "$WORKER_DIR" -- \
    /bin/bash "${WORKER_DIR}/job_scripts/${TAG}_cmd.sh"
fi
