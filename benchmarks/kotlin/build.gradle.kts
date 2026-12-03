plugins {
    kotlin("jvm") version "2.2.10"
    application
}

repositories {
    // Published 0.1.0-alpha.2 Maven repository (release asset tacr-kotlin-0.1.0-alpha.2-maven-repo.tar.gz,
    // or the staged copy in .work/release). Override with -PtacrRepo=/path/to/repo.
    maven { url = uri((findProperty("tacrRepo") as String?) ?: "../../.work/release/0.1.0-alpha.2/kotlin/repo") }
    mavenCentral()
}

dependencies {
    implementation("tacr:tacr-kotlin:0.1.0-alpha.2")
}

kotlin { jvmToolchain(21) }

application {
    mainClass.set("tacrbench.MainKt")
    applicationName = "tacr-bench"
}
