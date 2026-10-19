// Same plugin versions as the Flutter toolchain test that built on this machine (AGP 9.1, Gradle 9.3.1, Kotlin 2.4).
plugins {
    id("com.android.application") version "9.1.0" apply false
    id("org.jetbrains.kotlin.android") version "2.4.0" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.4.0" apply false
}
