// ShopForge field app (Android). `:core` is plain Kotlin/JVM: capture store, sync engine,
// units, transforms, EXIF stripping. It builds and tests anywhere with a JDK.
// `:app` is the Android shell (Compose + CameraX + ARCore). It needs the Android SDK and is only
// included when local.properties names one (see app/README.md).
val sdk = file("local.properties").takeIf { it.exists() }?.readLines()?.any { it.startsWith("sdk.dir=") } ?: false
val withAndroid = sdk || System.getenv("ANDROID_HOME") != null
pluginManagement {
    repositories { gradlePluginPortal(); mavenCentral(); google() }
}
dependencyResolutionManagement {
    // google() (dl.google.com) is only needed for :app; :core resolves from Maven Central alone.
    repositories { mavenCentral(); if (withAndroid) google() }
}
rootProject.name = "shopforge-field"
include(":core")
if (withAndroid) include(":app")
