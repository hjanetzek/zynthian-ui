cmake_minimum_required(VERSION 3.20)
project(zynmod C)

# The native modulation renderer (docs/zynmod.md): a JACK client, C11 atomics
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)

link_directories(/usr/local/lib)

add_library(zynmod SHARED zynmod.c zynmod.h zynmod_zm.c zynmod_zm.h zynmod_voices.c zynmod_voices.h zynmod_arp.c zynmod_arp.h)
add_definitions(-Werror)
# -ffp-contract=off: no fused multiply-adds (aarch64 contracts by default), so the ZM maths round as
# Python's (zyngine/zynmod_modulators.py) and the parity holds on every target
target_compile_options(zynmod PRIVATE -Wall -Wmisleading-indentation -ffp-contract=off)
target_link_libraries(zynmod jack m pthread)

install(TARGETS zynmod LIBRARY DESTINATION lib)
