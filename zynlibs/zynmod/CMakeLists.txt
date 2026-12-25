cmake_minimum_required(VERSION 3.20)
project(zynmod C)

# The native modulation renderer (docs/zynmod.md): a JACK client, C11 atomics
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)

link_directories(/usr/local/lib)

# zynmpe (../zynmpe, docs/zynmpe.md): the MPE zones, decoder, voice allocators and encoder, compiled in
set(ZYNMPE_DIR ${CMAKE_CURRENT_SOURCE_DIR}/../zynmpe)
set(ZYNMPE_SOURCES ${ZYNMPE_DIR}/mpe_zones.c ${ZYNMPE_DIR}/mpe_decode.c ${ZYNMPE_DIR}/mpe_alloc.c ${ZYNMPE_DIR}/mpe_encode.c
    ${ZYNMPE_DIR}/mpe_ump.c)
add_library(zynmod SHARED zynmod.c zynmod.h zynmod_zm.c zynmod_zm.h zynmod_arp.c zynmod_arp.h ${ZYNMPE_SOURCES})
target_include_directories(zynmod PRIVATE ${ZYNMPE_DIR} ${CMAKE_CURRENT_SOURCE_DIR}/..)
add_definitions(-Werror)
# -ffp-contract=off: no fused multiply-adds (aarch64 contracts by default), so the ZM maths round as
# Python's (zyngine/zynmod_modulators.py) and the parity holds on every target
target_compile_options(zynmod PRIVATE -Wall -Wmisleading-indentation -ffp-contract=off)
target_link_libraries(zynmod jack m pthread)

install(TARGETS zynmod LIBRARY DESTINATION lib)
