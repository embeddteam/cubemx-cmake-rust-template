"""Exercise cargo generate on the CubeMX projects shipped in tests/."""

import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path


TESTS = Path(__file__).resolve().parent
PROJECTS = {
    "F103_USB_CDC": ("thumbv7m-none-eabi", "cortex-m3"),
    "F303_GPIO": ("thumbv7em-none-eabihf", "cortex-m4"),
    "F407_LwIP": ("thumbv7em-none-eabihf", "cortex-m4"),
    "G071_SPI_DMA": ("thumbv6m-none-eabi", "cortex-m0plus"),
    "H743_FatFs_FreeRTOS": ("thumbv7em-none-eabihf", "cortex-m7"),
}


class GenerationTests(unittest.TestCase):
    def test_user_code_markers_survive_regeneration(self):
        fixture = TESTS / "F303_GPIO"
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)
            core = dest / "Core"
            shutil.copytree(fixture / "Core", core)
            shutil.copytree(TESTS.parent / "tools", dest / "tools")
            shutil.copy2(fixture / "startup_stm32f303xc.s", dest)
            before = [sys.executable, str(dest / "tools/cubemx_before.py")]
            after = [sys.executable, str(dest / "tools/cubemx_after.py")]

            subprocess.run(after, cwd=dest, check=True)
            path = core / "main.rs"
            board = path.read_text(encoding="utf-8")
            self.assertNotIn("// USER CODE ", board)
            self.assertIn("/* USER CODE BEGIN MX_GPIO_Init_1 */", board)

            empty = "    /* USER CODE BEGIN 2 */\n    /* USER CODE END 2 */"
            self.assertIn(empty, board)
            body = "    // User comment\n    let _ = 42;\n"
            saved = "    /* USER CODE BEGIN 2 */\n" + body + "    /* USER CODE END 2 */"
            legacy = "    // USER CODE BEGIN 2\n" + body + "    // USER CODE END 2"
            path.write_text(board.replace(empty, legacy), encoding="utf-8")

            for _ in range(2):
                subprocess.run(before, cwd=dest, check=True)
                shutil.copytree(fixture / "Core", core, dirs_exist_ok=True)
                subprocess.run(after, cwd=dest, check=True)
                self.assertEqual(path.read_text(encoding="utf-8"), board.replace(empty, saved))

    def test_all_projects(self):
        self.assertEqual({ioc.parent.name for ioc in TESTS.glob("*/*.ioc")}, set(PROJECTS))
        for project, (target, cpu) in PROJECTS.items():
            with self.subTest(project=project), tempfile.TemporaryDirectory() as temp:
                dest = shutil.copytree(TESTS / project, Path(temp) / project)
                name = project.lower().replace("_", "-")
                vscode = project != "F103_USB_CDC"
                vscode_commands = project in {"F303_GPIO", "F407_LwIP", "G071_SPI_DMA"}
                existing_tasks = project == "F407_LwIP"
                selected_profile = {"G071_SPI_DMA": "Release"}.get(project, "Debug")
                status_bar = vscode_commands and not existing_tasks
                gitignore = project in {"F407_LwIP", "G071_SPI_DMA", "H743_FatFs_FreeRTOS"}
                options = []
                if vscode:
                    options.extend(["--define", "vscode=true"])
                if vscode_commands:
                    options.extend(["--define", "vscode_commands=true"])
                if selected_profile == "Release":
                    options.extend(["--define", "vscode_profile=Release"])
                if gitignore:
                    options.extend(["--define", "gitignore=true"])
                preserve = project == "H743_FatFs_FreeRTOS"
                if existing_tasks:
                    (dest / ".vscode").mkdir()
                    (dest / ".vscode/tasks.json").write_bytes(b"// custom tasks\r\n{}")
                if preserve:
                    (dest / ".vscode").mkdir()
                    (dest / ".vscode/launch.json").write_bytes(b"// custom launch\r\n{}")
                    (dest / ".vscode/extensions.json").write_bytes(b"// custom extensions\r\n{}")
                    (dest / ".gitignore").write_bytes(b"/custom/\r\n")
                presets_path = dest / "CMakePresets.json"
                presets = json.loads(presets_path.read_bytes())
                if preserve:
                    presets["configurePresets"].append({
                        "name": "Custom", "inherits": "Debug", "binaryDir": "${sourceDir}/out",
                    })
                    presets_path.write_text(json.dumps(presets), encoding="utf-8")
                generation = subprocess.run(
                    ["cargo", "generate", "--path", str(TESTS.parent), "--init",
                     "--name", name, "--no-workspace", "--allow-commands", "--silent",
                     "--define", f"rust_target={target}", "--define", f"rust_cpu={cpu}", *options],
                    cwd=dest, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                )
                log = generation.stdout.decode("utf-8", errors="replace")
                self.assertEqual(generation.returncode, 0, log)
                self.assertEqual("https://github.com/embeddteam/EmbeddedProjectManager" in log, vscode, log)
                self.assertEqual("Skipping VS Code status-bar commands" in log, existing_tasks, log)
                default = next(p for p in presets["configurePresets"] if p["name"] == "default")
                default["binaryDir"] = "${sourceDir}/target/${presetName}"
                self.assertEqual(json.loads(presets_path.read_bytes()), presets)

                manifest = tomllib.loads((dest / "Cargo.toml").read_text(encoding="utf-8"))
                self.assertEqual(manifest["package"]["name"], name)
                self.assertEqual(manifest["bin"][0]["path"], "Core/main.rs")
                config = tomllib.loads((dest / ".cargo/config.toml").read_text(encoding="utf-8"))
                self.assertEqual(config["build"]["target"], target)
                self.assertIn(f"target-cpu={cpu}", config["target"][target]["rustflags"])
                for path in ("Core/main.rs", "Core/interrupts.rs", "Platform/native/cubemx_generated.h"):
                    self.assertGreater((dest / path).stat().st_size, 0, path)
                settings = (dest / f"{project}.ioc").read_text(encoding="utf-8").splitlines()
                for phase in ("Before", "After"):
                    hook = f"tools/cubemx_{phase.lower()}.py"
                    self.assertIn(f"ProjectManager.UAScript{phase}Path={hook}", settings)
                    self.assertTrue((dest / hook).is_file(), hook)
                self.assertFalse((dest / ".github/workflows/release.yml").exists())
                self.assertFalse((dest / "tests").exists())
                workspace = dest / f"{project}.code-workspace"
                self.assertEqual(workspace.exists(), vscode)
                self.assertEqual((dest / ".vscode").exists(), vscode)
                self.assertEqual((dest / ".gitignore").exists(), gitignore)
                self.assertFalse((dest / "vscode").exists())
                self.assertFalse((dest / "project.gitignore").exists())
                if vscode:
                    settings = json.loads(workspace.read_bytes())["settings"]
                    self.assertEqual(settings["rust-analyzer.cargo.target"], target)
                    task_label = "Cargo: build"
                    executable = f"${{workspaceFolder}}/target/{target}/debug/{name}.elf"
                    task_path = dest / ".vscode/tasks.json"
                    if existing_tasks:
                        self.assertEqual(task_path.read_bytes(), b"// custom tasks\r\n{}")
                    else:
                        task_config = json.loads(task_path.read_bytes())
                        tasks = {task["label"]: task for task in task_config["tasks"]}
                        self.assertEqual(tasks["Cargo: build"]["args"], ["build"])
                        if status_bar:
                            task_label = "Cargo: build selected firmware"
                            command_prefix = "${command:statusBarParam.get."
                            executable = f"${{workspaceFolder}}/target/{target}/" + (
                                command_prefix + "profile.dir}/" + command_prefix + "firmware}.elf"
                            )
                            self.assertEqual(tasks[task_label]["args"], [
                                "build", "--bin", command_prefix + "firmware}",
                                "--profile", command_prefix + "profile.cargo}",
                            ])
                            inputs = {entry["id"]: entry for entry in task_config["inputs"]}
                            for key, entry in inputs.items():
                                self.assertEqual(entry["command"], f"statusBarParam.get.{key}")
                            self.assertEqual(inputs["firmware"]["args"], {
                                "values": [name], "initialSelection": name,
                            })
                            self.assertEqual(inputs["profile"]["args"], {
                                "values": [
                                    {"displayValue": "Debug", "value": {"cargo": "dev", "dir": "debug"}},
                                    {"displayValue": "Release", "value": {"cargo": "release", "dir": "release"}},
                                ],
                                "initialSelection": selected_profile,
                            })
                            self.assertEqual(tasks["Cargo: build"]["group"], "build")
                        else:
                            self.assertNotIn("inputs", task_config)
                        self.assertEqual(tasks[task_label]["group"], {"kind": "build", "isDefault": True})

                    extensions = (dest / ".vscode/extensions.json").read_bytes()
                    cpp = json.loads((dest / ".vscode/c_cpp_properties.json").read_bytes())
                    self.assertEqual(cpp["configurations"][0]["configurationProvider"], "ms-vscode.cmake-tools")
                    if preserve:
                        self.assertEqual((dest / ".vscode/launch.json").read_bytes(), b"// custom launch\r\n{}")
                        self.assertEqual(extensions, b"// custom extensions\r\n{}")
                    else:
                        recommendations = json.loads(extensions)["recommendations"]
                        self.assertEqual(set(recommendations) - {"mschababerle.status-bar-param"}, {
                            "ms-vscode.cpptools", "ms-vscode.cmake-tools", "rust-lang.rust-analyzer",
                            "embedd-team.embedd-project-manager",
                        })
                        self.assertEqual("mschababerle.status-bar-param" in recommendations, status_bar)
                        configs = json.loads((dest / ".vscode/launch.json").read_bytes())["configurations"]
                        stlink, openocd = configs
                        self.assertEqual((stlink["servertype"], openocd["servertype"]), ("stlink", "openocd"))
                        for launch in configs:
                            self.assertEqual(launch["executable"], executable)
                            self.assertEqual(launch["preLaunchTask"], task_label)
                            for key in ("armToolchainPath", "gdbPath"):
                                self.assertTrue(launch[key].startswith("${config:EPMVSCodeExtension.CLT.path}/"), key)
                        for key in ("serverpath", "stm32cubeprogrammer"):
                            self.assertTrue(stlink[key].startswith("${config:EPMVSCodeExtension.CLT.path}/"), key)
                        family = {"F303_GPIO": "stm32f3x", "F407_LwIP": "stm32f4x", "G071_SPI_DMA": "stm32g0x"}[project]
                        self.assertEqual(openocd["configFiles"], ["interface/stlink.cfg", f"target/{family}.cfg"])
                if preserve:
                    self.assertEqual((dest / ".gitignore").read_bytes(), b"/custom/\r\n")
                elif gitignore:
                    self.assertIn("/target/", (dest / ".gitignore").read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
