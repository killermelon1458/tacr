// Standalone example build: it is NOT part of the library's Gradle project.
// It consumes the published artifact from a local Maven repository only.
pluginManagement {
    repositories {
        gradlePluginPortal()
        mavenCentral()
    }
}
rootProject.name = "tacr-integration-example"
