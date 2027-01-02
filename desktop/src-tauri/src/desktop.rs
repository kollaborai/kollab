//! Kollab desktop: a menu bar app that owns a local Kollab runtime.
//!
//! On launch it attaches to a web UI already answering on KOLLAB_WEBUI_PORT
//! (default 8080), or starts `kollab --web-ui` from the newer of the bundled
//! sidecar and an installed CLI. Closing the window hides it to the menu bar;
//! only Quit stops the runtime the app started, and it asks first.

// A release build on Windows is a GUI program: no console window behind it.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::sync::atomic::{AtomicU16, Ordering};
#[cfg(target_os = "macos")]
use std::sync::OnceLock;
use std::time::{Duration, Instant};

use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::TrayIconBuilder;
use tauri::webview::{NewWindowResponse, PageLoadEvent};
use tauri::{
    AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent, Wry,
};
#[cfg(target_os = "macos")]
use tauri::ActivationPolicy;
use tauri_plugin_autostart::{MacosLauncher, ManagerExt as _};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind, MessageDialogResult};
#[cfg(target_os = "macos")]
use objc2::{rc::Retained, runtime::{AnyObject, ClassBuilder, Sel}, class, msg_send, sel};
use tauri_plugin_window_state::StateFlags;

#[path = "updater.rs"]
mod updater;

/// How long a spawned web UI gets to answer before the error page shows.
const START_TIMEOUT: Duration = Duration::from_secs(30);

/// The bundled status page (loading, install, error). Tauri serves the app's own
/// files from tauri://localhost on macOS and Linux, and from http://tauri.localhost
/// on Windows, where WebView2 has no custom schemes.
#[cfg(not(windows))]
const STATUS_PAGE: &str = "tauri://localhost/index.html";
#[cfg(windows)]
const STATUS_PAGE: &str = "http://tauri.localhost/index.html";

/// CreateProcess: a console program started by this GUI app gets no console window.
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum DesktopChannel {
    Stable,
    Nightly,
}

impl DesktopChannel {
    fn from_version(version: &str) -> Self {
        if version.contains(".dev") || version.contains("-dev.") {
            Self::Nightly
        } else {
            Self::Stable
        }
    }

    fn name(self) -> &'static str {
        match self {
            Self::Stable => "stable",
            Self::Nightly => "nightly",
        }
    }

    fn webui_port(self) -> u16 {
        if self == Self::Nightly {
            return self.default_webui_port();
        }
        std::env::var("KOLLAB_WEBUI_PORT")
            .ok()
            .and_then(|port| port.parse::<u16>().ok())
            .filter(|port| *port != 0)
            .unwrap_or_else(|| self.default_webui_port())
    }

    fn default_webui_port(self) -> u16 {
        match self {
            Self::Stable => 8080,
            Self::Nightly => 8081,
        }
    }

    fn engine_port(self) -> u16 {
        if self == Self::Nightly {
            return self.default_engine_port();
        }
        std::env::var("KOLLAB_ENGINE_PORT")
            .ok()
            .and_then(|port| port.parse::<u16>().ok())
            .filter(|port| *port != 0)
            .unwrap_or_else(|| self.default_engine_port())
    }

    fn default_engine_port(self) -> u16 {
        match self {
            Self::Stable => 7433,
            // Stable's engine search occupies 7433-7442.
            Self::Nightly => 7443,
        }
    }
}

fn desktop_channel() -> DesktopChannel {
    match std::env::var("KOLLAB_DESKTOP_CHANNEL").as_deref() {
        Ok("nightly") => DesktopChannel::Nightly,
        _ => DesktopChannel::Stable,
    }
}

fn window_title(version: &str) -> String {
    let channel = DesktopChannel::from_version(version);
    format!(
        "Kollab {} · {version}",
        if channel == DesktopChannel::Nightly { "Nightly" } else { "Stable" }
    )
}

/// Reports the page title and whether the React root rendered, once it has or
/// after 10 s, by navigating to `kollab-desktop://report?...`, which
/// `on_navigation` logs and cancels. No IPC, so it works on the web UI's origin.
const REPORT_JS: &str = r#"(() => {
  const root = document.getElementById('root');
  let sent = false;
  const report = () => {
    if (sent) return;
    sent = true;
    const rendered = !!(root && root.childElementCount);
    location.href = 'kollab-desktop://report?' + new URLSearchParams({ title: document.title, rendered });
  };
  if (!root || root.childElementCount) return report();
  new MutationObserver(report).observe(root, { childList: true });
  setTimeout(report, 10000);
})();"#;

/// Tells the web UI it runs in this window, so it can hand over what only the app
/// can do: its update banner a Kollab.app update, and on a Mac its voice notice the
/// microphone settings, because macOS asks for the microphone only once (#3627).
#[cfg(not(target_os = "macos"))]
const DESKTOP_JS: &str = "window.kollabDesktop = { update: 'kollab-desktop://update' };";
#[cfg(target_os = "macos")]
const DESKTOP_JS: &str = "window.kollabDesktop = { update: 'kollab-desktop://update', \
     microphone: 'kollab-desktop://microphone' };";
#[cfg(target_os = "macos")]
const MICROPHONE_SETTINGS: &str =
    "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone";

/// Whether the page followed one of the links in `DESKTOP_JS`.
fn page_asks_for(url: &Url, what: &str) -> bool {
    url.scheme() == "kollab-desktop" && url.host_str() == Some(what)
}

/// Startup and Retry share one operation. Spawn admission and publishing happen
/// under this same lock, so closing it cannot leave a late, untracked child.
struct Runtime<C> {
    owned: Option<C>,
    operation: Option<u64>,
    next_id: u64,
    closing: bool,
    quit_prompt: Option<u64>,
    exit_worker: bool,
    exit_ready: bool,
    /// Boot saw the web UI answer; the watcher takes this as "was up" even when the
    /// runtime died before its own first look (#1123).
    came_up: bool,
}

#[derive(Debug, PartialEq)]
enum Quit {
    Ignore,
    Exit,
    Confirm(u64),
}

impl<C> Default for Runtime<C> {
    fn default() -> Self {
        Self { owned: None, operation: None, next_id: 0, closing: false, quit_prompt: None,
            exit_worker: false, exit_ready: false, came_up: false }
    }
}

impl<C> Runtime<C> {
    fn begin(&mut self) -> Option<u64> {
        if self.closing || self.operation.is_some() { return None; }
        self.next_id += 1;
        self.operation = Some(self.next_id);
        self.operation
    }

    fn current(&self, operation: u64) -> bool {
        !self.closing && self.operation == Some(operation)
    }

    fn spawn(&mut self, operation: u64, spawn: impl FnOnce() -> std::io::Result<C>) -> std::io::Result<bool> {
        if !self.current(operation) { return Ok(false); }
        if self.owned.is_some() { return Err(std::io::Error::other("the previous runtime has not stopped")); }
        self.owned = Some(spawn()?);
        Ok(true)
    }

    fn mark_up(&mut self) {
        self.came_up = true;
    }

    fn take_up(&mut self) -> bool {
        std::mem::take(&mut self.came_up)
    }

    fn finish(&mut self, operation: u64) {
        if self.operation == Some(operation) { self.operation = None; }
    }

    fn close(&mut self) {
        self.closing = true;
        self.operation = None;
        self.quit_prompt = None;
    }

    fn finish_exit(&mut self, stopped: bool) -> bool {
        self.exit_worker = false;
        self.exit_ready = stopped && self.owned.is_none();
        if !self.exit_ready { self.closing = false; }
        self.exit_ready
    }

    fn request_quit(&mut self) -> Quit {
        if self.closing || self.quit_prompt.is_some() { return Quit::Ignore; }
        if self.owned.is_none() && self.operation.is_none() {
            self.close();
            return Quit::Exit;
        }
        self.next_id += 1;
        self.quit_prompt = Some(self.next_id);
        Quit::Confirm(self.next_id)
    }

    fn confirm_quit(&mut self, prompt: u64, quit: bool) -> bool {
        if self.closing || self.quit_prompt != Some(prompt) { return false; }
        self.quit_prompt = None;
        if quit { self.close(); }
        quit
    }
}

#[derive(Default)]
struct Spawned(Mutex<Runtime<Child>>);

/// After launch the app keeps looking at the web UI (#1123): the runtime died
/// (another program stopped everything on the engine port) and the window kept a
/// page that could not load anything until Kollab was quit and reopened.
const WATCH_EVERY: Duration = Duration::from_secs(5);
/// Failed looks in a row before the web UI counts as gone (a busy one answers late, not never).
const DOWN_LOOKS: u32 = 3;
const RESTART_LIMIT: usize = 3;
const RESTART_WINDOW: Duration = Duration::from_secs(600);

#[derive(Debug, PartialEq, Clone, Copy)]
enum Watched {
    Nothing,
    Restart,
    GiveUp,
}

fn should_start_boot(watched: Watched) -> bool {
    matches!(watched, Watched::Restart)
}

/// When a web UI that was answering has gone away. Only a web UI seen up counts:
/// before that, and after a restart until it answers again, the boot pages own the window.
#[derive(Default)]
struct Watch {
    seen_up: bool,
    down: u32,
    restarts: Vec<Instant>,
}

impl Watch {
    fn observe(&mut self, up: bool, now: Instant) -> Watched {
        if up {
            self.seen_up = true;
            self.down = 0;
            return Watched::Nothing;
        }
        if !self.seen_up {
            return Watched::Nothing;
        }
        self.down += 1;
        if self.down < DOWN_LOOKS {
            return Watched::Nothing;
        }
        self.seen_up = false;
        self.down = 0;
        self.restarts.retain(|t| now.duration_since(*t) < RESTART_WINDOW);
        if self.restarts.len() >= RESTART_LIMIT {
            return Watched::GiveUp;
        }
        self.restarts.push(now);
        Watched::Restart
    }
}

/// Restarts a runtime this app owns when its web UI stops answering. A web UI the
/// app only attached to (started in a terminal) is not replaced behind its owner's
/// back: the window shows the error page with Retry, and returns by itself when
/// that web UI answers again.
fn watch_runtime(app: AppHandle) {
    let channel = desktop_channel();
    let mut watch = Watch::default();
    let mut error_shown = false;
    loop {
        std::thread::sleep(WATCH_EVERY);
        let came_up = {
            let state = app.state::<Spawned>();
            let mut runtime = state.0.lock().unwrap();
            if runtime.closing || runtime.quit_prompt.is_some() || runtime.operation.is_some() {
                continue; // booting, retrying or quitting: those own the window
            }
            runtime.take_up()
        };
        if came_up {
            watch.observe(true, Instant::now());
        }
        let found_url = running_webui_url(channel);
        let up = found_url.is_some();
        let url = found_url.unwrap_or_else(ui_url);
        if up {
            ACTIVE_WEBUI_PORT.store(url.port().unwrap_or(channel.webui_port()), Ordering::Relaxed);
        }
        if up && error_shown {
            error_shown = false;
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.navigate(url.clone());
            }
        }
        let watched = watch.observe(up, Instant::now());
        if should_start_boot(watched) {
            eprintln!("kollab-desktop: the web UI stopped answering; restarting the runtime");
            start_boot(&app, true);
        } else if watched == Watched::GiveUp {
            eprintln!("kollab-desktop: the web UI stopped answering; showing the error page");
            if let Some(win) = app.get_webview_window("main") {
                show_status(&win, "error", "Kollab stopped answering. Choose Retry to start it again.", "");
                error_shown = true;
            }
        }
    }
}

/// The tray's "Launch at Login" item, so its check mark follows the real setting.
struct LoginItem(CheckMenuItem<Wry>);

fn ui_url() -> Url {
    let channel = desktop_channel();
    let port = ACTIVE_WEBUI_PORT.load(Ordering::Relaxed);
    let port = if port == 0 { channel.webui_port() } else { port };
    format!("http://127.0.0.1:{port}/").parse().expect("valid url")
}

static ACTIVE_WEBUI_PORT: AtomicU16 = AtomicU16::new(0);

fn webui_ports(first: u16, fixed: bool) -> impl Iterator<Item = u16> {
    (first..=u16::MAX).take(if fixed { 1 } else { 20 })
}

fn running_webui_url(channel: DesktopChannel) -> Option<Url> {
    let active = ACTIVE_WEBUI_PORT.load(Ordering::Relaxed);
    let fixed = channel == DesktopChannel::Stable && std::env::var_os("KOLLAB_WEBUI_PORT").is_some();
    // Probe the active listener first so normal watchdog checks stay on one port.
    let ports = webui_ports(channel.webui_port(), fixed);
    std::iter::once(active)
        .filter(|port| *port != 0)
        .chain(ports.filter(|port| *port != active))
        .filter_map(|port| format!("http://127.0.0.1:{port}/").parse().ok())
        .find(|url| webui_running(url, channel))
}

/// True when a Kollab web UI answers at `url`: its /openapi.json is titled
/// "Kollab WebUI", the same check `kollab --web-ui` makes before it starts one.
fn webui_running(url: &Url, channel: DesktopChannel) -> bool {
    let Ok(addr) = format!("127.0.0.1:{}", url.port().unwrap_or(80)).parse::<SocketAddr>() else {
        return false;
    };
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(1)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let mut response = Vec::new();
    if stream.write_all(b"GET /openapi.json HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n").is_err()
        || stream.read_to_end(&mut response).is_err()
    {
        return false;
    }
    let response = String::from_utf8_lossy(&response);
    let Some((_, body)) = response.split_once("\r\n\r\n") else {
        return false;
    };
    serde_json::from_str::<serde_json::Value>(body).is_ok_and(|v| {
        v["info"]["title"] == "Kollab WebUI"
            && v["info"]["x-kollab-channel"] == channel.name()
    })
}

/// A helper process for this GUI app: on Windows it must not flash a console window.
#[cfg(windows)]
fn hidden(mut command: Command) -> Command {
    command.creation_flags(CREATE_NO_WINDOW);
    command
}

#[cfg(not(windows))]
fn hidden(command: Command) -> Command {
    command
}

/// A command for kollab, or for the shell that finds it, without the AppImage's
/// environment. The AppImage's AppRun points PYTHONHOME, PYTHONPATH and
/// LD_LIBRARY_PATH into the mounted image; a kollab runtime started with them
/// looks for its standard library there and dies with "No module named
/// 'encodings'", so neither the bundled nor an installed kollab ever started.
fn child_command(program: impl AsRef<std::ffi::OsStr>) -> Command {
    without_appimage_env(hidden(Command::new(program)))
}

/// `command` without what AppRun added to this process's environment; unchanged
/// outside an AppImage. The browser opener needs this too: a browser started
/// with the image's LD_LIBRARY_PATH loads the image's libraries.
fn without_appimage_env(mut command: Command) -> Command {
    if let Some(appdir) = std::env::var_os("APPDIR").filter(|dir| !dir.is_empty()) {
        let vars = std::env::vars_os();
        for (name, value) in appimage_env_changes(&appdir, vars) {
            match value {
                Some(value) => command.env(name, value),
                None => command.env_remove(name),
            };
        }
    }
    command
}

/// What a child must not inherit from the AppImage mounted at `appdir`: a path
/// list keeps its entries outside the image, any other value pointing into the
/// image is dropped, and so is APPIMAGE, which tells a program it runs from one.
/// `None` removes the variable.
fn appimage_env_changes(
    appdir: impl AsRef<std::ffi::OsStr>,
    vars: impl Iterator<Item = (std::ffi::OsString, std::ffi::OsString)>,
) -> Vec<(std::ffi::OsString, Option<std::ffi::OsString>)> {
    let appdir = Path::new(appdir.as_ref());
    vars.filter_map(|(name, value)| {
        if name == std::ffi::OsStr::new("APPIMAGE") {
            return Some((name, None));
        }

        let mut found_image_path = false;
        let kept: Vec<_> = std::env::split_paths(&value)
            .filter(|entry| !entry.as_os_str().is_empty())
            .filter(|entry| {
                if entry.starts_with(appdir) {
                    found_image_path = true;
                    false
                } else {
                    true
                }
            })
            .collect();
        if !found_image_path {
            return None;
        }

        let changed = if kept.is_empty() {
            None
        } else {
            std::env::join_paths(kept).ok()
        };
        Some((name, changed))
    })
    .collect()
}

/// The user's home folder, where a spawned runtime starts.
fn home_dir() -> String {
    std::env::var("HOME").or_else(|_| std::env::var("USERPROFILE")).unwrap_or_else(|_| "/".into())
}

/// The version `kollab --version` prints ("<name> X.Y.Z"), or None if it doesn't run.
/// A runtime that fails is logged, so "no kollab found" beside a bundled runtime says why.
fn kollab_version(bin: &Path) -> Option<Vec<u32>> {
    let out = match child_command(bin).arg("--version").stdin(Stdio::null()).output() {
        Ok(out) => out,
        Err(error) => {
            eprintln!("kollab-desktop: {} --version did not start: {error}", bin.display());
            return None;
        }
    };
    let text = String::from_utf8_lossy(&out.stdout);
    let version = text.split_whitespace().last().and_then(|word| {
        word.split('.')
            .map(|part| part.chars().take_while(char::is_ascii_digit).collect::<String>().parse().ok())
            .collect()
    });
    if version.is_none() {
        let errors = String::from_utf8_lossy(&out.stderr);
        let errors = errors.trim();
        let tail = &errors[errors.char_indices().rev().nth(2000).map_or(0, |(at, _)| at)..];
        eprintln!(
            "kollab-desktop: {} --version printed no version ({}): {text:?} {tail}",
            bin.display(),
            out.status
        );
    }
    version
}

fn kollab_is_nightly(bin: &Path) -> bool {
    let out = match child_command(bin).arg("--version").stdin(Stdio::null()).output() {
        Ok(out) => out,
        Err(_) => return false,
    };
    out.status.success() && is_nightly_runtime(&String::from_utf8_lossy(&out.stdout))
}

fn is_nightly_runtime(text: &str) -> bool {
    text.split_whitespace().last().is_some_and(|version| {
        version.contains(".dev") || version.contains("-dev.")
    })
}

/// macOS bundles a launcher beside an unpacked, signed Python runtime
/// (scripts/desktop_release.py stage), since codesign cannot sign a scie.
/// Linux and Windows keep the scie as opaque package data: nothing rewrites it.
fn bundled_kollab() -> Option<PathBuf> {
    #[cfg(target_os = "linux")]
    let path = linux_bundled_kollab(&std::env::current_exe().ok()?)?;
    #[cfg(target_os = "macos")]
    let path = macos_bundled_kollab(&std::env::current_exe().ok()?)?;
    #[cfg(windows)]
    let path = windows_bundled_kollab(&std::env::current_exe().ok()?)?;
    #[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
    let path = std::env::current_exe().ok()?.with_file_name("kollab");
    path.is_file().then_some(path)
}

/// The NSIS installer puts the app's resources beside kollab-desktop.exe;
/// scripts/desktop_release.py stage maps the scie to runtime\kollab.exe there.
#[cfg(any(windows, test))]
fn windows_bundled_kollab(executable: &Path) -> Option<PathBuf> {
    Some(executable.parent()?.join("runtime").join("kollab.exe"))
}

/// Kollab.app/Contents/MacOS/kollab-desktop -> Kollab.app/Contents/Resources/kollab,
/// the sh launcher that runs Resources/runtime/bin/python3.14 -m kollabor_cli_main.
#[cfg(any(target_os = "macos", test))]
fn macos_bundled_kollab(executable: &Path) -> Option<PathBuf> {
    Some(executable.parent()?.parent()?.join("Resources/kollab"))
}

/// Debian and AppImage share the usr/bin + usr/share package layout. Keeping
/// the scie outside linuxdeploy's ELF scan preserves its appended Python data.
#[cfg(any(target_os = "linux", test))]
fn linux_bundled_kollab(executable: &Path) -> Option<PathBuf> {
    Some(executable.parent()?.parent()?.join("share/kollab/runtime/kollab"))
}

/// A GUI app on Windows gets the user's PATH from Explorer, so `where` finds an
/// installed kollab; `uv tool install kollab` puts it in ~/.local/bin.
#[cfg(windows)]
fn installed_kollab() -> Option<PathBuf> {
    let from_path = hidden(Command::new("where.exe"))
        .arg("kollab.exe")
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .ok()
        .and_then(|out| {
            let text = String::from_utf8(out.stdout).ok()?;
            text.lines().map(str::trim).find(|line| !line.is_empty()).map(PathBuf::from)
        });
    let fallback = PathBuf::from(home_dir()).join(".local").join("bin").join("kollab.exe");
    from_path.into_iter().chain([fallback]).find(|p| p.is_file())
}

/// GUI apps don't get the shell's PATH: ask the login shell, then try the usual install spots.
#[cfg(not(windows))]
fn installed_kollab() -> Option<PathBuf> {
    let default_shell = if cfg!(target_os = "macos") { "/bin/zsh" } else { "/bin/sh" };
    let shell = std::env::var("SHELL").unwrap_or_else(|_| default_shell.into());
    let from_shell = child_command(shell)
        .args(["-lc", "command -v kollab"])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .ok()
        .and_then(|out| {
            let text = String::from_utf8(out.stdout).ok()?;
            text.lines().rev().map(str::trim).find(|l| l.starts_with('/')).map(PathBuf::from)
        });
    let home = home_dir();
    let fallbacks = [
        format!("{home}/.local/bin/kollab"),
        "/opt/homebrew/bin/kollab".into(),
        "/usr/local/bin/kollab".into(),
        #[cfg(target_os = "linux")]
        "/usr/bin/kollab".into(),
    ];
    from_shell
        .into_iter()
        .chain(fallbacks.into_iter().map(PathBuf::from))
        .find(|p| p.is_file())
}

/// The newer of the bundled and an installed kollab; the bundled one on a tie.
fn pick_kollab(channel: DesktopChannel) -> Option<PathBuf> {
    if channel == DesktopChannel::Nightly {
        return bundled_kollab()
            .filter(|path| kollab_is_nightly(path));
    }
    let versioned = |path: PathBuf| kollab_version(&path).map(|version| (version, path));
    let bundled = bundled_kollab().and_then(versioned);
    let installed = installed_kollab().and_then(versioned);
    eprintln!("kollab-desktop: bundled kollab {bundled:?}, installed kollab {installed:?}");
    match (bundled, installed) {
        (Some(bundled), Some(installed)) if installed.0 > bundled.0 => Some(installed.1),
        (Some(bundled), _) => Some(bundled.1),
        (None, installed) => installed.map(|(_, path)| path),
    }
}

/// The desktop app's own `--web-ui-hosts [IP[,IP...]]` argument: forwarded to
/// kollab so LAN exposure stays an explicit per-launch choice on the desktop
/// path too (#674). An explicitly empty value still forwards, as "localhost
/// only" overriding any KOLLAB_WEBUI_HOSTS the desktop process inherited.
fn webui_hosts_from_args<I>(args: I) -> Option<String>
where
    I: Iterator<Item = String>,
{
    let mut args = args;
    while let Some(arg) = args.next() {
        if let Some(value) = arg.strip_prefix("--web-ui-hosts=") {
            return Some(value.to_string());
        }
        if arg == "--web-ui-hosts" {
            return args.next();
        }
    }
    None
}

/// [`webui_hosts_from_args`] over this process's own arguments.
fn webui_hosts() -> Option<String> {
    webui_hosts_from_args(std::env::args().skip(1))
}

/// Bindable non-loopback addresses this desktop launch will expose the web UI
/// to: the explicit `--web-ui-hosts` value when given, otherwise the inherited
/// KOLLAB_WEBUI_HOSTS. Loopback is never exposure; addresses kollab refuses to
/// bind (public, unspecified, DNS names) never reach a socket, so they are not
/// exposure either — the startup error page already shows kollab's refusal.
fn exposure_notice(explicit: Option<&str>) -> Option<Vec<String>> {
    let spec = match explicit {
        Some(spec) => spec.to_string(),
        None => std::env::var("KOLLAB_WEBUI_HOSTS").ok()?,
    };
    let mut exposed: Vec<String> = Vec::new();
    for host in spec.split(',') {
        let Ok(ip) = host.trim().trim_matches(['[', ']']).parse::<std::net::IpAddr>() else { continue };
        let bindable = match ip {
            std::net::IpAddr::V4(v4) => v4.is_private() || v4.is_link_local(),
            std::net::IpAddr::V6(v6) => match v6.to_ipv4_mapped() {
                Some(v4) => v4.is_private() || v4.is_link_local(),
                None => v6.is_unique_local() || v6.is_unicast_link_local(),
            },
        };
        let text = ip.to_string();
        if !ip.is_loopback() && bindable && !exposed.contains(&text) {
            exposed.push(text);
        }
    }
    (!exposed.is_empty()).then_some(exposed)
}

/// Builds the `kollab --web-ui` command: its own session and process group
/// (on Windows, no console window, so `stop_child` can end its tree), its
/// output going to `log`.
fn webui_command(
    kollab: &Path,
    log: &Path,
    hosts: Option<&str>,
    channel: DesktopChannel,
) -> std::io::Result<Command> {
    let out = std::fs::File::create(log)?;
    let mut command = child_command(kollab);
    command
        .arg("--web-ui")
        .env("KOLLAB_WEBUI_NO_BROWSER", "1") // no browser tab: this window is the browser
        .env("PYTHONUNBUFFERED", "1") // so the error page shows the latest output
        .env("KOLLAB_DESKTOP_CHANNEL", channel.name())
        .env("KOLLAB_ENGINE_PORT", channel.engine_port().to_string())
        .current_dir(home_dir())
        .stdin(Stdio::null())
        .stdout(out.try_clone()?)
        .stderr(out);
    if channel == DesktopChannel::Nightly {
        // A Stable override inherited from the shell must not pin Nightly.
        command.env_remove("KOLLAB_WEBUI_PORT");
    } else if std::env::var_os("KOLLAB_WEBUI_PORT").is_some() {
        command.env("KOLLAB_WEBUI_PORT", channel.webui_port().to_string());
    }
    if let Some(hosts) = hosts {
        command.arg("--web-ui-hosts").arg(hosts);
    }
    // setsid: Quit signals the CLI, its engine and its UI server as one group.
    #[cfg(unix)]
    unsafe {
        command.pre_exec(|| match libc::setsid() {
            -1 => Err(std::io::Error::last_os_error()),
            _ => Ok(()),
        });
    }
    #[cfg(windows)]
    command.creation_flags(CREATE_NO_WINDOW);
    // Windows: stdin stays open until stop_child closes it, which asks the runtime to stop.
    #[cfg(windows)]
    command.stdin(Stdio::piped()).env("KOLLAB_STOP_ON_STDIN_EOF", "1");
    Ok(command)
}

/// Starts `kollab --web-ui`, forwarding the desktop app's `--web-ui-hosts`.
fn spawn_webui(
    kollab: &Path,
    log: &Path,
    hosts: Option<&str>,
    channel: DesktopChannel,
) -> std::io::Result<Child> {
    webui_command(kollab, log, hosts, channel)?.spawn()
}

fn show_status(win: &WebviewWindow, state: &str, log: &str, warn: &str) {
    let mut url: Url = STATUS_PAGE.parse().expect("valid url");
    url.query_pairs_mut().append_pair("state", state).append_pair("log", log);
    if !warn.is_empty() {
        url.query_pairs_mut().append_pair("warn", warn);
    }
    let _ = win.navigate(url);
}

fn while_current(app: &AppHandle, operation: u64, action: impl FnOnce()) -> bool {
    let current = app.state::<Spawned>().0.lock().unwrap().current(operation);
    if !current { return false; }
    // Tauri may dispatch this action to the UI thread. Never hold its state
    // lock while waiting for that thread, which also handles Quit callbacks.
    action();
    true
}

fn start_boot(app: &AppHandle, restart: bool) {
    let Some(operation) = app.state::<Spawned>().0.lock().unwrap().begin() else { return; };
    let app = app.clone();
    std::thread::spawn(move || {
        if restart && !stop_spawned(&app) {
            while_current(&app, operation, || {
                if let Some(win) = app.get_webview_window("main") {
                    show_status(&win, "error", "The previous runtime has not stopped. Retry after it exits.", "");
                }
            });
        } else {
            if restart {
                while_current(&app, operation, || {
                    if let Some(win) = app.get_webview_window("main") {
                        show_status(&win, "loading", "", "");
                    }
                });
            }
            boot(&app, operation);
        }
        app.state::<Spawned>().0.lock().unwrap().finish(operation);
    });
}

/// Attach to a running web UI, or start one and wait for it to answer.
fn boot(app: &AppHandle, operation: u64) {
    let Some(win) = app.get_webview_window("main") else {
        return;
    };
    let channel = desktop_channel();
    if let Some(url) = running_webui_url(channel) {
        ACTIVE_WEBUI_PORT.store(url.port().unwrap_or(channel.webui_port()), Ordering::Relaxed);
        eprintln!("kollab-desktop: attaching to the web UI at {url}");
        app.state::<Spawned>().0.lock().unwrap().mark_up();
        while_current(app, operation, || { let _ = win.navigate(url); });
        return;
    }
    let Some(kollab) = pick_kollab(channel) else {
        eprintln!("kollab-desktop: no kollab found, showing the install page");
        while_current(app, operation, || show_status(&win, "install", "", ""));
        return;
    };
    let notice = exposure_notice(webui_hosts().as_deref());
    let warn = notice.as_ref().map(|hosts| hosts.join(", ")).unwrap_or_default();
    let log = app
        .path()
        .app_log_dir()
        .unwrap_or_else(|_| std::env::temp_dir())
        .join("webui.log");
    let _ = std::fs::create_dir_all(log.parent().expect("log file has a folder"));
    let spawned = app.state::<Spawned>().0.lock().unwrap().spawn(operation, || {
        spawn_webui(&kollab, &log, webui_hosts().as_deref(), channel)
    });
    match spawned {
        Ok(true) => {
            eprintln!("kollab-desktop: started {} --web-ui", kollab.display());
            if notice.is_some() {
                while_current(app, operation, || show_status(&win, "loading", "", &warn));
            }
        }
        Ok(false) => return,
        Err(err) => {
            while_current(app, operation, || show_status(&win, "error", &format!("could not start {}: {err}", kollab.display()), ""));
            return;
        }
    }
    let deadline = Instant::now() + START_TIMEOUT;
    while Instant::now() < deadline {
        if !while_current(app, operation, || {}) { return; }
        if let Some(url) = running_webui_url(channel) {
            ACTIVE_WEBUI_PORT.store(url.port().unwrap_or(channel.webui_port()), Ordering::Relaxed);
            eprintln!("kollab-desktop: web UI is up at {url}");
            app.state::<Spawned>().0.lock().unwrap().mark_up();
            if notice.is_some() {
                while_current(app, operation, || show_status(&win, "running", "", &warn));
            } else {
                while_current(app, operation, || { let _ = win.navigate(url); });
            }
            return;
        }
        // WNOWAIT leaves even an exited leader reserved until cleanup. try_wait
        // here would reap it and make a cached process-group ID unsafe to signal.
        let exited = app.state::<Spawned>().0.lock().unwrap().owned.as_mut()
            .is_some_and(|child| child_exited(child).unwrap_or(true));
        if exited {
            break;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    eprintln!("kollab-desktop: the web UI did not answer, showing the error page");
    let text = std::fs::read_to_string(&log).unwrap_or_default();
    let lines: Vec<&str> = text.lines().collect();
    while_current(app, operation, || show_status(&win, "error", &lines[lines.len().saturating_sub(40)..].join("\n"), ""));
}

/// Stops the web UI this app started the way Ctrl+C would: SIGINT to its
/// process group, then SIGTERM if anything is left after 5 s.
fn stop_spawned(app: &AppHandle) -> bool {
    let state = app.state::<Spawned>();
    let mut runtime = state.0.lock().unwrap();
    let Some(child) = runtime.owned.as_mut() else { return true; };
    match stop_child(child) {
        Ok(true) => { runtime.owned = None; true }
        Ok(false) => {
            eprintln!("kollab-desktop: owned runtime remains after the cleanup deadline; no force used");
            false
        }
        Err(err) => {
            eprintln!("kollab-desktop: cannot verify/stop the owned runtime: {err}; no unverified signal sent");
            false
        }
    }
}

/// An unreaped direct child reserves its PID, including after it exits. Never
/// turn this observation into try_wait: freeing that PID before the last group
/// signal could target an unrelated process group that later reuses its number.
#[cfg(unix)]
fn child_exited(child: &Child) -> std::io::Result<bool> {
    let mut info: libc::siginfo_t = unsafe { std::mem::zeroed() };
    let result = unsafe {
        libc::waitid(libc::P_PID, child.id() as libc::id_t, &mut info,
            libc::WEXITED | libc::WNOHANG | libc::WNOWAIT)
    };
    if result != 0 { return Err(std::io::Error::last_os_error()); }
    #[cfg(target_os = "macos")]
    let pid = info.si_pid;
    #[cfg(target_os = "linux")]
    let pid = unsafe { info.si_pid() };
    Ok(pid != 0)
}

#[cfg(target_os = "macos")]
fn group_has_peers(group: libc::pid_t) -> std::io::Result<bool> {
    const PROC_PGRP_ONLY: u32 = 2; // sys/proc_info.h; libc exposes the function, not this constant.
    // libproc returns bytes. A full buffer is inconclusive, so hold rather than
    // reap the leader while an unseen group member could still be running.
    let mut pids = [0 as libc::pid_t; 1024];
    let capacity = std::mem::size_of_val(&pids);
    unsafe { *libc::__error() = 0; }
    let bytes = unsafe {
        libc::proc_listpids(PROC_PGRP_ONLY, group as u32,
            pids.as_mut_ptr().cast(), capacity as i32)
    };
    if bytes < 0 || (bytes == 0 && std::io::Error::last_os_error().raw_os_error() != Some(0)) {
        return Err(std::io::Error::last_os_error());
    }
    if bytes as usize >= capacity {
        return Err(std::io::Error::new(std::io::ErrorKind::WouldBlock, "process group listing is incomplete"));
    }
    Ok(pids[..bytes as usize / std::mem::size_of::<libc::pid_t>()]
        .iter().any(|pid| *pid > 0 && *pid != group))
}

/// Linux exposes process groups through /proc, not macOS libproc. The command
/// name may contain spaces and parentheses, so read fields only after its end.
#[cfg(all(unix, any(target_os = "linux", test)))]
fn stat_process_group(stat: &str) -> std::io::Result<libc::pid_t> {
    stat.rsplit_once(") ").and_then(|(_, fields)| fields.split_whitespace().nth(2))
        .and_then(|group| group.parse().ok())
        .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::InvalidData, "invalid /proc process stat"))
}

#[cfg(target_os = "linux")]
fn group_has_peers(group: libc::pid_t) -> std::io::Result<bool> {
    for entry in std::fs::read_dir("/proc")? {
        let entry = entry?;
        let Some(pid) = entry.file_name().to_str().and_then(|name| name.parse::<libc::pid_t>().ok()) else {
            continue;
        };
        if pid == group { continue; }
        match std::fs::read_to_string(entry.path().join("stat")) {
            Ok(stat) if stat_process_group(&stat)? == group => return Ok(true),
            Ok(_) => {}
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => {} // exited during the scan
            Err(err) => return Err(err), // incomplete evidence must not release ownership
        }
    }
    Ok(false)
}

#[cfg(unix)]
fn signal_owned_group(child: &Child, signal: libc::c_int) -> std::io::Result<()> {
    child_exited(child)?; // ECHILD refuses a cached/reaped PID; WNOWAIT retains ownership.
    if unsafe { libc::killpg(child.id() as libc::pid_t, signal) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    Ok(())
}

#[cfg(unix)]
fn stop_child(child: &mut Child) -> std::io::Result<bool> {
    if group_exited(child, Duration::ZERO)? { return Ok(true); }
    eprintln!("kollab-desktop: stopping owned process group {}", child.id());
    signal_owned_group(child, libc::SIGINT)?;
    if group_exited(child, Duration::from_secs(5))? { return Ok(true); }
    eprintln!("kollab-desktop: still running after 5 s, sending SIGTERM");
    signal_owned_group(child, libc::SIGTERM)?;
    group_exited(child, Duration::from_secs(2))
}

/// Reap only once the leader exited and has no remaining group members. Until
/// then the same exact Child stays in the slot, including on a failed Retry.
#[cfg(unix)]
fn group_exited(child: &mut Child, timeout: Duration) -> std::io::Result<bool> {
    let deadline = Instant::now() + timeout;
    loop {
        if child_exited(child)? && !group_has_peers(child.id() as libc::pid_t)? {
            child.wait()?;
            return Ok(true);
        }
        if Instant::now() >= deadline {
            return Ok(false);
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Windows keeps the child's handle open until it is dropped, so its id cannot
/// name another process while this app owns it: try_wait observing an exit is safe.
#[cfg(windows)]
fn child_exited(child: &mut Child) -> std::io::Result<bool> {
    Ok(child.try_wait()?.is_some())
}

/// Windows has no process groups to signal, and a GUI parent has no console to
/// send Ctrl+C through. The runtime is first asked to stop by closing its stdin
/// (KOLLAB_STOP_ON_STDIN_EOF=1); if it has not exited within 10 s, the owned tree
/// (the CLI, its engine and its UI server) ends with `taskkill /T /F` on the child
/// this app still holds. That fallback is forceful, unlike the SIGINT-then-SIGTERM
/// stop on macOS and Linux (docs/specs/windows-desktop.md).
#[cfg(windows)]
fn stop_child(child: &mut Child) -> std::io::Result<bool> {
    if child_exited(child)? { return Ok(true); }
    drop(child.stdin.take());
    eprintln!("kollab-desktop: asked the runtime to stop (stdin closed)");
    let deadline = Instant::now() + Duration::from_secs(10);
    loop {
        if child_exited(child)? {
            eprintln!("kollab-desktop: runtime stopped after stdin closed");
            return Ok(true);
        }
        if Instant::now() >= deadline { break; }
        std::thread::sleep(Duration::from_millis(100));
    }
    eprintln!("kollab-desktop: stopping owned process tree {}", child.id());
    let killed = hidden(Command::new("taskkill.exe"))
        .args(["/PID", &child.id().to_string(), "/T", "/F"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()?;
    if !killed.success() {
        eprintln!("kollab-desktop: taskkill exited with {killed}");
    }
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        if child_exited(child)? { return Ok(true); }
        if Instant::now() >= deadline { return Ok(false); }
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// While the window is hidden the app lives in the menu bar only: an accessory
/// app with no Dock icon, as Docker Desktop does.
fn menu_bar_only(app: &AppHandle, on: bool) {
    #[cfg(target_os = "macos")]
    {
    let policy = if on { ActivationPolicy::Accessory } else { ActivationPolicy::Regular };
    if let Err(err) = app.set_activation_policy(policy) {
        eprintln!("kollab-desktop: could not change the activation policy: {err}");
    }
    }
    #[cfg(not(target_os = "macos"))]
    let _ = (app, on); // Linux/Windows keep their ordinary taskbar/tray policy.
}

fn show_window(app: &AppHandle) {
    menu_bar_only(app, false);
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

/// What quitting does with running agents (`application.quit_agents`, #2674).
#[derive(Debug, PartialEq, Clone, Copy)]
enum QuitAgents {
    Ask,
    Keep,
    Stop,
}

/// What the quit does once the setting and the running agents are known.
#[derive(Debug, PartialEq)]
enum QuitPlan {
    /// No agents are running (or none can be reached): quit without asking.
    Exit,
    Keep,
    Stop,
    Ask(usize),
}

/// The user's answer to the Quit dialog.
#[derive(Debug, PartialEq, Clone, Copy)]
enum QuitChoice {
    Keep,
    Stop,
    Cancel,
}

const KEEP_LABEL: &str = "Keep Agents Running";
const STOP_LABEL: &str = "Stop Agents";
const CANCEL_LABEL: &str = "Cancel";

/// `application.quit_agents` from config.json text; anything else means Ask.
fn parse_quit_agents(config: Option<&str>) -> QuitAgents {
    let value = config.and_then(|text| serde_json::from_str::<serde_json::Value>(text).ok());
    match value.as_ref().and_then(|v| v["application"]["quit_agents"].as_str()) {
        Some("keep") => QuitAgents::Keep,
        Some("stop") => QuitAgents::Stop,
        _ => QuitAgents::Ask,
    }
}

fn quit_plan(setting: QuitAgents, running: usize) -> QuitPlan {
    match (running, setting) {
        (0, _) => QuitPlan::Exit,
        (_, QuitAgents::Keep) => QuitPlan::Keep,
        (_, QuitAgents::Stop) => QuitPlan::Stop,
        (n, QuitAgents::Ask) => QuitPlan::Ask(n),
    }
}

/// The dialog button that was pressed. Closing the dialog is Cancel.
fn quit_choice(button: Option<&str>) -> QuitChoice {
    match button {
        Some(KEEP_LABEL) => QuitChoice::Keep,
        Some(STOP_LABEL) => QuitChoice::Stop,
        _ => QuitChoice::Cancel,
    }
}

fn quit_message(running: usize) -> String {
    let noun = if running == 1 { "agent is" } else { "agents are" };
    format!("{running} {noun} running. Keep them running after Kollab quits?")
}

fn kollab_home() -> std::path::PathBuf {
    std::env::var_os("KOLLAB_CONFIG_DIR")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from(home_dir()).join(".kollab"))
}

/// A small authenticated request to this app's engine on loopback; the body of a 200 reply.
fn engine_request(method: &str, path: &str) -> Option<String> {
    let token = std::fs::read_to_string(kollab_home().join("engine.token")).ok()?;
    let port = desktop_channel().engine_port();
    let addr: SocketAddr = format!("127.0.0.1:{port}").parse().ok()?;
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(1)).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
    let request = format!(
        "{method} {path} HTTP/1.0\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {}\r\n\r\n",
        token.trim()
    );
    stream.write_all(request.as_bytes()).ok()?;
    let mut response = Vec::new();
    stream.read_to_end(&mut response).ok()?;
    let response = String::from_utf8_lossy(&response).into_owned();
    let (head, body) = response.split_once("\r\n\r\n")?;
    head.split_whitespace().nth(1).filter(|code| code.starts_with('2'))?;
    Some(body.to_string())
}

/// The ids of agents this app's engine owns. Empty when the engine cannot be reached.
fn running_agents() -> Vec<String> {
    let Some(body) = engine_request("GET", "/sessions") else { return Vec::new(); };
    let Ok(value) = serde_json::from_str::<serde_json::Value>(&body) else { return Vec::new(); };
    value["sessions"].as_array().map(|rows| {
        rows.iter()
            .filter(|row| row["external"].as_bool() == Some(false))
            .filter_map(|row| row["session_id"].as_str().map(str::to_string))
            .collect()
    }).unwrap_or_default()
}

/// Stops the agents through the engine's own stop API, before the runtime stops.
fn stop_agents(ids: &[String]) {
    for id in ids {
        if engine_request("DELETE", &format!("/sessions/{id}")).is_none() {
            eprintln!("kollab-desktop: could not stop agent {id}");
        }
    }
}

/// Quit from the tray, Cmd+Q or the Dock. Asks whether the running agents
/// should keep running (default) or stop; an attached runtime is left alone.
fn request_quit(app: &AppHandle) {
    let action = app.state::<Spawned>().0.lock().unwrap().request_quit();
    let prompt = match action {
        Quit::Ignore => return,
        Quit::Exit => return exit_now(app),
        Quit::Confirm(prompt) => prompt,
    };
    let handle = app.clone();
    // The engine is asked over the network: keep that off the event loop.
    std::thread::spawn(move || {
        let setting = parse_quit_agents(std::fs::read_to_string(kollab_home().join("config.json")).ok().as_deref());
        let agents = running_agents();
        let plan = quit_plan(setting, agents.len());
        let finish = move |choice: QuitChoice, handle: AppHandle| {
            let quit = choice != QuitChoice::Cancel;
            let accepted = handle.state::<Spawned>().0.lock().unwrap().confirm_quit(prompt, quit);
            if !accepted { return; }
            if choice == QuitChoice::Stop { stop_agents(&agents); }
            exit_now(&handle);
        };
        match plan {
            QuitPlan::Exit | QuitPlan::Keep => finish(QuitChoice::Keep, handle),
            QuitPlan::Stop => finish(QuitChoice::Stop, handle),
            QuitPlan::Ask(running) => {
                let dialog_handle = handle.clone();
                dialog_handle.dialog()
                    .message(quit_message(running))
                    .title("Quit Kollab")
                    .kind(MessageDialogKind::Info)
                    .buttons(MessageDialogButtons::YesNoCancelCustom(KEEP_LABEL.into(), STOP_LABEL.into(), CANCEL_LABEL.into()))
                    .show_with_result(move |result| {
                        let label = match &result {
                            MessageDialogResult::Custom(label) => Some(label.as_str()),
                            _ => None,
                        };
                        finish(quit_choice(label), handle);
                    });
            }
        }
    });
}

fn exit_now(app: &AppHandle) {
    {
        let state = app.state::<Spawned>();
        let mut runtime = state.0.lock().unwrap();
        runtime.close();
        if runtime.exit_worker { return; }
        runtime.exit_worker = true;
    }
    let app = app.clone();
    std::thread::spawn(move || {
        let stopped = stop_spawned(&app);
        let ready = app.state::<Spawned>().0.lock().unwrap().finish_exit(stopped);
        if ready {
            app.exit(0);
        } else {
            show_window(&app);
            app.dialog()
                .message("Some owned processes could not be stopped safely. Kollab will stay open. Choose Quit again to retry.")
                .title("Could not quit Kollab")
                .kind(MessageDialogKind::Error)
                .show(|_| {});
        }
    });
}

/// The app for the quit Apple Event handler, an Objective-C callback with no context.
#[cfg(target_os = "macos")]
static QUIT_APP: OnceLock<AppHandle> = OnceLock::new();

#[cfg(target_os = "macos")]
const fn four_char(code: &[u8; 4]) -> u32 {
    u32::from_be_bytes(*code)
}

/// Takes the quit Apple Event (Dock > Quit, AppleScript, logout) from AppKit,
/// which quits at once and so stops the runtime unasked. Window utilities send
/// one when an app's last window closes (Vorssaint does, ~0.1 s after). Logout, restart and shutdown still
/// quit; a quit while the window shows asks like Quit Kollab; a quit while the
/// app sits in the menu bar is refused.
#[cfg(target_os = "macos")]
fn take_quit_event(app: &AppHandle) {
    unsafe extern "C-unwind" fn on_quit(_: &AnyObject, _: Sel, event: *mut AnyObject, reply: *mut AnyObject) {
        let Some(app) = QUIT_APP.get() else { return };
        unsafe {
            let sender: *mut AnyObject = msg_send![event, attributeDescriptorForKeyword: four_char(b"spid")];
            let pid: i32 = if sender.is_null() { -1 } else { msg_send![sender, int32Value] };
            let reason: *mut AnyObject = msg_send![event, attributeDescriptorForKeyword: four_char(b"why?")];
            let ns_app: *mut AnyObject = msg_send![class!(NSApplication), sharedApplication];
            let policy: isize = msg_send![ns_app, activationPolicy];
            let name = Command::new("/bin/ps").args(["-o", "comm=", "-p", &pid.to_string()]).output();
            let name = name.map(|out| String::from_utf8_lossy(&out.stdout).trim().to_string()).unwrap_or_default();
            eprintln!("kollab-desktop: quit event from pid {pid} ({name})");
            if !reason.is_null() {
                exit_now(app); // logout, restart or shutdown
            } else if policy == 0 {
                request_quit(app); // the window shows (a regular app)
            } else {
                eprintln!("kollab-desktop: refused, the app is in the menu bar (Quit Kollab quits)");
                if !reply.is_null() {
                    let canceled: *mut AnyObject = msg_send![class!(NSAppleEventDescriptor), descriptorWithInt32: -128i32];
                    let () = msg_send![reply, setParamDescriptor: canceled, forKeyword: four_char(b"errn")];
                }
            }
        }
    }
    let _ = QUIT_APP.set(app.clone());
    let mut builder = ClassBuilder::new(c"KollabQuitHandler", class!(NSObject)).expect("a new class name");
    unsafe {
        builder.add_method(sel!(handleQuit:withReplyEvent:), on_quit as unsafe extern "C-unwind" fn(_, _, _, _));
    }
    let handler: Retained<AnyObject> = unsafe { msg_send![builder.register(), new] };
    unsafe {
        let manager: *mut AnyObject = msg_send![class!(NSAppleEventManager), sharedAppleEventManager];
        let () = msg_send![manager, setEventHandler: Retained::into_raw(handler), andSelector: sel!(handleQuit:withReplyEvent:), forEventClass: four_char(b"aevt"), andEventID: four_char(b"quit")];
    }
}

/// "Launch at Login" starts the app hidden in the menu bar. Off by default.
fn toggle_launch_at_login(app: &AppHandle) {
    let autolaunch = app.autolaunch();
    let result = match autolaunch.is_enabled() {
        Ok(true) => autolaunch.disable(),
        _ => autolaunch.enable(),
    };
    if let Err(err) = result {
        eprintln!("kollab-desktop: could not change Launch at Login: {err}");
    }
    let _ = app.state::<LoginItem>().0.set_checked(autolaunch.is_enabled().unwrap_or(false));
}

/// An update install stops the owned runtime the way Quit does. On Err the app
/// carries on as it was (the runtime that could not stop is still owned).
pub(crate) fn stop_for_update(app: &AppHandle) -> Result<(), String> {
    {
        let state = app.state::<Spawned>();
        let mut runtime = state.0.lock().unwrap();
        if runtime.closing { return Err("Kollab is quitting.".into()); }
        runtime.close();
        runtime.exit_worker = true;
    }
    let stopped = stop_spawned(app);
    if app.state::<Spawned>().0.lock().unwrap().finish_exit(stopped) { return Ok(()); }
    Err("Some owned processes could not be stopped safely, so the update was not installed.".into())
}

/// The swap failed after the runtime stopped: the old app is back, start it again.
pub(crate) fn resume_after_update(app: &AppHandle) {
    app.state::<Spawned>().0.lock().unwrap().finish_exit(false);
    start_boot(app, true);
}

/// Ctrl+C or a closed console quit through the same exit path as Quit (without
/// the question), so a spawned web UI is never orphaned.
#[cfg(windows)]
fn quit_on_signals(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        if tokio::signal::ctrl_c().await.is_ok() {
            eprintln!("kollab-desktop: quit signal received");
            exit_now(&app);
        }
    });
}

/// Ctrl+C, `kill` or a closed terminal quit through the same exit path as
/// Quit (without the question), so a spawned web UI is never orphaned.
#[cfg(unix)]
fn quit_on_signals(app: &AppHandle) {
    use tokio::signal::unix::{signal, SignalKind};
    for kind in [SignalKind::interrupt(), SignalKind::terminate(), SignalKind::hangup()] {
        let app = app.clone();
        tauri::async_runtime::spawn(async move {
            if let Ok(mut stream) = signal(kind) {
                stream.recv().await;
                eprintln!("kollab-desktop: quit signal received");
                exit_now(&app);
            }
        });
    }
}

/// Http(s) and mailto links open in the default browser; other schemes are dropped.
pub(crate) fn open_external(url: &Url) {
    if matches!(url.scheme(), "http" | "https" | "mailto") {
        eprintln!("kollab-desktop: opening {url} in the default browser");
        let url = url.to_string();
        #[cfg(target_os = "macos")]
        let opener = "open";
        #[cfg(target_os = "linux")]
        let opener = "xdg-open";
        #[cfg(target_os = "windows")]
        let opener = "explorer.exe";
        std::thread::spawn(move || without_appimage_env(Command::new(opener)).arg(url).status());
    }
}

/// The web UI's background (`--background` in its always-dark theme, oklch(0.145 0 0)).
const APP_BACKGROUND: tauri::window::Color = tauri::window::Color(10, 10, 10, 255);

/// On macOS the title bar shows no title and takes the window's background, so it
/// reads as part of the app while keeping native dragging.
#[cfg(target_os = "macos")]
fn blend_title_bar<'a, M: Manager<Wry>>(
    builder: WebviewWindowBuilder<'a, Wry, M>,
) -> WebviewWindowBuilder<'a, Wry, M> {
    builder.title_bar_style(tauri::TitleBarStyle::Transparent).hidden_title(true)
}

#[cfg(not(target_os = "macos"))]
fn blend_title_bar<'a, M: Manager<Wry>>(
    builder: WebviewWindowBuilder<'a, Wry, M>,
) -> WebviewWindowBuilder<'a, Wry, M> {
    builder
}

/// The window shows only the bundled status page and the web UI's own origin.
fn allowed_in_window(url: &Url) -> bool {
    matches!(url.scheme(), "tauri" | "about" | "data" | "blob")
        || (cfg!(windows) && url.host_str() == Some("tauri.localhost")) // the status page, see STATUS_PAGE
        || url.origin() == ui_url().origin()
}

/// The macOS menu bar: the usual items, except that Quit goes through `request_quit`.
#[cfg(target_os = "macos")]
fn app_menu(app: &AppHandle) -> tauri::Result<Menu<Wry>> {
    Menu::with_items(
        app,
        &[
            &Submenu::with_items(
                app,
                "Kollab",
                true,
                &[
                    &PredefinedMenuItem::about(app, None, None)?,
                    &MenuItem::with_id(app, "update", "Check for Updates…", true, None::<&str>)?,
                    &PredefinedMenuItem::separator(app)?,
                    &PredefinedMenuItem::hide(app, None)?,
                    &PredefinedMenuItem::hide_others(app, None)?,
                    &PredefinedMenuItem::show_all(app, None)?,
                    &PredefinedMenuItem::separator(app)?,
                    &MenuItem::with_id(app, "quit", "Quit Kollab", true, Some("CmdOrCtrl+Q"))?,
                ],
            )?,
            &Submenu::with_items(
                app,
                "Edit",
                true,
                &[
                    &PredefinedMenuItem::undo(app, None)?,
                    &PredefinedMenuItem::redo(app, None)?,
                    &PredefinedMenuItem::separator(app)?,
                    &PredefinedMenuItem::cut(app, None)?,
                    &PredefinedMenuItem::copy(app, None)?,
                    &PredefinedMenuItem::paste(app, None)?,
                    &PredefinedMenuItem::select_all(app, None)?,
                ],
            )?,
            &Submenu::with_items(
                app,
                "Window",
                true,
                &[&PredefinedMenuItem::minimize(app, None)?, &PredefinedMenuItem::close_window(app, None)?],
            )?,
        ],
    )
}

#[cfg(not(target_os = "macos"))]
fn app_menu(app: &AppHandle) -> tauri::Result<Menu<Wry>> {
    Menu::with_items(app, &[
        &Submenu::with_items(app, "Kollab", true, &[
            &MenuItem::with_id(app, "open", "Open Kollab", true, None::<&str>)?,
            &MenuItem::with_id(app, "quit", "Quit Kollab", true, Some("CmdOrCtrl+Q"))?,
        ])?,
        &Submenu::with_items(app, "Edit", true, &[
            &PredefinedMenuItem::undo(app, None)?,
            &PredefinedMenuItem::redo(app, None)?,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::cut(app, None)?,
            &PredefinedMenuItem::copy(app, None)?,
            &PredefinedMenuItem::paste(app, None)?,
            &PredefinedMenuItem::select_all(app, None)?,
        ])?,
    ])
}

/// The menu bar (tray) icon: Open Kollab, Launch at Login, Check for Updates, Quit Kollab.
fn build_tray(app: &tauri::App) -> tauri::Result<()> {
    let login_enabled = app.autolaunch().is_enabled().unwrap_or(false);
    let login = CheckMenuItem::with_id(app, "login", "Launch at Login", true, login_enabled, None::<&str>)?;
    let menu = Menu::with_items(
        app,
        &[
            &MenuItem::with_id(app, "open", "Open Kollab", true, None::<&str>)?,
            &login,
            &MenuItem::with_id(app, "update", "Check for Updates…", true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "quit", "Quit Kollab", true, None::<&str>)?,
        ],
    )?;
    app.manage(LoginItem(login));
    TrayIconBuilder::with_id("main")
        .icon(tauri::image::Image::from_bytes(include_bytes!("../icons/tray.png"))?)
        .icon_as_template(cfg!(target_os = "macos"))
        .tooltip("Kollab")
        .menu(&menu)
        .build(app)?;
    Ok(())
}

/// Test hook: presses the window's red close button. `performClose:` takes the
/// same AppKit path as a click (windowShouldClose:), which `Window::close` skips.
#[cfg(target_os = "macos")]
fn press_close_button(app: &AppHandle) {
    let Some(ns_window) = app.get_webview_window("main").and_then(|win| win.ns_window().ok()) else {
        return;
    };
    let sender = std::ptr::null_mut::<AnyObject>();
    unsafe {
        let () = msg_send![ns_window.cast::<AnyObject>(), performClose: sender];
    }
}

#[cfg(not(target_os = "macos"))]
fn press_close_button(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") { let _ = win.close(); }
}

#[tauri::command]
fn retry(app: AppHandle) {
    start_boot(&app, true);
}

/// Continues from the exposure warning page into the running web UI.
#[tauri::command]
fn proceed(app: AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.navigate(ui_url());
    }
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            if args.iter().any(|arg| arg == "--quit") {
                eprintln!("kollab-desktop: second launch asked to quit");
                return exit_now(app);
            }
            eprintln!("kollab-desktop: second launch, focusing the existing window");
            show_window(app);
        }))
        // Never restore "hidden": a window closed to the menu bar must open on the next launch.
        .plugin(
            tauri_plugin_window_state::Builder::default()
                .with_state_flags(StateFlags::all() & !StateFlags::VISIBLE)
                .build(),
        )
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, Some(vec!["--hidden"])))
        .manage(Spawned::default())
        .manage(updater::Updater::default())
        .menu(app_menu)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => show_window(app),
            "quit" => request_quit(app),
            "login" => toggle_launch_at_login(app),
            "update" => updater::check(app, true),
            _ => {}
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
                menu_bar_only(window.app_handle(), true);
                eprintln!("kollab-desktop: window closed; hidden, the app keeps running in the menu bar");
            }
        })
        .invoke_handler(tauri::generate_handler![retry, proceed])
        .setup(|app| {
            let hidden = std::env::args().any(|arg| arg == "--hidden"); // Launch at Login
            let version = app.package_info().version.to_string();
            let channel = DesktopChannel::from_version(&version);
            std::env::set_var("KOLLAB_DESKTOP_CHANNEL", channel.name());
            let handle = app.handle().clone();
            blend_title_bar(WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into())))
                .title(window_title(&version))
                .inner_size(1280.0, 800.0)
                .min_inner_size(390.0, 600.0)
                .background_color(APP_BACKGROUND)
                .visible(!hidden)
                .on_navigation(move |url| {
                    // The web UI's update banner hands a Kollab.app update to the app.
                    if page_asks_for(url, "update") {
                        updater::check(&handle, true);
                        return false;
                    }
                    #[cfg(target_os = "macos")]
                    if page_asks_for(url, "microphone") {
                        std::thread::spawn(|| Command::new("open").arg(MICROPHONE_SETTINGS).status());
                        return false;
                    }
                    if url.scheme() == "kollab-desktop" {
                        let report: Vec<_> = url.query_pairs().collect();
                        eprintln!("kollab-desktop: page report: {report:?}");
                        // Test hook: press the red close button a second later, as the user does.
                        if std::env::var_os("KOLLAB_DESKTOP_SELFTEST_CLOSE").is_some() {
                            let app = handle.clone();
                            std::thread::spawn(move || {
                                std::thread::sleep(Duration::from_secs(1));
                                let main = app.clone();
                                let _ = app.run_on_main_thread(move || press_close_button(&main));
                            });
                        }
                        return false;
                    }
                    let allowed = allowed_in_window(url);
                    if !allowed {
                        open_external(url);
                    }
                    allowed
                })
                .on_new_window(|url, _features| {
                    open_external(&url);
                    NewWindowResponse::Deny
                })
                .on_page_load(|win, payload| {
                    eprintln!("kollab-desktop: page {:?}: {}", payload.event(), payload.url());
                    if matches!(payload.event(), PageLoadEvent::Finished)
                        && payload.url().origin() == ui_url().origin()
                    {
                        if let Err(err) = win.eval(format!("{DESKTOP_JS}\n{REPORT_JS}")) {
                            eprintln!("kollab-desktop: could not run the page report: {err}");
                        }
                    }
                })
                .build()?;
            build_tray(app)?;
            if hidden {
                menu_bar_only(app.handle(), true);
            }
            #[cfg(target_os = "macos")]
            take_quit_event(app.handle());
            let handle = app.handle().clone();
            quit_on_signals(&handle);
            start_boot(&handle, false);
            let watcher = handle.clone();
            std::thread::spawn(move || watch_runtime(watcher));
            updater::watch(&handle);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Kollab")
        .run(|app, event| match event {
            #[cfg(target_os = "macos")]
            RunEvent::Reopen { .. } => show_window(app),
            // A menu bar app outlives its window: only an explicit exit (Quit, a signal) has a code.
            RunEvent::ExitRequested { code, api, .. } => {
                eprintln!("kollab-desktop: exit requested (code {code:?})");
                let ready = app.state::<Spawned>().0.lock().unwrap().exit_ready;
                if code.is_none() {
                    api.prevent_exit();
                } else if !ready {
                    api.prevent_exit();
                    exit_now(app);
                }
            }
            RunEvent::WindowEvent { label, event: WindowEvent::Destroyed, .. } => {
                eprintln!("kollab-desktop: window {label} destroyed");
            }
            RunEvent::Exit => {
                app.state::<Spawned>().0.lock().unwrap().close();
                // Normal exits already drained before app.exit. Forced OS
                // termination can bypass ExitRequested; only best effort is
                // possible once this final, non-cancellable event is reached.
                if !stop_spawned(app) {
                    eprintln!("kollab-desktop: OS exit interrupted owned cleanup; no force used");
                }
            }
            _ => {}
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    static ENGINE_ENV_LOCK: Mutex<()> = Mutex::new(());

    // #3627: the links the page gets are the ones the window answers.
    #[test]
    fn page_gets_the_links_the_window_answers() {
        let links: Vec<_> = DESKTOP_JS.split('\'').filter_map(|part| Url::parse(part).ok()).collect();
        let answered: &[&str] = if cfg!(target_os = "macos") { &["update", "microphone"] } else { &["update"] };
        assert_eq!(links.len(), answered.len());
        assert!(links.iter().zip(answered).all(|(url, what)| page_asks_for(url, what)), "{links:?}");
    }

    // #2674: quitting asks about running agents; keeping them is the default.
    fn quit_agents_setting(value: &str) -> QuitAgents {
        parse_quit_agents(Some(&format!(r#"{{"application":{{"quit_agents":{value}}}}}"#)))
    }

    #[test]
    fn quit_agents_setting_is_parsed_and_anything_else_asks() {
        assert_eq!(quit_agents_setting(r#""keep""#), QuitAgents::Keep);
        assert_eq!(quit_agents_setting(r#""stop""#), QuitAgents::Stop);
        assert_eq!(quit_agents_setting(r#""ask""#), QuitAgents::Ask);
        assert_eq!(quit_agents_setting(r#""bogus""#), QuitAgents::Ask);
        assert_eq!(quit_agents_setting("7"), QuitAgents::Ask);
        assert_eq!(parse_quit_agents(Some("{}")), QuitAgents::Ask);
        assert_eq!(parse_quit_agents(Some("not json")), QuitAgents::Ask);
        assert_eq!(parse_quit_agents(None), QuitAgents::Ask);
    }

    #[test]
    fn quit_agents_plan_follows_the_setting_and_skips_the_prompt_with_no_agents() {
        for setting in [QuitAgents::Ask, QuitAgents::Keep, QuitAgents::Stop] {
            assert_eq!(quit_plan(setting, 0), QuitPlan::Exit);
        }
        assert_eq!(quit_plan(QuitAgents::Keep, 3), QuitPlan::Keep);
        assert_eq!(quit_plan(QuitAgents::Stop, 3), QuitPlan::Stop);
        assert_eq!(quit_plan(QuitAgents::Ask, 3), QuitPlan::Ask(3));
    }

    #[test]
    fn quit_agents_dialog_buttons_map_to_keep_stop_cancel() {
        assert_eq!(quit_choice(Some(KEEP_LABEL)), QuitChoice::Keep);
        assert_eq!(quit_choice(Some(STOP_LABEL)), QuitChoice::Stop);
        assert_eq!(quit_choice(Some(CANCEL_LABEL)), QuitChoice::Cancel);
        assert_eq!(quit_choice(None), QuitChoice::Cancel);
    }

    #[test]
    fn quit_agents_message_names_how_many_are_running() {
        assert_eq!(quit_message(1), "1 agent is running. Keep them running after Kollab quits?");
        assert_eq!(quit_message(4), "4 agents are running. Keep them running after Kollab quits?");
    }

    #[test]
    fn quit_agents_count_only_engine_owned_sessions() {
        let _env_lock = ENGINE_ENV_LOCK.lock().unwrap();
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let home = std::env::temp_dir().join(format!("kollab-quit-agents-{}", std::process::id()));
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(home.join("engine.token"), "test-token").unwrap();
        let old_port = std::env::var_os("KOLLAB_ENGINE_PORT");
        let old_config_dir = std::env::var_os("KOLLAB_CONFIG_DIR");
        std::env::set_var("KOLLAB_ENGINE_PORT", port.to_string());
        std::env::set_var("KOLLAB_CONFIG_DIR", &home);
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = Vec::new();
            let mut byte = [0];
            while !request.ends_with(b"\r\n\r\n") {
                stream.read_exact(&mut byte).unwrap();
                request.push(byte[0]);
            }
            let body = r#"{"sessions":[{"session_id":"owned","external":false},{"session_id":"other-engine","external":true,"discovered":true}]}"#;
            write!(stream, "HTTP/1.0 200 OK\r\nContent-Length: {}\r\n\r\n{}", body.len(), body).unwrap();
        });
        let agents = running_agents();
        server.join().unwrap();
        match old_port {
            Some(value) => std::env::set_var("KOLLAB_ENGINE_PORT", value),
            None => std::env::remove_var("KOLLAB_ENGINE_PORT"),
        }
        match old_config_dir {
            Some(value) => std::env::set_var("KOLLAB_CONFIG_DIR", value),
            None => std::env::remove_var("KOLLAB_CONFIG_DIR"),
        }
        std::fs::remove_dir_all(home).unwrap();
        assert_eq!(agents, vec!["owned"]);
    }

    #[cfg(unix)]
    fn appimage_env(vars: &[(&str, &str)]) -> Vec<(String, Option<String>)> {
        let vars = vars.iter().map(|(name, value)| {
            (
                std::ffi::OsString::from(*name),
                std::ffi::OsString::from(*value),
            )
        });
        let mut changes: Vec<_> = appimage_env_changes("/tmp/.mount_kollabX", vars)
            .into_iter()
            .map(|(name, value)| {
                (
                    name.into_string().expect("environment name is UTF-8"),
                    value.map(|value| value.into_string().expect("test value is UTF-8")),
                )
            })
            .collect();
        changes.sort();
        changes
    }

    // The AppImage's AppRun pointed PYTHONHOME into the image, so kollab died with
    // "No module named 'encodings'" and the app showed its install page.
    #[cfg(unix)]
    #[test]
    fn a_kollab_started_from_the_appimage_drops_the_images_python_and_libraries() {
        let changes = appimage_env(&[
            ("PYTHONHOME", "/tmp/.mount_kollabX/usr/"),
            ("PYTHONPATH", "/tmp/.mount_kollabX/usr/share/pyshared/:"),
            ("LD_LIBRARY_PATH", "/tmp/.mount_kollabX/usr/lib/:/opt/mine/lib:/tmp/.mount_kollabX/lib64/:"),
            ("PATH", "/tmp/.mount_kollabX/usr/bin/:/home/me/.local/bin:/usr/bin"),
            ("APPDIR", "/tmp/.mount_kollabX"),
            ("APPIMAGE", "/opt/kollab-desktop/kollab.AppImage"),
            ("HOME", "/home/me"),
            ("PYTHONDONTWRITEBYTECODE", "1"),
        ]);
        assert_eq!(
            changes,
            vec![
                ("APPDIR".into(), None),
                ("APPIMAGE".into(), None),
                ("LD_LIBRARY_PATH".into(), Some("/opt/mine/lib".into())),
                ("PATH".into(), Some("/home/me/.local/bin:/usr/bin".into())),
                ("PYTHONHOME".into(), None),
                ("PYTHONPATH".into(), None),
            ]
        );
    }

    #[cfg(unix)]
    #[test]
    fn a_path_that_only_shares_the_images_prefix_is_kept() {
        let changes = appimage_env(&[("PATH", "/tmp/.mount_kollabXY/bin:/tmp/.mount_kollabX/usr/bin")]);
        assert_eq!(changes, vec![("PATH".into(), Some("/tmp/.mount_kollabXY/bin".into()))]);
    }

    #[cfg(unix)]
    #[test]
    fn a_non_utf8_path_still_drops_appimage_entries() {
        use std::os::unix::ffi::OsStringExt;

        const CHILD_MARKER: &str = "KOLLAB_APPIMAGE_ENV_TEST_CHILD";
        if std::env::var_os(CHILD_MARKER).is_some() {
            let mut command = Command::new("/usr/bin/env");
            command.arg("-0");
            let output = without_appimage_env(command)
                .output()
                .expect("read the child environment");
            assert!(output.status.success());
            let path = output
                .stdout
                .split(|byte| *byte == 0)
                .find_map(|entry| entry.strip_prefix(b"PATH="))
                .expect("child PATH is present");
            assert_eq!(path, b"/usr/bin:\xff");
            return;
        }

        let output = Command::new(std::env::current_exe().expect("test executable"))
            .arg("a_non_utf8_path_still_drops_appimage_entries")
            .arg("--nocapture")
            .env(CHILD_MARKER, "1")
            .env("APPDIR", "/tmp/.mount_kollabX")
            .env(
                "PATH",
                std::ffi::OsString::from_vec(
                    b"/tmp/.mount_kollabX/usr/bin:/usr/bin:\xff".to_vec(),
                ),
            )
            .output()
            .expect("run the isolated child test");
        assert!(
            output.status.success(),
            "subprocess failed:\n{}",
            String::from_utf8_lossy(&output.stderr)
        );
    }

    #[cfg(unix)]
    #[test]
    fn a_non_utf8_appdir_still_drops_appimage_entries() {
        use std::os::unix::ffi::OsStringExt;

        const CHILD_MARKER: &str = "KOLLAB_APPIMAGE_ENV_TEST_CHILD";
        if std::env::var_os(CHILD_MARKER).is_some() {
            let mut command = Command::new("/usr/bin/env");
            command.arg("-0");
            let output = without_appimage_env(command)
                .output()
                .expect("read the child environment");
            assert!(output.status.success());
            let path = output
                .stdout
                .split(|byte| *byte == 0)
                .find_map(|entry| entry.strip_prefix(b"PATH="))
                .expect("child PATH is present");
            assert_eq!(path, b"/usr/bin:\xff");
            return;
        }

        let output = Command::new(std::env::current_exe().expect("test executable"))
            .arg("a_non_utf8_appdir_still_drops_appimage_entries")
            .arg("--nocapture")
            .env(CHILD_MARKER, "1")
            .env(
                "APPDIR",
                std::ffi::OsString::from_vec(b"/tmp/.mount_kollab\xff".to_vec()),
            )
            .env(
                "PATH",
                std::ffi::OsString::from_vec(
                    b"/tmp/.mount_kollab\xff/usr/bin:/usr/bin:\xff".to_vec(),
                ),
            )
            .output()
            .expect("run the isolated child test");
        assert!(
            output.status.success(),
            "subprocess failed:\n{}",
            String::from_utf8_lossy(&output.stderr)
        );
    }

    // #1123: the runtime died after launch and the window kept a dead page until Kollab was reopened.
    #[test]
    fn a_web_ui_that_never_came_up_is_left_to_the_boot_pages() {
        let (mut watch, t0) = (Watch::default(), Instant::now());
        for n in 0..10 {
            assert_eq!(watch.observe(false, t0 + WATCH_EVERY * n), Watched::Nothing);
        }
    }

    #[test]
    fn a_web_ui_that_stops_answering_is_restarted_after_three_failed_looks() {
        let (mut watch, t0) = (Watch::default(), Instant::now());
        assert_eq!(watch.observe(true, t0), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 2), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 3), Watched::Restart);
        // The restart's own boot owns the window now: nothing more until the web UI is up again.
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 4), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 9), Watched::Nothing);
    }

    #[test]
    fn an_attached_web_ui_restart_is_dispatched_to_boot() {
        assert!(should_start_boot(Watched::Restart));
        assert!(!should_start_boot(Watched::GiveUp));
        assert!(!should_start_boot(Watched::Nothing));
    }

    #[test]
    fn a_runtime_that_dies_before_the_first_look_is_still_restarted() {
        // Boot saw the web UI answer, then the runtime died before the watcher's first look.
        let mut runtime: Runtime<&str> = Runtime::default();
        runtime.mark_up();
        let (mut watch, t0) = (Watch::default(), Instant::now());
        if runtime.take_up() {
            assert_eq!(watch.observe(true, t0), Watched::Nothing);
        }
        assert!(!runtime.take_up());
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 2), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 3), Watched::Restart);
    }

    #[test]
    fn one_slow_answer_is_not_a_restart() {
        let (mut watch, t0) = (Watch::default(), Instant::now());
        assert_eq!(watch.observe(true, t0), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 2), Watched::Nothing);
        assert_eq!(watch.observe(true, t0 + WATCH_EVERY * 3), Watched::Nothing);
        assert_eq!(watch.observe(false, t0 + WATCH_EVERY * 4), Watched::Nothing);
    }

    #[test]
    fn restarts_stop_at_the_limit_and_resume_after_the_window() {
        let (mut watch, t0) = (Watch::default(), Instant::now());
        let mut at = t0;
        let mut acts = Vec::new();
        for _ in 0..RESTART_LIMIT + 1 {
            assert_eq!(watch.observe(true, at), Watched::Nothing);
            for _ in 0..DOWN_LOOKS {
                at += WATCH_EVERY;
                acts.push(watch.observe(false, at));
            }
        }
        assert_eq!(acts.iter().filter(|a| **a == Watched::Restart).count(), RESTART_LIMIT);
        assert_eq!(acts.last(), Some(&Watched::GiveUp));

        at += RESTART_WINDOW;
        assert_eq!(watch.observe(true, at), Watched::Nothing);
        let mut last = Watched::Nothing;
        for _ in 0..DOWN_LOOKS {
            at += WATCH_EVERY;
            last = watch.observe(false, at);
        }
        assert_eq!(last, Watched::Restart);
    }

    #[test]
    fn web_ui_hosts_flag_is_parsed_from_the_desktop_args() {
        let parse = |args: &[&str]| webui_hosts_from_args(args.iter().map(|s| s.to_string()));
        assert_eq!(parse(&["kollab-desktop", "--web-ui-hosts", "10.0.0.7"]).as_deref(), Some("10.0.0.7"));
        assert_eq!(parse(&["kollab-desktop", "--web-ui-hosts=10.0.0.7"]).as_deref(), Some("10.0.0.7"));
        assert_eq!(parse(&["kollab-desktop", "--web-ui-hosts", ""]).as_deref(), Some(""));
        assert_eq!(parse(&["kollab-desktop"]).as_deref(), None);
        assert_eq!(parse(&["kollab-desktop", "--web-ui"]).as_deref(), None);
    }

    /// The desktop exposes the web UI when its configuration names bindable
    /// non-loopback addresses: the explicit `--web-ui-hosts` value when given,
    /// otherwise the inherited KOLLAB_WEBUI_HOSTS. Addresses kollab refuses to
    /// bind never reach a socket, so they are not exposure; the startup error
    /// page already shows that refusal.
    #[test]
    fn exposure_notice_resolves_the_launch_exposure_from_flag_and_env() {
        std::env::remove_var("KOLLAB_WEBUI_HOSTS");
        assert_eq!(exposure_notice(None), None, "no flag and no env stays on loopback");
        assert_eq!(exposure_notice(Some("")), None, "an explicit empty value is a deliberate localhost-only launch");
        assert_eq!(exposure_notice(Some("127.0.0.1")), None);
        assert_eq!(exposure_notice(Some("[::1]")), None);
        assert_eq!(exposure_notice(Some("10.0.0.7")), Some(vec!["10.0.0.7".to_string()]));
        assert_eq!(exposure_notice(Some(" 192.168.1.20 , 127.0.0.1 ")), Some(vec!["192.168.1.20".to_string()]));
        assert_eq!(exposure_notice(Some("[fd00::5]")), Some(vec!["fd00::5".to_string()]));
        assert_eq!(exposure_notice(Some("fe80::1")), Some(vec!["fe80::1".to_string()]));
        assert_eq!(
            exposure_notice(Some("::ffff:10.0.0.7")),
            Some(vec!["::ffff:10.0.0.7".to_string()]),
            "IPv4-mapped private IPv4 address is exposed"
        );
        assert_eq!(
            exposure_notice(Some("::ffff:192.168.68.179")),
            Some(vec!["::ffff:192.168.68.179".to_string()]),
            "IPv4-mapped private IPv4 address is exposed"
        );
        assert_eq!(
            exposure_notice(Some("::ffff:169.254.1.1")),
            Some(vec!["::ffff:169.254.1.1".to_string()]),
            "IPv4-mapped link-local IPv4 address is exposed"
        );
        assert_eq!(
            exposure_notice(Some("::ffff:127.0.0.1")),
            None,
            "IPv4-mapped loopback is not exposed"
        );
        assert_eq!(
            exposure_notice(Some("::ffff:8.8.8.8")),
            None,
            "IPv4-mapped public IPv4 address is refused"
        );
        assert_eq!(exposure_notice(Some("10.0.0.7,10.0.0.7")), Some(vec!["10.0.0.7".to_string()]), "duplicates collapse");
        assert_eq!(exposure_notice(Some("myhost.local")), None, "DNS names are refused by kollab, not exposure");
        assert_eq!(exposure_notice(Some("0.0.0.0")), None, "unspecified addresses are refused by kollab");
        assert_eq!(exposure_notice(Some("8.8.8.8")), None, "public addresses are refused by kollab");
        std::env::set_var("KOLLAB_WEBUI_HOSTS", "10.0.0.7");
        assert_eq!(exposure_notice(None), Some(vec!["10.0.0.7".to_string()]), "an inherited env value exposes too");
        assert_eq!(exposure_notice(Some("")), None, "an explicit empty value overrides the inherited environment");
        std::env::set_var("KOLLAB_WEBUI_HOSTS", "127.0.0.1");
        assert_eq!(exposure_notice(None), None);
        std::env::remove_var("KOLLAB_WEBUI_HOSTS");
    }

    #[test]
    fn spawned_kollab_receives_the_web_ui_hosts_flag() {
        let _env_lock = ENGINE_ENV_LOCK.lock().unwrap();
        let old_webui_port = std::env::var_os("KOLLAB_WEBUI_PORT");
        let old_engine_port = std::env::var_os("KOLLAB_ENGINE_PORT");
        std::env::set_var("KOLLAB_WEBUI_PORT", "8080");
        std::env::set_var("KOLLAB_ENGINE_PORT", "7433");
        let log = std::env::temp_dir().join("kollab-desktop-test-webui.log");
        let command = webui_command(
            Path::new("/usr/bin/kollab"), &log, Some("10.0.0.7"), DesktopChannel::Nightly
        ).unwrap();
        let args: Vec<String> = command
            .get_args()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect();
        let flag = args.iter().position(|arg| arg == "--web-ui-hosts").expect("flag forwarded");
        assert_eq!(args[flag + 1], "10.0.0.7");
        let envs: Vec<(String, String)> = command
            .get_envs()
            .filter_map(|(k, v)| v.map(|v| (k.to_string_lossy().into_owned(), v.to_string_lossy().into_owned())))
            .collect();
        match old_webui_port {
            Some(value) => std::env::set_var("KOLLAB_WEBUI_PORT", value),
            None => std::env::remove_var("KOLLAB_WEBUI_PORT"),
        }
        match old_engine_port {
            Some(value) => std::env::set_var("KOLLAB_ENGINE_PORT", value),
            None => std::env::remove_var("KOLLAB_ENGINE_PORT"),
        }
        assert!(envs.contains(&("KOLLAB_WEBUI_NO_BROWSER".into(), "1".into())));
        assert!(envs.contains(&("KOLLAB_DESKTOP_CHANNEL".into(), "nightly".into())));
        assert!(!envs.iter().any(|(key, _)| key == "KOLLAB_WEBUI_PORT"));
        assert!(envs.contains(&("KOLLAB_ENGINE_PORT".into(), "7443".into())));
    }

    #[test]
    fn spawned_kollab_omits_the_web_ui_hosts_flag_when_not_given() {
        let log = std::env::temp_dir().join("kollab-desktop-test-webui.log");
        let command = webui_command(
            Path::new("/usr/bin/kollab"), &log, None, DesktopChannel::Stable
        ).unwrap();
        let args: Vec<String> = command
            .get_args()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect();
        assert!(!args.contains(&"--web-ui-hosts".to_string()));
        assert!(args.contains(&"--web-ui".to_string()));
    }

    #[test]
    fn repeated_retry_and_confirmed_quit_cannot_launch_a_late_child() {
        let mut runtime = Runtime::<u32>::default();
        let operation = runtime.begin().unwrap();
        assert_eq!(runtime.begin(), None);
        let Quit::Confirm(prompt) = runtime.request_quit() else { panic!("startup must ask before quit"); };
        assert!(runtime.confirm_quit(prompt, true));
        let mut launches = 0;
        assert!(!runtime.spawn(operation, || { launches += 1; Ok(7) }).unwrap());
        runtime.finish(operation);
        assert_eq!(launches, 0);
        assert!(runtime.owned.is_none());
        assert_eq!(runtime.begin(), None);
    }

    #[test]
    fn quit_after_publish_keeps_the_exact_owned_child_for_cleanup() {
        let mut runtime = Runtime::default();
        let operation = runtime.begin().unwrap();
        assert!(runtime.spawn(operation, || Ok("original child")).unwrap());
        let Quit::Confirm(prompt) = runtime.request_quit() else { panic!("owned child requires confirmation"); };
        assert!(runtime.confirm_quit(prompt, true));
        runtime.finish(operation);
        assert_eq!(runtime.owned, Some("original child"));
        assert_eq!(runtime.begin(), None);
        assert!(!runtime.spawn(operation, || panic!("replacement must never spawn")).unwrap());
    }

    #[test]
    fn failed_spawn_can_retry_without_an_old_worker_publishing_or_finishing_it() {
        let mut runtime = Runtime::default();
        let first = runtime.begin().unwrap();
        assert!(runtime.spawn(first, || Err(std::io::Error::other("fixture spawn failure"))).is_err());
        runtime.finish(first);
        let second = runtime.begin().unwrap();
        assert!(!runtime.spawn(first, || panic!("stale worker must not run")).unwrap());
        runtime.finish(first);
        assert!(runtime.current(second));
        assert!(runtime.spawn(second, || Ok("retry child")).unwrap());
        runtime.finish(second);
        assert_eq!(runtime.owned, Some("retry child"));
    }

    #[test]
    fn failed_cleanup_cannot_replace_or_lose_the_previous_child() {
        let mut runtime = Runtime::default();
        runtime.owned = Some("still owned");
        let retry = runtime.begin().unwrap();
        assert!(runtime.spawn(retry, || panic!("uncleaned runtime must not be replaced")).is_err());
        runtime.finish(retry);
        assert_eq!(runtime.owned, Some("still owned"));
        let next = runtime.begin().unwrap();
        // Only successful cleanup removes the old slot, before the next spawn.
        assert_eq!(runtime.owned.take(), Some("still owned"));
        assert!(runtime.spawn(next, || Ok("new child")).unwrap());
    }

    #[test]
    fn cancel_quit_keeps_the_runtime_but_a_late_dialog_cannot_undo_signal_exit() {
        let mut runtime = Runtime::default();
        runtime.owned = Some("owned");
        let Quit::Confirm(first) = runtime.request_quit() else { panic!("expected confirmation"); };
        assert_eq!(runtime.request_quit(), Quit::Ignore);
        assert!(!runtime.confirm_quit(first, false));
        assert!(!runtime.closing);
        assert_eq!(runtime.owned, Some("owned"));
        let Quit::Confirm(second) = runtime.request_quit() else { panic!("expected second confirmation"); };
        runtime.close();
        assert!(!runtime.confirm_quit(second, false));
        assert!(runtime.closing);
        assert_eq!(runtime.begin(), None);
        assert_eq!(runtime.owned, Some("owned"));
    }

    #[test]
    fn attaching_then_quitting_never_acquires_an_external_runtime() {
        let mut runtime = Runtime::<u32>::default();
        let attach = runtime.begin().unwrap();
        runtime.finish(attach);
        assert_eq!(runtime.request_quit(), Quit::Exit);
        assert!(runtime.owned.is_none());
        assert_eq!(runtime.begin(), None);
    }

    #[test]
    fn spawn_and_publish_are_atomic_with_the_quit_fence() {
        use std::sync::{Arc, mpsc};
        let runtime = Arc::new(Mutex::new(Runtime::<u32>::default()));
        let operation = runtime.lock().unwrap().begin().unwrap();
        let (entered, entry) = mpsc::channel();
        let (resume, resumed) = mpsc::channel();
        let worker_state = runtime.clone();
        let worker = std::thread::spawn(move || {
            worker_state.lock().unwrap().spawn(operation, || {
                entered.send(()).unwrap();
                resumed.recv_timeout(Duration::from_secs(2)).unwrap();
                Ok(41)
            }).unwrap()
        });
        entry.recv_timeout(Duration::from_secs(2)).unwrap();
        assert!(runtime.try_lock().is_err());
        resume.send(()).unwrap();
        assert!(worker.join().unwrap());
        runtime.lock().unwrap().close();
        let mut state = runtime.lock().unwrap();
        assert_eq!(state.owned, Some(41));
        assert!(!state.spawn(operation, || panic!("post-quit child")).unwrap());
    }

    #[test]
    fn failed_quit_retains_ownership_and_invalidates_the_cancelled_startup() {
        let mut runtime = Runtime::default();
        let old = runtime.begin().unwrap();
        assert!(runtime.spawn(old, || Ok("owned child")).unwrap());
        runtime.close();
        assert!(!runtime.finish_exit(false));
        assert!(!runtime.exit_ready);
        assert_eq!(runtime.owned, Some("owned child"));
        let retry = runtime.begin().unwrap();
        runtime.finish(old);
        assert!(runtime.current(retry));
        assert!(!runtime.spawn(old, || panic!("cancelled startup")).unwrap());
        runtime.close();
        assert!(!runtime.finish_exit(true)); // an acknowledgement cannot discard a surviving owner
        runtime.close();
        assert_eq!(runtime.owned.take(), Some("owned child"));
        assert!(runtime.finish_exit(true));
        assert!(runtime.exit_ready);
        assert_eq!(runtime.begin(), None);
    }

    #[cfg(unix)]
    #[test]
    fn linux_stat_parser_handles_command_parentheses_and_rejects_partial_records() {
        assert_eq!(stat_process_group("17 (a command (with) spaces) S 12 41 17 0").unwrap(), 41);
        assert_eq!(stat_process_group("17 (closing) ) name) Z 12 41 17 0").unwrap(), 41);
        assert!(stat_process_group("17 (truncated").is_err());
        assert!(stat_process_group("17 (name) S 12 invalid").is_err());
    }

    #[test]
    fn linux_sidecar_lookup_matches_debian_and_extracted_appimage_layouts() {
        assert_eq!(linux_bundled_kollab(Path::new("/usr/bin/kollab-desktop")),
            Some(PathBuf::from("/usr/share/kollab/runtime/kollab")));
        assert_eq!(linux_bundled_kollab(Path::new("/tmp/Kollab.AppDir/usr/bin/kollab-desktop")),
            Some(PathBuf::from("/tmp/Kollab.AppDir/usr/share/kollab/runtime/kollab")));
        assert_eq!(linux_bundled_kollab(Path::new("kollab-desktop")), None);
    }

    #[test]
    fn macos_sidecar_lookup_uses_bundle_resources() {
        assert_eq!(macos_bundled_kollab(Path::new("/Applications/Kollab.app/Contents/MacOS/kollab-desktop")),
            Some(PathBuf::from("/Applications/Kollab.app/Contents/Resources/kollab")));
        assert_eq!(macos_bundled_kollab(Path::new("kollab-desktop")), None);
    }

    #[test]
    fn windows_sidecar_lookup_uses_the_runtime_folder_beside_the_app() {
        assert_eq!(windows_bundled_kollab(Path::new("/opt/Kollab/kollab-desktop.exe")),
            Some(PathBuf::from("/opt/Kollab/runtime/kollab.exe")));
        assert_eq!(windows_bundled_kollab(Path::new("kollab-desktop.exe")), Some(PathBuf::from("runtime/kollab.exe")));
    }

    /// These kernel tests create only private groups with short natural
    /// lifetimes, even if an assertion fails. No Kollab, GUI or user runtime.
    #[cfg(unix)]
    fn kernel_child(script: &str) -> Child {
        let mut command = Command::new("/bin/sh");
        command.args(["-c", script]).stdin(Stdio::null())
            .stdout(Stdio::piped()).stderr(Stdio::null());
        unsafe {
            command.pre_exec(|| {
                libc::signal(libc::SIGINT, libc::SIG_DFL);
                if libc::setsid() == -1 { return Err(std::io::Error::last_os_error()); }
                Ok(())
            });
        }
        command.spawn().unwrap()
    }

    #[cfg(unix)]
    #[test]
    fn kernel_wnowait_reserves_the_exited_child_and_reaped_handles_refuse_signals() {
        let mut child = kernel_child("exit 0");
        let deadline = Instant::now() + Duration::from_secs(2);
        while !child_exited(&child).unwrap() {
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(child_exited(&child).unwrap()); // still waitable: observation did not reap it
        assert!(child.wait().unwrap().success());
        assert_eq!(child_exited(&child).unwrap_err().raw_os_error(), Some(libc::ECHILD));
        assert_eq!(signal_owned_group(&child, libc::SIGINT).unwrap_err().raw_os_error(), Some(libc::ECHILD));
    }

    #[cfg(unix)]
    #[test]
    fn kernel_owned_group_stops_with_sigint_and_is_reaped() {
        use std::os::unix::process::ExitStatusExt;
        let mut child = kernel_child("exec /bin/sleep 2");
        assert!(!child_exited(&child).unwrap());
        assert!(stop_child(&mut child).unwrap());
        assert_eq!(child.wait().unwrap().signal(), Some(libc::SIGINT));
        assert_eq!(child_exited(&child).unwrap_err().raw_os_error(), Some(libc::ECHILD));
    }

    #[cfg(unix)]
    #[test]
    fn kernel_peer_listing_retains_the_exited_leader_until_its_group_drains() {
        use std::io::{BufRead, BufReader};
        let mut child = kernel_child("/bin/sleep 0.4 & printf 'ready\\n'; wait");
        let mut ready = String::new();
        BufReader::new(child.stdout.take().unwrap()).read_line(&mut ready).unwrap();
        assert_eq!(ready, "ready\n");
        assert!(group_has_peers(child.id() as libc::pid_t).unwrap());
        assert!(stop_child(&mut child).unwrap());
        assert_eq!(child_exited(&child).unwrap_err().raw_os_error(), Some(libc::ECHILD));
    }

    /// Serves one canned HTTP/1.0 response on a free port and returns its URL.
    fn serve_once(body: impl Into<String>) -> Url {
        let body = body.into();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        std::thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            let _ = conn.read(&mut [0; 1024]);
            let _ = write!(conn, "HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n{body}");
        });
        format!("http://127.0.0.1:{port}/").parse().unwrap()
    }

    #[test]
    fn webui_fallback_is_bounded_and_fixed_ports_never_move() {
        assert_eq!(webui_ports(8080, false).last(), Some(8099));
        assert_eq!(webui_ports(8081, false).last(), Some(8100));
        assert_eq!(webui_ports(65535, true).collect::<Vec<_>>(), vec![65535]);
        assert_eq!(webui_ports(8123, true).collect::<Vec<_>>(), vec![8123]);
    }

    #[test]
    fn webui_running_checks_the_channel_identity() {
        assert!(webui_running(
            &serve_once(r#"{"info":{"title":"Kollab WebUI","x-kollab-channel":"nightly"}}"#),
            DesktopChannel::Nightly,
        ));
        assert!(!webui_running(
            &serve_once(r#"{"info":{"title":"Kollab WebUI","x-kollab-channel":"stable"}}"#),
            DesktopChannel::Nightly,
        ));
        assert!(!webui_running(
            &serve_once(r#"{"info":{"title":"Something Else","x-kollab-channel":"nightly"}}"#),
            DesktopChannel::Nightly,
        ));
        let closed = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        assert!(!webui_running(
            &format!("http://127.0.0.1:{closed}/").parse().unwrap(),
            DesktopChannel::Nightly,
        ));
    }

    #[test]
    fn stable_and_nightly_instances_stay_separate_in_either_startup_order() {
        for (first, second) in [
            (DesktopChannel::Stable, DesktopChannel::Nightly),
            (DesktopChannel::Nightly, DesktopChannel::Stable),
        ] {
            let body = format!(
                r#"{{"info":{{"title":"Kollab WebUI","x-kollab-channel":"{}"}}}}"#,
                first.name()
            );
            let running = serve_once(&body);
            assert!(webui_running(&running, first));
            let running = serve_once(&body);
            assert!(!webui_running(&running, second));
        }
    }

    #[test]
    fn nightly_version_has_separate_ports_and_channel_identity() {
        let nightly = DesktopChannel::from_version("0.23.3-dev.202612010900");
        let stable = DesktopChannel::from_version("0.23.2");
        assert_eq!(nightly, DesktopChannel::Nightly);
        assert_eq!(stable, DesktopChannel::Stable);
        assert_eq!(window_title("0.23.3-dev.202612010900"), "Kollab Nightly · 0.23.3-dev.202612010900");
        assert_eq!(window_title("0.23.2"), "Kollab Stable · 0.23.2");
        assert_eq!(nightly.default_webui_port(), 8081);
        assert_eq!(stable.default_webui_port(), 8080);
        assert!(nightly.default_engine_port() >= stable.default_engine_port() + 10);
        assert!(is_nightly_runtime("kollab 0.23.3.dev202612010900"));
        assert!(is_nightly_runtime("kollab 0.23.3-dev.202612010900"));
        assert!(!is_nightly_runtime("kollab 0.23.3"));
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn nightly_prefers_the_bundled_runtime_over_a_newer_installed_stable_runtime() {
        use std::os::unix::fs::PermissionsExt;

        let executable = std::env::current_exe().unwrap();
        let bundled = linux_bundled_kollab(&executable).unwrap();
        std::fs::create_dir_all(bundled.parent().unwrap()).unwrap();
        assert!(!bundled.exists(), "bundled runtime fixture path is occupied");

        let unique = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let fixtures = std::env::temp_dir().join(format!(
            "kollab-desktop-nightly-picker-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&fixtures).unwrap();
        let installed = fixtures.join("kollab");
        let shell = fixtures.join("login-shell");
        let write_executable = |path: &Path, contents: &str| {
            std::fs::write(path, contents).unwrap();
            let mut permissions = std::fs::metadata(path).unwrap().permissions();
            permissions.set_mode(0o700);
            std::fs::set_permissions(path, permissions).unwrap();
        };
        write_executable(&bundled, "#!/bin/sh\nprintf 'kollab 0.23.3.dev202612010900\\n'\n");
        write_executable(&installed, "#!/bin/sh\nprintf 'kollab 99.0.0\\n'\n");
        write_executable(&shell, "#!/bin/sh\nprintf '%s\\n' \"$KOLLAB_TEST_INSTALLED\"\n");

        let old_shell = std::env::var_os("SHELL");
        let old_installed = std::env::var_os("KOLLAB_TEST_INSTALLED");
        std::env::set_var("SHELL", &shell);
        std::env::set_var("KOLLAB_TEST_INSTALLED", &installed);
        let selected = pick_kollab(DesktopChannel::Nightly);
        match old_shell {
            Some(value) => std::env::set_var("SHELL", value),
            None => std::env::remove_var("SHELL"),
        }
        match old_installed {
            Some(value) => std::env::set_var("KOLLAB_TEST_INSTALLED", value),
            None => std::env::remove_var("KOLLAB_TEST_INSTALLED"),
        }
        std::fs::remove_file(&bundled).unwrap();
        std::fs::remove_dir_all(&fixtures).unwrap();

        assert_eq!(selected, Some(bundled));
    }

    #[cfg(unix)]
    #[test]
    fn kollab_version_reads_the_last_word() {
        let script = std::env::temp_dir().join("kollab-desktop-test-version.sh");
        std::fs::write(&script, "#!/bin/sh\necho kollab-aarch64-apple-darwin 0.15.7\n").unwrap();
        Command::new("chmod").arg("+x").arg(&script).status().unwrap();
        assert_eq!(kollab_version(&script), Some(vec![0, 15, 7]));
        assert!(Some(vec![0, 16, 0]) > kollab_version(&script));
        assert_eq!(kollab_version(Path::new("/nonexistent/kollab")), None);
    }
}
