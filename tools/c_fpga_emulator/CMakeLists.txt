cmake_minimum_required(VERSION 4.3)
project(Emulator C)

set(CMAKE_C_STANDARD 99)

add_executable(Emulator main.c
        structs.h)
