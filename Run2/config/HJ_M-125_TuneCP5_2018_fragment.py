import os

import FWCore.ParameterSet.Config as cms


_gridpack_path = os.environ.get("GRIDPACK_PATH", "")
if not os.path.isabs(_gridpack_path):
    raise RuntimeError("GRIDPACK_PATH must be absolute; run the production script to set it.")
if os.path.basename(_gridpack_path) != "HJ_el8_amd64_gcc11_CMSSW_13_2_5_HJ_MiNNLO_Run2_M125_Private.tgz":
    raise RuntimeError("The 2018 fragment requires the Run2 M125 private gridpack.")
if not os.path.isfile(_gridpack_path) or not os.access(_gridpack_path, os.R_OK):
    raise RuntimeError("Custom gridpack is missing or unreadable: " + _gridpack_path)


externalLHEProducer = cms.EDProducer(
    "ExternalLHEProducer",
    args=cms.vstring(_gridpack_path),
    nEvents=cms.untracked.uint32(5000),
    numberOfParameters=cms.uint32(1),
    outputFile=cms.string("cmsgrid_final.lhe"),
    generateConcurrently=cms.untracked.bool(True),
    # The 2018 cmsRun uses EL7; the gridpack requires its own EL8 runtime.
    scriptName=cms.FileInPath("Configuration/GenProduction/data/run_gridpack_el8.sh"),
)


from Configuration.Generator.Pythia8CommonSettings_cfi import *
from Configuration.Generator.MCTunes2017.PythiaCP5Settings_cfi import *
from Configuration.Generator.PSweightsPythia.PythiaPSweightsSettings_cfi import *


generator = cms.EDFilter(
    "Pythia8ConcurrentHadronizerFilter",
    maxEventsToPrint=cms.untracked.int32(1),
    pythiaPylistVerbosity=cms.untracked.int32(1),
    filterEfficiency=cms.untracked.double(1.0),
    pythiaHepMCVerbosity=cms.untracked.bool(False),
    comEnergy=cms.double(13000.0),
    PythiaParameters=cms.PSet(
        pythia8CommonSettingsBlock,
        pythia8CP5SettingsBlock,
        pythia8PSweightsSettingsBlock,
        processParameters=cms.vstring(
            "SpaceShower:pTmaxMatch = 1",
            "TimeShower:pTmaxMatch = 1",
            "25:m0 = 125.0",
            "25:onMode = off",
            "25:onIfMatch = 23 22",
            "23:mMin = 50.0",
            "23:onMode = off",
            "23:onIfAny = 11 13 15",
        ),
        parameterSets=cms.vstring(
            "pythia8CommonSettings",
            "pythia8CP5Settings",
            "pythia8PSweightsSettings",
            "processParameters",
        ),
    ),
)


ProductionFilterSequence = cms.Sequence(generator)
