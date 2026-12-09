use cubemx_rust::bindgen;
use std::{env, fs, path::PathBuf};

fn main() {
    println!("cargo:rerun-if-env-changed=CUBE_BINDGEN_ARGS");
    let args_file = PathBuf::from(
        env::var_os("CUBE_BINDGEN_ARGS").expect("Build this crate through the CMake Rust preset"),
    );
    println!("cargo:rerun-if-changed={}", args_file.display());
    let inline_c = args_file.with_file_name("rust-inline.c");
    let contents = fs::read_to_string(&args_file).expect("Read CMake's bindgen arguments");
    let mut args = contents.lines();
    let compiler = args.next().expect("CMake must export the Arm GNU compiler");
    let include = cubemx_rust::gcc_sysroot(compiler).join("include");
    let out = PathBuf::from(env::var_os("OUT_DIR").expect("Cargo output directory"));
    let wrapper = PathBuf::from(env::var("CARGO_MANIFEST_DIR").expect("Cargo manifest directory"))
        .join("wrapper.h");

    let bindings = bindgen::Builder::default()
        .header(wrapper.to_str().expect("UTF-8 wrapper header path"))
        .clang_arg("--target=arm-none-eabi")
        .clang_arg(format!("-isystem{}", include.display()))
        .clang_args(args.filter(|arg| !arg.is_empty()))
        .allowlist_file(r".*[/\\](Drivers|Middlewares|Core|FATFS|USB_DEVICE|rust)[/\\].*")
        // Bindgen 0.72 treats the writable CMSIS output parameters as const.
        .blocklist_function("(?:__)?NVIC_DecodePriority")
        .wrap_static_fns(true)
        .wrap_static_fns_path(inline_c)
        .parse_callbacks(Box::new(bindgen::CargoCallbacks::new()))
        .use_core()
        .layout_tests(false)
        .prepend_enum_name(false)
        .generate_comments(false);
    cubemx_rust::generate_bindings(bindings, &out.join("bindings.rs"));
}
