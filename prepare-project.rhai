// Pass the destination through a file so the shell never interprets the path.
file::write(".cubemx-destination", env::destination_directory);
print(system::command("python", ["tools/cubemx.py", "--init-template"]));
file::delete(".cubemx-destination");
if variable::get("vscode") {
    print("For ST-Link debugging in VS Code, install Embedded Project Manager and set EPMVSCodeExtension.CLT.path to your STM32CubeCLT directory: https://github.com/embeddteam/EmbeddedProjectManager");
}
