plugins {
    kotlin("jvm")
    kotlin("plugin.serialization")
    application
}

kotlin { jvmToolchain(21) }

dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    testImplementation(kotlin("test"))
}

application { mainClass.set("com.lawless.shopforge.core.ReplayCliKt") }

tasks.test {
    useJUnitPlatform()
    systemProperty("shopforge.repo", rootDir.parentFile.parentFile.absolutePath)
    testLogging { events("passed", "failed"); showStandardStreams = false }
}

// Fat jar so the replay harness can launch separate JVM processes (crash, then reopen).
tasks.register<Jar>("replayJar") {
    archiveFileName.set("shopforge-replay.jar")
    manifest { attributes["Main-Class"] = "com.lawless.shopforge.core.ReplayCliKt" }
    from(sourceSets.main.get().output)
    dependsOn(configurations.runtimeClasspath)
    from({ configurations.runtimeClasspath.get().filter { it.name.endsWith("jar") }.map { zipTree(it) } })
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
}
