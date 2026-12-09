# ZcReload.cmake's check (tests/scripts/run_reload_cmake_test.py): a host built by
# zc_reload_host loads a module, edits it, and sees the edit after poll(). The host imports
# host_dep.zc from TEST_IMPORT_DIR, a copy of dep/host_dep.zc the check edits: the next build must see that too.
cmake_minimum_required(VERSION 3.21)
project(zc_reload_cmake_test LANGUAGES C)
set(ZENC_CMAKE_DIR "" CACHE PATH "The directory ZcReload.cmake is in")
set(TEST_ZC "zc" CACHE FILEPATH "The zc to test")
set(TEST_MODULE "" CACHE FILEPATH "The module: a copy, which the host rewrites")
set(TEST_IMPORT_DIR "" CACHE PATH "Where host_dep.zc is: a copy, which the check rewrites")
include("${ZENC_CMAKE_DIR}/ZcReload.cmake")
zc_reload_host(reload_cmake_host HOST host.zc MODULE "${TEST_MODULE}" ZC "${TEST_ZC}"
               ZC_FLAGS -I "${CMAKE_CURRENT_SOURCE_DIR}/include" -I "${TEST_IMPORT_DIR}")
