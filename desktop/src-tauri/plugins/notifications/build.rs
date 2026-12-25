fn main() {
    tauri_plugin::Builder::new(&["enable", "open_settings", "take_opened", "forget"])
        .ios_path("ios")
        .build();
}
