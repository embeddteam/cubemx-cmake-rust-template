// Pass the destination through a file so the shell never interprets the path.
file::write(".cubemx-destination", env::destination_directory);
let args = ["tools/cubemx.py", "--init-template"];
if variable::get("vscode") && variable::get("vscode_commands") {
    args.push(variable::get("project-name"));
    args.push(variable::get("vscode_profile"));
}
print(system::command("python", args));
file::delete(".cubemx-destination");
if variable::get("vscode") {
    print("For ST-Link debugging in VS Code, install Embedded Project Manager and set EPMVSCodeExtension.CLT.path to your STM32CubeCLT directory: https://github.com/embeddteam/EmbeddedProjectManager");
}
