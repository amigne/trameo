//! Trameo for Windows and Android (#91, #92, ADR 0041): the web app in a window, served by
//! the application itself so that it opens offline, and connected to the person's Trameo
//! server.

#[cfg(target_os = "android")]
mod keystore;
mod relay;

use http::header::{CONTENT_SECURITY_POLICY, CONTENT_TYPE};
use http::{Response, StatusCode};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, Runtime, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_opener::OpenerExt;

#[cfg(target_os = "android")]
use crate::relay::{IpcRequest, IpcResponse};
use crate::relay::{Relay, Reply, device_name};

/// The protocol the page is served from.
const SCHEME: &str = "trameo";

/// Address of the page: WebView2 (Windows) and Android reach a custom protocol over http.
fn app_url() -> url::Url {
    let address = if cfg!(any(windows, target_os = "android")) {
        "http://trameo.localhost/"
    } else {
        "trameo://localhost/"
    };
    address.parse().expect("valid address")
}

/// The application's own pages: exactly its address, scheme, host and port included.
fn is_app_url(url: &url::Url) -> bool {
    let app = app_url();
    url.scheme() == app.scheme() && url.host_str() == app.host_str() && url.port() == app.port()
}

/// Links the system opens, not this application: other sites in the person's browser,
/// e-mail addresses and phone numbers in the application chosen for them.
fn is_outside(url: &url::Url) -> bool {
    matches!(url.scheme(), "http" | "https" | "mailto" | "tel") && !is_app_url(url)
}

fn open_outside<R: Runtime>(app: &AppHandle<R>, url: &url::Url) {
    if is_outside(url) {
        let _ = app.opener().open_url(url.as_str(), None::<&str>);
    }
}

/// What the page may load (#289): the same policy as the one Caddy gives browsers, but sync
/// opens a WebSocket to the server the person chose, known only at run time (`ws:`/`wss:`).
/// `/api/…` and `/native/…` are served by the application itself (`'self'`).
pub const CONTENT_POLICY: &str = "default-src 'self'; script-src 'self'; \
style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; \
font-src 'self' data:; connect-src 'self' ws: wss:; frame-src 'self' blob:; \
worker-src 'none'; object-src 'none'; base-uri 'self'; form-action 'self'; \
frame-ancestors 'none'";

/// An asset of the web app; the routes of the application (`/page/…`) get its page.
fn asset<R: Runtime>(app: &AppHandle<R>, path: &str) -> Response<Vec<u8>> {
    let resolver = app.asset_resolver();
    let is_route = !path.rsplit('/').next().unwrap_or("").contains('.');
    let found = resolver.get(path.to_string()).or_else(|| {
        is_route
            .then(|| resolver.get("index.html".to_string()))
            .flatten()
    });
    match found {
        Some(asset) => Response::builder()
            .header(CONTENT_TYPE, asset.mime_type)
            .header(CONTENT_SECURITY_POLICY, CONTENT_POLICY)
            .body(asset.bytes)
            .expect("valid response"),
        None => Response::builder()
            .status(StatusCode::NOT_FOUND)
            .body(Vec::new())
            .expect("valid response"),
    }
}

/// Set before the page loads. On Android, links meant for a new tab would do nothing: they
/// go through a navigation instead, which opens them in the browser.
fn init_script() -> String {
    let mut script = format!(
        "window.__TRAMEO_NATIVE__ = {{ platform: {:?}, version: {:?}, build: {:?} }};",
        std::env::consts::OS,
        env!("CARGO_PKG_VERSION"),
        // The build date, recorded by build.rs for packaged builds; empty otherwise (#757).
        option_env!("TRAMEO_BUILD_DATE").unwrap_or("")
    );
    if cfg!(mobile) {
        script.push_str(
            r#"
document.addEventListener("click", (event) => {
  const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
  if (!link) return;
  const url = new URL(link.href, location.href);
  if (url.origin !== location.origin && /^(https?|mailto|tel):$/.test(url.protocol)) {
    event.preventDefault();
    location.href = url.href;
  }
}, true);"#,
        );
    }
    if cfg!(target_os = "android") {
        script.push_str(ANDROID_BODIES);
    }
    script
}

/// The Android WebView gives the application's protocol no request body (#92): requests of
/// the page to `/api/…` and `/native/…` with a method that may carry one go through the IPC
/// instead (`relay_request`), and come back as an ordinary response. The IPC of Android
/// carries JSON: bodies cross it as base64 text, not as arrays of numbers (#551), which
/// took about 13 bytes of the page's memory per byte.
const ANDROID_BODIES: &str = r#"
(() => {
  const send = window.fetch.bind(window);
  const empty = [101, 204, 205, 304];
  const toBase64 = (bytes) => {
    if (bytes.toBase64) return bytes.toBase64();
    let text = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return btoa(text);
  };
  const fromBase64 = (text) => {
    if (Uint8Array.fromBase64) return Uint8Array.fromBase64(text);
    const raw = atob(text);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return bytes;
  };
  window.fetch = async (input, init) => {
    const request = new Request(input, init);
    const url = new URL(request.url);
    const relayed =
      url.origin === location.origin &&
      (url.pathname.startsWith("/api/") || url.pathname.startsWith("/native/"));
    if (!relayed || request.method === "GET" || request.method === "HEAD") return send(request);
    const body = new Uint8Array(await request.arrayBuffer());
    const answer = await window.__TAURI_INTERNALS__.invoke("relay_request", {
      request: {
        method: request.method,
        path: url.pathname + url.search,
        headers: [...request.headers],
        body: toBase64(body),
      },
    });
    return new Response(empty.includes(answer.status) ? null : fromBase64(answer.body), {
      status: answer.status,
      headers: answer.headers,
    });
  };
})();"#;

/// A request of the page with a body (#92): the Android WebView gives none to the
/// application's protocol, so the page sends those requests here (see `init_script`).
/// Only Android has it: elsewhere the page has no use for it.
#[cfg(target_os = "android")]
#[tauri::command]
async fn relay_request(
    relay: tauri::State<'_, Relay>,
    request: IpcRequest,
) -> Result<IpcResponse, ()> {
    Ok(relay.handle_ipc(request).await)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let builder = tauri::Builder::default().plugin(tauri_plugin_opener::init());
    #[cfg(target_os = "android")]
    let builder = builder.invoke_handler(tauri::generate_handler![relay_request]);
    builder
        .register_asynchronous_uri_scheme_protocol(SCHEME, |ctx, request, responder| {
            let app = ctx.app_handle().clone();
            tauri::async_runtime::spawn(async move {
                let relay = app.state::<Relay>();
                let response = match relay.handle(&request).await {
                    Reply::Asset(path) => asset(&app, &path),
                    Reply::Response(response) => response,
                };
                responder.respond(response);
            });
        })
        .setup(|app| {
            let file = app.path().app_config_dir()?.join("connection.json");
            // On Android, the token is encrypted with a key of the Keystore (#634).
            #[cfg(target_os = "android")]
            let vault: Option<Box<dyn relay::Vault>> = Some(Box::new(keystore::Keystore));
            #[cfg(not(target_os = "android"))]
            let vault: Option<Box<dyn relay::Vault>> = None;
            app.manage(Relay::with_vault(file, device_name(), vault));
            let navigation = app.handle().clone();
            let popups = app.handle().clone();
            WebviewWindowBuilder::new(app, "main", WebviewUrl::CustomProtocol(app_url()))
                .title("Trameo")
                .inner_size(1280.0, 820.0)
                .min_inner_size(420.0, 520.0)
                .initialization_script(init_script())
                // The window's own drag and drop catches every drag on Windows, so the
                // page's (pages in the sidebar, blocks, files on the editor) never got a
                // drop (#328). The page handles dropped files itself.
                .disable_drag_drop_handler()
                .on_navigation(move |url| {
                    if is_app_url(url) || matches!(url.scheme(), "about" | "blob" | "data") {
                        return true;
                    }
                    open_outside(&navigation, url);
                    false
                })
                .on_new_window(move |url, _features| {
                    open_outside(&popups, &url);
                    NewWindowResponse::Deny
                })
                .build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Trameo");
}

#[cfg(test)]
mod tests {
    use super::{CONTENT_POLICY, app_url, is_app_url, is_outside};

    #[test]
    fn links_the_system_opens() {
        for link in [
            "https://example.org/",
            "mailto:someone@example.org",
            "tel:+41791234567",
        ] {
            assert!(is_outside(&link.parse().unwrap()), "{link}");
        }
        for link in ["file:///etc/hosts", "blob:https://example.org/1", "data:,x"] {
            assert!(!is_outside(&link.parse().unwrap()), "{link}");
        }
        assert!(!is_outside(&app_url()));
    }

    #[test]
    fn only_the_applications_own_address_is_the_application() {
        assert!(is_app_url(&app_url()));
        assert!(is_app_url(&app_url().join("page/abc?x=1").unwrap()));
        let other_scheme = if app_url().scheme() == "http" {
            "https://trameo.localhost/"
        } else {
            "trameo://elsewhere/"
        };
        for other in [
            other_scheme,
            "http://trameo.localhost:8080/",
            "https://trameo.localhost.example.org/",
            "https://example.org/",
        ] {
            assert!(!is_app_url(&other.parse().unwrap()), "{other}");
        }
    }

    #[test]
    fn the_page_runs_only_the_applications_scripts() {
        let directives: Vec<&str> = CONTENT_POLICY.split("; ").collect();
        assert!(directives.contains(&"script-src 'self'"));
        assert!(directives.contains(&"object-src 'none'"));
        assert!(directives.contains(&"connect-src 'self' ws: wss:"));
        assert!(directives.contains(&"frame-ancestors 'none'"));
        assert!(!CONTENT_POLICY.contains("unsafe-eval"));
        assert!(!CONTENT_POLICY.contains("  "));
    }

    /// The window's policy in `tauri.conf.json` is the one the application serves (#572).
    #[test]
    fn the_configuration_has_the_same_policy() {
        let text = include_str!("../tauri.conf.json");
        let config: serde_json::Value = serde_json::from_str(text).unwrap();
        let policy = config["app"]["security"]["csp"].as_str();
        assert_eq!(policy, Some(CONTENT_POLICY));
    }
}
