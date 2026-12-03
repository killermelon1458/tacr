import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    kotlin("jvm") version "2.2.10"
}

group = "tacr"
version = "0.1.0-draft2"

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
