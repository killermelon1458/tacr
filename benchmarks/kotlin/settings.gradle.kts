// Standalone benchmark build: NOT part of the library's Gradle project.
// It consumes the published tacr-kotlin artifact from a local Maven repository only.
pluginManagement {
    repositories {
        gradlePluginPortal()
        mavenCentral()
    }
}
rootProject.name = "tacr-bench-kotlin"
