use cubemx_rust::{bindgen, Cmake};
use std::{
    env,
    hash::{DefaultHasher, Hash, Hasher},
    path::{Path, PathBuf},
};

fn main() {
    let root = PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap());
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let native = root.join("Platform/native");
    let profile_dir = out
        .ancestors()
        .find(|dir| dir.ends_with("build"))
        .and_then(Path::parent)
        .expect("Cargo profile directory");
    // Keep Ninja's object paths short on Windows and isolate different Cargo builds.
    let mut key = DefaultHasher::new();
    out.hash(&mut key);
    let cube = profile_dir.join(format!("cube-{:016x}", key.finish()));
    let profile = if env::var("PROFILE").unwrap() == "release" {
        "Release"
    } else {
        "Debug"
    };

    for path in [
        "CMakeLists.txt",
        "CMakePresets.json",
        "cmake",
        "Core",
        "Platform/native",
    ] {
        println!("cargo:rerun-if-changed={path}");
    }
    println!("cargo:rerun-if-env-changed=LIBCLANG_PATH");

    let cmake = Cmake {
        program: Path::new("cmake"),
        source_dir: &root,
        build_dir: &cube,
    };
    cmake.configure(["--preset", profile, "-DCUBE_BINDGEN=ON"]);
    let settings = cmake.build_settings();
    settings.watch_inputs();

    let wrapper = native.join("wrapper.h");
    let bindings = bindgen::Builder::default()
        .header(wrapper.to_str().expect("UTF-8 wrapper header path"))
        .allowlist_file(r".*[/\\](Drivers|Middlewares|Platform|FATFS|USB_DEVICE|LWIP)[/\\].*")
        // Bindgen 0.72 treats writable CMSIS output parameters as const.
        .blocklist_function("(?:__)?NVIC_DecodePriority")
        .wrap_static_fns(true)
        .wrap_static_fns_path(cube.join("cube-inline.c"))
        .parse_callbacks(Box::new(bindgen::CargoCallbacks::new()))
        .use_core()
        .layout_tests(false)
        .prepend_enum_name(false)
        .generate_comments(false);
    cubemx_rust::generate_bindings(
        settings.configure_bindgen(bindings),
        &out.join("bindings.rs"),
    );
    cmake.build(["--target", "cube"]);

    let bin = env!("CARGO_PKG_NAME");
    println!(
        "cargo:rustc-env=CUBE_FIRMWARE_ARTIFACT={}",
        profile_dir.join(bin).display()
    );
    println!("cargo:rustc-link-search=native={}", cube.display());
    println!("cargo:rustc-link-lib=static:+whole-archive=cube");
    println!(
        "cargo:rustc-link-arg-bin={bin}=-T{}",
        settings.linker_script.display()
    );
    println!(
        "cargo:rustc-link-arg-bin={bin}=--specs={}",
        native.join("firmware.specs").display()
    );
    for arg in settings.link_args.iter().map(String::as_str).chain([
        "-Wl,--start-group",
        "-lm",
        "-lc",
        "-lgcc",
        "-Wl,--end-group",
    ]) {
        println!("cargo:rustc-link-arg-bin={bin}={arg}");
    }
}
