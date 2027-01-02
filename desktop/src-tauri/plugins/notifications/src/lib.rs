use tauri::{plugin::{Builder, TauriPlugin}, Runtime};

#[cfg(target_os = "ios")]
tauri::ios_plugin_binding!(init_plugin_kollab_notifications);

pub fn init<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("kollab-notifications")
        .setup(|_app, api| {
            #[cfg(target_os = "ios")]
            api.register_ios_plugin(init_plugin_kollab_notifications)?;
            #[cfg(target_os = "android")]
            api.register_android_plugin("ai.kollabor.notifications", "NotificationsPlugin")?;
            Ok(())
        })
        .build()
}
