pluginManagement {
    repositories {
        google {
            content {
                includeGroupByRegex("com\\.android.*")
                includeGroupByRegex("com\\.google.*")
                includeGroupByRegex("androidx.*")
            }
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
        // THINKLET SDK(sdk-audio / sdk-led)。認証情報は環境変数または local.properties(USERNAME / TOKEN)から読む
        val localProperties =
            java.util.Properties().apply {
                val file = file("local.properties")
                if (file.exists()) file.inputStream().use { load(it) }
            }
        maven {
            name = "GitHubPackages"
            setUrl("https://maven.pkg.github.com/FairyDevicesRD/thinklet.app.sdk")
            credentials {
                username =
                    System.getenv("USERNAME") ?: localProperties.getProperty("USERNAME") ?: ""
                password = System.getenv("TOKEN") ?: localProperties.getProperty("TOKEN") ?: ""
            }
        }
    }
}

rootProject.name = "thinklet-agent"

include(":app")
