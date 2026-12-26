//! Kollab app: the desktop menu bar app, or the phone app shell (#369).

#[cfg(mobile)]
use tauri::Manager;
#[cfg(mobile)]
use tauri_plugin_opener::OpenerExt;

#[cfg(desktop)]
mod desktop;

#[cfg(any(mobile, test))]
mod phone_nav;

// The updater reaches these through `crate::`, as it did when it lived in main.rs.
#[cfg(desktop)]
pub(crate) use desktop::{open_external, resume_after_update, stop_for_update};

// The link screen, where a loader error sends the phone to scan a new QR code (#369).
#[cfg(target_os = "android")]
const RELINK: &str = "http://tauri.localhost/?relink";
#[cfg(target_os = "ios")]
const RELINK: &str = "tauri://localhost/?relink";

/// Opens a link in the phone's browser. The link handlers run on the main thread, and on Android `open_url` waits for
/// that same thread: called there, it freezes the app (#3404).
#[cfg(mobile)]
fn open_outside(app: &tauri::AppHandle, url: &tauri::Url) {
    let (app, url) = (app.clone(), url.clone());
    std::thread::spawn(move || {
        if let Err(error) = app.opener().open_url(url.as_str(), None::<&str>) {
            eprintln!("kollab-phone: could not open {url} externally: {error}");
        }
    });
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    #[cfg(desktop)]
    desktop::run();
    #[cfg(mobile)]
    tauri::Builder::default()
        .plugin(tauri_plugin_barcode_scanner::init())
        .plugin(tauri_plugin_biometric::init())
        // Its own click handler cancels a link's tap and calls a command this app does not allow, so the link would do
        // nothing. Without it the tap reaches on_new_window below (#3379).
        .plugin(tauri_plugin_opener::Builder::new().open_js_links_on_click(false).build())
        .setup(|app| {
            let navigation_handle = app.handle().clone();
            let new_window_handle = app.handle().clone();
            let window = tauri::WebviewWindowBuilder::new(app, "main", tauri::WebviewUrl::default())
                // The page's own #101215. Without it iOS shows the system white until the page draws.
                .background_color(tauri::window::Color(16, 18, 21, 255))
                .on_navigation(move |url| match phone_nav::classify_navigation(url) {
                    phone_nav::NavigationDecision::Stay => true,
                    phone_nav::NavigationDecision::OpenOutside => {
                        open_outside(&navigation_handle, url);
                        false
                    }
                    phone_nav::NavigationDecision::Block => false,
                })
                .on_new_window(move |url, _features| {
                    if phone_nav::classify_navigation(&url)
                        == phone_nav::NavigationDecision::OpenOutside
                    {
                        open_outside(&new_window_handle, &url);
                    }
                    tauri::webview::NewWindowResponse::Deny
                })
                .initialization_script(format!(
                    "window.__KOLLAB_APP__ = {{ relink() {{ location.replace({RELINK:?}); }} }};"
                ));
            // The arrows and Done bar covers the terminal's last line. A tap outside the field closes the keyboard.
            #[cfg(target_os = "ios")]
            let window = window.with_input_accessory_view_builder(|_webview| None);
            window.build()?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while running the Kollab phone app")
        .run(|app, event| {
            // The phone's own camera read a pairing code and opened Kollab with it (#3515). When that started the app, the
            // page's script has not run yet, so the link waits in the session storage and the script looks there.
            if let tauri::RunEvent::Opened { urls } = event {
                if let (Some(link), Some(window)) = (phone_nav::first_https(&urls), app.get_webview_window("main")) {
                    let script = format!(
                        "sessionStorage.setItem('kollab.phone.opened-link', {:?}); window.dispatchEvent(new Event('kollab:opened-link'))",
                        link.as_str()
                    );
                    if let Err(error) = window.eval(script) {
                        eprintln!("kollab-phone: could not hand over the opened link: {error}");
                    }
                }
            }
        });
}
