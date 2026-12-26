//! Navigation policy for the bundled phone app.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum NavigationDecision {
    Stay,
    OpenOutside,
    Block,
}

#[cfg(target_os = "android")]
const APP_SCHEME: &str = "http";
#[cfg(target_os = "android")]
const APP_HOST: &str = "tauri.localhost";

#[cfg(not(target_os = "android"))]
const APP_SCHEME: &str = "tauri";
#[cfg(not(target_os = "android"))]
const APP_HOST: &str = "localhost";

/// Select the first secure opened address for the page to validate.
pub(crate) fn first_https(urls: &[tauri::Url]) -> Option<&tauri::Url> {
    urls.iter().find(|url| url.scheme() == "https")
}

/// Classify a navigation without side effects; only the app origin may stay in the WebView.
pub(crate) fn classify_navigation(url: &tauri::Url) -> NavigationDecision {
    if url.scheme().eq_ignore_ascii_case(APP_SCHEME)
        && url
            .host_str()
            .is_some_and(|host| host.eq_ignore_ascii_case(APP_HOST))
        && url.port().is_none()
        && url.username().is_empty()
        && url.password().is_none()
    {
        return NavigationDecision::Stay;
    }

    if matches!(url.scheme(), "http" | "https" | "mailto") {
        NavigationDecision::OpenOutside
    } else {
        NavigationDecision::Block
    }
}

#[cfg(test)]
mod tests {
    use super::{classify_navigation, NavigationDecision};

    fn decide(url: &str) -> NavigationDecision {
        classify_navigation(&tauri::Url::parse(url).expect("test URL should parse"))
    }

    #[test]
    fn opened_link_selects_first_https() {
        let urls = [
            "custom://example",
            "https://example.test/one",
            "https://example.test/two",
        ]
        .map(|url| tauri::Url::parse(url).unwrap());
        assert_eq!(super::first_https(&urls), Some(&urls[1]));
        assert_eq!(super::first_https(&urls[..1]), None);
    }

    #[test]
    fn app_origin_stays_for_any_path_and_query() {
        #[cfg(target_os = "android")]
        let app_url = "http://tauri.localhost/any/path?relink#phone";
        #[cfg(not(target_os = "android"))]
        let app_url = "tauri://localhost/any/path?relink#phone";

        assert_eq!(decide(app_url), NavigationDecision::Stay);
    }

    #[test]
    fn app_origin_scheme_and_host_are_case_insensitive() {
        #[cfg(target_os = "android")]
        let app_url = "HTTP://TAURI.LOCALHOST/?relink";
        #[cfg(not(target_os = "android"))]
        let app_url = "TAURI://LOCALHOST/?relink";

        assert_eq!(decide(app_url), NavigationDecision::Stay);
    }

    #[test]
    fn https_and_mailto_open_outside() {
        assert_eq!(
            decide("https://kollabor.ai/relay/v1/phone/"),
            NavigationDecision::OpenOutside
        );
        assert_eq!(
            decide("HTTPS://example.test/path"),
            NavigationDecision::OpenOutside
        );
        assert_eq!(
            decide("mailto:help@kollabor.ai"),
            NavigationDecision::OpenOutside
        );
    }

    #[test]
    fn deceptive_hosts_do_not_match_the_app_origin() {
        assert_eq!(
            decide("https://tauri.localhost.evil.com/"),
            NavigationDecision::OpenOutside
        );
        assert_eq!(decide("tauri://localhost.evil/"), NavigationDecision::Block);
    }

    #[test]
    fn other_http_hosts_open_outside() {
        assert_eq!(
            decide("http://example.test/"),
            NavigationDecision::OpenOutside
        );
        assert_eq!(
            decide("http://tauri.localhost.evil/"),
            NavigationDecision::OpenOutside
        );
        assert_eq!(
            decide("http://user@tauri.localhost/"),
            NavigationDecision::OpenOutside
        );
    }

    #[test]
    fn non_web_schemes_are_blocked() {
        assert_eq!(decide("file:///etc/passwd"), NavigationDecision::Block);
        assert_eq!(decide("javascript:alert(1)"), NavigationDecision::Block);
        assert_eq!(decide("data:text/plain,hi"), NavigationDecision::Block);
        assert_eq!(decide("custom:thing"), NavigationDecision::Block);
    }

    #[test]
    fn an_explicit_port_is_not_the_app_origin() {
        #[cfg(target_os = "android")]
        let app_url = "http://tauri.localhost:8080/";
        #[cfg(not(target_os = "android"))]
        let app_url = "tauri://localhost:8080/";

        assert_eq!(
            decide(app_url),
            if cfg!(target_os = "android") {
                NavigationDecision::OpenOutside
            } else {
                NavigationDecision::Block
            }
        );
    }
}
