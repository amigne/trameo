// The Android Keystore vault of the device token (#634). scripts/android-apk-build.sh puts
// this file next to MainActivity.kt; the Rust code calls it through JNI (src/keystore.rs).
//
// The key: AES-256-GCM in the Android Keystore, in StrongBox when the device has one; not
// exportable, not in backups. A sealed token is base64(IV || ciphertext || tag).
package io.github.amigne.trameo

import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.security.keystore.StrongBoxUnavailableException
import android.util.Base64
import androidx.annotation.Keep
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

// Kept by name in the release build: only JNI calls it.
@Keep
object TokenVault {
  private const val ALIAS = "trameo-device-token"
  private const val STORE = "AndroidKeyStore"
  private const val CIPHER = "AES/GCM/NoPadding"
  private const val IV = 12
  private const val TAG_BITS = 128

  private fun store(): KeyStore = KeyStore.getInstance(STORE).apply { load(null) }

  private fun existing(): SecretKey? =
    (store().getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry)?.secretKey

  private fun generate(strongBox: Boolean): SecretKey {
    val spec = KeyGenParameterSpec.Builder(
      ALIAS,
      KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
    )
      .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
      .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
      .setKeySize(256)
      .setRandomizedEncryptionRequired(true)
    if (strongBox && Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
      spec.setIsStrongBoxBacked(true)
    }
    val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE)
    generator.init(spec.build())
    return generator.generateKey()
  }

  private fun key(): SecretKey =
    existing() ?: try {
      generate(strongBox = true)
    } catch (e: StrongBoxUnavailableException) {
      generate(strongBox = false)
    }

  /** The token, encrypted; null when the Keystore cannot. */
  @JvmStatic
  fun seal(token: String): String? = try {
    val cipher = Cipher.getInstance(CIPHER)
    cipher.init(Cipher.ENCRYPT_MODE, key())
    val sealed = cipher.iv + cipher.doFinal(token.toByteArray(Charsets.UTF_8))
    Base64.encodeToString(sealed, Base64.NO_WRAP)
  } catch (e: Exception) {
    null
  }

  /** The token, decrypted; null when the key is lost or invalidated, or the data changed. */
  @JvmStatic
  fun open(sealed: String): String? = try {
    val key = existing()
    if (key == null) {
      null
    } else {
      val data = Base64.decode(sealed, Base64.NO_WRAP)
      val cipher = Cipher.getInstance(CIPHER)
      cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(TAG_BITS, data, 0, IV))
      String(cipher.doFinal(data, IV, data.size - IV), Charsets.UTF_8)
    }
  } catch (e: Exception) {
    null
  }

  /** Deletes the key, at sign-out. */
  @JvmStatic
  fun forget() {
    try {
      store().deleteEntry(ALIAS)
    } catch (e: Exception) {
      // Nothing to delete.
    }
  }
}
