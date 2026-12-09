add_executable(test_config test_config.cpp)
target_link_libraries(test_config PRIVATE runpod-monitor-lib Qt5::Test)
add_test(NAME config COMMAND test_config)

add_executable(test_imagepod test_imagepod.cpp)
target_link_libraries(test_imagepod PRIVATE runpod-monitor-lib Qt5::Test)
add_test(NAME imagepod COMMAND test_imagepod)

add_executable(test_slots test_slots.cpp)
target_link_libraries(test_slots PRIVATE runpod-monitor-lib Qt5::Test)
add_test(NAME slots COMMAND test_slots)
