//! What the application serves to its page (ADR 0041): the web app itself, its connection
//! at `/native/…`, and `/api/…` relayed to the chosen server with the device's token.
//!
//! The page never sees the token: it lives here and in a file of the application's
//! configuration folder. The relay drops cookies both ways, so the server only ever sees
//! the token.

use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::RwLock;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

use http::header::{CONTENT_TYPE, HeaderName};
use http::{Method, Request, Response, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

/// What to answer: an asset of the web app, or a response made here.
pub enum Reply {
    Asset(String),
    Response(Response<Vec<u8>>),
}

/// The server the device is signed in to, and its personal access token.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Connection {
    pub server: String,
    pub token: String,
}

/// Protects the token kept on the device (#634): on Android, a key of the Android Keystore
/// that never leaves it. Elsewhere there is none, and the token is kept as it is.
pub trait Vault: Send + Sync {
    /// The token, encrypted; an error keeps the device from saving the connection.
    fn seal(&self, token: &str) -> Result<String, String>;
    /// The token, decrypted; None when the key is lost (app data cleared, key invalidated)
    /// or the file was changed: the device is then signed out.
    fn open(&self, sealed: &str) -> Option<String>;
    /// Deletes the key, at sign-out.
    fn forget(&self);
}

/// `connection.json`: the token in clear without a vault, encrypted with one.
#[derive(Serialize, Deserialize)]
struct Stored {
    server: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    token: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    sealed_token: Option<String>,
}

pub struct Relay {
    client: reqwest::Client,
    file: PathBuf,
    device: String,
    connection: RwLock<Option<Connection>>,
    vault: Option<Box<dyn Vault>>,
}

/// The connection kept in `file`. With a vault, a token kept in clear by an older version
/// is encrypted at once (the session goes on), and a token that no longer opens signs the
/// device out.
fn load_connection(file: &Path, vault: Option<&dyn Vault>) -> Option<Connection> {
    let stored = serde_json::from_slice::<Stored>(&std::fs::read(file).ok()?).ok()?;
    let server = stored.server;
    match (vault, stored.token, stored.sealed_token) {
        (Some(vault), _, Some(sealed)) => match vault.open(&sealed) {
            Some(token) => Some(Connection { server, token }),
            None => {
                let _ = std::fs::remove_file(file);
                vault.forget();
                None
            }
        },
        (Some(vault), Some(token), None) => {
            if let Ok(sealed) = vault.seal(&token) {
                let stored = Stored {
                    server: server.clone(),
                    token: None,
                    sealed_token: Some(sealed),
                };
                if let Ok(bytes) = serde_json::to_vec(&stored) {
                    // Not written: the clear file stays, and is encrypted at the next start.
                    let _ = write_whole(file, &bytes);
                }
            }
            Some(Connection { server, token })
        }
        (None, Some(token), _) => Some(Connection { server, token }),
        _ => None,
    }
}

/// A request of the page carried by the application's IPC instead of its protocol (#92).
/// The Android WebView gives the protocol no request body, so the page sends the requests
/// that have one this way; `path` keeps the query. The body crosses as base64 text (#551).
#[derive(Debug, Deserialize)]
#[cfg_attr(not(target_os = "android"), allow(dead_code))]
pub struct IpcRequest {
    pub method: String,
    pub path: String,
    #[serde(default)]
    pub headers: Vec<(String, String)>,
    #[serde(default, with = "base64_body")]
    pub body: Vec<u8>,
}

/// The answer to an [`IpcRequest`], rebuilt as a response by the page.
#[derive(Debug, Serialize)]
#[cfg_attr(not(target_os = "android"), allow(dead_code))]
pub struct IpcResponse {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    #[serde(with = "base64_body")]
    pub body: Vec<u8>,
}

/// Bodies over the IPC as base64 text: the IPC of Android carries JSON, where bytes would
/// be an array of numbers, about 13 bytes of the page's memory each (#551).
#[cfg_attr(not(target_os = "android"), allow(dead_code))]
mod base64_body {
    use base64::Engine;
    use base64::engine::general_purpose::STANDARD;
    use serde::{Deserialize, Deserializer, Serializer};

    pub fn serialize<S: Serializer>(bytes: &[u8], serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(&STANDARD.encode(bytes))
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Vec<u8>, D::Error> {
        let text = String::deserialize(deserializer)?;
        STANDARD.decode(text).map_err(serde::de::Error::custom)
    }
}

impl From<Response<Vec<u8>>> for IpcResponse {
    fn from(response: Response<Vec<u8>>) -> Self {
        let headers = response
            .headers()
            .iter()
            .filter_map(|(name, value)| {
                Some((name.as_str().to_string(), value.to_str().ok()?.to_string()))
            })
            .collect();
        Self {
            status: response.status().as_u16(),
            headers,
            body: response.into_body(),
        }
    }
}

#[derive(Deserialize)]
struct ConnectIn {
    server: String,
    email: String,
    password: String,
}

/// Headers of the page's requests that go on to the server. Cookies never do, nor the
/// page's origin: the request carries the token instead.
fn forwarded_request_header(name: &str) -> bool {
    !matches!(
        name,
        "host"
            | "cookie"
            | "authorization"
            | "origin"
            | "referer"
            | "connection"
            | "content-length"
            | "transfer-encoding"
            | "accept-encoding"
            | "keep-alive"
            | "upgrade"
    )
}

/// Headers of the server's responses that come back to the page.
fn forwarded_response_header(name: &str) -> bool {
    !matches!(
        name,
        "set-cookie"
            | "connection"
            | "content-length"
            | "transfer-encoding"
            | "keep-alive"
            | "strict-transport-security"
            | "alt-svc"
    )
}

/// The origin of a server address, `https://notes.example.org`; None if it is not one.
pub fn server_origin(input: &str) -> Option<String> {
    let url = url::Url::parse(input.trim()).ok()?;
    if !matches!(url.scheme(), "http" | "https") || url.host_str().is_none() {
        return None;
    }
    Some(url.origin().ascii_serialization())
}

/// The name of the device's token, as its owner sees it among their tokens.
pub fn device_name() -> String {
    let platform = match std::env::consts::OS {
        "windows" => "Windows",
        "macos" => "macOS",
        "linux" => "Linux",
        "android" => "Android",
        "ios" => "iOS",
        other => other,
    };
    let host = if cfg!(target_os = "android") {
        // The model of the phone, "Pixel 9": Android has no host name to show.
        std::process::Command::new("getprop")
            .arg("ro.product.model")
            .output()
            .ok()
            .and_then(|out| String::from_utf8(out.stdout).ok())
    } else {
        std::env::var("COMPUTERNAME")
            .or_else(|_| std::env::var("HOSTNAME"))
            .ok()
    }
    .map(|h| h.trim().to_string())
    .filter(|h| !h.is_empty());
    match host {
        Some(host) => format!("Trameo for {platform} ({host})"),
        None => format!("Trameo for {platform}"),
    }
}

/// Where the server serves the files of the extension modules (#108).
const MODULE_FILES: &str = "/api/v1/modules/files/";

/// Keeps a module file on the device; a copy that cannot be written is fetched again later.
fn keep(path: &Path, body: &[u8]) {
    if write_whole(path, body).is_ok() {
        drop_other_versions(path);
    }
}

/// Bounds the copies of module files (#577): once a file of a module is kept under a new
/// checksum, the files kept under its other checksums go (`<id>~<checksum>~<path>`).
fn drop_other_versions(path: &Path) {
    let (Some(dir), Some(name)) = (path.parent(), path.file_name().and_then(|n| n.to_str())) else {
        return;
    };
    let mut parts = name.splitn(3, '~');
    let (Some(id), Some(tag)) = (parts.next(), parts.next()) else {
        return;
    };
    let module = format!("{id}~");
    let version = format!("{id}~{tag}~");
    let Ok(entries) = std::fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let other = entry.file_name();
        let other = other.to_string_lossy();
        if other.starts_with(&module) && !other.starts_with(&version) {
            let _ = std::fs::remove_file(entry.path());
        }
    }
}

/// Writes a file whole or not at all (#551): into a file of its own next to it, then
/// renamed over it, so a crash leaves the previous file or none, never half of one. Only
/// the account may read it (on Unix: Android, Linux): it is created so.
fn write_whole(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let (Some(dir), Some(name)) = (path.parent(), path.file_name()) else {
        return Err(std::io::Error::other("not a file path"));
    };
    std::fs::create_dir_all(dir)?;
    let partial = dir.join(format!(
        ".{}.{}-{}.partial",
        name.to_string_lossy(),
        std::process::id(),
        NEXT.fetch_add(1, Ordering::Relaxed)
    ));
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let written = options.open(&partial).and_then(|mut file| {
        file.write_all(bytes)?;
        file.sync_all()?;
        drop(file);
        std::fs::rename(&partial, path)
    });
    if written.is_err() {
        let _ = std::fs::remove_file(&partial);
    }
    written
}

fn module_type(path: &Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()) {
        Some("js" | "mjs") => "text/javascript",
        Some("css") => "text/css",
        Some("json") => "application/json",
        Some("svg") => "image/svg+xml",
        Some("png") => "image/png",
        _ => "application/octet-stream",
    }
}

fn json_response(status: StatusCode, body: Value) -> Response<Vec<u8>> {
    Response::builder()
        .status(status)
        .header(CONTENT_TYPE, "application/json")
        .header("cache-control", "no-store")
        .body(body.to_string().into_bytes())
        .expect("valid response")
}

fn error(status: StatusCode, code: &str, detail: &str) -> Response<Vec<u8>> {
    json_response(
        status,
        json!({ "code": code, "detail": detail, "params": {} }),
    )
}

fn unreachable_server() -> Response<Vec<u8>> {
    error(
        StatusCode::BAD_GATEWAY,
        "server_unreachable",
        "Cannot reach the server.",
    )
}

/// The certificate authorities the relay trusts for HTTPS. On Android, the system's
/// checker that reqwest uses by default needs Java code the application does not bundle,
/// and stops at the first HTTPS request: the public authorities are used instead.
#[cfg(target_os = "android")]
fn trusted_roots(builder: reqwest::ClientBuilder) -> reqwest::ClientBuilder {
    builder.tls_certs_only(
        webpki_root_certs::TLS_SERVER_ROOT_CERTS
            .iter()
            .filter_map(|der| reqwest::Certificate::from_der(der).ok()),
    )
}

/// Elsewhere, the system's own certificate authorities.
#[cfg(not(target_os = "android"))]
fn trusted_roots(builder: reqwest::ClientBuilder) -> reqwest::ClientBuilder {
    builder
}

impl Relay {
    /// `file` keeps the connection between launches, the token in clear.
    #[cfg(test)]
    pub fn new(file: PathBuf, device: String) -> Self {
        Self::with_vault(file, device, None)
    }

    /// The same, the token protected by `vault` (#634).
    pub fn with_vault(file: PathBuf, device: String, vault: Option<Box<dyn Vault>>) -> Self {
        let connection = load_connection(&file, vault.as_deref());
        let client = trusted_roots(reqwest::Client::builder())
            .connect_timeout(Duration::from_secs(10))
            // A server that stops answering mid-way: the request fails rather than hang
            // (#551). Long enough for a large import to be read.
            .read_timeout(Duration::from_secs(300))
            .user_agent(format!(
                "Trameo/{} ({})",
                env!("CARGO_PKG_VERSION"),
                std::env::consts::OS
            ))
            .build()
            .expect("HTTP client");
        Self {
            client,
            file,
            device,
            connection: RwLock::new(connection),
            vault,
        }
    }

    pub fn connection(&self) -> Option<Connection> {
        self.connection.read().expect("connection lock").clone()
    }

    fn set_connection(&self, connection: Option<Connection>) -> std::io::Result<()> {
        // The copies of module files belong to one server (#577): signed out, or connected
        // to another server, the device keeps none of them.
        let server = |c: &Option<Connection>| c.as_ref().map(|c| c.server.clone());
        if (connection.is_none() || server(&connection) != server(&self.connection()))
            && let Some(dir) = self.file.parent()
        {
            let _ = std::fs::remove_dir_all(dir.join("modules"));
        }
        match &connection {
            Some(value) => {
                let stored = match &self.vault {
                    Some(vault) => Stored {
                        server: value.server.clone(),
                        token: None,
                        sealed_token: Some(
                            vault.seal(&value.token).map_err(std::io::Error::other)?,
                        ),
                    },
                    None => Stored {
                        server: value.server.clone(),
                        token: Some(value.token.clone()),
                        sealed_token: None,
                    },
                };
                write_whole(&self.file, &serde_json::to_vec(&stored)?)?;
            }
            None => {
                if let Some(vault) = &self.vault {
                    vault.forget();
                }
                match std::fs::remove_file(&self.file) {
                    Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(e),
                    _ => {}
                }
            }
        }
        *self.connection.write().expect("connection lock") = connection;
        Ok(())
    }

    pub async fn handle(&self, request: &Request<Vec<u8>>) -> Reply {
        let path = request.uri().path();
        if path.starts_with("/api/") {
            Reply::Response(self.forward(request).await)
        } else if let Some(action) = path.strip_prefix("/native/") {
            Reply::Response(self.native(action, request).await)
        } else {
            Reply::Asset(path.to_string())
        }
    }

    /// A request that came over the IPC: only `/api/…` and `/native/…`, answered as the
    /// protocol would answer it.
    #[cfg_attr(not(target_os = "android"), allow(dead_code))]
    pub async fn handle_ipc(&self, input: IpcRequest) -> IpcResponse {
        if !(input.path.starts_with("/api/") || input.path.starts_with("/native/")) {
            return error(StatusCode::NOT_FOUND, "not_found", "Not found").into();
        }
        let Ok(method) = Method::from_bytes(input.method.as_bytes()) else {
            return error(StatusCode::BAD_REQUEST, "bad_request", "Invalid method").into();
        };
        let mut builder = Request::builder()
            .method(method)
            .uri(format!("http://trameo.localhost{}", input.path));
        for (name, value) in &input.headers {
            if let (Ok(name), Ok(value)) = (
                HeaderName::from_bytes(name.as_bytes()),
                http::HeaderValue::from_str(value),
            ) {
                builder = builder.header(name, value);
            }
        }
        let Ok(request) = builder.body(input.body) else {
            return error(StatusCode::BAD_REQUEST, "bad_request", "Invalid request").into();
        };
        match self.handle(&request).await {
            Reply::Response(response) => response.into(),
            Reply::Asset(_) => error(StatusCode::NOT_FOUND, "not_found", "Not found").into(),
        }
    }

    /// Files of the extension modules (#108): their address carries the package's
    /// checksum, so a copy kept on the device never goes stale. Kept, they load the
    /// modules without network.
    fn module_cache(&self, request: &Request<Vec<u8>>) -> Option<PathBuf> {
        if request.method() != Method::GET {
            return None;
        }
        let rest = request.uri().path().strip_prefix(MODULE_FILES)?;
        let safe_part = |part: &str| !part.is_empty() && part != "." && part != "..";
        let safe_char = |c: char| c.is_ascii_alphanumeric() || "-_./".contains(c);
        if !rest.split('/').all(safe_part) || !rest.chars().all(safe_char) {
            return None;
        }
        let dir = self.file.parent()?.join("modules");
        Some(dir.join(rest.replace('/', "~")))
    }

    async fn forward(&self, request: &Request<Vec<u8>>) -> Response<Vec<u8>> {
        let cached = self.module_cache(request);
        if let Some(path) = &cached
            && let Ok(body) = std::fs::read(path)
        {
            return Response::builder()
                .status(StatusCode::OK)
                .header("content-type", module_type(path))
                .header("cache-control", "public, max-age=31536000, immutable")
                .body(body)
                .expect("valid response");
        }
        let response = self.forward_to_server(request).await;
        if let Some(path) = cached
            && response.status() == StatusCode::OK
        {
            keep(&path, response.body());
        }
        response
    }

    async fn forward_to_server(&self, request: &Request<Vec<u8>>) -> Response<Vec<u8>> {
        let Some(connection) = self.connection() else {
            return error(
                StatusCode::SERVICE_UNAVAILABLE,
                "not_connected",
                "Not connected to a server",
            );
        };
        let target = request.uri().path_and_query().map_or("/", |p| p.as_str());
        let mut builder = self
            .client
            .request(
                request.method().clone(),
                format!("{}{target}", connection.server),
            )
            .bearer_auth(&connection.token)
            .body(request.body().clone());
        for (name, value) in request.headers() {
            if forwarded_request_header(name.as_str()) {
                builder = builder.header(name, value);
            }
        }
        let Ok(response) = builder.send().await else {
            return unreachable_server();
        };
        let mut reply = Response::builder().status(response.status());
        for (name, value) in response.headers() {
            if forwarded_response_header(name.as_str()) {
                reply = reply.header(name, value);
            }
        }
        match response.bytes().await {
            Ok(body) => reply.body(body.to_vec()).expect("valid response"),
            Err(_) => unreachable_server(),
        }
    }

    async fn native(&self, action: &str, request: &Request<Vec<u8>>) -> Response<Vec<u8>> {
        let language = request.headers().get("accept-language").cloned();
        match (request.method(), action) {
            (&Method::GET, "state") => json_response(
                StatusCode::OK,
                json!({ "server": self.connection().map(|c| c.server) }),
            ),
            (&Method::POST, "connect") => {
                let Ok(body) = serde_json::from_slice::<ConnectIn>(request.body()) else {
                    return error(
                        StatusCode::BAD_REQUEST,
                        "invalid_server",
                        "Invalid server address",
                    );
                };
                self.connect(body, language).await
            }
            (&Method::POST, "disconnect") => {
                self.disconnect().await;
                json_response(StatusCode::OK, json!({ "server": null }))
            }
            _ => error(StatusCode::NOT_FOUND, "not_found", "Not found"),
        }
    }

    /// Signs the device in: checks that a Trameo server answers, then asks it for a token
    /// named after the device. The server's own refusals reach the page as they are.
    async fn connect(
        &self,
        body: ConnectIn,
        language: Option<http::HeaderValue>,
    ) -> Response<Vec<u8>> {
        let Some(server) = server_origin(&body.server) else {
            return error(
                StatusCode::BAD_REQUEST,
                "invalid_server",
                "Invalid server address",
            );
        };
        let instance = self
            .client
            .get(format!("{server}/api/v1/instance"))
            .send()
            .await;
        let Ok(instance) = instance else {
            return unreachable_server();
        };
        let trameo = instance.status().is_success()
            && instance
                .json::<Value>()
                .await
                .is_ok_and(|v| v.get("instance_id").is_some_and(Value::is_string));
        if !trameo {
            return error(
                StatusCode::BAD_REQUEST,
                "not_a_trameo_server",
                "No Trameo instance answers at this address",
            );
        }
        let mut sign_in = self
            .client
            .post(format!("{server}/api/v1/auth/device"))
            .json(&json!({
                "email": body.email,
                "password": body.password,
                "device": self.device,
            }));
        if let Some(language) = language {
            sign_in = sign_in.header(HeaderName::from_static("accept-language"), language);
        }
        let Ok(response) = sign_in.send().await else {
            return unreachable_server();
        };
        let status = response.status();
        let Ok(answer) = response.json::<Value>().await else {
            return unreachable_server();
        };
        if status != StatusCode::CREATED {
            return json_response(status, answer);
        }
        let Some(token) = answer.get("token").and_then(Value::as_str) else {
            return unreachable_server();
        };
        let connection = Connection {
            server: server.clone(),
            token: token.to_string(),
        };
        if self.set_connection(Some(connection)).is_err() {
            return error(
                StatusCode::INTERNAL_SERVER_ERROR,
                "storage_failed",
                "Cannot save the connection on this device",
            );
        }
        json_response(StatusCode::OK, json!({ "server": server }))
    }

    /// Signs the device out: revokes its token when the server answers, and forgets it
    /// in any case.
    async fn disconnect(&self) {
        if let Some(connection) = self.connection() {
            let _ = self
                .client
                .delete(format!("{}/api/v1/auth/device", connection.server))
                .bearer_auth(&connection.token)
                .timeout(Duration::from_secs(5))
                .send()
                .await;
        }
        let _ = self.set_connection(None);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_file(name: &str) -> PathBuf {
        std::env::temp_dir()
            .join(format!("trameo-relay-{name}-{}", std::process::id()))
            .join("connection.json")
    }

    fn request(method: &str, uri: &str, body: &str) -> Request<Vec<u8>> {
        Request::builder()
            .method(method)
            .uri(uri)
            .body(body.as_bytes().to_vec())
            .unwrap()
    }

    async fn answer(relay: &Relay, request: Request<Vec<u8>>) -> (StatusCode, Value) {
        match relay.handle(&request).await {
            Reply::Response(response) => (
                response.status(),
                serde_json::from_slice(response.body()).unwrap_or(Value::Null),
            ),
            Reply::Asset(path) => panic!("asset {path}"),
        }
    }

    #[test]
    fn server_addresses() {
        assert_eq!(
            server_origin("https://notes.example.org/"),
            Some("https://notes.example.org".into())
        );
        assert_eq!(
            server_origin(" http://192.168.1.20:8080/a "),
            Some("http://192.168.1.20:8080".into())
        );
        assert_eq!(server_origin("ftp://notes.example.org"), None);
        assert_eq!(server_origin("notes.example.org"), None);
    }

    #[test]
    fn headers_that_cross() {
        assert!(forwarded_request_header("accept-language"));
        assert!(forwarded_request_header("range"));
        assert!(forwarded_request_header("content-type"));
        assert!(!forwarded_request_header("cookie"));
        assert!(!forwarded_request_header("authorization"));
        assert!(!forwarded_request_header("origin"));
        assert!(forwarded_response_header("content-disposition"));
        assert!(forwarded_response_header("retry-after"));
        assert!(!forwarded_response_header("set-cookie"));
    }

    #[test]
    fn device_names() {
        assert!(device_name().starts_with("Trameo for "));
    }

    #[tokio::test]
    async fn pages_and_assets_come_from_the_application() {
        let relay = Relay::new(temp_file("assets"), "Test".into());
        for path in ["/", "/page/abc", "/assets/index.js"] {
            match relay.handle(&request("GET", path, "")).await {
                Reply::Asset(found) => assert_eq!(found, path),
                Reply::Response(_) => panic!("{path} relayed"),
            }
        }
    }

    #[tokio::test]
    async fn module_files_are_kept_for_offline_use() {
        let file = temp_file("modules");
        let relay = Relay::new(file.clone(), "Test".into());
        let path = "/api/v1/modules/files/demo/0123456789abcdef/dist/index.js";
        let kept = relay
            .module_cache(&request("GET", path, ""))
            .expect("cached path");
        let dir = file.parent().unwrap().join("modules");
        assert_eq!(kept, dir.join("demo~0123456789abcdef~dist~index.js"));
        std::fs::create_dir_all(kept.parent().unwrap()).unwrap();
        std::fs::write(&kept, b"export default 1;").unwrap();
        // Served from the device, without a server.
        match relay.handle(&request("GET", path, "")).await {
            Reply::Response(response) => {
                assert_eq!(response.status(), StatusCode::OK);
                assert_eq!(response.headers()["content-type"], "text/javascript");
                assert_eq!(response.body(), b"export default 1;");
            }
            Reply::Asset(_) => panic!("not relayed"),
        }
        for other in [
            "/api/v1/modules/files/demo/../../secret",
            "/api/v1/modules/files/",
            "/api/v1/modules",
        ] {
            assert!(
                relay.module_cache(&request("GET", other, "")).is_none(),
                "{other}"
            );
        }
        assert!(relay.module_cache(&request("POST", path, "")).is_none());
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn module_files_of_one_version_and_one_server_are_kept() {
        let file = temp_file("module-versions");
        let relay = Relay::new(file.clone(), "Test".into());
        let dir = file.parent().unwrap().join("modules");
        let old = dir.join("demo~0000000000000000~dist~index.js");
        let other = dir.join("other~0000000000000000~dist~index.js");
        let new = dir.join("demo~1111111111111111~dist~index.js");
        keep(&old, b"1");
        keep(&other, b"1");
        keep(&new, b"2");
        assert!(!old.exists(), "the former version goes");
        assert!(other.exists() && new.exists());
        let connection = Connection {
            server: "https://one.example".into(),
            token: "trm_x".into(),
        };
        relay.set_connection(Some(connection.clone())).unwrap();
        assert!(!dir.exists(), "another server: no copy kept");
        keep(&new, b"2");
        relay.set_connection(Some(connection)).unwrap();
        assert!(new.exists(), "the same server keeps them");
        relay.set_connection(None).unwrap();
        assert!(!dir.exists(), "signed out: no copy kept");
        let _ = std::fs::remove_dir_all(file.parent().unwrap());
    }

    #[tokio::test]
    async fn without_a_server() {
        let file = temp_file("none");
        let relay = Relay::new(file.clone(), "Test".into());
        assert_eq!(
            answer(&relay, request("GET", "/native/state", "")).await,
            (StatusCode::OK, json!({"server": null}))
        );
        let (status, body) = answer(&relay, request("GET", "/api/v1/auth/session", "")).await;
        assert_eq!(
            (status, body["code"].as_str()),
            (StatusCode::SERVICE_UNAVAILABLE, Some("not_connected"))
        );
        let (status, body) = answer(
            &relay,
            request(
                "POST",
                "/native/connect",
                r#"{"server":"nope","email":"a","password":"b"}"#,
            ),
        )
        .await;
        assert_eq!(
            (status, body["code"].as_str()),
            (StatusCode::BAD_REQUEST, Some("invalid_server"))
        );
        // Nothing listens on port 9 (discard): unreachable.
        let (status, body) = answer(
            &relay,
            request(
                "POST",
                "/native/connect",
                r#"{"server":"http://127.0.0.1:9","email":"a","password":"b"}"#,
            ),
        )
        .await;
        assert_eq!(
            (status, body["code"].as_str()),
            (StatusCode::BAD_GATEWAY, Some("server_unreachable"))
        );
        assert!(!file.exists());
    }

    #[tokio::test]
    async fn the_connection_survives_a_restart() {
        let file = temp_file("restart");
        let relay = Relay::new(file.clone(), "Test".into());
        let connection = Connection {
            server: "https://notes.example.org".into(),
            token: "trm_x".into(),
        };
        relay.set_connection(Some(connection.clone())).unwrap();
        assert_eq!(
            Relay::new(file.clone(), "Test".into()).connection(),
            Some(connection)
        );
        relay.set_connection(None).unwrap();
        assert_eq!(Relay::new(file.clone(), "Test".into()).connection(), None);
    }

    /// A vault that "encrypts" by reversing, and can lose its key.
    struct FakeVault {
        lost: std::sync::Arc<std::sync::atomic::AtomicBool>,
        forgotten: std::sync::Arc<std::sync::atomic::AtomicBool>,
    }

    impl Vault for FakeVault {
        fn seal(&self, token: &str) -> Result<String, String> {
            self.lost.store(false, std::sync::atomic::Ordering::SeqCst);
            Ok(format!(
                "sealed:{}",
                token.chars().rev().collect::<String>()
            ))
        }
        fn open(&self, sealed: &str) -> Option<String> {
            if self.lost.load(std::sync::atomic::Ordering::SeqCst) {
                return None;
            }
            Some(sealed.strip_prefix("sealed:")?.chars().rev().collect())
        }
        fn forget(&self) {
            self.forgotten
                .store(true, std::sync::atomic::Ordering::SeqCst);
            self.lost.store(true, std::sync::atomic::Ordering::SeqCst);
        }
    }

    fn vault() -> (
        Box<dyn Vault>,
        std::sync::Arc<std::sync::atomic::AtomicBool>,
        std::sync::Arc<std::sync::atomic::AtomicBool>,
    ) {
        let lost = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let forgotten = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let vault = FakeVault {
            lost: lost.clone(),
            forgotten: forgotten.clone(),
        };
        (Box::new(vault), lost, forgotten)
    }

    #[test]
    fn the_token_is_kept_encrypted_with_a_vault() {
        let file = temp_file("vault");
        let connection = Connection {
            server: "https://notes.example.org".into(),
            token: "trm_secret".into(),
        };
        let (v, _, _) = vault();
        let relay = Relay::with_vault(file.clone(), "Test".into(), Some(v));
        relay.set_connection(Some(connection.clone())).unwrap();
        let text = std::fs::read_to_string(&file).unwrap();
        assert!(!text.contains("trm_secret"), "{text}");
        assert!(text.contains("sealed_token"));
        let (v, _, _) = vault();
        assert_eq!(
            Relay::with_vault(file.clone(), "Test".into(), Some(v)).connection(),
            Some(connection)
        );
        // Signing out deletes the key along with the file.
        let (v, _, forgotten) = vault();
        let relay = Relay::with_vault(file.clone(), "Test".into(), Some(v));
        relay.set_connection(None).unwrap();
        assert!(!file.exists());
        assert!(forgotten.load(std::sync::atomic::Ordering::SeqCst));
        let _ = std::fs::remove_dir_all(file.parent().unwrap());
    }

    #[test]
    fn a_clear_token_is_encrypted_at_the_next_start() {
        let file = temp_file("migrate");
        let connection = Connection {
            server: "https://notes.example.org".into(),
            token: "trm_older".into(),
        };
        // Written by an older version: the token in clear.
        Relay::new(file.clone(), "Test".into())
            .set_connection(Some(connection.clone()))
            .unwrap();
        assert!(
            std::fs::read_to_string(&file)
                .unwrap()
                .contains("trm_older")
        );
        let (v, _, _) = vault();
        let relay = Relay::with_vault(file.clone(), "Test".into(), Some(v));
        assert_eq!(relay.connection(), Some(connection));
        let text = std::fs::read_to_string(&file).unwrap();
        assert!(!text.contains("trm_older"), "{text}");
        assert!(text.contains("sealed_token"));
        let _ = std::fs::remove_dir_all(file.parent().unwrap());
    }

    #[test]
    fn a_lost_key_signs_the_device_out() {
        let file = temp_file("lost");
        let (v, lost, _) = vault();
        Relay::with_vault(file.clone(), "Test".into(), Some(v))
            .set_connection(Some(Connection {
                server: "https://notes.example.org".into(),
                token: "trm_x".into(),
            }))
            .unwrap();
        lost.store(true, std::sync::atomic::Ordering::SeqCst);
        let (v, lost_again, forgotten) = vault();
        lost_again.store(true, std::sync::atomic::Ordering::SeqCst);
        let relay = Relay::with_vault(file.clone(), "Test".into(), Some(v));
        assert_eq!(relay.connection(), None);
        assert!(!file.exists());
        assert!(forgotten.load(std::sync::atomic::Ordering::SeqCst));
        // A file damaged in the same way.
        std::fs::create_dir_all(file.parent().unwrap()).unwrap();
        std::fs::write(
            &file,
            br#"{"server":"https://x.example","sealed_token":"junk"}"#,
        )
        .unwrap();
        let (v, _, _) = vault();
        assert_eq!(
            Relay::with_vault(file.clone(), "Test".into(), Some(v)).connection(),
            None
        );
        let _ = std::fs::remove_dir_all(file.parent().unwrap());
    }

    #[test]
    fn files_are_written_whole() {
        let file = temp_file("whole");
        write_whole(&file, b"first").unwrap();
        write_whole(&file, b"second").unwrap();
        assert_eq!(std::fs::read(&file).unwrap(), b"second");
        let dir = file.parent().unwrap();
        let names: Vec<_> = std::fs::read_dir(dir)
            .unwrap()
            .map(|entry| entry.unwrap().file_name())
            .collect();
        assert_eq!(names, vec![std::ffi::OsString::from("connection.json")]);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(&file).unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o600);
        }
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn bodies_cross_the_ipc_as_base64() {
        let request: IpcRequest = serde_json::from_value(json!({
            "method": "POST",
            "path": "/api/v1/files",
            "body": "AAH/",
        }))
        .unwrap();
        assert_eq!(request.body, vec![0, 1, 255]);
        let answer = IpcResponse {
            status: 200,
            headers: vec![],
            body: vec![0, 1, 255],
        };
        assert_eq!(serde_json::to_value(answer).unwrap()["body"], "AAH/");
        let invalid = serde_json::from_value::<IpcRequest>(json!({
            "method": "POST",
            "path": "/api/v1/files",
            "body": [1, 2],
        }));
        assert!(invalid.is_err());
    }

    /// Against a real server: `TRAMEO_TEST_SERVER`, `TRAMEO_TEST_EMAIL`, `TRAMEO_TEST_PASSWORD`.
    #[tokio::test]
    async fn against_a_server() {
        let (Ok(server), Ok(email), Ok(password)) = (
            std::env::var("TRAMEO_TEST_SERVER"),
            std::env::var("TRAMEO_TEST_EMAIL"),
            std::env::var("TRAMEO_TEST_PASSWORD"),
        ) else {
            eprintln!("TRAMEO_TEST_SERVER not set: skipped");
            return;
        };
        let file = temp_file("server");
        let relay = Relay::new(file.clone(), "Trameo for tests".into());
        let wrong =
            json!({"server": server, "email": email, "password": "not the password"}).to_string();
        let (status, body) = answer(&relay, request("POST", "/native/connect", &wrong)).await;
        assert_eq!(
            (status, body["code"].as_str()),
            (StatusCode::UNAUTHORIZED, Some("bad_credentials"))
        );

        let right = json!({"server": server, "email": email, "password": password}).to_string();
        let (status, _) = answer(&relay, request("POST", "/native/connect", &right)).await;
        assert_eq!(status, StatusCode::OK);
        assert!(file.exists());

        let mut session = request("GET", "/api/v1/auth/session", "");
        // A cookie of the page never reaches the server: the token alone does.
        session
            .headers_mut()
            .insert("cookie", "trameo_session=stale".parse().unwrap());
        let (status, body) = answer(&relay, session).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["user"]["email"].as_str(), Some(email.as_str()));
        let (status, body) = answer(&relay, request("POST", "/api/v1/sync/ticket", "")).await;
        assert_eq!(status, StatusCode::OK);
        assert!(body["ticket"].as_str().unwrap().starts_with("trs_"));

        let token = relay.connection().unwrap().token;
        answer(&relay, request("POST", "/native/disconnect", "")).await;
        assert!(!file.exists());
        let revoked = reqwest::Client::new()
            .get(format!("{server}/api/v1/auth/session"))
            .bearer_auth(token)
            .send()
            .await
            .unwrap();
        assert_eq!(revoked.status(), StatusCode::UNAUTHORIZED);
    }

    #[tokio::test]
    async fn requests_over_the_ipc_keep_their_body() {
        let relay = Relay::new(temp_file("ipc"), "Test".into());
        // The body reaches the relay: the address is read, and refused.
        let answer = relay
            .handle_ipc(IpcRequest {
                method: "POST".into(),
                path: "/native/connect".into(),
                headers: vec![("content-type".into(), "application/json".into())],
                body: br#"{"server":"nope","email":"a","password":"b"}"#.to_vec(),
            })
            .await;
        let body: Value = serde_json::from_slice(&answer.body).unwrap();
        assert_eq!(
            (answer.status, body["code"].as_str()),
            (400, Some("invalid_server"))
        );
        assert!(
            answer
                .headers
                .iter()
                .any(|(name, value)| name == "content-type" && value == "application/json")
        );
        // Not signed in: /api/ is refused, as over the protocol.
        let answer = relay
            .handle_ipc(IpcRequest {
                method: "POST".into(),
                path: "/api/v1/pages?x=1".into(),
                headers: vec![],
                body: b"{}".to_vec(),
            })
            .await;
        assert_eq!(answer.status, 503);
        // Never the assets of the application, nor an invalid method.
        for (method, path) in [("POST", "/index.html"), ("NOT A METHOD", "/api/v1/pages")] {
            let answer = relay
                .handle_ipc(IpcRequest {
                    method: method.into(),
                    path: path.into(),
                    headers: vec![],
                    body: vec![],
                })
                .await;
            assert!(
                answer.status == 404 || answer.status == 400,
                "{method} {path}"
            );
        }
    }
}
