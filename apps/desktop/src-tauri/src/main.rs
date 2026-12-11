// No console window next to the application in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    trameo_lib::run();
}
