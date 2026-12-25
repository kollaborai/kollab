import java.util.Properties
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("rust")
}

val tauriProperties = Properties().apply {
    val propFile = file("tauri.properties")
    if (propFile.exists()) {
        propFile.inputStream().use { load(it) }
    }
}

val androidVersionCode = System.getenv("KOLLAB_ANDROID_VERSION_CODE")?.let { value ->
    value.toIntOrNull() ?: error("KOLLAB_ANDROID_VERSION_CODE must be an integer.")
} ?: tauriProperties.getProperty("tauri.android.versionCode", "1").toInt()
val androidVersionName = System.getenv("KOLLAB_ANDROID_VERSION_NAME")
    ?.takeIf { it.isNotBlank() }
    ?: tauriProperties.getProperty("tauri.android.versionName", "1.0")

val uploadKeystorePath = System.getenv("KOLLAB_ANDROID_UPLOAD_KEYSTORE_PATH")
val uploadKeystorePassword = System.getenv("KOLLAB_ANDROID_UPLOAD_KEYSTORE_PASSWORD")
val uploadKeyAlias = System.getenv("KOLLAB_ANDROID_UPLOAD_KEY_ALIAS")
val uploadKeyPassword = System.getenv("KOLLAB_ANDROID_UPLOAD_KEY_PASSWORD")
val uploadSigningValues = listOf(
    uploadKeystorePath,
    uploadKeystorePassword,
    uploadKeyAlias,
    uploadKeyPassword,
)
val hasUploadSigning = uploadSigningValues.all { !it.isNullOrBlank() }
check(uploadSigningValues.none { !it.isNullOrBlank() } || hasUploadSigning) {
    "All four KOLLAB_ANDROID_UPLOAD_* values are required to sign a release build."
}

android {
    compileSdk = 37
    namespace = "ai.kollabor.kollab"
    defaultConfig {
        manifestPlaceholders["usesCleartextTraffic"] = "false"
        applicationId = "ai.kollabor.kollab"
        listOf(
            "google_app_id" to "KOLLAB_FIREBASE_APP_ID",
            "google_api_key" to "KOLLAB_FIREBASE_API_KEY",
            "project_id" to "KOLLAB_FIREBASE_PROJECT_ID",
            "gcm_defaultSenderId" to "KOLLAB_FIREBASE_SENDER_ID",
        ).forEach { (name, env) -> resValue("string", name, System.getenv(env) ?: "") }
        minSdk = 24
        targetSdk = 37
        versionCode = androidVersionCode
        versionName = androidVersionName
    }
    signingConfigs {
        if (hasUploadSigning) {
            create("upload") {
                storeFile = file(requireNotNull(uploadKeystorePath))
                storePassword = requireNotNull(uploadKeystorePassword)
                keyAlias = requireNotNull(uploadKeyAlias)
                keyPassword = requireNotNull(uploadKeyPassword)
            }
        }
    }
    buildTypes {
        getByName("debug") {
            manifestPlaceholders["usesCleartextTraffic"] = "true"
            isDebuggable = true
            isJniDebuggable = true
            isMinifyEnabled = false
            packaging {
                jniLibs.keepDebugSymbols.add("*/arm64-v8a/*.so")
                jniLibs.keepDebugSymbols.add("*/armeabi-v7a/*.so")
                jniLibs.keepDebugSymbols.add("*/x86/*.so")
                jniLibs.keepDebugSymbols.add("*/x86_64/*.so")
            }
        }
        getByName("release") {
            if (hasUploadSigning) {
                signingConfig = signingConfigs.getByName("upload")
            }
            optimization {
               enable = true
            }
            proguardFiles(
                *fileTree(".") {
                  include("**/*.pro")
                  exclude("build/**")
                }.files.toTypedArray()
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
    buildFeatures {
        buildConfig = true
        resValues = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget = JvmTarget.JVM_1_8
    }
}

rust {
    rootDirRel = "../../../"
}

dependencies {
    implementation("androidx.webkit:webkit:1.14.0")
    implementation("androidx.appcompat:appcompat:1.7.1")
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.lifecycle:lifecycle-process:2.10.0")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test.ext:junit:1.1.4")
    androidTestImplementation("androidx.test.espresso:espresso-core:3.5.0")
}

apply(from = file("tauri.build.gradle.kts"))
