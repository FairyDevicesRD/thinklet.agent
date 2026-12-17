import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.compose.compiler)
    alias(libs.plugins.ksp)
    alias(libs.plugins.hilt)
}

// デモの設定は local.properties から BuildConfig の初期値として読む
val localProperties =
    Properties().apply {
        val file = rootProject.file("local.properties")
        if (file.exists()) file.inputStream().use { load(it) }
    }

fun localProperty(key: String, default: String): String =
    "\"" + (localProperties.getProperty(key) ?: default) + "\""

android {
    namespace = "ai.fd.thinklet.app.agent"
    compileSdk = 36

    defaultConfig {
        applicationId = "ai.fd.thinklet.app.agent"
        minSdk = 27
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"

        buildConfigField(
            "String",
            "AGENT_SERVER_URL",
            localProperty("AGENT_SERVER_URL", "ws://192.168.1.10:8080/v1/ws"),
        )
        buildConfigField(
            "String",
            "AGENT_DEVICE_ID",
            localProperty("AGENT_DEVICE_ID", "thinklet-001"),
        )
        buildConfigField(
            "String",
            "AGENT_DEVICE_TOKEN",
            localProperty("AGENT_DEVICE_TOKEN", "change-me"),
        )
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    testOptions { unitTests.isReturnDefaultValues = true }
}

// golden JSON(protocol/examples/)のパスを、ユニットテストに渡す
tasks.withType<Test>().configureEach {
    systemProperty("protocol.dir", rootProject.file("../protocol").path)
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.service)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.compose.material3)
    debugImplementation(libs.androidx.compose.ui.tooling)

    implementation(libs.hilt.android)
    ksp(libs.hilt.compiler)
    implementation(libs.hilt.navigation.compose)

    implementation(libs.okhttp)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.kotlinx.coroutines.android)

    implementation(libs.androidx.camera.core)
    implementation(libs.androidx.camera.camera2)
    implementation(libs.androidx.camera.lifecycle)

    implementation(libs.thinklet.sdk.audio)
    implementation(libs.thinklet.sdk.led)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)
}
