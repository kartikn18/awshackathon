plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }

android {
    namespace = "com.crashgrid"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.crashgrid"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1"
        for (key in listOf("CG_API", "CG_REGION", "CG_CLIENT_ID")) {
            buildConfigField("String", key, "\"${project.findProperty(key) ?: ""}\"")
        }
    }
    buildFeatures { buildConfig = true }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
