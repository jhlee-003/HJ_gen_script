#!/usr/bin/env python3
"""Offline fixtures: no CERN access, no actual Condor submission."""
import array
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HELPER = Path(__file__).resolve().parents[1]
UL18_DATASET = "GluGluHToZG_ZToLL_M-125_TuneCP5_13TeV-powheg-pythia8"
UL18_INPUT = ("/eos/cms/store/mc/RunIISummer20UL18NanoAODv9/" + UL18_DATASET +
              "/NANOAODSIM/106X_upgrade2018_realistic_v16_L1v1-v1")
UL18_HJ_DATASET = "GluGluHtoZG_ZtoLL_M-125_TuneCP5_13TeV_powhegMiNNLO-pythia8"
try:
    import ROOT
    ROOT.gROOT.SetBatch(True)
except ImportError:
    ROOT = None


def embedded(script, marker):
    return script.split("<<'" + marker + "'\n", 1)[1].split("\n" + marker + "\n", 1)[0]


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_shell_syntax(self):
        for script in HELPER.glob("*.sh"):
            subprocess.run(["bash", "-n", str(script)], check=True)

    def test_condor_transfer_and_failure_logs(self):
        text = (HELPER / "baseline.sub").read_text()
        for setting in ("when_to_transfer_output = ON_SUCCESS",
                        "transfer_output_files = $(pico_name)",
                        "transfer_executable = False", "/cmssw/el9:x86_64",
                        "on_exit_hold = (ExitBySignal == true) || (ExitCode != 0)"):
            self.assertIn(setting, text)
        self.assertNotIn("root://", next(line for line in text.splitlines() if line.startswith("error =")))
        self.assertNotIn("tar.gz", text)
        self.assertNotIn("stream_output =", text)
        self.assertNotIn("stream_error =", text)
        self.assertNotIn("export XrdSecPROTOCOL=gsi", (HELPER / "setup_runtime.sh").read_text())

    def preparation_parts(self):
        code = embedded((HELPER / "submit_baseline.sh").read_text(), "PREPARE")
        assignment = "input_location, output_location, run_dir, helper, limit = sys.argv[1:]"
        prelude, driver = code.split(assignment, 1)
        return prelude, assignment + driver

    def preparation_helpers(self):
        prelude, _ = self.preparation_parts()
        namespace = {}
        with patch.dict(sys.modules, ROOT=SimpleNamespace()):
            exec(compile(prelude, "<preparation helpers>", "exec"), namespace)
        return namespace

    def test_cli_directories_and_optional_arguments(self):
        script = (HELPER / "submit_baseline.sh").read_text()
        parser = script.split('\nHELPER_DIR=', 1)[0]
        parser += '\nprintf "%s\\n" "$INPUT_LOCATION" "$OUTPUT_LOCATION" "$CAMPAIGN" "$LIMIT" "$MODE"\n'
        source = "/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M130"
        output = "/eos/user/j/junhyuk/pico/HJ_2022_M-130_pico/"
        for options, expected in [([], ["HJ_2022_M-130_pico", "0", "prepare"]),
                                  (["100", "--dry-run"], ["HJ_2022_M-130_pico", "100", "dry-run"]),
                                  (["pilot", "1", "--submit"], ["pilot", "1", "submit"])]:
            with self.subTest(options=options):
                result = subprocess.run(["bash", "-c", parser, "fixture", source, output] + options,
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout.splitlines(), [source, output] + expected)
        for options in (["0"], ["1", "2"], ["--dry-run", "--submit"], ["--unknown"], ["../bad"]):
            rejected = subprocess.run(["bash", "-c", parser, "fixture", source, output] + list(options),
                                      capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)

    def test_eos_filesystem_paths_and_urls(self):
        locate = self.preparation_helpers()["eos_location"]
        for path, endpoint in (("/eos/user/j/junhyuk/nano", "eosuser.cern.ch"),
                               ("/eos/cms/store/mc/nano", "eoscms.cern.ch")):
            expected = (Path(path), "root://" + endpoint)
            self.assertEqual(locate(path + "/"), expected)
            self.assertEqual(locate("root://" + endpoint + "/" + path), expected)
            self.assertEqual(locate("root://" + endpoint + ":1094/" + path), expected)
        for value in ("relative/path", "/tmp/not_eos", "/eos/user/../../tmp",
                      "root://eoscms.cern.ch//eos/user/j/junhyuk/nano", "/eos/user/j/a b",
                      "root://eosuser.cern.ch//eos/user/j/nano?token=secret", "/eos/user/j/$(unsafe)"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                locate(value)

    def test_metadata_inference_for_known_inputs(self):
        infer = self.preparation_helpers()["infer_sample"]
        base = "/eos/user/j/junhyuk"
        for mass in (120, 125, 130):
            year, sample, dataset, tag = infer(base + f"/ggF_MiNNLO_NanoAOD/2022/M{mass}", ["uuid.root"])
            self.assertEqual((year, sample, tag), ("2022", f"HJ_M{mass}", "__PrvGrid"))
            self.assertEqual(dataset, f"GluGluHtoZG_Zto2L_M-{mass}_TuneCP5_13p6TeV_powhegMiNNLO-pythia8")
            year, sample, dataset, tag = infer(base + f"/ggH_qme_central/2022_M{mass}", ["uuid.root"])
            self.assertEqual((year, sample, tag), ("2022", f"ggH_M{mass}", ""))
            self.assertEqual(dataset, f"GluGluHtoZG_Zto2L_M-{mass}_TuneCP5_13p6TeV_powheg-pythia8")
        dataset = "GluGluHtoZG_Zto2L_M-125_TuneCP5_13p6TeV_powheg-pythia8"
        result = infer("/eos/cms/store/mc/Run3Summer22NanoAODv12/" + dataset +
                       "/NANOAODSIM/130X_mcRun3_2022_realistic_v5-v2", ["uuid.root"])
        self.assertEqual(result, ("2022", "ggH_M125", dataset, ""))

    def test_metadata_can_come_from_filenames(self):
        infer = self.preparation_helpers()["infer_sample"]
        result = infer("/eos/user/j/junhyuk/arbitrary_input", [
            "GluGluHtoZG_Zto2L_M-130_TuneCP5_13p6TeV_powhegMiNNLO-pythia8__Run3Summer22__PrvGrid.root"])
        self.assertEqual((result[0], result[1], result[3]), ("2022", "HJ_M130", "__PrvGrid"))

    def test_2018_ul_central_metadata(self):
        infer = self.preparation_helpers()["infer_sample"]
        self.assertEqual(infer(UL18_INPUT, ["37ab017b-6b6b-4451-a9cc-f316e27edd50.root"]),
                         ("2018", "ggH_M125", UL18_DATASET, ""))
        for path in (UL18_INPUT.replace("NanoAODv9", "NanoAODv12"),
                     UL18_INPUT.replace("M-125", "M-130"),
                     UL18_INPUT.replace("RunIISummer20UL18", "RunIIAutumn18"),
                     UL18_INPUT.replace("powheg-pythia8", "powhegMiNNLO-pythia8")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                infer(path, ["uuid.root"])

    def test_ambiguous_mixed_or_unsupported_inputs_rejected(self):
        infer = self.preparation_helpers()["infer_sample"]
        for path, names in [
                ("/eos/user/j/junhyuk/nano", ["uuid.root"]),
                ("/eos/user/j/junhyuk/2022/M130", ["uuid.root"]),
                ("/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2018/M125", ["uuid.root"]),
                ("/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M140", ["uuid.root"]),
                ("/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022EE/M125", ["Run3Summer22EE_NanoAODv12.root"]),
                ("/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M125", ["RunIISummer20UL18NanoAODv9.root"]),
                ("/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M125", ["Run3Summer22NanoAODv11.root"]),
                ("/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M130", ["other_M-120_test.root"]),
                ("/eos/user/j/junhyuk/ggF_MiNNLO_NanoAOD/2022/M130", ["sample_powheg-pythia8.root"])]:
            with self.subTest(path=path, names=names), self.assertRaises(ValueError):
                infer(path, names)

    def test_json_directory_key_adaptation(self):
        code = embedded((HELPER / "run_baseline.sh").read_text(), "NORM")
        source, output = self.base / "global.json", self.base / "worker.json"
        weights = {"genEventSumw": 13, **{f"LHEScaleSumw{i}": 3 for i in range(9)}}
        source.write_text(json.dumps({"dataset": "Higgs", "weights": weights}))
        argv = ["-", str(source), "/scratch/NanoAODv12/nano/2022/mc",
                "Higgs__Run3Summer22NanoAODv12__abc.root", str(output)]
        with patch.object(sys, "argv", argv):
            exec(compile(code, "<worker normalization>", "exec"), {})
        self.assertEqual(json.loads(output.read_text()), {argv[2]: {"Higgs": weights}})
        argv[3] = "WrongDataset__abc.root"
        with patch.object(sys, "argv", argv), self.assertRaises(SystemExit):
            exec(compile(code, "<worker normalization>", "exec"), {})

    def prepare_fixture(self, limit=1, existing=False, bad=None, bad_index=0,
                        sample="ggH", filenames=None, first_sum=5, overlap=False, run_exists=False, year="2022"):
        mass = sample.split("_M", 1)[1] if "_M" in sample else "125"
        source_name = (f"ggF_MiNNLO_NanoAOD/{year}/M{mass}" if sample.startswith("HJ_M")
                       else f"ggH_qme_central/2022_M{mass}")
        if year == "2018" and not sample.startswith("HJ_M"):
            source_name = "RunIISummer20UL18NanoAODv9/" + UL18_DATASET
        inputs = self.base / source_name
        inputs.mkdir(parents=True)
        output, run, helper = [self.base / name for name in ("pico", "run", "helper")]
        for path in (inputs, output, helper):
            path.mkdir(exist_ok=True)
        (helper / "baseline.sub").write_text((HELPER / "baseline.sub").read_text())
        if run_exists:
            run.mkdir()
            (run / "normalization.json").write_text("existing campaign must be preserved")
        filenames = filenames or ["a.root", "child/b.root", "child/deeper/c.root"]
        files = [inputs / name for name in filenames]
        records = {}
        for index, path in enumerate(files):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            values = [first_sum] if index == 0 else [-2, 10]
            entries = [SimpleNamespace(genEventSumw=value, LHEScaleSumw=[1.] * 9) for value in values]
            if bad == "scale" and index == bad_index:
                entries[0].LHEScaleSumw = [1.] * 8
            if bad == "nan" and index == bad_index:
                entries[0].genEventSumw = float("nan")
            missing = bad if index == bad_index else None
            class Runs(list):
                def GetEntries(self): return len(self)
                def GetBranch(self, name, missing=missing): return name != missing
            runs = Runs(entries)
            records["root://fixture/" + str(path)] = SimpleNamespace(
                Get=lambda name, runs=runs: runs if name == "Runs" else SimpleNamespace(GetEntries=lambda: 7),
                IsZombie=lambda: False, Close=lambda: None)
        self.opened = []
        fake = SimpleNamespace(gROOT=SimpleNamespace(SetBatch=lambda flag: None),
                               TFile=SimpleNamespace(Open=lambda url, mode: self.opened.append(url) or records[url]))
        if existing:
            (output / "old.root").touch()
        argv = ["-", str(inputs), str(output), str(run), str(helper), str(limit)]
        prelude, driver = self.preparation_parts()
        namespace = {}
        with patch.dict(sys.modules, ROOT=fake), patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            exec(compile(prelude, "<preparation helpers>", "exec"), namespace)
            # Only map EOS access to fixture paths; discovery, inference and sums run unchanged.
            namespace["eos_location"] = lambda value: (inputs if overlap else Path(value), "root://fixture")
            exec(compile(driver, "<sample preparation>", "exec"), namespace)
        return run

    def test_normalize_selected_files_only(self):
        run = self.prepare_fixture()
        norm = json.loads((run / "normalization.json").read_text())
        self.assertEqual(norm["weights"]["genEventSumw"], 5)
        self.assertEqual([norm["weights"][f"LHEScaleSumw{i}"] for i in range(9)], [1] * 9)
        inputs = (run / "inputs.txt").read_text().splitlines()
        self.assertEqual(len(inputs), 1)
        self.assertEqual(self.opened, inputs)
        rows = (run / "jobs.tsv").read_text().splitlines()
        self.assertEqual(len(rows), 1)
        self.assertEqual([row.split("\t")[0] for row in rows], inputs)
        self.assertIn("Run3Summer22NanoAODv12", rows[0])
        self.assertIn("pico_baseline_ggH_2022_M-125_", rows[0])

    def test_2018_ul_preparation_preserves_year_version_and_dataset(self):
        run = self.prepare_fixture(year="2018", limit=0)
        norm = json.loads((run / "normalization.json").read_text())
        self.assertEqual((norm["year"], norm["sample"], norm["dataset"]),
                         ("2018", "ggH_M125", UL18_DATASET))
        self.assertEqual(norm["weights"]["genEventSumw"], 13)
        self.assertEqual([norm["weights"][f"LHEScaleSumw{i}"] for i in range(9)], [3] * 9)
        rows = [line.split("\t") for line in (run / "jobs.tsv").read_text().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.opened, [row[0] for row in rows])
        for row in rows:
            self.assertTrue(row[2].startswith(UL18_DATASET + "__RunIISummer20UL18NanoAODv9__"))
            self.assertNotIn("Run3Summer22", row[2])
            self.assertNotIn("NanoAODv12", row[2])
            self.assertNotIn("13p6TeV", row[2])
            self.assertTrue(row[3].startswith("pico_baseline_ggH_2018_M-125_"))
        self.assertIn("YEAR = 2018\nSAMPLE = ggH_M125\n", (run / "baseline.sub").read_text())

    def test_2018_private_hj_preparation_uses_producer_sample_name(self):
        nano_name = (UL18_HJ_DATASET + "__RunIISummer20UL18__PrvGrid_NanoAODv9-"
                     "106X_upgrade2018_realistic_v16_L1v1__privateProduction__condor-123__job-1.root")
        run = self.prepare_fixture(year="2018", sample="HJ_M125", filenames=[nano_name])
        norm = json.loads((run / "normalization.json").read_text())
        self.assertEqual((norm["year"], norm["sample"], norm["dataset"]),
                         ("2018", "HJ_M125", UL18_HJ_DATASET))
        self.assertEqual(norm["weights"]["genEventSumw"], 5)
        source, basename, alias, pico = (run / "jobs.tsv").read_text().strip().split("\t")
        self.assertEqual(self.opened, [source])
        self.assertTrue(source.endswith("/ggF_MiNNLO_NanoAOD/2018/M125/" + nano_name))
        self.assertEqual(basename, nano_name)
        self.assertTrue(alias.startswith(UL18_HJ_DATASET + "__RunIISummer20UL18NanoAODv9__"))
        self.assertIn("__PrvGrid__", alias)
        self.assertTrue(pico.startswith("pico_baseline_HJ_2018_M-125_"))
        self.assertIn("YEAR = 2018\nSAMPLE = HJ_M125\n", (run / "baseline.sub").read_text())

    def test_private_gridpack_mass_labels_and_independent_normalization(self):
        preparations = []
        for mass, sumw in ((120, 5), (125, 7), (130, 11)):
            directory = self.base / str(mass)
            directory.mkdir()
            with self.subTest(mass=mass), patch.object(self, "base", directory):
                run = self.prepare_fixture(sample=f"HJ_M{mass}", first_sum=sumw,
                                           filenames=[f"GluGluHtoZG_Zto2L_M-{mass}_test.root",
                                                      "child/ignored.root"])
                inputs = (run / "inputs.txt").read_text().splitlines()
                rows = [line.split("\t") for line in (run / "jobs.tsv").read_text().splitlines()]
                norm = json.loads((run / "normalization.json").read_text())
                self.assertEqual(norm["dataset"], f"GluGluHtoZG_Zto2L_M-{mass}_TuneCP5_13p6TeV_powhegMiNNLO-pythia8")
                self.assertEqual(norm["weights"]["genEventSumw"], sumw)
                self.assertEqual([norm["weights"][f"LHEScaleSumw{i}"] for i in range(9)], [1] * 9)
                self.assertEqual(self.opened, inputs)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0][0], inputs[0])
                self.assertTrue(rows[0][2].startswith(norm["dataset"] + "__Run3Summer22NanoAODv12__"))
                self.assertIn("__PrvGrid__", rows[0][2])
                self.assertEqual(rows[0][2].split("__", 1)[0], norm["dataset"])
                self.assertTrue(rows[0][3].startswith(f"pico_baseline_HJ_2022_M-{mass}_"))
                self.assertIn(f"SAMPLE = HJ_M{mass}\n", (run / "baseline.sub").read_text())
                preparations.append((run, sumw))
        for run, sumw in preparations:
            self.assertEqual(json.loads((run / "normalization.json").read_text())["weights"]["genEventSumw"], sumw)

    def test_wrong_mass_input_is_rejected_before_normalization(self):
        with self.assertRaisesRegex(SystemExit, "Conflicting Higgs masses"):
            self.prepare_fixture(sample="HJ_M120", filenames=["GluGluHtoZG_M-130_test.root"])
        self.assertEqual(self.opened, [])

    def test_central_m120_uuid_aliases_and_common_normalization(self):
        run = self.prepare_fixture(sample="ggH_M120", limit=0,
                                   filenames=["37ab017b-6b6b-4451-a9cc-f316e27edd50.root",
                                              "0000/second-uuid.root", "0000/deeper/excluded.root"])
        inputs = (run / "inputs.txt").read_text().splitlines()
        rows = [line.split("\t") for line in (run / "jobs.tsv").read_text().splitlines()]
        norm = json.loads((run / "normalization.json").read_text())
        self.assertEqual(norm["dataset"], "GluGluHtoZG_Zto2L_M-120_TuneCP5_13p6TeV_powheg-pythia8")
        self.assertEqual(norm["weights"]["genEventSumw"], 13)
        self.assertEqual([norm["weights"][f"LHEScaleSumw{i}"] for i in range(9)], [3] * 9)
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.opened, inputs)
        self.assertEqual([row[0] for row in rows], inputs)
        for row in rows:
            self.assertTrue(row[2].startswith(norm["dataset"] + "__Run3Summer22NanoAODv12__"))
            self.assertEqual(row[2].split("__", 1)[0], norm["dataset"])
            self.assertNotIn("__PrvGrid", row[2])
            self.assertNotIn("powhegMiNNLO", row[2])
            self.assertTrue(row[3].startswith("pico_baseline_ggH_2022_M-120_"))
        self.assertIn("SAMPLE = ggH_M120\n", (run / "baseline.sub").read_text())

    def test_central_m120_wrong_mass_is_rejected(self):
        with self.assertRaisesRegex(SystemExit, "Conflicting Higgs masses"):
            self.prepare_fixture(sample="ggH_M120", filenames=["GluGluHtoZG_M-125_test.root"])
        self.assertEqual(self.opened, [])

    def test_central_m130_uuid_aliases_and_selected_normalization(self):
        run = self.prepare_fixture(sample="ggH_M130", limit=1, first_sum=7,
                                   filenames=["a-uuid.root", "b-uuid.root", "child/deeper/excluded.root"])
        inputs = (run / "inputs.txt").read_text().splitlines()
        rows = [line.split("\t") for line in (run / "jobs.tsv").read_text().splitlines()]
        norm = json.loads((run / "normalization.json").read_text())
        self.assertEqual(norm["dataset"], "GluGluHtoZG_Zto2L_M-130_TuneCP5_13p6TeV_powheg-pythia8")
        self.assertEqual(norm["weights"]["genEventSumw"], 7)
        self.assertEqual([norm["weights"][f"LHEScaleSumw{i}"] for i in range(9)], [1] * 9)
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.opened, inputs)
        self.assertEqual(rows[0][0], inputs[0])
        self.assertTrue(rows[0][2].startswith(norm["dataset"] + "__Run3Summer22NanoAODv12__"))
        self.assertEqual(rows[0][2].split("__", 1)[0], norm["dataset"])
        self.assertNotIn("__PrvGrid", rows[0][2])
        self.assertNotIn("powhegMiNNLO", rows[0][2])
        self.assertTrue(rows[0][3].startswith("pico_baseline_ggH_2022_M-130_"))
        self.assertIn("SAMPLE = ggH_M130\n", (run / "baseline.sub").read_text())

    def test_central_m130_wrong_mass_is_rejected(self):
        with self.assertRaisesRegex(SystemExit, "Conflicting Higgs masses"):
            self.prepare_fixture(sample="ggH_M130", filenames=["GluGluHtoZG_M-120_test.root"])
        self.assertEqual(self.opened, [])

    def test_unselected_wrong_mass_file_is_not_normalized(self):
        run = self.prepare_fixture(sample="HJ_M120", limit=1,
                                   filenames=["a_M-120_test.root", "b_M-130_test.root"])
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(json.loads((run / "normalization.json").read_text())["weights"]["genEventSumw"], 5)

    def test_normalize_all_files_without_limit(self):
        run = self.prepare_fixture(limit=0)
        norm = json.loads((run / "normalization.json").read_text())
        # Includes the second file's two Runs entries, including a negative sum.
        self.assertEqual(norm["weights"]["genEventSumw"], 13)
        self.assertEqual([norm["weights"][f"LHEScaleSumw{i}"] for i in range(9)], [3] * 9)
        inputs = (run / "inputs.txt").read_text().splitlines()
        rows = (run / "jobs.tsv").read_text().splitlines()
        self.assertEqual(len(inputs), 2)
        self.assertEqual(self.opened, inputs)
        self.assertEqual([row.split("\t")[0] for row in rows], inputs)

    def test_limit_larger_than_available_inputs(self):
        run = self.prepare_fixture(limit=100)
        self.assertEqual(len((run / "jobs.tsv").read_text().splitlines()), 2)
        self.assertEqual(len(self.opened), 2)
        self.assertEqual(json.loads((run / "normalization.json").read_text())["weights"]["genEventSumw"], 13)

    def test_invalid_metadata_in_unselected_file_is_not_read(self):
        run = self.prepare_fixture(bad="scale", bad_index=1)
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(json.loads((run / "normalization.json").read_text())["weights"]["genEventSumw"], 5)

    def test_depth_two_excludes_deeper_subdirectories(self):
        run = self.prepare_fixture(limit=0)
        self.assertEqual(len((run / "inputs.txt").read_text().splitlines()), 2)
        self.assertTrue(all("deeper" not in url for url in self.opened))

    def test_overlapping_input_and_output_rejected(self):
        with self.assertRaisesRegex(SystemExit, "must be separate"):
            self.prepare_fixture(overlap=True)
        self.assertEqual(self.opened, [])

    def test_existing_outputs_are_not_overwritten(self):
        with self.assertRaisesRegex(SystemExit, "already contains"):
            self.prepare_fixture(existing=True)

    def test_existing_campaign_is_not_overwritten(self):
        with self.assertRaisesRegex(SystemExit, "Campaign directory already exists"):
            self.prepare_fixture(run_exists=True)
        self.assertEqual((self.base / "run/normalization.json").read_text(), "existing campaign must be preserved")
        self.assertEqual(self.opened, [])

    def test_invalid_scale_metadata_is_not_assumed(self):
        with self.assertRaisesRegex(SystemExit, "Invalid Runs"):
            self.prepare_fixture(bad="scale")

    def test_nonfinite_metadata_rejected(self):
        with self.assertRaisesRegex(SystemExit, "Invalid Runs"):
            self.prepare_fixture(bad="nan")

    def test_missing_normalization_branch_rejected(self):
        with self.assertRaisesRegex(SystemExit, "Missing genEventSumw"):
            self.prepare_fixture(bad="genEventSumw")

    def test_setup_clean_shell_without_home(self):
        source = self.base / "cmsset.sh"
        source.write_text("export PATH=/usr/bin:/bin\n")
        cmssw = self.base / "CMSSW_15_0_17/src"
        cmssw.mkdir(parents=True)
        script = (HELPER / "setup_runtime.sh").read_text()
        script = script.replace("/cvmfs/cms.cern.ch/cmsset_default.sh", str(source))
        script = script.replace("/afs/cern.ch/user/j/junhyuk/CMSSW_15_0_17/src", str(cmssw))
        setup = self.base / "setup_runtime.sh"
        setup.write_text(script)
        command = ('set -eu; scramv1() { printf "%s\\n" "export CMSSW_VERSION=CMSSW_15_0_17"; }; '
                   'before="$PWD"; source ' + shlex.quote(str(setup)) +
                   '; test "$PWD" = "$before"; test "$SCRAM_ARCH" = el9_amd64_gcc12; '
                   'test "$CMSSW_VERSION" = CMSSW_15_0_17; test "$SET_ENV_PATH" = ' + shlex.quote(str(setup)))
        subprocess.run(["bash", "-c", command], env={"PATH": "/usr/bin:/bin"}, check=True, cwd=self.base)

    @unittest.skipIf(ROOT is None, "PyROOT unavailable")
    def test_bitmap_and_all_weight_branches_preserved(self):
        raw, selected = self.base / "raw.root", self.base / "selected.root"
        output = ROOT.TFile.Open(str(raw), "RECREATE")
        tree = ROOT.TTree("tree", "tree")
        use, bits, weight, lumi, extra = (array.array("i", [1]), array.array("i", [0]),
                                         array.array("d", [2.]), array.array("d", [.5]), array.array("i", [42]))
        for name, value, leaf in (("use_event", use, "I"), ("zg_cutBitMap", bits, "I"),
                                  ("weight", weight, "D"), ("w_lumi", lumi, "D"), ("extra", extra, "I")):
            tree.Branch(name, value, name + "/" + leaf)
        for flag in (1, 0):
            use[0] = flag
            for bit in range(4096):
                bits[0] = bit
                tree.Fill()
        tree.Write()
        output.Close()
        code = embedded((HELPER / "run_baseline.sh").read_text(), "SKIM")
        with patch.object(sys, "argv", ["-", str(raw), str(selected)]), redirect_stdout(io.StringIO()):
            exec(compile(code, "<baseline selection>", "exec"), {})
        result = ROOT.TFile.Open(str(selected))
        chosen = result.Get("tree")
        self.assertEqual(chosen.GetEntries(), 4)
        self.assertEqual(sorted(int(row.zg_cutBitMap) for row in chosen), [3070, 3071, 3582, 3583])
        self.assertTrue(chosen.GetBranch("extra"))
        self.assertEqual([float(row.weight) for row in chosen], [2.] * 4)
        self.assertEqual([float(row.w_lumi) for row in chosen], [.5] * 4)
        result.Close()

    def worker_fixture(self, converter_exit=0, zero=False):
        helper = self.base / "helper"
        converter = self.base / "nano2pico/run"
        sandbox = self.base / "sandbox"
        for directory in (helper, converter, sandbox):
            directory.mkdir(parents=True)
        (helper / "run_baseline.sh").write_text((HELPER / "run_baseline.sh").read_text())
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        python = bin_dir / "python3"
        python.write_text("#!/bin/bash\nexec " + shlex.quote(sys.executable) + ' "$@"\n')
        python.chmod(0o755)
        (helper / "setup_runtime.sh").write_text(
            "export NANO2PICO_DIR=" + shlex.quote(str(converter.parent)) +
            "\nexport PATH=" + shlex.quote(str(bin_dir)) + ':$PATH\n')
        program = converter / "process_nano.exe"
        if converter_exit:
            program.write_text(f"#!/bin/bash\necho fixture-converter-failure >&2\nexit {converter_exit}\n")
        else:
            program.write_text("""#!/usr/bin/env python3
import array, json, sys
from pathlib import Path
import ROOT
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
assert args["--nent"] == "-1"
assert "NanoAODv12" in args["--in_dir"]
assert Path.cwd() == Path(__file__).resolve().parents[1]
norm = json.loads(Path(args["--norm"]).read_text())
assert norm[args["--in_dir"]]["Higgs"]["genEventSumw"] == 13
raw = Path(args["--out_dir"]) / "raw_pico" / ("raw_pico_" + args["--in_file"])
file = ROOT.TFile.Open(str(raw), "RECREATE")
tree = ROOT.TTree("tree", "tree")
use, bits, weight, lumi = array.array("i", [1]), array.array("i", [3582]), array.array("d", [-2.]), array.array("d", [.5])
for name, value, kind in [("use_event", use, "I"), ("zg_cutBitMap", bits, "I"), ("weight", weight, "D"), ("w_lumi", lumi, "D")]:
    tree.Branch(name, value, name+"/"+kind)
for flag in FLAGS:
    use[0] = flag
    tree.Fill()
tree.Write()
file.Close()
""".replace("FLAGS", "[0, 0]" if zero else "[1, 0, 1]"))
        program.chmod(0o755)
        (sandbox / "uuid.root").write_bytes(b"NanoAOD fixture")
        (sandbox / "normalization.json").write_text(json.dumps({
            "dataset": "Higgs", "weights": {"genEventSumw": 13, **{f"LHEScaleSumw{i}": 3 for i in range(9)}}}))
        return helper, sandbox

    @unittest.skipIf(ROOT is None, "PyROOT unavailable")
    def test_complete_worker_direct_conversion_and_filter(self):
        helper, sandbox = self.worker_fixture()
        result = subprocess.run(["bash", str(helper / "run_baseline.sh"), "2022", "uuid.root",
                                 "Higgs__Run3Summer22NanoAODv12__abc.root", "pico.root", "normalization.json"],
                                cwd=sandbox, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Baseline events: 2", result.stdout)
        self.assertFalse(list(sandbox.glob("baseline_work.*")))
        pico = ROOT.TFile.Open(str(sandbox / "pico.root"))
        self.assertEqual(pico.Get("tree").GetEntries(), 2)
        pico.Close()

    @unittest.skipIf(ROOT is None, "PyROOT unavailable")
    def test_zero_baseline_events_is_valid_output(self):
        helper, sandbox = self.worker_fixture(zero=True)
        result = subprocess.run(["bash", str(helper / "run_baseline.sh"), "2022", "uuid.root",
                                 "Higgs__Run3Summer22NanoAODv12__abc.root", "pico.root", "normalization.json"],
                                cwd=sandbox, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        pico = ROOT.TFile.Open(str(sandbox / "pico.root"))
        self.assertEqual(pico.Get("tree").GetEntries(), 0)
        pico.Close()

    def test_worker_preserves_converter_failure_status(self):
        helper, sandbox = self.worker_fixture(converter_exit=134)
        result = subprocess.run(["bash", str(helper / "run_baseline.sh"), "2022", "uuid.root",
                                 "Higgs__Run3Summer22NanoAODv12__abc.root", "pico.root", "normalization.json"],
                                cwd=sandbox, capture_output=True, text=True)
        self.assertEqual(result.returncode, 134, result.stderr)
        self.assertIn("exit=134", result.stderr)
        self.assertFalse((sandbox / "pico.root").exists())
        self.assertFalse(list(sandbox.glob("baseline_work.*")))

    def test_2018_worker_uses_nanoaod9_scratch_and_matching_norm(self):
        helper, sandbox = self.worker_fixture(converter_exit=134)
        program = self.base / "nano2pico/run/process_nano.exe"
        program.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
norm = json.loads(Path(args["--norm"]).read_text())
Path(os.environ["BASELINE_TEST_CAPTURE"]).write_text(json.dumps({"args": args, "norm": norm}))
sys.exit(134)
""")
        capture = sandbox / "converter_args.json"
        result = subprocess.run(["bash", str(helper / "run_baseline.sh"), "2018", "uuid.root",
                                 "Higgs__RunIISummer20UL18NanoAODv9__abc.root", "pico.root", "normalization.json"],
                                cwd=sandbox, capture_output=True, text=True,
                                env=dict(os.environ, BASELINE_TEST_CAPTURE=str(capture)))
        self.assertEqual(result.returncode, 134, result.stderr)
        record = json.loads(capture.read_text())
        self.assertIn("/NanoAODv9/nano/2018/mc", record["args"]["--in_dir"])
        self.assertNotIn("NanoAODv12", record["args"]["--in_dir"])
        self.assertEqual(record["args"]["--nent"], "-1")
        self.assertEqual(record["norm"][record["args"]["--in_dir"]]["Higgs"]["genEventSumw"], 13)
        self.assertFalse(list(sandbox.glob("baseline_work.*")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
