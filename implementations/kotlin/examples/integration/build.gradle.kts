plugins {
    kotlin("jvm") version "2.2.10"
    application
}

repositories {
    // Local file repository produced by `./gradlew publish` in implementations/kotlin.
    // Override with -PtacrRepo=/path/to/repo when this directory is copied elsewhere.
    maven { url = uri((findProperty("tacrRepo") as String?) ?: "../../build/repo") }
    mavenCentral()
}

dependencies {
    implementation("tacr:tacr-kotlin:0.1.0-alpha.1")
}

kotlin { jvmToolchain(21) }

application {
    mainClass.set("example.MainKt")
}
