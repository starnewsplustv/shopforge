// Android shell for the field app. NOT COMPILED YET: the Android SDK download host is blocked in the
// build sandbox. Build on a machine with Android Studio (see README.md). Versions to re-check then.
plugins {
    id("com.android.application") version "8.13.0"
    kotlin("android")
    id("org.jetbrains.kotlin.plugin.compose") version "2.2.21"
}

android {
    namespace = "com.lawless.shopforge.field"
    compileSdk = 36
    defaultConfig {
        applicationId = "com.lawless.shopforge.field"
        minSdk = 29          // Android 10+: ARCore and scoped storage
        targetSdk = 36
        versionCode = 1
        versionName = "0.3.0"
        buildConfigField("String", "API_BASE", "\"https://shopforge.lan\"")
    }
    buildFeatures { compose = true; buildConfig = true }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_21; targetCompatibility = JavaVersion.VERSION_21 }
}

dependencies {
    implementation(project(":core"))
    implementation(platform("androidx.compose:compose-bom:2025.10.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.11.0")
    implementation("androidx.camera:camera-camera2:1.5.1")
    implementation("androidx.camera:camera-lifecycle:1.5.1")
    implementation("androidx.camera:camera-view:1.5.1")
    implementation("androidx.work:work-runtime-ktx:2.10.5")
    implementation("com.google.ar:core:1.51.0")
}
