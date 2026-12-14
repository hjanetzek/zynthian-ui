cmake_minimum_required(VERSION 3.20)
project(zyntpi C)

# The writer side of jalv's timed automation (tpi.h, C11 atomics)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)

add_library(zyntpi SHARED zyntpi.c)
add_definitions(-Werror)
target_compile_options(zyntpi PRIVATE -Wall -Wmisleading-indentation)
target_link_libraries(zyntpi m)

install(TARGETS zyntpi LIBRARY DESTINATION lib)
