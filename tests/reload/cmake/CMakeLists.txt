# ZcReload.cmake's check (tests/scripts/run_reload_cmake_test.sh): a host built by
# zc_reload_host loads a module, edits it, and sees the edit after poll().
cmake_minimum_required(VERSION 3.21)
project(zc_reload_cmake_test LANGUAGES C)
set(ZENC_CMAKE_DIR "" CACHE PATH "The directory ZcReload.cmake is in")
set(TEST_ZC "zc" CACHE FILEPATH "The zc to test")
set(TEST_MODULE "" CACHE FILEPATH "The module: a copy, which the host rewrites")
include("${ZENC_CMAKE_DIR}/ZcReload.cmake")
zc_reload_host(reload_cmake_host HOST host.zc MODULE "${TEST_MODULE}" ZC "${TEST_ZC}"
               ZC_FLAGS -I "${CMAKE_CURRENT_SOURCE_DIR}/include")
