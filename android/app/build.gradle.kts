import java.io.File
import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

val keystorePropsFile = rootProject.file("keystore.properties")
val keystoreProps = Properties().apply {
    if (keystorePropsFile.isFile) {
        keystorePropsFile.inputStream().use { load(it) }
    }
}

fun signingProp(propKey: String, envKey: String): String? =
    keystoreProps.getProperty(propKey)?.takeIf { it.isNotBlank() }
        ?: System.getenv(envKey)?.takeIf { it.isNotBlank() }

val releaseStoreFilePath = signingProp("storeFile", "ANDROID_KEYSTORE_PATH")
val releaseStorePassword = signingProp("storePassword", "ANDROID_KEYSTORE_PASSWORD")
val releaseKeyAlias = signingProp("keyAlias", "ANDROID_KEY_ALIAS")
val releaseKeyPassword = signingProp("keyPassword", "ANDROID_KEY_PASSWORD")
val resolvedStoreFile: File? = releaseStoreFilePath?.let { p ->
    val f = if (File(p).isAbsolute) File(p) else rootProject.file(p)
    f.takeIf { it.isFile }
}
val hasReleaseSigning = resolvedStoreFile != null &&
    !releaseStorePassword.isNullOrBlank() &&
    !releaseKeyAlias.isNullOrBlank() &&
    !releaseKeyPassword.isNullOrBlank()

val resolvedVersionName = (project.findProperty("versionName") as? String)?.trim()?.takeIf { it.isNotEmpty() }
    ?: System.getenv("ANDROID_VERSION_NAME")?.trim()?.takeIf { it.isNotEmpty() }
    ?: "2.3.2"
val rawVersionCode = (project.findProperty("versionCode") as? String)?.trim()?.takeIf { it.isNotEmpty() }
    ?: System.getenv("ANDROID_VERSION_CODE")?.trim()?.takeIf { it.isNotEmpty() }
val resolvedVersionCode = if (rawVersionCode != null) {
    rawVersionCode.toIntOrNull()?.takeIf { it >= 1 }
        ?: throw GradleException("Invalid versionCode '$rawVersionCode' (expected positive integer)")
} else {
    20302
}
val resolvedGitCommit = providers.exec {
    commandLine("git", "rev-parse", "--short=7", "HEAD")
    workingDir = rootProject.projectDir
    isIgnoreExitValue = true
}.standardOutput.asText.map { out ->
    val clean = out.trim()
    if (clean.matches(Regex("[0-9a-fA-F]{7,12}"))) clean else "local"
}.getOrElse("local")

android {
    namespace = "com.nx620v.suite"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.nx620v.suite"
        minSdk = 28
        targetSdk = 37
        versionCode = resolvedVersionCode
        versionName = resolvedVersionName
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "GIT_COMMIT", "\"$resolvedGitCommit\"")
        buildConfigField("String", "GITHUB_REPO", "\"londresarthur/nx620v-suite\"")
    }

    androidResources {
        localeFilters += listOf("pt", "en")
    }

    signingConfigs {
        if (hasReleaseSigning) {
            create("release") {
                storeFile = resolvedStoreFile
                storePassword = releaseStorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            ndk {
                abiFilters += listOf("arm64-v8a", "armeabi-v7a")
            }
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    packaging {
        resources.excludes += setOf(
            "META-INF/*.kotlin_module",
            "META-INF/versions/**",
            "DebugProbesKt.bin",
            "META-INF/{AL2.0,LGPL2.1}",
        )
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.09.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.animation:animation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    implementation("androidx.core:core-ktx:1.19.1")
    implementation("androidx.core:core-splashscreen:1.2.0")
    implementation("androidx.profileinstaller:profileinstaller:1.4.1")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.11.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")

    // Direct router communication: TP-Link GDPR HTTP API + Dropbear SSH
    implementation("com.squareup.okhttp3:okhttp:5.5.1")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0")
    implementation("com.github.mwiede:jsch:0.2.21")
    implementation("com.google.zxing:core:3.5.3")
    implementation("org.maplibre.gl:android-sdk:13.7.1")
    implementation("org.tukaani:xz:1.10")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.11.0")
}
