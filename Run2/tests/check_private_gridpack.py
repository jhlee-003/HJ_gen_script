#!/usr/bin/env python3
"""Check the 2018 configuration and mocked job flow without executing CMS tools.

Run from the repository root: python3 Run2/tests/check_private_gridpack.py
Add --check-gridpacks after copying the actual Run2 gridpack into Run2/.
"""

import ast
import io
import json
import os
import re
import shlex
import shutil
import string
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


CAMPAIGN = Path(__file__).resolve().parents[1]
PRODUCER = "ProduceHJ_M-125_TuneCP5_2018.sh"
ENV_FILE = "HJ_M-125_TuneCP5_2018_FullSim.env"
FRAGMENT = "HJ_M-125_TuneCP5_2018_fragment.py"
GRIDPACK = "HJ_el8_amd64_gcc11_CMSSW_13_2_5_HJ_MiNNLO_Run2_M125_Private.tgz"
REQUIRE_GRIDPACK = "--check-gridpacks" in sys.argv
if REQUIRE_GRIDPACK:
    sys.argv.remove("--check-gridpacks")


def assignments(path, expand=False):
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"')
        values[key.strip()] = string.Template(value).substitute(values) if expand else value
    return values


def fixture_archive(path, beam=6500, mass=125):
    with tarfile.open(path, "w:gz") as archive:
        for name, payload in {
            "powheg.input": "hmass {}\nebeam1 {}\nebeam2 {}\nfakevirt 1\n".format(mass, beam, beam),
            "runcmsgrid.sh": "fixture only - must never be executed\n",
            "pwhg_main": "fixture only - must never be executed\n",
        }.items():
            data = payload.encode()
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(data), 0o755
            archive.addfile(member, io.BytesIO(data))


def worker_fixture(worker):
    shutil.copy2(CAMPAIGN / "config" / ENV_FILE, worker / ENV_FILE)
    shutil.copy2(CAMPAIGN / "config" / FRAGMENT, worker / FRAGMENT)
    shutil.copy2(CAMPAIGN / "run_gridpack_el8.sh", worker / "run_gridpack_el8.sh")
    fixture_archive(worker / GRIDPACK)
    return assignments(worker / ENV_FILE, True)


def run_generation(worker, index="52", events="10", threads="3"):
    # Stop before the generated script is chmodded/executed: no CVMFS calls.
    source = (CAMPAIGN / PRODUCER).read_text().split('\necho "Made ${TAG}_cmd.sh"', 1)[0]
    environment = dict(os.environ, NTHREADS=threads, GRIDPACK_PATH="/stale/path")
    environment.pop("BASH_ENV", None)
    return subprocess.run(["bash", "-c", source, PRODUCER, index, events, ENV_FILE],
                          cwd=worker, env=environment, text=True, capture_output=True)


class Run2Checks(unittest.TestCase):
    def test_central_seven_stage_configuration(self):
        source = (CAMPAIGN / PRODUCER).read_text()
        expected = [
            ("LHE,GEN", "106X_upgrade2018_realistic_v4", "RAWSIM,LHE", "GEN,LHE"),
            ("SIM", "106X_upgrade2018_realistic_v11_L1v1", "RAWSIM", "GEN-SIM"),
            ("DIGI,DATAMIX,L1,DIGI2RAW", "106X_upgrade2018_realistic_v11_L1v1", "PREMIXRAW", "GEN-SIM-DIGI"),
            ("HLT:2018v32", "102X_upgrade2018_realistic_v15", "RAWSIM", "GEN-SIM-RAW"),
            ("RAW2DIGI,L1Reco,RECO,RECOSIM,EI", "106X_upgrade2018_realistic_v11_L1v1", "AODSIM", "AODSIM"),
            ("PAT", "106X_upgrade2018_realistic_v16_L1v1", "MINIAODSIM", "MINIAODSIM"),
            ("NANO", "106X_upgrade2018_realistic_v16_L1v1", "NANOAODSIM", "NANOAODSIM"),
        ]
        commands = re.findall(r"^cmsDriver\.py[\s\S]*?(?=^cmsRun )", source, re.M)
        self.assertEqual(len(commands), 7)
        for index, (command, row) in enumerate(zip(commands, expected)):
            tokens = shlex.split(command.replace("\\\n", " "))
            for option, value in zip(("--step", "--conditions", "--eventcontent", "--datatier"), row):
                self.assertEqual(tokens[tokens.index(option) + 1], value)
            self.assertEqual(tokens[tokens.index("--number") + 1], "$NEVENTS" if index == 0 else "-1")
            self.assertNotIn("--number_out", tokens)
            if index:
                self.assertTrue(tokens[tokens.index("--filein") + 1].startswith("file:"))
            self.assertEqual("--runUnscheduled" in tokens, index in (1, 2, 4, 5))
        self.assertIn("Realistic25ns13TeVEarly2018Collision", commands[0])
        self.assertIn("Realistic25ns13TeVEarly2018Collision", commands[1])
        self.assertIn("premix_stage2", commands[2])
        self.assertIn("UL18_106X_upgrade2018_realistic_v11_L1v1-v2/PREMIX", commands[2])
        self.assertIn("process.source.bypassVersionCheck = cms.untracked.bool(True)", commands[3])
        self.assertIn("run2_miniAOD_UL", commands[5])
        self.assertIn("Run2_2018,run2_nanoAOD_106Xv2", commands[6])
        self.assertEqual(re.findall(r"^if \[ -r (CMSSW[^/]+)/src", source, re.M),
                         ["CMSSW_10_6_28_patch1", "CMSSW_10_6_17_patch1", "CMSSW_10_2_16_UL", "CMSSW_10_6_20", "CMSSW_10_6_26"])
        self.assertIn("cd CMSSW_10_6_17_patch1/src", source.split('echo "-----------------------------------RECO')[1])
        self.assertEqual(set(re.findall(r"^export SCRAM_ARCH=(\S+)", source, re.M)), {"slc7_amd64_gcc700"})
        self.assertFalse(re.search(r"^\w+\(\)", source, re.M))
        for script in (PRODUCER, "run_gridpack_el8.sh", "condor_convert_wrapper.sh"):
            subprocess.run(["bash", "-n", str(CAMPAIGN / script)], check=True, capture_output=True)
            self.assertTrue(os.access(CAMPAIGN / script, os.X_OK))

    def test_condor_inputs_names_and_single_output(self):
        names = assignments(CAMPAIGN / "config" / ENV_FILE, True)
        submit = assignments(CAMPAIGN / "config" / "HJ_M-125_TuneCP5_2018_condor.sub")
        self.assertEqual(names["GRIDPACK_FILENAME"], GRIDPACK)
        self.assertEqual(names["PRODUCER_SCRIPT"], PRODUCER)
        self.assertEqual(submit["gridpack_file"], GRIDPACK)
        inputs = [value.strip() for value in submit["transfer_input_files"].split(",")]
        self.assertEqual(inputs, [PRODUCER, "run_gridpack_el8.sh", "config/" + ENV_FILE,
                                  "config/" + FRAGMENT, "$(gridpack_file)"])
        for filename in inputs[:-1]:
            self.assertTrue((CAMPAIGN / filename).is_file())
        self.assertEqual(submit["nano_output_file"], names["NANOAOD_NAME"] + "__condor-$(Cluster)__job-$(job_number).root")
        self.assertEqual(submit["transfer_output_files"], "$(nano_output_file)")
        self.assertEqual(submit["output_destination"], "root://eosuser.cern.ch//eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2018/M125/")
        self.assertEqual(submit["when_to_transfer_output"], "ON_SUCCESS")
        self.assertEqual(submit["events_per_job"], "10")
        self.assertEqual(submit["number_of_jobs"], "1")
        self.assertEqual(submit["number_of_threads"], "2")
        self.assertNotIn("$(Process)", submit["log"])
        self.assertIn("/el7:x86_64", submit["+SingularityImage"])
        self.assertEqual(submit["x509userproxy"], "$ENV(X509_USER_PROXY)")
        self.assertTrue((CAMPAIGN.parent / "Run3" / "2022" / "config").is_dir())

    def test_fragment_paths_and_run2_physics(self):
        source = (CAMPAIGN / "config" / FRAGMENT).read_text()
        tree = ast.parse(source)
        index = next(index for index, node in enumerate(tree.body)
                     if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "externalLHEProducer" for target in node.targets))
        preamble = compile(ast.Module(body=tree.body[:index + 1], type_ignores=[]), FRAGMENT, "exec")
        cms = types.ModuleType("FWCore.ParameterSet.Config")
        cms.EDProducer = lambda plugin, **kw: types.SimpleNamespace(plugin=plugin, **kw)
        cms.vstring = lambda *args: list(args)
        cms.uint32, cms.string, cms.FileInPath = int, str, str
        cms.untracked = types.SimpleNamespace(uint32=int, bool=bool)
        fwcore, parameters = types.ModuleType("FWCore"), types.ModuleType("FWCore.ParameterSet")
        fwcore.ParameterSet, parameters.Config = parameters, cms
        modules = {"FWCore": fwcore, "FWCore.ParameterSet": parameters, "FWCore.ParameterSet.Config": cms}
        with tempfile.TemporaryDirectory() as temporary, patch.dict(sys.modules, modules), patch.dict(os.environ):
            archive = Path(temporary) / GRIDPACK
            archive.write_bytes(b"unexecuted fixture")
            os.environ["GRIDPACK_PATH"] = str(archive)
            namespace = {}
            exec(preamble, namespace)
            external = namespace["externalLHEProducer"]
            self.assertEqual(external.args, [str(archive)])
            self.assertTrue(external.generateConcurrently)
            self.assertEqual(external.scriptName, "Configuration/GenProduction/data/run_gridpack_el8.sh")
            for invalid in ("", GRIDPACK, str(Path(temporary) / "Run3.tgz")):
                os.environ["GRIDPACK_PATH"] = invalid
                with self.assertRaises(RuntimeError):
                    exec(preamble, {})
        self.assertIn("MCTunes2017.PythiaCP5Settings_cfi", source)
        self.assertNotIn("MCTunesRun3", source)
        self.assertIn("comEnergy=cms.double(13000.0)", source)
        for value in ("25:m0 = 125.0", "25:onIfMatch = 23 22", "23:onIfAny = 11 13 15",
                      "23:mMin = 50.0", "SpaceShower:pTmaxMatch = 1", "TimeShower:pTmaxMatch = 1"):
            self.assertIn(value, source)

    def test_preflight_generation_and_wrong_beams(self):
        with tempfile.TemporaryDirectory(prefix="hj run2 ") as temporary:
            worker = Path(temporary)
            names = worker_fixture(worker)
            result = run_generation(worker)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("GRIDPACK_PATH = " + str(worker / GRIDPACK), result.stdout)
            script = worker / "job_scripts" / (names["BASE_TAG"] + "__job-53_cmd.sh")
            subprocess.run(["bash", "-n", str(script)], check=True, capture_output=True)
            text = script.read_text()
            self.assertIn("firstRun=cms.untracked.uint32(53)", text)
            self.assertEqual(text.count("--nThreads 3"), 7)
            self.assertIn("--number 10", text)
            self.assertTrue((worker / "config" / FRAGMENT).exists())
            self.assertFalse(any(path.name.startswith("CMSSW_") for path in worker.iterdir()))
            fixture_archive(worker / GRIDPACK, beam=6800)
            result = run_generation(worker)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ebeam1=ebeam2=6500", result.stderr)
            (worker / GRIDPACK).unlink()
            result = run_generation(worker)
            self.assertEqual(result.returncode, 3)

    def test_mocked_full_chain_and_hlt_failure(self):
        for fail_step in ("", "HLT:2018v32"):
            with self.subTest(fail_step=fail_step), tempfile.TemporaryDirectory(prefix="hj run2 mocked ") as temporary:
                worker = Path(temporary)
                names = worker_fixture(worker)
                result = run_generation(worker, index="2")
                self.assertEqual(result.returncode, 0, result.stderr)
                script = worker / "job_scripts" / (names["BASE_TAG"] + "__job-3_cmd.sh")
                tools_dir = worker / "bin"
                tools_dir.mkdir()
                mock_tools = {
                    "scram": '''#!/usr/bin/env python3
import sys
from pathlib import Path
args = sys.argv[1:]
if args[0] == "p":
    Path(args[2], "src").mkdir(parents=True, exist_ok=True)
''',
                    "cmsDriver.py": '''#!/usr/bin/env python3
import json, sys
from pathlib import Path
args = sys.argv[1:]
def option(name):
    return args[args.index(name) + 1] if name in args else None
record = {key: option("--" + key) for key in ("step", "conditions", "era", "filein", "fileout", "number", "nThreads")}
if record["filein"]:
    assert record["filein"].startswith("file:")
    assert Path(record["filein"][5:]).is_file(), record["filein"]
Path(option("--python_filename")).write_text(json.dumps(record))
with Path("drivers.jsonl").open("a") as output:
    output.write(json.dumps(record) + "\\n")
''',
                    "cmsRun": '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
record = json.loads(Path(sys.argv[-1]).read_text())
if os.environ.get("HJ_MOCK_FAIL_STEP") == record["step"]:
    sys.exit(134)
out = Path(record["fileout"][5:])
out.write_bytes(b"mock ROOT output; not physics data")
if record["step"] == "LHE,GEN":
    out.with_name(out.stem + "_inLHE.root").write_bytes(b"mock LHE EDM")
Path("FrameworkJobReport.xml").write_text("<MockReport/>")
''',
                    "root": "#!/bin/bash\nprintf 'Events = 10\\n'\n",
                }
                for name, body in mock_tools.items():
                    path = tools_dir / name
                    path.write_text(body)
                    path.chmod(0o755)
                setup = worker / "mock_cmsset_default.sh"
                setup.write_text("export PATH=" + shlex.quote(str(tools_dir)) + ":\"$PATH\"\n")
                script.write_text(script.read_text().replace("/cvmfs/cms.cern.ch/cmsset_default.sh", shlex.quote(str(setup))))
                environment = dict(os.environ, HJ_MOCK_FAIL_STEP=fail_step)
                environment.pop("BASH_ENV", None)
                result = subprocess.run(["bash", str(script)], cwd=worker, env=environment, text=True, capture_output=True)
                self.assertTrue((worker / "drivers.jsonl").exists(), result.stdout + result.stderr)
                records = [json.loads(line) for line in (worker / "drivers.jsonl").read_text().splitlines()]
                if fail_step:
                    self.assertEqual(result.returncode, 134, result.stdout + result.stderr)
                    self.assertEqual([record["step"] for record in records], ["LHE,GEN", "SIM", "DIGI,DATAMIX,L1,DIGI2RAW", "HLT:2018v32"])
                    self.assertFalse((worker / (names["NANOAOD_NAME"] + "__job-3.root")).exists())
                    self.assertTrue((worker / (names["DIGI_NAME"] + "__job-3.root")).exists())
                else:
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(len(records), 7)
                    self.assertTrue((worker / (names["NANOAOD_NAME"] + "__job-3.root")).is_file())
                    self.assertEqual(len(list(worker.glob("*.root"))), 1)
                    self.assertFalse(list(worker.glob("*__cfg.py")))
                    self.assertTrue((worker / "FrameworkJobReport.xml").is_file())

    def test_el8_helper_argument_and_environment_boundary(self):
        with tempfile.TemporaryDirectory(prefix="hj_el8_") as temporary:
            worker = Path(temporary)
            worker_fixture(worker)
            tools_dir = worker / "bin"
            tools_dir.mkdir()
            launcher = tools_dir / "cmssw-el8"
            launcher.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
Path(os.environ["HJ_LAUNCH_RECORD"]).write_text(json.dumps({"args": sys.argv[1:], "image": os.environ.get("UNPACKED_IMAGE")}))
''')
            launcher.chmod(0o755)
            (worker / "thread0").mkdir()
            environment = dict(os.environ, PATH=str(tools_dir) + os.pathsep + os.environ["PATH"],
                               UNPACKED_IMAGE="outer_el7_image", HJ_LAUNCH_RECORD=str(worker / "launch.json"))
            environment.pop("BASH_ENV", None)
            result = subprocess.run(["bash", str(worker / "run_gridpack_el8.sh"), str(worker / GRIDPACK), "10", "12345", "1"],
                                    cwd=worker / "thread0", env=environment, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads((worker / "launch.json").read_text())
            self.assertIsNone(record["image"])
            args = record["args"]
            self.assertIn(str(worker) + ":" + str(worker), args)
            self.assertIn("-i", args)
            self.assertEqual(args[-5:], ["--inside-el8", str(worker / GRIDPACK), "10", "12345", "1"])

    def test_condor_offset_output_and_failure_propagation(self):
        for exit_code in (0, 17):
            with self.subTest(exit_code=exit_code), tempfile.TemporaryDirectory() as temporary:
                worker = Path(temporary)
                names = worker_fixture(worker)
                (worker / PRODUCER).write_text('''#!/bin/bash
set -euo pipefail
source "$3"
printf '%s,%s,%s\\n' "$1" "$2" "$NTHREADS" > dispatch.txt
if [[ "$HJ_MOCK_EXIT" != 0 ]]; then exit "$HJ_MOCK_EXIT"; fi
printf 'mock output\\n' > "${NANOAOD_NAME}__job-$(($1 + 1)).root"
''')
                proxy = worker / "mock-proxy"
                proxy.write_text("test fixture, not a credential")
                environment = dict(os.environ, X509_USER_PROXY=str(proxy), HJ_MOCK_EXIT=str(exit_code))
                environment.pop("BASH_ENV", None)
                result = subprocess.run(["bash", str(CAMPAIGN / "condor_convert_wrapper.sh"), "2", "10", ENV_FILE, "3", "10", "stageout.root"],
                                        cwd=worker, env=environment, text=True, capture_output=True)
                self.assertEqual(result.returncode, exit_code, result.stdout + result.stderr)
                self.assertEqual((worker / "dispatch.txt").read_text().strip(), "12,10,3")
                self.assertEqual((worker / "stageout.root").is_file(), exit_code == 0)
                self.assertFalse((worker / (names["NANOAOD_NAME"] + "__job-13.root")).exists())

    def test_real_gridpack_when_supplied(self):
        path = CAMPAIGN / GRIDPACK
        if not path.is_file() and not REQUIRE_GRIDPACK:
            self.skipTest("Run2 gridpack has not been copied yet")
        self.assertTrue(path.is_file(), "Required gridpack is missing: " + str(path))
        with tarfile.open(path, "r:gz") as archive:
            for name in ("pwhg_main", "runcmsgrid.sh"):
                self.assertTrue(archive.getmember(name).mode & 0o111)
            values = {}
            for line in archive.extractfile("powheg.input").read().decode().splitlines():
                fields = re.split(r"[!#]", line, maxsplit=1)[0].split()
                if len(fields) >= 2 and fields[0].lower() in ("hmass", "ebeam1", "ebeam2"):
                    values[fields[0].lower()] = float(fields[1].lower().replace("d", "e"))
            self.assertEqual(values, {"hmass": 125.0, "ebeam1": 6500.0, "ebeam2": 6500.0})


if __name__ == "__main__":
    unittest.main(verbosity=2)
