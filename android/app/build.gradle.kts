plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "org.surakshasetu.app"
    compileSdk = 37

    defaultConfig {
        minSdk = 26            // Android 8.0: java.util.Base64, notification channels, ~99 % of Indian phones
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
    }

    // Two apps from one codebase (docs/RESCUE_CONTRACT.md): src/main is shared (Wire v1, API client,
    // SMS sender, map, theme), src/citizen = the citizen app + SMS gateway mode, src/rescue = the rescue
    // team app. Separate package names, so both can be installed on one phone.
    flavorDimensions += "app"
    productFlavors {
        create("citizen") {
            dimension = "app"
            applicationId = "org.surakshasetu.app"
        }
        create("rescue") {
            dimension = "app"
            applicationId = "org.surakshasetu.rescue"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.getByName("debug")   // demo build; real release needs its own key
        }
    }

    // One APK per CPU family keeps the download small on a weak network (MapLibre's native
    // library is most of the size). The universal APK is for the emulator / quick installs.
    splits {
        abi {
            isEnable = true
            reset()
            include("arm64-v8a", "armeabi-v7a", "x86_64")
            isUniversalApk = true
        }
    }

    // Compress MapLibre's native library inside the APK: a smaller download on a weak network
    // (Android unpacks it once at install).
    packaging {
        jniLibs { useLegacyPackaging = true }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2026.09.00")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended:1.7.8")   // line icons; R8 keeps only the used ones
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")

    implementation("androidx.core:core-ktx:1.19.1")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.11.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")

    // Map + offline regions (vector tiles, no API key)
    implementation("org.maplibre.gl:android-sdk:13.7.1")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")   // real org.json for parser tests (android.jar has only stubs)
}
