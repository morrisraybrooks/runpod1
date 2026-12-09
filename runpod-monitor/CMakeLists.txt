cmake_minimum_required(VERSION 3.16)
project(runpod-monitor LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_AUTOMOC ON)

# Qt 5, matching jetson-monitor. Qt 6.10 is also on this box, but the two apps
# are deliberately twins -- sharing Theme.cpp verbatim only works while they
# share a Qt major version.
find_package(Qt5 REQUIRED COMPONENTS Widgets Network Test)

# Everything but main.cpp lives in a static lib so the tests link the real
# classes rather than recompiling them. Same shape as jetson-monitor.
add_library(runpod-monitor-lib STATIC
    MainWindow.cpp
    MainWindow.h
    RunpodApi.cpp
    RunpodApi.h
    Config.cpp
    Config.h
    ImagePod.cpp
    ImagePod.h
    PodSlot.cpp
    PodSlot.h
    Ui.h
    Slots.h
    Theme.cpp
    Theme.h
)
target_link_libraries(runpod-monitor-lib PUBLIC Qt5::Widgets Qt5::Network)
target_include_directories(runpod-monitor-lib PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})

add_executable(runpod-monitor main.cpp)
target_link_libraries(runpod-monitor PRIVATE runpod-monitor-lib)

enable_testing()
add_subdirectory(tests)

# Dev-only: render the UI offscreen to a PNG for layout review.
add_executable(rp-shot tools_shot.cpp)
target_link_libraries(rp-shot PRIVATE runpod-monitor-lib)

# Dev-only: print the create-pod body, so a live test uses the real code path.
add_executable(rp-body tools_body.cpp)
target_link_libraries(rp-body PRIVATE runpod-monitor-lib)
