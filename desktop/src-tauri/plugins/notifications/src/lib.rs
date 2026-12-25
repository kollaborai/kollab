use tauri::{plugin::{Builder, TauriPlugin}, Runtime};

tauri::ios_plugin_binding!(init_plugin_kollab_notifications);

pub fn init<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("kollab-notifications")
        .setup(|_app, api| {
            api.register_ios_plugin(init_plugin_kollab_notifications)?;
            Ok(())
        })
        .build()
}
