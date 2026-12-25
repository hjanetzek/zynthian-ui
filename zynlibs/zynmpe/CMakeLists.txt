cmake_minimum_required(VERSION 3.20)
project(zynmpe C)

# zynmpe, the shared MPE library (docs/zynmpe.md): zones, decoding, voice allocation, encoding, UMP records. A static library
# (position-independent: linked into shared libraries); zynmod compiles its sources itself (ZYNMPE_SOURCES)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)

set(ZYNMPE_SOURCES mpe_zones.c mpe_decode.c mpe_alloc.c mpe_encode.c mpe_ump.c)
add_library(zynmpe STATIC ${ZYNMPE_SOURCES} mpe_zones.h mpe_decode.h mpe_alloc.h mpe_encode.h mpe_ump.h)
set_target_properties(zynmpe PROPERTIES POSITION_INDEPENDENT_CODE ON)
# (mpe_ump: zynring.h, in zynlibs)
target_include_directories(zynmpe PUBLIC ${CMAKE_CURRENT_SOURCE_DIR} ${CMAKE_CURRENT_SOURCE_DIR}/..)
add_definitions(-Werror)
# -ffp-contract=off: no fused multiply-adds (aarch64 contracts by default), as zynmod (the bend maths round the same
# on every target)
target_compile_options(zynmpe PRIVATE -Wall -Wextra -Wmisleading-indentation -ffp-contract=off)
target_link_libraries(zynmpe m)
