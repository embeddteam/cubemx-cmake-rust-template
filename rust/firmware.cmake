# CMAKE_PROJECT_INCLUDE runs during project(). Attach Rust after CubeMX declares its targets.
if(NOT CMAKE_CURRENT_SOURCE_DIR STREQUAL CMAKE_SOURCE_DIR)
    return()
endif()

function(cube_link_rust)
    if(NOT TARGET stm32cubemx OR NOT TARGET "${CMAKE_PROJECT_NAME}")
        message(FATAL_ERROR "Generate the STM32CubeMX project with the CMake GCC toolchain first.")
    endif()
    if(NOT CMAKE_C_COMPILER_ID STREQUAL "GNU")
        message(FATAL_ERROR "The CubeMX Rust template requires the Arm GNU toolchain.")
    endif()
    find_program(CARGO_EXECUTABLE cargo REQUIRED)
    find_package(Python3 3.8 REQUIRED COMPONENTS Interpreter)

    set(rust_target "{{rust_target}}")
    set(rust_cpu "{{rust_cpu}}")
    set(rust_dir "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")
    set(cargo_dir "${CMAKE_CURRENT_BINARY_DIR}/cargo")
    set(cargo_profile debug)
    if(NOT CMAKE_BUILD_TYPE STREQUAL "Debug")
        set(cargo_profile release)
        set(profile_arg --release)
    endif()
    set(archive "${cargo_dir}/${rust_target}/${cargo_profile}/libcube_rust.a")

    # Match the ARM ABI and reuse the generated HAL header paths and device macros.
    string(TOUPPER "${CMAKE_BUILD_TYPE}" build_type)
    separate_arguments(c_flags NATIVE_COMMAND "${CMAKE_C_FLAGS} ${CMAKE_C_FLAGS_${build_type}}")
    list(FILTER c_flags INCLUDE REGEX "^-m|^-f(no-)?short-(enums|wchar)$")
    set(cube_includes "$<TARGET_PROPERTY:stm32cubemx,INTERFACE_INCLUDE_DIRECTORIES>")
    set(cube_defines "$<FILTER:$<TARGET_PROPERTY:stm32cubemx,INTERFACE_COMPILE_DEFINITIONS>,EXCLUDE,^$>")
    set(bindgen_args "${CMAKE_CURRENT_BINARY_DIR}/rust-bindgen-args.txt")
    file(GENERATE OUTPUT "${bindgen_args}" CONTENT
"${CMAKE_C_COMPILER}
$<JOIN:${c_flags},\n>
-I$<JOIN:${cube_includes},\n-I>
-D$<JOIN:${cube_defines},\n-D>
")

    get_target_property(cube_sources "${CMAKE_PROJECT_NAME}" SOURCES)
    list(FILTER cube_sources EXCLUDE REGEX "(^|/)Core/Src/(main|stm32[^/]*_it)\\.c$")
    set_property(TARGET "${CMAKE_PROJECT_NAME}" PROPERTY SOURCES "${cube_sources}")

    # Export the current CubeMX sources before Cargo follows its normal dependency checks.
    set(inline_c "${CMAKE_CURRENT_BINARY_DIR}/rust-inline.c")
    add_custom_target(cube_rust_build
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/cubemx_after.py"
        COMMAND "${CMAKE_COMMAND}" -E env
            "CUBE_BINDGEN_ARGS=${bindgen_args}"
            "RUSTFLAGS=-C target-cpu=${rust_cpu}"
            "${CARGO_EXECUTABLE}" build --target "${rust_target}"
            --target-dir "${cargo_dir}" ${profile_arg}
        WORKING_DIRECTORY "${rust_dir}"
        BYPRODUCTS "${archive}" "${inline_c}"
        USES_TERMINAL
        VERBATIM
    )
    add_dependencies("${CMAKE_PROJECT_NAME}" cube_rust_build)
    target_sources("${CMAKE_PROJECT_NAME}" PRIVATE "${inline_c}")
    # The vector table has weak definitions, so the linker must load the Rust handlers.
    target_link_libraries("${CMAKE_PROJECT_NAME}" "-Wl,--whole-archive" "${archive}" "-Wl,--no-whole-archive")
endfunction()

cmake_language(DEFER CALL cube_link_rust)
