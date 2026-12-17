plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.serialization) apply false
    alias(libs.plugins.compose.compiler) apply false
    alias(libs.plugins.ksp) apply false
    alias(libs.plugins.hilt) apply false
    alias(libs.plugins.spotless) apply true
}

// コードの整形は spotless(ktfmt の kotlinlang スタイル)に任せる
//   整形する: ./gradlew spotlessApply
//   検査する: ./gradlew spotlessCheck(./gradlew build / check にも含まれる)
spotless {
    kotlin {
        // 表や図など、整形してはいけない例外のために、
        // `// spotless:off` と `// spotless:on` で囲んだ範囲を、整形の対象から外せるようにする
        toggleOffOn()
        target("**/*.kt")
        // KSP や Hilt が生成するコードなど、ビルドの生成物は対象にしない
        targetExclude("**/build/**")
        ktfmt(libs.versions.ktfmt.get()).kotlinlangStyle()
        trimTrailingWhitespace()
        endWithNewline()
    }
    // Gradle のビルドスクリプトも、同じスタイルで整形する
    kotlinGradle {
        target("**/*.gradle.kts")
        targetExclude("**/build/**")
        ktfmt(libs.versions.ktfmt.get()).kotlinlangStyle()
        trimTrailingWhitespace()
        endWithNewline()
    }
}
