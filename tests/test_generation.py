"""Exercise cargo generate on the CubeMX projects shipped in tests/."""

import shutil
import subprocess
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
    def test_all_projects(self):
        self.assertEqual({ioc.parent.name for ioc in TESTS.glob("*/*.ioc")}, set(PROJECTS))
        for project, (target, cpu) in PROJECTS.items():
            with self.subTest(project=project), tempfile.TemporaryDirectory() as temp:
                dest = shutil.copytree(TESTS / project, Path(temp) / project)
                name = project.lower().replace("_", "-")
                subprocess.run(
                    ["cargo", "generate", "--path", str(TESTS.parent), "--init",
                     "--name", name, "--no-workspace", "--allow-commands", "--silent",
                     "--define", f"rust_target={target}", "--define", f"rust_cpu={cpu}"],
                    cwd=dest, check=True,
                )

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


if __name__ == "__main__":
    unittest.main()
