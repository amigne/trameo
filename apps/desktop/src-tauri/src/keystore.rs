//! The Android Keystore vault of the device token (#634).
//!
//! The key is an AES-256 key of the Android Keystore, in StrongBox when the device has one,
//! otherwise in its trusted environment when it has one: it never leaves it, and is not in
//! backups. The cipher runs in `TokenVault` (android/TokenVault.kt), reached through JNI.

use jni::JavaVM;
use jni::objects::{JClass, JObject, JString, JValue};

use crate::relay::Vault;

const CLASS: &str = "io.github.amigne.trameo.TokenVault";

pub struct Keystore;

/// Runs `call` with the `TokenVault` class, on a thread attached to the Java VM. None when
/// Java raised an exception or a call failed.
fn with_vault<R>(
    call: impl FnOnce(&mut jni::JNIEnv, &JClass) -> jni::errors::Result<R>,
) -> Option<R> {
    let context = ndk_context::android_context();
    // SAFETY: the VM and the activity given by the Android runtime to the application,
    // valid as long as it runs.
    let vm = unsafe { JavaVM::from_raw(context.vm().cast()) }.ok()?;
    let mut env = vm.attach_current_thread().ok()?;
    let activity = unsafe { JObject::from_raw(context.context().cast()) };
    let result = (|| {
        // From a native thread, only the application's class loader knows its classes.
        let loader = env
            .call_method(
                &activity,
                "getClassLoader",
                "()Ljava/lang/ClassLoader;",
                &[],
            )?
            .l()?;
        let name = env.new_string(CLASS)?;
        let class = env
            .call_method(
                &loader,
                "loadClass",
                "(Ljava/lang/String;)Ljava/lang/Class;",
                &[JValue::Object(&name)],
            )?
            .l()?;
        call(&mut env, &JClass::from(class))
    })();
    if env.exception_check().unwrap_or(false) {
        let _ = env.exception_clear();
        return None;
    }
    result.ok()
}

/// Calls a static `(String) -> String?` method of `TokenVault`.
fn text_call(method: &str, input: &str) -> Option<String> {
    with_vault(|env, class| {
        let input = env.new_string(input)?;
        let output = env
            .call_static_method(
                class,
                method,
                "(Ljava/lang/String;)Ljava/lang/String;",
                &[JValue::Object(&input)],
            )?
            .l()?;
        if output.is_null() {
            return Ok(None);
        }
        let text: String = env.get_string(&JString::from(output))?.into();
        Ok(Some(text))
    })
    .flatten()
}

impl Vault for Keystore {
    fn seal(&self, token: &str) -> Result<String, String> {
        text_call("seal", token).ok_or_else(|| "the Android Keystore cannot encrypt".into())
    }

    fn open(&self, sealed: &str) -> Option<String> {
        text_call("open", sealed)
    }

    fn forget(&self) {
        let _ = with_vault(|env, class| {
            env.call_static_method(class, "forget", "()V", &[])?;
            Ok(())
        });
    }
}
