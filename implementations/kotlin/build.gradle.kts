import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    kotlin("jvm") version "2.2.10"
    `maven-publish`
}

// Library version (not the TACR V1 wire version, which is fixed by the specification).
group = "tacr"
version = "0.1.0-alpha.2"

repositories {
    mavenCentral()
}

dependencies {
    testImplementation(platform("org.junit:junit-bom:5.14.5"))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

java {
    // Java 8 bytecode keeps the library loadable by Android D8 on old API levels.
    sourceCompatibility = JavaVersion.VERSION_1_8
    targetCompatibility = JavaVersion.VERSION_1_8
    withSourcesJar()
}

// Reproducible archives: fixed entry order and timestamps.
tasks.withType<AbstractArchiveTask>().configureEach {
    isPreserveFileTimestamps = false
    isReproducibleFileOrder = true
}

// Ship the project license in the library and sources jars.
listOf("jar", "sourcesJar").forEach { name ->
    tasks.named<Jar>(name) {
        from(layout.projectDirectory.file("LICENSE")) { into("META-INF") }
    }
}

// Library publication only (the interop driver jar is never published).
// ./gradlew publish  ->  Maven layout under build/repo (local file repository; nothing is uploaded).
publishing {
    publications {
        create<MavenPublication>("library") {
            artifactId = "tacr-kotlin"
            from(components["java"])
            pom {
                name.set("TACR V1 for Kotlin/JVM")
                description.set("Transport-Agnostic Chunking and Reconstruction, V1 Draft 2 wire protocol (development prerelease; specification not frozen)")
                licenses {
                    license {
                        name.set("Apache-2.0")
                        url.set("https://www.apache.org/licenses/LICENSE-2.0.txt")
                        distribution.set("repo")
                    }
                }
            }
        }
    }
    repositories {
        maven {
            name = "localBuild"
            url = uri(layout.buildDirectory.dir("repo"))
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_1_8)
    }
    explicitApi()
}

// Main sources compile against the Java 8 API surface only, so any use of a
// newer JDK API (e.g. java.util.zip.CRC32C, java.nio.file outside the guarded
// helper) fails the build. Tests may use the full test JDK for cross-checks.
tasks.named<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>("compileKotlin") {
    compilerOptions.freeCompilerArgs.add("-Xjdk-release=1.8")
}
tasks.named<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>("compileTestKotlin") {
    compilerOptions.jvmTarget.set(JvmTarget.JVM_21)
}
tasks.named<JavaCompile>("compileTestJava") {
    sourceCompatibility = "21"
    targetCompatibility = "21"
}

tasks.test {
    useJUnitPlatform()
    maxHeapSize = "1g"
    systemProperty("tacr.spec.dir", rootDir.resolve("../../spec/v1").absolutePath)
    testLogging {
        events("failed")
        showStandardStreams = true
        exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL
    }
}

// M6 interop test driver (test code; not part of the library artifact).
// Built as a self-contained jar so the harness can launch and SIGKILL the JVM directly:
//   ./gradlew interopJar  ->  java -jar build/libs/tacr-interop-driver.jar ROOT [--frame N]
val interop: SourceSet by sourceSets.creating {
    compileClasspath += sourceSets["main"].output
    runtimeClasspath += sourceSets["main"].output
}
configurations[interop.implementationConfigurationName].extendsFrom(configurations["implementation"])
configurations[interop.runtimeOnlyConfigurationName].extendsFrom(configurations["runtimeOnly"])

tasks.register<Jar>("interopJar") {
    group = "build"
    description = "Self-contained M6 interop endpoint driver jar"
    archiveFileName.set("tacr-interop-driver.jar")
    manifest { attributes["Main-Class"] = "tacr.interop.DriverKt" }
    from(sourceSets["main"].output)
    from(interop.output)
    dependsOn(interop.runtimeClasspath)
    from({ interop.runtimeClasspath.filter { it.name.endsWith(".jar") }.map { zipTree(it) } })
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
    exclude("META-INF/*.SF", "META-INF/*.DSA", "META-INF/*.RSA", "META-INF/versions/**")
}

// Benchmarks (not run by `test`): ./gradlew bench -PbenchArgs="<scratch dir> 100,1024" -PbenchHeap=64m
tasks.register<JavaExec>("bench") {
    group = "verification"
    description = "Runs primitive and file-backed transfer benchmarks"
    dependsOn("testClasses")
    classpath = sourceSets["test"].runtimeClasspath
    mainClass.set("tacr.bench.Bench")
    maxHeapSize = (project.findProperty("benchHeap") as String?) ?: "64m"
    args = ((project.findProperty("benchArgs") as String?) ?: "build/bench 100").split(" ")
}
