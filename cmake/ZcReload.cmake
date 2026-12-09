# ZcReload.cmake: zc_reload_host, a Zen C program whose module hot reloads, for CMake projects.
# Installed with zc in share/zenc/cmake (`make install`, or CMake's install), beside the tcc it
# uses: include("<prefix>/share/zenc/cmake/ZcReload.cmake"), <prefix> being where zc's bin/ is.
# HOT_RELOAD.md ("Building with CMake") has an example. tests/reload/cmake/ checks it.
#
# zc_reload_host(<target> HOST <host.zc> MODULE <module.zc> [ZC <zc>] [ZC_FLAGS <flag>...]):
# a Zen C program whose MODULE is hot reloaded while it runs, by its HOST, with the Reloader of
# std/reload.zc (HOT_RELOAD.md). Nothing in it is particular to a library.
#
# - HOST is transpiled to C by zc and built as <target>, again when the host, a file it imports
#   or zc changes (zc's --depfile says which files those are). It links zc's libtcc, and
#   exports its symbols (-rdynamic; on Windows --export-all-symbols), so the module can call the
#   host and the libraries linked into it.
# - The host learns where things are from reload_paths.h (in <build>/zc_reload/<target>), which it
#   includes (`include "reload_paths.h"`):
#     ZC_RELOAD_MODULE    the module's root .zc, for Reloader::new
#     ZC_RELOAD_C         where the Reloader writes the module's C, for Reloader::new
#     ZC_RELOAD_ZC        the zc to run, for set_zc
#     ZC_RELOAD_ZC_FLAGS  ZC_FLAGS, one string, for set_zc_flags
# - ZC_FLAGS are given to zc for the host and the module alike: their -I import and include
#   paths reach tcc too, so the module finds the same headers.
# - ZC is the zc (default: zc on PATH).
#
# A library the module calls, linked into the host from a static archive, needs all of it
# linked (--whole-archive), or only what the host itself uses is there: the caller adds that.
# Where the Reloader runs (HOT_RELOAD.md, "Platforms"): on Windows, an msvcrt MinGW-w64's gcc.

function(zc_reload_host target)
    cmake_parse_arguments(PARSE_ARGV 1 arg "" "HOST;MODULE;ZC" "ZC_FLAGS")
    if(NOT arg_HOST OR NOT arg_MODULE)
        message(FATAL_ERROR "zc_reload_host(${target}): HOST and MODULE are needed")
    endif()
    if(CMAKE_VERSION VERSION_LESS 3.20)
        message(FATAL_ERROR "zc_reload_host needs CMake 3.20, for the DEPFILE of add_custom_command")
    endif()
    if(NOT arg_ZC)
        set(arg_ZC zc)
    endif()
    find_program(zc_reload_zc_${target} "${arg_ZC}" REQUIRED)
    set(zc "${zc_reload_zc_${target}}")
    execute_process(COMMAND "${zc}" --tcc-dir OUTPUT_VARIABLE tcc_dir
                    OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
    file(TO_CMAKE_PATH "${tcc_dir}" tcc_dir) # on Windows zc prints it with backslashes

    get_filename_component(host "${arg_HOST}" ABSOLUTE)
    get_filename_component(module "${arg_MODULE}" ABSOLUTE)
    get_filename_component(module_stem "${module}" NAME_WE)
    get_filename_component(host_stem "${host}" NAME_WE)
    set(dir "${CMAKE_CURRENT_BINARY_DIR}/zc_reload/${target}")
    set(host_c "${dir}/${host_stem}.c")

    # the paths header: the flags as one string, with C's quotes and backslashes escaped
    string(JOIN " " ZC_RELOAD_ZC_FLAGS ${arg_ZC_FLAGS})
    set(ZC_RELOAD_MODULE "${module}")
    set(ZC_RELOAD_C "${dir}/${module_stem}_reload.c")
    set(ZC_RELOAD_ZC "${zc}")
    foreach(var ZC_RELOAD_MODULE ZC_RELOAD_C ZC_RELOAD_ZC ZC_RELOAD_ZC_FLAGS)
        string(REPLACE "\\" "\\\\" ${var} "${${var}}")
        string(REPLACE "\"" "\\\"" ${var} "${${var}}")
    endforeach()
    file(CONFIGURE OUTPUT "${dir}/reload_paths.h" CONTENT [[
// Written by zc_reload_host (ZcReload.cmake) at configure time: not to edit.
#define ZC_RELOAD_MODULE "@ZC_RELOAD_MODULE@"
#define ZC_RELOAD_C "@ZC_RELOAD_C@"
#define ZC_RELOAD_ZC "@ZC_RELOAD_ZC@"
#define ZC_RELOAD_ZC_FLAGS "@ZC_RELOAD_ZC_FLAGS@"
]] @ONLY)

    # The host's C. zc alone knows the files the host imports, and a change to any of them
    # changes the C: zc lists what it read (--depfile), and the build runs it again when one of
    # those changed, or zc itself. CMP0116: the list's paths are read as zc wrote them.
    cmake_policy(PUSH)
    cmake_policy(SET CMP0116 NEW)
    add_custom_command(OUTPUT "${host_c}"
                       COMMAND "${CMAKE_COMMAND}" -E make_directory "${dir}"
                       COMMAND "${zc}" transpile -q ${arg_ZC_FLAGS} -I "${dir}" "${host}" -o "${host_c}"
                               --depfile "${host_c}.d"
                       DEPENDS "${host}" "${dir}/reload_paths.h" "${zc}"
                       DEPFILE "${host_c}.d"
                       WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
                       COMMENT "zc: ${arg_HOST} (hot reload host)"
                       VERBATIM)
    cmake_policy(POP)
    add_executable(${target} "${host_c}")
    target_include_directories(${target} PRIVATE "${dir}" "${tcc_dir}")
    if(WIN32)
        target_link_options(${target} PRIVATE "LINKER:--export-all-symbols")
    else()
        target_link_options(${target} PRIVATE -rdynamic)
    endif()
    target_link_libraries(${target} PRIVATE "${tcc_dir}/libtcc.a" ${CMAKE_DL_LIBS} pthread m)
endfunction()
