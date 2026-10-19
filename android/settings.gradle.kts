// Suraksha Setu citizen app (+ SMS gateway mode). Build from C:\dev\suraksha-setu\android only:
// Gradle breaks in a path that contains '!' (the Windows user folder).
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "SurakshaSetu"
include(":app")
