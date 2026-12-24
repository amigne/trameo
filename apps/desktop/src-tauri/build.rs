use std::time::{SystemTime, UNIX_EPOCH};

fn main() {
    tauri_build::build();

    // Build date for the About window (#757): recorded for packaged builds only (release
    // profile), so a development build shows no date. A reproducible build sets
    // SOURCE_DATE_EPOCH; otherwise the day the build runs is used.
    if std::env::var("PROFILE").as_deref() == Ok("release") {
        let secs = std::env::var("SOURCE_DATE_EPOCH")
            .ok()
            .and_then(|value| value.trim().parse::<i64>().ok())
            .unwrap_or_else(|| {
                SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .map(|elapsed| elapsed.as_secs() as i64)
                    .unwrap_or(0)
            });
        println!("cargo:rustc-env=TRAMEO_BUILD_DATE={}", iso_date(secs));
    }
    println!("cargo:rerun-if-env-changed=SOURCE_DATE_EPOCH");
}

/// The civil date (`YYYY-MM-DD`, UTC) of a Unix timestamp in seconds, without a date
/// dependency (Howard Hinnant's days-to-civil algorithm).
fn iso_date(secs: i64) -> String {
    let days = secs.div_euclid(86_400);
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!("{year:04}-{month:02}-{day:02}")
}
