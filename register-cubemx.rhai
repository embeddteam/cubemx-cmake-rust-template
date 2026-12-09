// Pass the destination through a file so the shell never interprets the path.
file::write(".cubemx-destination", env::destination_directory);
print(system::command("python", ["tools/cubemx.py", "--register-template"]));
file::delete(".cubemx-destination");
