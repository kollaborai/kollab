fn main() {
    // The last two are Tauri's own: the page cannot hear a tap without them.
    tauri_plugin::Builder::new(&["available", "enable", "open_settings", "take_opened", "forget", "register_listener", "remove_listener"])
        .ios_path("ios")
        .android_path("android")
        .build();
}
